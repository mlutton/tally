"""Temporary: an equal repeat of a call is a conflict until repeats are skipped. That task deletes this file."""

import importlib
import importlib.util
import unittest


class EqualRepeatRefused(unittest.TestCase):
    def test_an_equal_repeat_is_a_conflict(self):
        self.assertIsNotNone(importlib.util.find_spec("tally.core.counts"), "tally.core.counts is missing")
        records = importlib.import_module("tally.core.records")
        counts = importlib.import_module("tally.core.counts")
        call = records.Call("m1", None, "2040-01-01T00:00:01.000Z", "demo-c", (4, 2, 1, 3, 1), "base", None)
        result = counts.accept_call(call, call)
        self.assertIsInstance(result, records.Conflict)
        self.assertEqual(result.code, "CONFLICT")


if __name__ == "__main__":
    unittest.main()
