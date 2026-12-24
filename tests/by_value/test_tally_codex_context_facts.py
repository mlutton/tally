"""The turn context join: contexts, the turn map, the parent key and the map's limit.

Core decisions are tested by value; the order of records and the stored text, which only the shell
decides, are tested through the command. A test whose name or docstring says it pins behaviour passes
on the base too.
"""

import json
import tempfile
import unittest
from pathlib import Path

from tally.core import counts, identity, progress, records
from tests.by_value import test_tally_baseline as baseline

LIMIT = 4194304


def header(parent=None):
    payload = {"id": "delta", "session_id": "delta"}
    if parent is not None:
        payload["parent_thread_id"] = parent
    return {"type": "session_meta", "timestamp": "2040-01-01T00:00:01.000Z", "payload": payload}


def context(turn="t1", model="demo-x"):
    return {"type": "turn_context", "timestamp": "2040-01-01T00:00:02.000Z", "payload": {"turn_id": turn, "model": model}}


def usage(response="r1", turn="t1"):
    payload = {"thread_id": "delta", "session_id": "delta", "response_id": response,
               "usage": {"input_tokens": 4, "output_tokens": 1}}
    if turn is not None:
        payload["turn_id"] = turn
    return {"type": "token_usage_record", "timestamp": "2040-01-01T00:00:03.000Z", "payload": payload}


def call(model):
    return records.Call("r1", "t1", "2040-01-01T00:00:03.000Z", model, (4, 0, 0, 1, 0), "delta", "delta")


