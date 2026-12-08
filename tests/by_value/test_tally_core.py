"""The core by value: behaviour that lasts. Refusals a later task replaces are in test_tally_deferred_*.py.

A test checks the module is present before importing it, so that without it the test fails by assertion.
Result types are told apart with isinstance: empty named tuples compare equal.
"""

import importlib
import importlib.util
import json
import unittest

MAX = 9223372036854775807


class Core(unittest.TestCase):
    def load(self, name):
        full = f"tally.core.{name}"
        self.assertIsNotNone(importlib.util.find_spec(full), f"{full} is missing")
        return importlib.import_module(full)

    def refused(self, result, code):
        records = self.load("records")
        self.assertIsInstance(result, records.Error)
        self.assertEqual(result.code, code)


def record(**changes):
    """A plain assistant record carrying usage; a change replaces or, given `...`, removes a key."""
    usage = {
        "input_tokens": 4,
        "cache_read_input_tokens": 2,
        "cache_creation_input_tokens": 1,
        "output_tokens": 3,
        "output_tokens_details": {"thinking_tokens": 1},
    }
    message = {"id": "m1", "model": "demo-c", "usage": usage}
    top = {"type": "assistant", "sessionId": "base", "timestamp": "2040-01-01T00:00:01.000Z", "message": message}
    for path, value in changes.items():
        *parents, key = path.split("__")
        target = top
        for parent in parents:
            target = target[{"details": "output_tokens_details"}.get(parent, parent)]
        if value is ...:
            del target[key]
        else:
            target[key] = value
    return top


class Decoding(Core):
    def test_a_plain_line_decodes(self):
        records = self.load("records")
        self.assertEqual(records.decode_line(b'{"a":[1,{"b":null}]}\n'), {"a": [1, {"b": None}]})

    def test_each_line_that_is_not_one_json_object_is_refused(self):
        records = self.load("records")
        self.assertEqual(records.decode_line(b"{}"), {})
        for name, data in (
            ("not UTF-8", b'{"a":"\xff"}'),
            ("a byte order mark", b"\xef\xbb\xbf{}"),
            ("not JSON", b"{"),
            ("empty", b"\n"),
            ("two values", b"{} {}"),
            ("a duplicate key", b'{"a":1,"a":2}'),
            ("a nested duplicate key", b'{"a":{"b":1,"b":1}}'),
            ("NaN", b'{"a":NaN}'),
            ("Infinity", b'{"a":Infinity}'),
            ("minus Infinity", b'{"a":-Infinity}'),
            ("a list at the top", b"[]"),
            ("a string at the top", b'"a"'),
            ("null at the top", b"null"),
            ("nesting too deep", b'{"a":' + b"[" * 200000 + b"]" * 200000 + b"}"),
            ("a number Python refuses to read", b'{"a":' + b"9" * 5000 + b"}"),
        ):
            with self.subTest(name):
                self.refused(records.decode_line(data), "INVALID_LINE")


class Timestamps(Core):
    def test_a_canonical_time_is_returned_as_it_is(self):
        records = self.load("records")
        for value in (
            "2040-01-01T00:00:00.000Z",
            "2040-12-31T23:59:59.999Z",
            "2040-02-29T00:00:00.000Z",
            "2000-02-29T00:00:00.000Z",
        ):
            with self.subTest(value):
                self.assertEqual(records.normalize_timestamp(value), value)

    def test_anything_else_is_refused(self):
        records = self.load("records")
        for value in (
            "2041-02-29T00:00:00.000Z",
            "2100-02-29T00:00:00.000Z",
            "2040-04-31T00:00:00.000Z",
            "2040-00-01T00:00:00.000Z",
            "2040-13-01T00:00:00.000Z",
            "2040-01-00T00:00:00.000Z",
            "2040-01-01T24:00:00.000Z",
            "2040-01-01T00:60:00.000Z",
            "2040-01-01T00:00:60.000Z",
            "2040-01-01T00:00:00Z",
            "2040-01-01T00:00:00.000+00:00",
            "2040-01-01 00:00:00.000Z",
            "2040-01-01T00:00:00.000Z ",
            "2040-01-0١T00:00:00.000Z",
            "+040-01-01T00:00:00.000Z",
            None,
            1,
        ):
            with self.subTest(value=value):
                self.refused(records.normalize_timestamp(value), "INVALID_LINE")


