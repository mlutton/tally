"""A child's file is its own session, with its own calls. Parent links are not looked at here.

Copy this file to tests/by_value/test_tally_claude_child.py. Copy it; do not move it.
This task deletes no test file.
"""

import unittest

from tests.by_value import tally_examples


class ClaudeChild(tally_examples.Examples):
    def test_claude_child(self):
        self.check_example("claude-child", skip=("parent_session_key",))


if __name__ == "__main__":
    unittest.main()
