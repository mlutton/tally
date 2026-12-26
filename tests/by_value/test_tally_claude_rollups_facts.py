"""Roll-ups: a record that repeats usage counted elsewhere names its session and adds nothing.

The core answers are tested by value; what is stored is tested through the command. A test whose name
says it pins behaviour passes on the base too.
"""

import unittest

from tally.core import records
from tests.by_value import test_tally_baseline as baseline

USAGE = {"input_tokens": 4, "output_tokens": 3}

SHAPES = (
    ("attachment", {"type": "attachment"}),
    ("cost-state", {"type": "cost-state"}),
    ("user with an object result", {"type": "user", "toolUseResult": {}, "message": {"usage": USAGE}}),
    ("user with a text result", {"type": "user", "toolUseResult": "done"}),
)

# name, what the record holds beside its shape, the answer's type, the answer's fields
ANSWERS = (
    ("a valid sessionId", {"sessionId": "roll"}, records.Session, ("roll", None)),
    ("no sessionId", {}, records.Ignore, ()),
    ("a null sessionId", {"sessionId": None}, records.Ignore, ()),
    ("a number as sessionId", {"sessionId": 5}, records.Error, ("INVALID_IDENTITY",)),
    ("a number as agentId", {"sessionId": "roll", "agentId": 5}, records.Error, ("INVALID_IDENTITY",)),
    ("a text as isSidechain", {"sessionId": "roll", "isSidechain": "no"}, records.Error, ("INVALID_IDENTITY",)),
)

LINEAGE = (
    ("derived-from", {"type": "derived-from"}),
    ("compact_boundary", {"type": "system", "subtype": "compact_boundary"}),
    ("a result that is also a compact summary", {"type": "user", "toolUseResult": {}, "isCompactSummary": True}),
)


class Projected(unittest.TestCase):
    def check(self, record, kind, fields):
        made = records.project_record("claude", record)
        self.assertEqual((type(made), tuple(made)), (kind, fields))

    def test_a_rollup_identifies_its_session(self):
        for shape, rollup in SHAPES:
            for name, held, kind, fields in ANSWERS:
                with self.subTest(shape=shape, holds=name):
                    self.check(rollup | held, kind, fields)

    def test_a_lineage_record_is_still_refused_pins_unchanged_behaviour(self):
        for name, marker in LINEAGE:
            with self.subTest(name):
                self.check(marker | {"sessionId": "roll"}, records.Error, ("INVALID_LINE",))


def rollups(session):
    return b"".join(baseline.line(rollup | {"sessionId": session}) for _, rollup in SHAPES)


class Stored(baseline.Command):
    def test_appended_rollups_add_no_call_and_are_read_past(self):
        source = self.put("roll.jsonl", baseline.line(baseline.record("roll")))
        self.accepted(self.ingest(), 1, 1)
        turns = self.query("SELECT * FROM turns")
        with source.open("ab") as handle:
            handle.write(rollups("roll"))
        self.accepted(self.ingest(), 1, 0)
        self.assertEqual(self.query("SELECT * FROM turns"), turns)
        self.assertEqual(self.query("SELECT call_count, next_offset FROM sessions"), [(1, source.stat().st_size)])

    def test_a_file_of_rollups_only_is_a_session_with_no_call(self):
        self.put("roll.jsonl", rollups("roll"))
        self.accepted(self.ingest(), 1, 0)
        self.assertEqual(
            self.query("SELECT session_key, call_count, model, started_at FROM sessions"),
            [("session:roll", 0, None, None)],
        )

    def test_a_rollup_naming_another_session_refuses_its_file(self):
        self.plain()
        for number, (shape, rollup) in enumerate(SHAPES):
            with self.subTest(shape):
                root, db = self.work / f"root{number}", self.work / f"{number}.db"
                data = baseline.line(baseline.record("roll")) + baseline.line(rollup | {"sessionId": "other"})
                self.put("roll.jsonl", data, root=root)
                self.refused(self.ingest(root=root, db=db), "INVALID_IDENTITY", 1)
                self.assertEqual(self.everything(db), ([], []))


if __name__ == "__main__":
    unittest.main()