def turn_map(length):
    """Turn ids to non-ASCII model names whose canonical JSON is exactly `length` bytes of UTF-8."""
    made = {}
    left = length - 1  # each entry costs its quoted pair and one comma or brace

    def add(cost):
        width = cost - 13  # a seven-character turn id, four quotes, a colon and the separator
        made[f"t{len(made):06d}"] = "é" * (width // 2) + "a" * (width % 2)

    while left > 538:
        add(269)  # a model of 256 bytes, the longest a value may be
        left -= 269
    add(left // 2)
    add(left - left // 2)
    return made


class ContextValues(unittest.TestCase):
    def test_a_turn_context_record_is_projected(self):
        record = context()
        self.assertEqual(records.project_record("codex", record), records.CodexContext("t1", "demo-x"))

    def test_a_bad_turn_context_is_refused(self):
        for name, payload in (
            ("not an object", "t1"),
            ("blank turn", {"turn_id": " ", "model": "demo-x"}),
            ("missing turn", {"model": "demo-x"}),
            ("missing model", {"turn_id": "t1"}),
            ("mixed model", {"turn_id": "t1", "model": "<mixed>"}),
        ):
            with self.subTest(name):
                record = {"type": "turn_context", "payload": payload}
                self.assertEqual(records.project_record("codex", record), records.Error("INVALID_LINE"))

    def test_a_parent_gives_an_escaped_parent_key(self):
        self.assertEqual(self.identify("a:b").parent_key, "thread:a%3Ab")

    def test_no_parent_gives_none_pins_behaviour(self):
        self.assertIsNone(self.identify(None).parent_key)

    def identify(self, parent):
        layout = records.Layout("codex_rollout", "rollout-demo", None, None)
        facts = records.IdentityFacts("delta", parent, None, False, None)
        return identity.session_identity("codex", layout, facts)

    def test_accept_context_inserts_skips_or_refuses(self):
        self.assertTrue(hasattr(identity, "accept_context"), "accept_context is missing")
        known = records.CodexContext("t1", "demo-x")
        self.assertEqual(identity.accept_context(known, None), records.Insert())
        self.assertEqual(identity.accept_context(known, known), records.Skip())
        other = records.CodexContext("t1", "demo-y")
        self.assertEqual(identity.accept_context(other, known), records.Conflict("CONFLICT"))

    def test_join_model_gives_the_context_model(self):
        self.assertEqual(identity.join_model(records.CodexContext("t1", "demo-x")), "demo-x")

    def test_join_model_without_a_context_pins_behaviour(self):
        self.assertIsNone(identity.join_model(None))

    def test_agree_parent(self):
        self.assertTrue(hasattr(identity, "agree_parent"), "agree_parent is missing")
        for established, incoming, expected in (
            (None, None, None),
            ("thread:p", None, "thread:p"),
            (None, "thread:p", "thread:p"),
            ("thread:p", "thread:p", "thread:p"),
            ("thread:p", "thread:q", records.Error("INVALID_IDENTITY")),
        ):
            with self.subTest(established=established, incoming=incoming):
                self.assertEqual(identity.agree_parent(established, incoming), expected)

    def test_an_incoming_call_without_a_model_is_a_repeat(self):
        self.assertEqual(counts.accept_call(call(None), call("demo-x")), records.Skip())

    def test_a_stored_call_without_a_model_still_conflicts_pins_behaviour(self):
        self.assertEqual(counts.accept_call(call("demo-x"), call(None)), records.Conflict("CONFLICT"))

    def test_context_limit(self):
        self.assertTrue(hasattr(progress, "context_limit"), "context_limit is missing")
        self.assertIsNone(progress.context_limit(LIMIT))
        self.assertEqual(progress.context_limit(LIMIT + 1), records.Error("LIMIT"))


class ContextCommand(baseline.Command):
    def run_one(self, lines):
        """One rollout file in a fresh root and database; the command runs over it."""
        folder = Path(tempfile.mkdtemp(dir=self.work))
        root, db = folder / "root", folder / "tally.db"
        path = root / "2040" / "01" / "01" / "rollout-context.jsonl"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"".join(baseline.line(record) for record in lines))
        return self.ingest(root=root, db=db, source="codex"), db

    def refused_and_empty(self, lines, word):
        result, db = self.run_one(lines)
        self.refused(result, word, 1)
        self.assertEqual(self.everything(db), ([], []))

    def models(self, db):
        return self.query("SELECT call_key, model FROM turns ORDER BY call_key", db)

    def session(self, db, column):
        return self.query(f"SELECT {column} FROM sessions", db)

    def test_two_models_for_one_turn_are_refused(self):
        self.refused_and_empty([header(), context(), usage(), context(model="demo-y")], "CONFLICT")

    def test_the_same_context_twice_pins_behaviour(self):
        result, _ = self.run_one([header(), context(), usage(), context()])
        self.accepted(result, 1, 1)

    def test_a_context_without_a_model_is_refused(self):
        self.refused_and_empty([header(), context(model=None)], "INVALID_LINE")

    def test_a_repeated_call_after_its_context_is_one_turn(self):
        result, db = self.run_one([header(), context(), usage(), usage()])
        self.accepted(result, 1, 1)
        self.assertEqual(self.models(db), [("r1", "demo-x")])

    def test_a_context_after_its_call_names_the_stored_call(self):
        result, db = self.run_one([header(), usage(), context(), usage(), usage("r2")])
        self.accepted(result, 1, 2)
        self.assertEqual(self.models(db), [("r1", "demo-x"), ("r2", "demo-x")])
        self.assertEqual(self.session(db, "model, context_json"), [("demo-x", '{"t1":"demo-x"}')])

    def test_the_parent_key_is_stored(self):
        for name, lines, expected in (
            ("escaped", [header("a:b")], "thread:a%3Ab"),
            ("named by a later header", [header(), header("p")], "thread:p"),
        ):
            with self.subTest(name):
                result, db = self.run_one(lines)
                self.accepted(result, 1, 0)
                self.assertEqual(self.session(db, "parent_session_key"), [(expected,)])

    def test_two_parents_are_refused(self):
        self.refused_and_empty([header("p"), header("q")], "INVALID_IDENTITY")

    def test_a_map_at_the_limit_is_stored(self):
        made = turn_map(LIMIT)
        result, db = self.run_one([header()] + [context(turn, model) for turn, model in made.items()])
        self.accepted(result, 1, 0)
        ((stored,),) = self.session(db, "context_json")
        self.assertEqual(len(stored.encode("utf-8")), LIMIT)
        self.assertLess(len(stored), LIMIT)

    def test_a_map_over_the_limit_is_refused(self):
        made = turn_map(LIMIT + 1)
        text = json.dumps(made, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        self.assertEqual(len(text.encode("utf-8")), LIMIT + 1)
        self.assertLess(len(text), LIMIT)
        self.refused_and_empty([header()] + [context(turn, model) for turn, model in made.items()], "LIMIT")

    def test_the_stored_map_is_sorted_compact_and_not_escaped(self):
        result, db = self.run_one([header(), context("t2", "démo-y"), context(), usage()])
        self.accepted(result, 1, 1)
        self.assertEqual(self.session(db, "context_json"), [('{"t1":"demo-x","t2":"démo-y"}',)])

    def test_a_context_before_the_header_names_the_later_call(self):
        result, db = self.run_one([context(), header(), usage()])
        self.accepted(result, 1, 1)
        self.assertEqual(self.models(db), [("r1", "demo-x")])

    def test_a_call_without_a_turn_pins_behaviour(self):
        result, db = self.run_one([header(), context(), usage(turn=None)])
        self.accepted(result, 1, 1)
        self.assertEqual(self.models(db), [("r1", None)])

    def test_contexts_without_a_header_write_nothing_pins_behaviour(self):
        result, db = self.run_one([context()])
        self.accepted(result, 1, 0)
        self.assertEqual(self.everything(db), ([], []))


if __name__ == "__main__":
    unittest.main()
