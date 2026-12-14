"""A `<synthetic>` record is skipped, whatever its usage says."""

import unittest

from tally.core import records
from tests.by_value import tally_examples


class SkipSynthetic(tally_examples.Examples):
    def test_skip_synthetic(self):
        self.check_example("claude-synthetic")

    def test_skip_synthetic_by_value(self):
        for name, message in (
            ("with usage", {"id": "m0", "model": "<synthetic>", "usage": {"input_tokens": 0, "output_tokens": 0}}),
            ("without usage", {"id": "m0", "model": "<synthetic>"}),
            ("with usage that is not an object", {"id": "m0", "model": "<synthetic>", "usage": 1}),
        ):
            with self.subTest(name):
                record = {
                    "type": "assistant",
                    "sessionId": "synth",
                    "timestamp": "2040-01-01T00:00:01.000Z",
                    "message": message,
                }
                self.assertIsInstance(records.project_record("claude", record), records.Ignore)


if __name__ == "__main__":
    unittest.main()
