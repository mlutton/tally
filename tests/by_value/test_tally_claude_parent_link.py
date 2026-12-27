"""A child is linked to its parent only when its sidecar names an invocation the parent made.

Copy this file to tests/by_value/test_tally_claude_parent_link.py. Copy it; do not move it.
This task deletes no test file.
"""

import unittest

from tests.by_value import tally_examples


class ClaudeParentLink(tally_examples.Examples):
    def test_claude_parent_link(self):
        self.check_example("claude-child")


if __name__ == "__main__":
    unittest.main()