class Projection(Core):
    def call(self, source_record):
        records = self.load("records")
        result = records.project_record("claude", source_record)
        self.assertIsInstance(result, records.ClaudeCall)
        return result

    def test_a_call_carries_its_projected_fields(self):
        result = self.call(record())
        self.assertEqual(result.call.key, "m1")
        self.assertIsNone(result.call.source_turn_id)
        self.assertEqual(result.call.timestamp, "2040-01-01T00:00:01.000Z")
        self.assertEqual(result.call.model, "demo-c")
        self.assertEqual(result.call.counts, (4, 2, 1, 3, 1))
        self.assertEqual(result.call.session_native_id, "base")
        self.assertIsNone(result.call.thread_id)
        self.assertIsNone(result.agent_id)
        self.assertIs(result.is_sidechain, False)

    def test_agent_and_sidechain_facts_are_carried(self):
        result = self.call(record(agentId="a1", isSidechain=True))
        self.assertEqual((result.agent_id, result.is_sidechain), ("a1", True))
        self.assertIsNone(self.call(record(agentId=None)).agent_id)

    def test_absent_cache_and_reasoning_counts_are_zero(self):
        for name, changes in (
            ("each key absent", {
                "message__usage__cache_read_input_tokens": ...,
                "message__usage__cache_creation_input_tokens": ...,
                "message__usage__details__thinking_tokens": ...,
            }),
            ("no details object", {
                "message__usage__cache_read_input_tokens": ...,
                "message__usage__cache_creation_input_tokens": ...,
                "message__usage__output_tokens_details": ...,
            }),
        ):
            with self.subTest(name):
                self.assertEqual(self.call(record(**changes)).call.counts, (4, 0, 0, 3, 0))

    def test_boundary_values_are_accepted(self):
        for name, changes in (
            ("the largest count", {"message__usage__input_tokens": MAX}),
            ("reasoning equal to output", {"message__usage__details__thinking_tokens": 3}),
            ("a 256 byte id", {"message__id": "a" * 256}),
            ("256 bytes of two-byte characters", {"message__id": "é" * 128}),
        ):
            with self.subTest(name):
                self.call(record(**changes))

    def test_a_bad_message_line_or_time_is_an_invalid_line(self):
        records = self.load("records")
        self.call(record())
        for name, changes in (
            ("message absent", {"message": ...}),
            ("message not an object", {"message": []}),
            ("id absent", {"message__id": ...}),
            ("id not a string", {"message__id": 1}),
            ("id blank", {"message__id": "  "}),
            ("id with a control character", {"message__id": "a\x1fb"}),
            ("id with a delete character", {"message__id": "a\x7fb"}),
            ("id with a C1 control character", {"message__id": "a\x9fb"}),
            ("id too long", {"message__id": "a" * 257}),
            ("id too long in bytes", {"message__id": "é" * 129}),
            ("id with a lone surrogate", {"message__id": "a\ud800"}),
            ("model absent", {"message__model": ...}),
            ("model null", {"message__model": None}),
            ("model with a lone surrogate", {"message__model": "\udfff"}),
            ("the reserved model", {"message__model": "<mixed>"}),
            ("timestamp absent", {"timestamp": ...}),
            ("timestamp invalid", {"timestamp": "2040-01-01"}),
        ):
            with self.subTest(name):
                self.refused(records.project_record("claude", record(**changes)), "INVALID_LINE")

    def test_a_bad_identity_on_a_call_is_refused(self):
        records = self.load("records")
        self.call(record())
        for name, changes in (
            ("sessionId absent", {"sessionId": ...}),
            ("sessionId null", {"sessionId": None}),
            ("sessionId blank", {"sessionId": ""}),
            ("sessionId not a string", {"sessionId": 7}),
            ("sessionId with a lone surrogate", {"sessionId": "\ud800"}),
            ("agentId invalid", {"agentId": ""}),
            ("agentId not a string", {"agentId": 1}),
            ("isSidechain not a boolean", {"isSidechain": 1}),
            ("isSidechain null", {"isSidechain": None}),
        ):
            with self.subTest(name):
                self.refused(records.project_record("claude", record(**changes)), "INVALID_IDENTITY")

    def test_bad_usage_is_refused(self):
        records = self.load("records")
        self.call(record())
        for name, changes in (
            ("usage not an object", {"message__usage": 4}),
            ("usage null", {"message__usage": None}),
            ("input missing", {"message__usage__input_tokens": ...}),
            ("output missing", {"message__usage__output_tokens": ...}),
            ("negative", {"message__usage__input_tokens": -1}),
            ("a float", {"message__usage__input_tokens": 1.0}),
            ("a string", {"message__usage__output_tokens": "3"}),
            ("a boolean", {"message__usage__input_tokens": True}),
            ("a null cache count", {"message__usage__cache_read_input_tokens": None}),
            ("a negative cache write", {"message__usage__cache_creation_input_tokens": -1}),
            ("above the largest integer", {"message__usage__input_tokens": MAX + 1}),
            ("details not an object", {"message__usage__output_tokens_details": []}),
            ("details null", {"message__usage__output_tokens_details": None}),
            ("a boolean reasoning count", {"message__usage__details__thinking_tokens": False}),
            ("reasoning above output", {"message__usage__details__thinking_tokens": 4}),
        ):
            with self.subTest(name):
                self.refused(records.project_record("claude", record(**changes)), "INVALID_USAGE")

    def test_identity_is_checked_before_the_line_and_the_line_before_usage(self):
        records = self.load("records")
        identity_first = record(sessionId="", timestamp="bad", message__usage=1)
        self.refused(records.project_record("claude", identity_first), "INVALID_IDENTITY")
        line_next = record(timestamp="bad", message__usage=1)
        self.refused(records.project_record("claude", line_next), "INVALID_LINE")

    def test_a_record_that_is_not_a_call_identifies_the_session(self):
        records = self.load("records")
        for name, source_record in (
            ("a user record", {"type": "user", "sessionId": "base"}),
            ("a system record", {"type": "system", "subtype": "other", "sessionId": "base"}),
            ("an unknown type", {"type": "later", "sessionId": "base"}),
            ("no type", {"sessionId": "base"}),
            ("an assistant record without usage", record(message__usage=...)),
        ):
            with self.subTest(name):
                result = records.project_record("claude", source_record)
                self.assertIsInstance(result, records.Session)
                self.assertEqual((result.native_id, result.parent_thread_id), ("base", None))

    def test_a_record_that_names_no_session_is_ignored(self):
        records = self.load("records")
        for name, source_record in (
            ("no sessionId", {"type": "user"}),
            ("a null sessionId", {"type": "user", "sessionId": None}),
            ("an assistant record without usage", record(message__usage=..., sessionId=...)),
        ):
            with self.subTest(name):
                self.assertIsInstance(records.project_record("claude", source_record), records.Ignore)

    def test_an_invalid_session_id_is_refused_on_a_record_that_is_not_a_call(self):
        records = self.load("records")
        for name, source_record in (
            ("a user record", {"type": "user", "sessionId": ""}),
            ("an assistant record without usage", record(message__usage=..., sessionId=5)),
        ):
            with self.subTest(name):
                self.refused(records.project_record("claude", source_record), "INVALID_IDENTITY")

    def test_invalid_agent_facts_are_refused_on_a_record_that_is_not_a_call(self):
        records = self.load("records")
        plain = {"type": "user", "sessionId": "base", "agentId": None, "isSidechain": False}
        self.assertIsInstance(records.project_record("claude", plain), records.Session)
        for name, source_record in (
            ("agentId blank", {"type": "user", "sessionId": "base", "agentId": ""}),
            ("agentId not a string", {"type": "user", "sessionId": "base", "agentId": 5}),
            ("isSidechain not a boolean", {"type": "user", "sessionId": "base", "isSidechain": "yes"}),
            ("isSidechain null", {"type": "user", "sessionId": "base", "isSidechain": None}),
            ("an assistant record without usage", record(message__usage=..., isSidechain=1)),
        ):
            with self.subTest(name):
                self.refused(records.project_record("claude", source_record), "INVALID_IDENTITY")

    def test_an_unknown_source_is_refused(self):
        records = self.load("records")
        self.refused(records.project_record("other", record()), "INVALID_SOURCE")
        self.refused(records.project_record("other", {"type": "attachment"}), "INVALID_SOURCE")

    def test_the_rollup_and_lineage_shapes_are_recognised(self):
        records = self.load("records")
        for source_record, rollup, lineage in (
            ({"type": "attachment"}, True, False),
            ({"type": "cost-state"}, True, False),
            ({"type": "user", "toolUseResult": None}, True, False),
            ({"type": "assistant", "toolUseResult": {}}, False, False),
            ({"type": "derived-from"}, False, True),
            ({"type": "system", "subtype": "compact_boundary"}, False, True),
            ({"type": "system", "subtype": "other"}, False, False),
            ({"type": "user", "isCompactSummary": True}, False, True),
            ({"type": "user", "isCompactSummary": 1}, False, False),
            ({"type": "user"}, False, False),
            ({"type": ["attachment"]}, False, False),
        ):
            with self.subTest(json.dumps(source_record)):
                self.assertIs(records.is_claude_rollup(source_record), rollup)
                self.assertIs(records.is_claude_lineage(source_record), lineage)


