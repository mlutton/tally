"""The report decisions by value: the range, the refusal words, and the report built from rows.

The cases of the report ticket. Each test checks the module is present before importing it, so that
without it the test fails by assertion. A session means a top session with its subagents; only calls
inside the range count toward any figure, and no two token columns or vendors are ever added together.
See docs/spec.md, "Report".
"""

import importlib
import importlib.util
import unittest

from tally.core import identity, records

# The range the cases build, as the core takes it, and the same two times as epoch seconds.
FROM = "2040-01-01T00:00:00.000Z"
TO = "2040-01-08T00:00:00.000Z"
FROM_EPOCH = 2208988800
TO_EPOCH = 2209593600
MAX_EPOCH = 253402300799
MAX_COUNT = 9223372036854775807

UNFINISHED_WRITE_LINE = ("report refused: UNFINISHED_WRITE: no report was made; a writer stopped in the "
                         "middle of a write, and the next ingest on this database repairs it.")
BUSY_LINE = "report refused: BUSY: no report was made; another process holds the database locked."
INVALID_DATABASE_LINE = ("report refused: INVALID_DATABASE: no report was made; the database could not be "
                         "read, or is not a tally database of this version.")


class Report(unittest.TestCase):
    """The module is present before it is imported; rows are built by the helpers below."""

    def load(self):
        full = "tally.core.report"
        self.assertIsNotNone(importlib.util.find_spec(full), f"{full} is missing")
        return importlib.import_module(full)

    def session(self, key, parent=None, source="claude"):
        """A stored session row: source, session key, parent key or none."""
        return (source, key, parent)

    def turn(self, key, stamp, model="demo-c", counts=(4, 2, 1, 3, 1), source="claude"):
        """A stored turn row: source, session key, time, model, then the five counts."""
        return (source, key, stamp, model, *counts)

    def build(self, sessions=(), turns=(), first=FROM, last=TO):
        report = self.load()
        got = report.build(first, last, tuple(sessions), tuple(turns))
        self.assertNotIsInstance(got, records.Error)
        return got

    def refused(self, sessions=(), turns=(), first=FROM, last=TO):
        report = self.load()
        got = report.build(first, last, tuple(sessions), tuple(turns))
        self.assertIsInstance(got, records.Error)
        self.assertEqual(got.code, "INVALID_DATABASE")


class TheRange(Report):
    def test_the_range_accepts_its_ends_and_rejects_its_edges(self):
        report = self.load()
        self.assertTrue(report.admit_range(0, 1))
        self.assertTrue(report.admit_range(FROM_EPOCH, TO_EPOCH))
        self.assertTrue(report.admit_range(MAX_EPOCH - 1, MAX_EPOCH))
        self.assertFalse(report.admit_range(FROM_EPOCH, FROM_EPOCH))
        self.assertFalse(report.admit_range(TO_EPOCH, FROM_EPOCH))
        self.assertFalse(report.admit_range(-1, 0))
        self.assertFalse(report.admit_range(0, MAX_EPOCH + 1))
        self.assertFalse(report.admit_range(-1, -2))


class TheWords(Report):
    def test_each_refusal_line_is_the_word_and_its_sentence(self):
        report = self.load()
        self.assertEqual(report.refusal_line("UNFINISHED_WRITE"), UNFINISHED_WRITE_LINE)
        self.assertEqual(report.refusal_line("BUSY"), BUSY_LINE)
        self.assertEqual(report.refusal_line("INVALID_DATABASE"), INVALID_DATABASE_LINE)

    def test_the_table_holds_exactly_the_three_words(self):
        report = self.load()
        self.assertEqual(sorted(report.REFUSAL_SENTENCES), ["BUSY", "INVALID_DATABASE", "UNFINISHED_WRITE"])

    def test_the_error_name_table_decides_each_word(self):
        report = self.load()
        self.assertEqual(report.refusal_word("SQLITE_READONLY_ROLLBACK"), "UNFINISHED_WRITE")
        for name in ("SQLITE_BUSY", "SQLITE_BUSY_RECOVERY", "SQLITE_BUSY_SNAPSHOT", "SQLITE_BUSY_TIMEOUT"):
            self.assertEqual(report.refusal_word(name), "BUSY")
        for name in ("SQLITE_CORRUPT", "SQLITE_NOTADB", "SQLITE_READONLY", "SQLITE_READONLY_DBMOVED",
                     "SQLITE_CANTOPEN", "SQLITE_LOCKED",
                     "SQLITE_BUSY_", "SQLITE_BUSYX", None, ""):
            self.assertEqual(report.refusal_word(name), "INVALID_DATABASE")


