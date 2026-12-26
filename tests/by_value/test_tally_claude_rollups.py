"""Roll-up records add no call and no tokens.

Copy this file to tests/by_value/test_tally_claude_rollups.py. Copy it; do not move it.
This task deletes tests/by_value/test_tally_deferred_claude_rollups.py.
"""

import unittest

from tests.by_value import tally_examples


class ClaudeRollups(tally_examples.Examples):
    def test_claude_rollups(self):
        self.check_example("claude-attachment")
        self.check_example("claude-child", only=["project/parent.jsonl"])


if __name__ == "__main__":
    unittest.main()