class Calls(Core):
    def a_call(self, counts=(4, 2, 1, 3, 1), model="demo-c", at="2040-01-01T00:00:01.000Z"):
        records = self.load("records")
        return records.Call("m1", None, at, model, counts, "base", None)


class Acceptance(Calls):
    def test_a_new_key_is_inserted(self):
        records, counts = self.load("records"), self.load("counts")
        self.assertIsInstance(counts.accept_call(self.a_call(), None), records.Insert)

    def test_a_seen_key_with_other_counts_is_a_conflict(self):
        records, counts = self.load("records"), self.load("counts")
        result = counts.accept_call(self.a_call(), self.a_call(counts=(5, 2, 1, 3, 1)))
        self.assertIsInstance(result, records.Conflict)
        self.assertEqual(result.code, "CONFLICT")


class SummaryFold(Calls):
    def fold(self, *calls):
        counts = self.load("counts")
        summary = counts.new_summary()
        for one in calls:
            summary = counts.update_summary(summary, one)
        return summary

    def test_an_empty_summary(self):
        counts = self.load("counts")
        empty = counts.new_summary()
        self.assertEqual(tuple(empty), (0, (0, 0, 0, 0, 0), None, None, None, False, 0))
        self.assertIsNone(counts.stored_model(empty))

    def test_counts_add_by_column_and_times_are_the_earliest_and_latest(self):
        counts = self.load("counts")
        later = self.a_call(counts=(3, 1, 0, 2, 1), at="2040-01-01T00:00:05.000Z")
        earlier = self.a_call(at="2040-01-01T00:00:01.000Z")
        summary = self.fold(later, earlier)
        self.assertEqual(summary.call_count, 2)
        self.assertEqual(summary.counts, (7, 3, 1, 5, 2))
        self.assertEqual(summary.started_at, "2040-01-01T00:00:01.000Z")
        self.assertEqual(summary.ended_at, "2040-01-01T00:00:05.000Z")
        self.assertEqual(counts.stored_model(summary), "demo-c")

    def test_two_models_are_mixed(self):
        counts = self.load("counts")
        summary = self.fold(self.a_call(), self.a_call(model="demo-d"), self.a_call())
        self.assertEqual(counts.stored_model(summary), "<mixed>")

    def test_an_unresolved_model_hides_the_known_one(self):
        counts = self.load("counts")
        summary = self.fold(self.a_call(), self.a_call(model=None))
        self.assertEqual(summary.unresolved_count, 1)
        self.assertIsNone(counts.stored_model(summary))

    def test_mixed_wins_over_unresolved(self):
        counts = self.load("counts")
        summary = self.fold(self.a_call(model=None), self.a_call(), self.a_call(model="demo-d"))
        self.assertEqual(counts.stored_model(summary), "<mixed>")

    def test_a_sum_up_to_the_largest_integer_is_kept_and_one_above_is_refused_in_each_column(self):
        counts = self.load("counts")
        self.assertEqual(counts.add_counts((MAX - 1, 0, 0, 0, 0), (1, 0, 0, 0, 0)), (MAX, 0, 0, 0, 0))
        for column in range(5):
            with self.subTest(column=column):
                left = tuple(MAX if index == column else 0 for index in range(5))
                right = tuple(1 if index == column else 0 for index in range(5))
                self.refused(counts.add_counts(left, right), "INVALID_USAGE")
        full = self.fold(self.a_call(counts=(MAX, 0, 0, 0, 0)))
        self.refused(counts.update_summary(full, self.a_call()), "INVALID_USAGE")