class TheBoundary(Report):
    def test_a_call_at_from_counts_and_a_call_at_to_does_not(self):
        at_from = self.turn("session:a", "2040-01-01T00:00:00.000Z")
        at_to = self.turn("session:b", "2040-01-08T00:00:00.000Z")
        got = self.build(turns=(at_from, at_to))
        self.assertEqual(got["vendors"]["claude"]["totals"]["calls"], 1)
        self.assertEqual([top["session_key"] for top in got["vendors"]["claude"]["top_sessions"]], ["session:a"])
        got = self.build(turns=(at_from,), first="2040-01-01T00:00:01.000Z")
        self.assertEqual(got["vendors"]["claude"]["totals"]["calls"], 0)
        got = self.build(turns=(at_to,), last=TO)
        self.assertEqual(got["vendors"]["claude"]["totals"]["calls"], 0)

    def test_the_reply_names_the_version_and_the_range_it_was_given(self):
        got = self.build()
        self.assertEqual((got["version"], got["from"], got["to"]), (1, FROM, TO))


class TheFigures(Report):
    def test_totals_add_each_column_alone(self):
        got = self.build(turns=(
            self.turn("session:a", "2040-01-01T00:00:01.000Z", counts=(1, 2, 3, 4, 5)),
            self.turn("session:a", "2040-01-01T00:00:02.000Z", counts=(10, 20, 30, 40, 50)),
        ))
        totals = got["vendors"]["claude"]["totals"]
        self.assertEqual(
            (totals["calls"], totals["input_tokens"], totals["cache_read_tokens"],
             totals["cache_write_tokens"], totals["output_tokens"], totals["reasoning_tokens"]),
            (2, 11, 22, 33, 44, 55))

    def test_models_sort_with_the_absent_model_last(self):
        got = self.build(turns=(
            self.turn("session:a", "2040-01-01T00:00:01.000Z", model="b"),
            self.turn("session:a", "2040-01-01T00:00:02.000Z", model=None),
            self.turn("session:a", "2040-01-01T00:00:03.000Z", model="a"),
        ))
        claude = got["vendors"]["claude"]
        self.assertEqual([row["model"] for row in claude["models"]], ["a", "b", None])
        self.assertEqual(claude["top_sessions"][0]["models"], ["a", "b", None])

    def test_a_model_row_counts_the_sessions_that_hold_its_calls(self):
        got = self.build(
            sessions=(self.session("session:a"), self.session("session:b"), self.session("session:c")),
            turns=(
                self.turn("session:a", "2040-01-01T00:00:01.000Z", model="a"),
                self.turn("session:b", "2040-01-01T00:00:01.000Z", model="a"),
                self.turn("session:c", "2040-01-01T00:00:01.000Z", model="a"),
                self.turn("session:c", "2040-01-01T00:00:02.000Z", model="b"),
            ))
        rows = {row["model"]: row for row in got["vendors"]["claude"]["models"]}
        self.assertEqual((rows["a"]["sessions"], rows["a"]["calls"]), (3, 3))
        self.assertEqual((rows["b"]["sessions"], rows["b"]["calls"]), (1, 1))

    def test_the_two_vendors_are_never_added_together(self):
        got = self.build(turns=(
            self.turn("session:a", "2040-01-01T00:00:01.000Z", counts=(1, 0, 0, 0, 0)),
            self.turn("thread:t", "2040-01-01T00:00:01.000Z", counts=(0, 0, 0, 1, 0), source="codex"),
        ))
        self.assertEqual(got["vendors"]["claude"]["totals"]["output_tokens"], 0)
        self.assertEqual(got["vendors"]["codex"]["totals"]["output_tokens"], 1)
        self.assertEqual(got["vendors"]["codex"]["totals"]["input_tokens"], 0)


