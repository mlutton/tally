"""Temporary: a `<synthetic>` record is refused until skipping it is built. That task deletes this file."""

import importlib
import importlib.util
import unittest

from tests.by_value import test_tally_baseline as baseline


class SyntheticRefused(unittest.TestCase):
    def test_a_synthetic_record_is_refused_with_and_without_usage(self):
        self.assertIsNotNone(importlib.util.find_spec("tally.core.records"), "tally.core.records is missing")
        records = importlib.import_module("tally.core.records")
        usage = {"input_tokens": 0, "output_tokens": 0}
        for name, message in (
            ("with usage", {"id": "m0", "model": "<synthetic>", "usage": usage}),
            ("without usage", {"id": "m0", "model": "<synthetic>"}),
            ("with usage that is not valid", {"id": "m0", "model": "<synthetic>", "usage": 1}),
        ):
            with self.subTest(name):
                source_record = {"type": "assistant", "sessionId": "synth", "timestamp": "2040-01-01T00:00:01.000Z", "message": message}
                result = records.project_record("claude", source_record)
                self.assertIsInstance(result, records.Error)
                self.assertEqual(result.code, "INVALID_LINE")



class SyntheticRefusedByTheCommand(baseline.Command):
    def test_a_synthetic_record_refuses_its_file(self):
        self.plain()
        synthetic = baseline.record("syn", "m2")
        synthetic["message"]["model"] = "<synthetic>"
        for number, usage in enumerate((True, False)):
            with self.subTest(usage=usage):
                if not usage:
                    del synthetic["message"]["usage"]
                root, db = self.work / f"root{number}", self.work / f"{number}.db"
                data = baseline.line(baseline.record("syn")) + baseline.line(synthetic)
                self.put("syn.jsonl", data, root=root)
                self.refused(self.ingest(root=root, db=db), "INVALID_LINE", 1)
                self.assertEqual(self.everything(db), ([], []))


if __name__ == "__main__":
    unittest.main()