class Progress(Core):
    def saved(self):
        records = self.load("records")
        return records.SavedProgress("key", 1, 2, 10, "head", "tail", 10, 100)

    def observed(self, **changes):
        records = self.load("records")
        facts = {"file_key": "key", "device": 1, "inode": 2, "size": 10, "mtime_ns": 100, "head_sha256": "head", "tail_sha256": "tail"}
        facts.update(changes)
        return records.ObservedFile(**facts)

    def test_a_new_file_starts_and_an_unchanged_one_continues(self):
        records, progress = self.load("records"), self.load("progress")
        self.assertIsInstance(progress.plan_read(None, self.observed()), records.Start)
        result = progress.plan_read(self.saved(), self.observed())
        self.assertIsInstance(result, records.Continue)
        self.assertEqual(result.offset, 10)

    def test_each_changed_fact_is_a_changed_file(self):
        records, progress = self.load("records"), self.load("progress")
        for name, changes in (
            ("another path", {"file_key": "other"}),
            ("another device", {"device": 9}),
            ("another inode", {"inode": 9}),
            ("another head", {"head_sha256": "x"}),
            ("another tail", {"tail_sha256": "x"}),
            ("truncated", {"size": 9}),
            ("same size, rewritten", {"mtime_ns": 101}),
        ):
            with self.subTest(name):
                self.assertIsInstance(progress.plan_read(self.saved(), self.observed(**changes)), records.ChangedFile)

    def test_only_a_terminated_line_inside_the_snapshot_advances(self):
        records, progress = self.load("records"), self.load("progress")
        result = progress.line_progress(5, 5, True, 10)
        self.assertIsInstance(result, records.Advance)
        self.assertEqual(result.offset, 10)
        for name, arguments in (("unterminated", (5, 5, False, 10)), ("past the snapshot", (5, 6, True, 10))):
            with self.subTest(name):
                self.assertIsInstance(progress.line_progress(*arguments), records.StopBeforeLine)

    def test_a_line_over_the_limit_is_refused(self):
        progress = self.load("progress")
        self.assertIsNone(progress.line_limit(8388608))
        self.refused(progress.line_limit(8388609), "LIMIT")


