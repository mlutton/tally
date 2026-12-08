"""Temporary: lineage records are refused until they are handled. That task deletes this file."""

import importlib
import importlib.util
import unittest


class LineageRefused(unittest.TestCase):
    def test_each_lineage_record_is_refused(self):
        self.assertIsNotNone(importlib.util.find_spec("tally.core.records"), "tally.core.records is missing")
        records = importlib.import_module("tally.core.records")
        for name, source_record in (
            ("derived-from", {"type": "derived-from", "sessionId": "resume"}),
            ("compact boundary", {"type": "system", "subtype": "compact_boundary", "sessionId": "resume"}),
            ("compact summary", {"type": "user", "isCompactSummary": True, "sessionId": "resume"}),
        ):
            with self.subTest(name):
                result = records.project_record("claude", source_record)
                self.assertIsInstance(result, records.Error)
                self.assertEqual(result.code, "INVALID_LINE")


if __name__ == "__main__":
    unittest.main()
