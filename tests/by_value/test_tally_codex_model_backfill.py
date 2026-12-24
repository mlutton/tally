"""A context that arrives after its call fills the model in.

Copy this file to tests/by_value/test_tally_codex_model_backfill.py. Copy it; do not move it.
This task deletes no test file.
"""

import unittest

from tally.core import counts, records
from tests.by_value import tally_examples


class CodexModelBackfill(tally_examples.Examples):
    def test_codex_model_backfill(self):
        self.check_example("codex-context")

    def test_codex_model_backfill_by_value(self):
        unresolved = counts.new_summary()
        for key in ("r1", "r2"):
            call = records.Call(key, "t9", "2040-01-01T00:00:01.000Z", None, (1, 0, 0, 1, 0), "join", "join")
            unresolved = counts.update_summary(unresolved, call)

        one = counts.backfill_summary(unresolved, "demo-x", 1)
        self.assertIsInstance(one, records.Summary)
        self.assertIsNone(counts.stored_model(one))
        both = counts.backfill_summary(unresolved, "demo-x", 2)
        self.assertIsInstance(both, records.Summary)
        self.assertEqual(counts.stored_model(both), "demo-x")
        mixed = counts.backfill_summary(one, "demo-y", 1)
        self.assertIsInstance(mixed, records.Summary)
        self.assertEqual(counts.stored_model(mixed), "<mixed>")
        self.assertIsInstance(counts.backfill_summary(unresolved, "demo-x", 3), records.Error)


if __name__ == "__main__":
    unittest.main()
