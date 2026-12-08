"""Temporary: roll-up records are refused until they are handled. That task deletes this file."""

import importlib
import importlib.util
import unittest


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


if __name__ == "__main__":
    unittest.main()
