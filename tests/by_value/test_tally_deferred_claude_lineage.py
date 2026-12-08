"""Temporary: lineage records are refused until they are handled. That task deletes this file."""

import importlib
import importlib.util
import unittest

from tests.by_value import test_tally_baseline as baseline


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



class LineageRefusedByTheCommand(baseline.Command):
    def test_each_lineage_record_refuses_its_file(self):
        self.plain()
        for number, marker in enumerate(
            (
                {"type": "derived-from"},
                {"type": "system", "subtype": "compact_boundary"},
                {"type": "user", "isCompactSummary": True},
            )
        ):
            with self.subTest(marker=marker):
                root, db = self.work / f"root{number}", self.work / f"{number}.db"
                data = baseline.line(baseline.record("line")) + baseline.line({**marker, "sessionId": "line"})
                self.put("line.jsonl", data, root=root)
                self.refused(self.ingest(root=root, db=db), "INVALID_LINE", 1)
                self.assertEqual(self.everything(db), ([], []))


if __name__ == "__main__":
    unittest.main()