class TheRanking(Report):
    def ranks(self, *tops):
        """The order of the top sessions of tops given as (key, output tokens, calls)."""
        sessions, turns = [], []
        for key, output, calls in tops:
            sessions.append(self.session(key))
            for number in range(calls):
                turns.append(self.turn(key, f"2040-01-01T00:00:{number + 1:02d}.000Z",
                                       counts=(0, 0, 0, output if number == 0 else 0, 0)))
        return [top["session_key"] for top in self.build(sessions=sessions, turns=turns)["vendors"]["claude"]["top_sessions"]]

    def test_top_sessions_rank_by_output_then_calls_then_key(self):
        got = self.ranks(("session:zz", 5, 2), ("session:aa", 5, 2), ("session:bb", 5, 3), ("session:cc", 7, 1))
        self.assertEqual(got, ["session:cc", "session:bb", "session:aa", "session:zz"])

    def test_the_top_five_are_capped(self):
        letters = "abcdefg"
        got = self.ranks(*[(f"session:{letter}", 1, 1) for letter in letters])
        self.assertEqual(got, ["session:a", "session:b", "session:c", "session:d", "session:e"])
        built = self.build(
            sessions=tuple(self.session(f"session:{letter}") for letter in letters),
            turns=tuple(self.turn(f"session:{letter}", "2040-01-01T00:00:01.000Z", counts=(0, 0, 0, 1, 0))
                        for letter in letters))
        self.assertEqual(built["vendors"]["claude"]["totals"]["sessions"], 7)
        self.assertEqual(built["vendors"]["claude"]["totals"]["calls"], 7)


class ClaudeLineage(Report):
    def test_a_claude_agent_counts_under_its_parent_even_when_the_parent_is_not_stored(self):
        got = self.build(
            sessions=(self.session("agent:parent:child"),),
            turns=(self.turn("agent:parent:child", "2040-01-01T00:00:01.000Z"),))
        claude = got["vendors"]["claude"]
        self.assertEqual(claude["totals"]["sessions"], 1)
        top = claude["top_sessions"][0]
        self.assertEqual(top["session_key"], "session:parent")
        self.assertEqual(top["id"], "parent")
        self.assertEqual(top["calls"], 1)
        self.assertEqual(top["subagent_sessions"], 1)

    def test_a_top_sessions_figures_cover_its_subagents(self):
        got = self.build(
            sessions=(self.session("session:parent"), self.session("agent:parent:child", "session:parent")),
            turns=(
                self.turn("session:parent", "2040-01-01T00:00:01.000Z", counts=(1, 1, 1, 1, 1)),
                self.turn("agent:parent:child", "2040-01-01T00:00:02.000Z", counts=(2, 2, 2, 2, 2))))
        top = got["vendors"]["claude"]["top_sessions"][0]
        self.assertEqual(top["calls"], 2)
        self.assertEqual((top["input_tokens"], top["cache_read_tokens"], top["cache_write_tokens"],
                          top["output_tokens"], top["reasoning_tokens"]), (3, 3, 3, 3, 3))
        self.assertEqual(top["subagent_sessions"], 1)


class CodexLineage(Report):
    def test_a_codex_key_follows_the_stored_parents(self):
        got = self.build(
            sessions=(
                self.session("thread:child", "thread:parent", source="codex"),
                self.session("thread:parent", None, source="codex")),
            turns=(
                self.turn("thread:child", "2040-01-01T00:00:01.000Z", source="codex"),
                self.turn("thread:parent", "2040-01-01T00:00:02.000Z", source="codex")))
        codex = got["vendors"]["codex"]
        self.assertEqual(codex["totals"]["sessions"], 1)
        top = codex["top_sessions"][0]
        self.assertEqual(top["session_key"], "thread:parent")
        self.assertEqual(top["id"], "parent")
        self.assertEqual(top["calls"], 2)
        self.assertEqual(top["subagent_sessions"], 1)

    def test_a_codex_key_with_no_stored_parent_stands_alone(self):
        got = self.build(
            sessions=(self.session("thread:x", None, source="codex"),),
            turns=(self.turn("thread:x", "2040-01-01T00:00:01.000Z", source="codex"),))
        top = got["vendors"]["codex"]["top_sessions"][0]
        self.assertEqual((top["session_key"], top["subagent_sessions"]), ("thread:x", 0))

    def test_a_codex_key_with_no_row_stands_alone(self):
        got = self.build(turns=(self.turn("thread:y", "2040-01-01T00:00:01.000Z", source="codex"),))
        top = got["vendors"]["codex"]["top_sessions"][0]
        self.assertEqual(top["session_key"], "thread:y")

    def test_a_codex_chain_ends_at_the_last_key_with_a_row(self):
        for rows, top in (
            ((("thread:c", "thread:b"), ("thread:b", "thread:p")), "thread:b"),
            ((("thread:c", "thread:b"), ("thread:b", "thread:a"), ("thread:a", "thread:p")), "thread:a"),
        ):
            with self.subTest(top=top):
                got = self.build(
                    sessions=tuple(self.session(key, parent, source="codex") for key, parent in rows),
                    turns=tuple(self.turn(key, "2040-01-01T00:00:01.000Z", source="codex") for key, _ in rows))
                sessions = got["vendors"]["codex"]["top_sessions"]
                self.assertEqual(
                    [(one["session_key"], one["calls"], one["subagent_sessions"]) for one in sessions],
                    [(top, len(rows), len(rows) - 1)])

    def test_keys_as_identity_writes_them_are_read_back(self):
        native = "a:b%3A%"
        claude = identity.session_identity(
            "claude", records.Layout("claude_main", native, None, None),
            records.IdentityFacts(native, None, None, False, None))
        child = identity.session_identity(
            "claude", records.Layout("claude_child", "agent-x", native, "x:%"),
            records.IdentityFacts(native, None, None, True, None))
        codex = identity.session_identity(
            "codex", records.Layout("codex_rollout", "rollout-x", None, None),
            records.IdentityFacts(native, None, None, False, None))
        got = self.build(turns=(
            self.turn(claude.key, "2040-01-01T00:00:01.000Z"),
            self.turn(child.key, "2040-01-01T00:00:02.000Z"),
            self.turn(codex.key, "2040-01-01T00:00:03.000Z", source="codex")))
        for vendor, calls in (("claude", 2), ("codex", 1)):
            with self.subTest(vendor):
                (top,) = got["vendors"][vendor]["top_sessions"]
                self.assertEqual((top["id"], top["calls"]), (native, calls))

    def test_a_codex_loop_ends_at_the_smallest_key(self):
        sessions = (self.session("thread:b", "thread:a", source="codex"),
                    self.session("thread:a", "thread:b", source="codex"))
        for key in ("thread:a", "thread:b"):
            with self.subTest(key=key):
                got = self.build(sessions=sessions,
                                 turns=(self.turn(key, "2040-01-01T00:00:01.000Z", source="codex"),))
                self.assertEqual(got["vendors"]["codex"]["top_sessions"][0]["session_key"], "thread:a")


