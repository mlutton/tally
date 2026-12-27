"""Lineage records: resume and compaction records name their session and add no call and no tokens.

The core answers are tested by value in one table; what is stored is tested through the command.
"""

import tempfile
import unittest
from pathlib import Path

from tally.core import records
from tests.by_value import test_tally_baseline as baseline

USAGE = {"input_tokens": 4, "output_tokens": 3}

SHAPES = (
    ("derived-from naming another session", {"type": "derived-from", "sessions": [{"id": "other"}]}),
    ("compact boundary", {"type": "system", "subtype": "compact_boundary"}),
    ("a compact summary with usage", {"type": "user", "isCompactSummary": True, "message": {"usage": USAGE}}),
    ("a compact summary with a result", {"type": "user", "isCompactSummary": True, "toolUseResult": {}}),
)

# name, what the record holds beside its shape, the answer's type, the answer's fields
ANSWERS = (
    ("a valid sessionId", {"sessionId": "lin"}, records.Session, ("lin", None)),
    ("valid agent facts", {"sessionId": "lin", "agentId": "a1", "isSidechain": True}, records.Session, ("lin", None)),
    ("no sessionId", {}, records.Ignore, ()),
    ("a null sessionId", {"sessionId": None}, records.Ignore, ()),
    ("a number as sessionId", {"sessionId": 5}, records.Error, ("INVALID_IDENTITY",)),
    ("a number as agentId", {"sessionId": "lin", "agentId": 5}, records.Error, ("INVALID_IDENTITY",)),
    ("a text as isSidechain", {"sessionId": "lin", "isSidechain": "no"}, records.Error, ("INVALID_IDENTITY",)),
)


def lineage(session):
    """The four lineage records, each naming `session`."""
    return b"".join(baseline.line(shape | {"sessionId": session}) for _, shape in SHAPES)


class Projected(unittest.TestCase):
    def check(self, record, kind, fields):
        made = records.project_record("claude", record)
        self.assertEqual((type(made), tuple(made)), (kind, fields))

    def test_a_lineage_record_identifies_its_session(self):
        for shape, marker in SHAPES:
            for name, held, kind, fields in ANSWERS:
                with self.subTest(shape=shape, holds=name):
                    self.check(marker | held, kind, fields)


class Stored(baseline.Command):
    def test_a_stored_file_that_grows_with_lineage_records_counts_only_its_new_call(self):
        source = self.put("lin.jsonl", baseline.line(baseline.record("lin")))
        self.accepted(self.ingest(), 1, 1)
        turns = self.query("SELECT * FROM turns")
        with source.open("ab") as handle:
            handle.write(lineage("lin"))
            handle.write(baseline.line(baseline.record("lin")))
            handle.write(baseline.line(baseline.record("lin", "m2")))
        self.accepted(self.ingest(), 1, 1)
        self.assertEqual(self.query("SELECT * FROM turns")[0], turns[0])
        self.assertEqual(self.query("SELECT call_count, next_offset FROM sessions"), [(2, source.stat().st_size)])

    def test_a_file_of_lineage_records_only_is_a_session_with_no_call(self):
        self.put("lin.jsonl", lineage("lin"))
        self.accepted(self.ingest(), 1, 0)
        self.assertEqual(
            self.query("SELECT session_key, call_count, model, started_at FROM sessions"),
            [("session:lin", 0, None, None)],
        )

    def test_a_lineage_record_naming_no_session_stores_nothing_and_the_file_is_counted(self):
        self.put("lin.jsonl", b"".join(baseline.line(shape) for _, shape in SHAPES))
        self.accepted(self.ingest(), 1, 0)
        self.assertEqual(self.everything(), ([], []))

    def test_a_lineage_record_naming_another_session_refuses_its_file(self):
        self.plain()
        for name, shape in SHAPES:
            with self.subTest(name):
                folder = Path(tempfile.mkdtemp(dir=self.work))
                root, db = folder / "root", folder / "tally.db"
                self.put("lin.jsonl", baseline.line(shape | {"sessionId": "other"}), root=root)
                self.refused(self.ingest(root=root, db=db), "INVALID_IDENTITY", 1)
                self.assertEqual(self.everything(db), ([], []))

    def test_a_child_file_with_lineage_records_is_stored_with_its_call(self):
        call = baseline.record("s", isSidechain=True, agentId="a")
        self.put("s/subagents/agent-a.jsonl", lineage("s") + baseline.line(call))
        self.accepted(self.ingest(), 1, 1)
        self.assertEqual(
            self.query("SELECT session_key, call_count, input_tokens FROM sessions"), [("agent:s:a", 1, 4)]
        )
        self.assertEqual(
            self.query("SELECT session_key, call_key FROM turns"), [("agent:s:a", "m1")]
        )

    def test_a_main_file_with_lineage_records_gives_its_child_a_parent_link(self):
        parent = baseline.record("s", "p1")
        parent["message"]["content"] = [{"type": "tool_use", "id": "t1", "name": "Agent", "input": {}}]
        self.put("s.jsonl", baseline.line(parent) + lineage("s"))
        self.put("s/subagents/agent-a.jsonl", baseline.line(baseline.record("s", isSidechain=True, agentId="a")))
        self.put("s/subagents/agent-a.meta.json", b'{"toolUseId":"t1"}')
        self.accepted(self.ingest(), 2, 2)
        self.assertEqual(
            self.query("SELECT session_key, parent_session_key FROM sessions ORDER BY session_key"),
            [("agent:s:a", "session:s"), ("session:s", None)],
        )


if __name__ == "__main__":
    unittest.main()
