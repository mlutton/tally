"""Temporary: roll-up records are refused until they are handled. That task deletes this file."""

import importlib
import importlib.util
import unittest

from tests.by_value import test_tally_baseline as baseline


class RollupsRefused(unittest.TestCase):
    def test_each_rollup_record_is_refused(self):
        self.assertIsNotNone(importlib.util.find_spec("tally.core.records"), "tally.core.records is missing")
        records = importlib.import_module("tally.core.records")
        for name, source_record in (
            ("attachment", {"type": "attachment", "sessionId": "attach"}),
            ("cost-state", {"type": "cost-state", "sessionId": "attach"}),
            ("user toolUseResult", {"type": "user", "sessionId": "parent", "toolUseResult": {}}),
        ):
            with self.subTest(name):
                result = records.project_record("claude", source_record)
                self.assertIsInstance(result, records.Error)
                self.assertEqual(result.code, "INVALID_LINE")



class RollupsRefusedByTheCommand(baseline.Command):
    def test_each_rollup_record_refuses_its_file(self):
        self.plain()
        for number, rollup in enumerate(
            ({"type": "attachment"}, {"type": "cost-state"}, {"type": "user", "toolUseResult": {}})
        ):
            with self.subTest(rollup=rollup):
                root, db = self.work / f"root{number}", self.work / f"{number}.db"
                data = baseline.line(baseline.record("roll")) + baseline.line({**rollup, "sessionId": "roll"})
                self.put("roll.jsonl", data, root=root)
                self.refused(self.ingest(root=root, db=db), "INVALID_LINE", 1)
                self.assertEqual(self.everything(db), ([], []))


if __name__ == "__main__":
    unittest.main()