class TheGroups(Report):
    def test_subagent_sessions_exclude_a_child_whose_calls_are_all_out_of_range(self):
        got = self.build(
            sessions=(self.session("agent:parent:in"), self.session("agent:parent:out")),
            turns=(
                self.turn("agent:parent:in", "2040-01-01T00:00:01.000Z"),
                self.turn("agent:parent:out", "2039-12-31T23:59:59.000Z")))
        top = got["vendors"]["claude"]["top_sessions"][0]
        self.assertEqual(top["session_key"], "session:parent")
        self.assertEqual(top["subagent_sessions"], 1)
        self.assertEqual(top["calls"], 1)

    def test_a_tops_times_and_models_come_from_parent_and_child_together(self):
        got = self.build(turns=(
            self.turn("session:parent", "2040-01-01T00:00:02.000Z", model="b"),
            self.turn("agent:parent:child", "2040-01-01T00:00:01.000Z", model="a"),
            self.turn("agent:parent:child", "2040-01-01T00:00:03.000Z", model="c")))
        (top,) = got["vendors"]["claude"]["top_sessions"]
        self.assertEqual(
            (top["first_call"], top["last_call"], top["models"]),
            ("2040-01-01T00:00:01.000Z", "2040-01-01T00:00:03.000Z", ["a", "b", "c"]))

    def test_subagent_sessions_do_not_count_the_top_itself(self):
        got = self.build(
            sessions=(self.session("session:parent"),),
            turns=(self.turn("session:parent", "2040-01-01T00:00:01.000Z"),))
        self.assertEqual(got["vendors"]["claude"]["top_sessions"][0]["subagent_sessions"], 0)

    def test_an_empty_vendor_has_no_span_and_no_figures(self):
        got = self.build(sessions=(self.session("session:a"),))
        codex = got["vendors"]["codex"]
        self.assertEqual((codex["first_stored_call"], codex["last_stored_call"]), (None, None))
        self.assertEqual(codex["models"], [])
        self.assertEqual(codex["top_sessions"], [])
        self.assertEqual(codex["totals"], {"sessions": 0, "calls": 0, "input_tokens": 0, "cache_read_tokens": 0,
                                           "cache_write_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0})

    def test_the_stored_span_covers_calls_outside_the_range(self):
        got = self.build(turns=(
            self.turn("session:a", "2039-12-31T23:59:59.000Z"),
            self.turn("session:a", "2040-01-01T00:00:01.000Z"),
            self.turn("session:a", "2040-01-09T00:00:00.000Z")))
        claude = got["vendors"]["claude"]
        self.assertEqual(claude["first_stored_call"], "2039-12-31T23:59:59.000Z")
        self.assertEqual(claude["last_stored_call"], "2040-01-09T00:00:00.000Z")
        self.assertEqual(claude["totals"]["calls"], 1)


class TheId(Report):
    def test_the_id_unescapes_a_colon_and_a_percent(self):
        got = self.build(
            sessions=(self.session("session:p%25%3Aq"), self.session("session:a%3Ab"), self.session("session:100%25")),
            turns=(
                self.turn("session:p%25%3Aq", "2040-01-01T00:00:01.000Z"),
                self.turn("session:a%3Ab", "2040-01-01T00:00:02.000Z"),
                self.turn("session:100%25", "2040-01-01T00:00:03.000Z")))
        ids = {top["session_key"]: top["id"] for top in got["vendors"]["claude"]["top_sessions"]}
        self.assertEqual(ids["session:p%25%3Aq"], "p%:q")
        self.assertEqual(ids["session:a%3Ab"], "a:b")
        self.assertEqual(ids["session:100%25"], "100%")


class TheShape(Report):
    def test_the_report_adds_no_column_and_no_vendor(self):
        got = self.build(sessions=(self.session("session:a"),),
                         turns=(self.turn("session:a", "2040-01-01T00:00:01.000Z"),))
        self.assertEqual(set(got), {"version", "from", "to", "vendors"})
        self.assertEqual(sorted(got["vendors"]), ["claude", "codex"])
        vendor = got["vendors"]["claude"]
        self.assertEqual(set(vendor), {"first_stored_call", "last_stored_call", "totals", "models", "top_sessions"})
        self.assertEqual(set(vendor["totals"]), {"sessions", "calls", "input_tokens", "cache_read_tokens",
                                                 "cache_write_tokens", "output_tokens", "reasoning_tokens"})
        self.assertEqual(set(vendor["models"][0]), {"model", "sessions", "calls", "input_tokens",
                                                    "cache_read_tokens", "cache_write_tokens", "output_tokens",
                                                    "reasoning_tokens"})
        self.assertEqual(set(vendor["top_sessions"][0]), {"session_key", "id", "first_call", "last_call", "models",
                                                          "calls", "input_tokens", "cache_read_tokens",
                                                          "cache_write_tokens", "output_tokens", "reasoning_tokens",
                                                          "subagent_sessions"})

    def test_a_stored_count_of_the_wrong_shape_is_refused(self):
        for value in (-1, 4.5, "4", True, None, MAX_COUNT + 1, b"4"):
            with self.subTest(value=value):
                self.refused(turns=(("claude", "session:a", "2040-01-01T00:00:01.000Z", "demo-c",
                                     value, 0, 0, 0, 0),))

    def test_a_stored_model_of_the_wrong_shape_is_refused(self):
        for model in (5, 4.5, True, b"demo-c", ["demo-c"], "", "   ", "a" * 300):
            with self.subTest(model=model):
                self.refused(turns=(("claude", "session:a", "2040-01-01T00:00:01.000Z", model,
                                     0, 0, 0, 0, 0),))

    def test_an_unknown_key_form_is_refused(self):
        for source, key in (
            ("claude", "session:"), ("claude", "session:a:b"), ("claude", "agent:a"), ("claude", "agent:a:b:c"),
            ("claude", "agent::x"), ("claude", "agent:x:"), ("claude", "agent:a:b%zz"), ("claude", "bogus"),
            ("claude", "SESSION:a"), ("codex", "thread:"), ("codex", "thread:a:b"), ("codex", "session:a"),
            ("other", "session:a")):
            with self.subTest(key=key):
                self.refused(sessions=(self.session(key, source=source),))
                self.refused(turns=(self.turn(key, "2040-01-01T00:00:01.000Z", source=source),))

    def test_a_time_that_is_not_canonical_is_refused(self):
        for stamp in ("2040-1-1T00:00:00.000Z", "2040-01-01 00:00:00.000Z", "2040-01-01T00:00:00Z",
                      "2040-01-01T00:00:00.00Z", "2040-13-01T00:00:00.000Z", "2040-01-32T00:00:00.000Z",
                      "2040-01-01T24:00:00.000Z", "2039-02-29T00:00:00.000Z", "2040-01-01T00:00:00.000z",
                      "", None, 5):
            with self.subTest(stamp=stamp):
                self.refused(turns=(("claude", "session:a", stamp, "demo-c", 0, 0, 0, 0, 0),))
