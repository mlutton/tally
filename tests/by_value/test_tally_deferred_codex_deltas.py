"""Temporary: Codex is refused until it is read. That task deletes this file."""

import importlib
import importlib.util
import unittest


class CodexRefused(unittest.TestCase):
    def test_codex_is_refused_at_admission_and_by_projection(self):
        self.assertIsNotNone(importlib.util.find_spec("tally.core.admission"), "tally.core.admission is missing")
        records = importlib.import_module("tally.core.records")
        admission = importlib.import_module("tally.core.admission")
        for name, result in (
            ("admission", admission.admit_source("codex", records.RootFacts(False, True))),
            ("projection", records.project_record("codex", {"type": "session_meta", "payload": {"id": "delta"}})),
        ):
            with self.subTest(name):
                self.assertIsInstance(result, records.Error)
                self.assertEqual(result.code, "INVALID_SOURCE")


if __name__ == "__main__":
    unittest.main()
