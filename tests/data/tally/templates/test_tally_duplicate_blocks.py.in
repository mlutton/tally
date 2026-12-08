"""A repeat of a call with the same counts is skipped; with other counts it is a conflict.

Copy this file to tests/by_value/test_tally_duplicate_blocks.py. Copy it; do not move it.
This task deletes tests/by_value/test_tally_deferred_duplicate_blocks.py.
"""

import unittest

from tally.core import counts, records
from tests.by_value import tally_examples


class DuplicateBlocks(tally_examples.Examples):
    def test_duplicate_blocks(self):
        self.check_example("claude-blocks")

    def test_duplicate_blocks_by_value(self):
        stored = records.Call("m2", None, "2040-01-01T00:00:01.000Z", "demo-c", (4, 2, 1, 3, 1), "blocks", None)
        later = stored._replace(timestamp="2040-01-01T00:00:02.000Z")
        self.assertIsInstance(counts.accept_call(later, stored), records.Skip)
        other = later._replace(counts=(4, 2, 1, 4, 1))
        self.assertIsInstance(counts.accept_call(other, stored), records.Conflict)


if __name__ == "__main__":
    unittest.main()
