"""Temporary: a `<synthetic>` record is refused until skipping it is built. That task deletes this file."""

import importlib
import importlib.util
import unittest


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


if __name__ == "__main__":
    unittest.main()
