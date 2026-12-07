"""Temporary: a file that grew is a changed file until appends are read. That task deletes this file."""

import importlib
import importlib.util
import unittest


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


if __name__ == "__main__":
    unittest.main()
