"""Call acceptance for Claude blocks with the same message id."""

import unittest

from tally.core import counts, records


class ClaudeRepeatFacts(unittest.TestCase):
    def setUp(self):
        self.call = records.Call(
            "m2", None, "2040-01-01T00:00:02.000Z", "demo-c", (4, 2, 1, 3, 1), "blocks", None
        )

    def test_a_repeat_with_equal_facts_skips_regardless_of_timestamp(self):
        for timestamp in ("2040-01-01T00:00:03.000Z", "2040-01-01T00:00:01.000Z"):
            with self.subTest(timestamp=timestamp):
                repeat = self.call._replace(timestamp=timestamp)
                self.assertEqual(counts.accept_call(repeat, self.call), records.Skip())

    def test_a_change_to_any_counter_remains_a_conflict(self):
        changed_counts = (
            (5, 2, 1, 3, 1),
            (4, 3, 1, 3, 1),
            (4, 2, 2, 3, 1),
            (4, 2, 1, 4, 1),
            (4, 2, 1, 3, 2),
        )
        for counters in changed_counts:
            with self.subTest(counters=counters):
                repeat = self.call._replace(counts=counters)
                result = counts.accept_call(repeat, self.call)
                self.assertIsInstance(result, records.Conflict)
                self.assertEqual(result.code, "CONFLICT")

    def test_a_changed_model_remains_a_conflict(self):
        repeat = self.call._replace(model="demo-other")
        result = counts.accept_call(repeat, self.call)
        self.assertIsInstance(result, records.Conflict)
        self.assertEqual(result.code, "CONFLICT")

    def test_a_call_without_a_stored_call_is_still_inserted(self):
        self.assertEqual(counts.accept_call(self.call, None), records.Insert())