class Identity(Core):
    def identity(self, source="claude", stem="base", native="base", agent=None, sidechain=False):
        records, identity = self.load("records"), self.load("identity")
        layout = records.Layout("claude_main", stem, None, None)
        facts = records.IdentityFacts(native, None, agent, sidechain, None)
        return identity.session_identity(source, layout, facts)

    def test_a_main_file_has_a_session_key_and_no_parent(self):
        records = self.load("records")
        result = self.identity()
        self.assertIsInstance(result, records.SessionIdentity)
        self.assertEqual((result.key, result.parent_key), ("session:base", None))

    def test_separators_in_an_id_are_escaped(self):
        for native, key in (("a:b", "session:a%3Ab"), ("a%3Ab", "session:a%253Ab"), ("%:", "session:%25%3A")):
            with self.subTest(native):
                self.assertEqual(self.identity(stem=native, native=native).key, key)

    def test_a_main_file_that_disagrees_with_its_record_is_refused(self):
        for name, changes in (
            ("another session id", {"native": "other"}),
            ("an agent id", {"agent": "a1"}),
            ("a sidechain", {"sidechain": True}),
            ("an unknown source", {"source": "other"}),
        ):
            with self.subTest(name):
                self.refused(self.identity(**changes), "INVALID_IDENTITY")

    def test_a_session_key_belongs_to_one_file(self):
        identity = self.load("identity")
        self.assertIsNone(identity.claim_session(None, "one"))
        self.assertIsNone(identity.claim_session("one", "one"))
        self.refused(identity.claim_session("one", "two"), "INVALID_IDENTITY")


