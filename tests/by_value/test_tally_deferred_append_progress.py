"""Temporary: a file that grew is a changed file until appends are read. That task deletes this file."""

import importlib
import importlib.util
import unittest

from tests.by_value import test_tally_baseline as baseline


class GrowthRefused(unittest.TestCase):
    def test_a_grown_or_partly_read_file_is_a_changed_file(self):
        self.assertIsNotNone(importlib.util.find_spec("tally.core.progress"), "tally.core.progress is missing")
        records = importlib.import_module("tally.core.records")
        progress = importlib.import_module("tally.core.progress")
        for name, saved_size, size, mtime_ns in (
            ("grown", 10, 11, 101),
            ("grown with the same time", 10, 11, 100),
            ("unchanged but not fully read", 11, 11, 100),
        ):
            with self.subTest(name):
                saved = records.SavedProgress("key", 1, 2, 10, "head", "tail", saved_size, 100)
                observed = records.ObservedFile("key", 1, 2, size, mtime_ns, "head", "tail")
                self.assertIsInstance(progress.plan_read(saved, observed), records.ChangedFile)



class AppendRefusedByTheCommand(baseline.Command):
    def test_an_appended_file_is_changed_and_its_rows_and_offset_are_kept(self):
        first = baseline.line(baseline.record("grow"))
        path = self.put("grow.jsonl", first)
        self.accepted(self.ingest(), 1, 1)
        rows = self.everything()
        with path.open("ab") as handle:
            handle.write(baseline.line(baseline.record("grow", "m2")))
        self.refused(self.ingest(), "CHANGED_FILE", 1)
        self.assertEqual(self.everything(), rows)
        self.assertEqual(self.query("SELECT next_offset FROM sessions"), [(len(first),)])


if __name__ == "__main__":
    unittest.main()