def header(magic=b"SQLite format 3\x00", version=1, application=0x54414C59, length=100):
    data = bytearray(100)
    data[:16] = magic
    data[60:64] = version.to_bytes(4, "big")
    data[68:72] = application.to_bytes(4, "big")
    return bytes(data[:length])


def sessions_columns():
    text = ("source", "session_key", "parent_session_key", "model", "started_at", "ended_at")
    integers = ("call_count", "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "reasoning_tokens")
    nullable = {"parent_session_key", "model", "started_at", "ended_at"}
    keys = {"source": 1, "session_key": 2}
    names = [(name, "TEXT") for name in text] + [(name, "INTEGER") for name in integers]
    names += [("file_key", "TEXT"), ("device", "INTEGER"), ("inode", "INTEGER"), ("next_offset", "INTEGER")]
    names += [("head_sha256", "TEXT"), ("tail_sha256", "TEXT"), ("observed_size", "INTEGER")]
    names += [("observed_mtime_ns", "INTEGER"), ("context_json", "TEXT"), ("ingested_at", "TEXT")]
    return tuple((name, kind, 0 if name in nullable else 1, keys.get(name, 0)) for name, kind in names)


def turns_columns():
    names = [("source", "TEXT"), ("session_key", "TEXT"), ("call_key", "TEXT"), ("source_turn_id", "TEXT")]
    names += [("timestamp", "TEXT"), ("model", "TEXT"), ("input_tokens", "INTEGER"), ("cache_read_tokens", "INTEGER")]
    names += [("cache_write_tokens", "INTEGER"), ("output_tokens", "INTEGER"), ("reasoning_tokens", "INTEGER")]
    nullable = {"source_turn_id", "model"}
    keys = {"source": 1, "session_key": 2, "call_key": 3}
    return tuple((name, kind, 0 if name in nullable else 1, keys.get(name, 0)) for name, kind in names)


class Admission(Core):
    def source(self, source="claude", is_symlink=False, is_dir=True):
        records, admission = self.load("records"), self.load("admission")
        return admission.admit_source(source, records.RootFacts(is_symlink, is_dir))

    def database(self, exists=True, is_symlink=False, under_root=False, data=None):
        records, admission = self.load("records"), self.load("admission")
        facts = records.DatabaseFacts(exists, is_symlink, under_root, header() if data is None else data)
        return admission.admit_database(facts)

    def test_a_claude_source_with_a_real_folder_is_admitted(self):
        self.assertIsNone(self.source())

    def test_each_other_source_or_root_is_refused(self):
        for name, changes in (
            ("an unknown source", {"source": "other"}),
            ("a symlink root", {"is_symlink": True}),
            ("not a folder", {"is_dir": False}),
        ):
            with self.subTest(name):
                self.refused(self.source(**changes), "INVALID_SOURCE")

    def test_a_missing_database_is_created_and_a_tally_database_opened(self):
        records = self.load("records")
        self.assertIsInstance(self.database(exists=False, data=b""), records.Create)
        self.assertIsInstance(self.database(), records.Open)

    def test_each_other_database_is_refused(self):
        for name, changes in (
            ("a symlink", {"is_symlink": True}),
            ("a dangling symlink", {"is_symlink": True, "exists": False}),
            ("under the root", {"under_root": True}),
            ("under the root and not there yet", {"under_root": True, "exists": False}),
            ("empty", {"data": b""}),
            ("a short header", {"data": header(length=99)}),
            ("not SQLite", {"data": header(magic=b"SQLite format 4\x00")}),
            ("version 0", {"data": header(version=0)}),
            ("version 2", {"data": header(version=2)}),
            ("another application", {"data": header(application=0)}),
        ):
            with self.subTest(name):
                self.refused(self.database(**changes), "INVALID_DATABASE")

    def test_the_two_tables_are_admitted_in_either_order(self):
        admission = self.load("admission")
        pair = (("sessions", sessions_columns()), ("turns", turns_columns()))
        self.assertIsNone(admission.admit_schema(pair))
        self.assertIsNone(admission.admit_schema(pair[::-1]))

    def test_each_other_schema_is_refused(self):
        admission = self.load("admission")
        sessions, turns = sessions_columns(), turns_columns()
        first = turns[0]
        for name, tables in (
            ("no tables", ()),
            ("one table", (("sessions", sessions),)),
            ("a third table", (("sessions", sessions), ("turns", turns), ("more", turns))),
            ("another table name", (("sessions", sessions), ("calls", turns))),
            ("a column missing", (("sessions", sessions), ("turns", turns[:-1]))),
            ("a column more", (("sessions", sessions), ("turns", turns + (("x", "TEXT", 0, 0),)))),
            ("another column name", (("sessions", sessions), ("turns", (("x",) + first[1:],) + turns[1:]))),
            ("another type", (("sessions", sessions), ("turns", (("source", "BLOB", 1, 1),) + turns[1:]))),
            ("nullable", (("sessions", sessions), ("turns", (("source", "TEXT", 0, 1),) + turns[1:]))),
            ("not in the key", (("sessions", sessions), ("turns", (("source", "TEXT", 1, 0),) + turns[1:]))),
        ):
            with self.subTest(name):
                self.refused(admission.admit_schema(tables), "INVALID_DATABASE")


class RefusalLine(Core):
    def test_every_reason_word_has_one_line_with_a_fix(self):
        records = self.load("records")
        for code in (
            "INVALID_SOURCE", "INVALID_DATABASE", "IO_ERROR", "CHANGED_FILE", "INVALID_LINE",
            "INVALID_IDENTITY", "INVALID_USAGE", "CONFLICT", "LIMIT",
        ):
            with self.subTest(code):
                line = records.refusal_line(code, 2)
                start = f"ingest refused: {code} file=2: "
                self.assertTrue(line.startswith(start), line)
                self.assertIn(";", line[len(start):])
                self.assertNotIn("\n", line)


if __name__ == "__main__":
    unittest.main()
