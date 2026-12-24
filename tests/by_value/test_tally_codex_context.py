"""A turn's model comes from its turn context, and the session keeps the turn-to-model map.

Copy this file to tests/by_value/test_tally_codex_context.py. Copy it; do not move it.
This task deletes no test file. It also changes the marked MODEL line of
tests/by_value/test_tally_codex_deltas.py.
"""

import unittest

from tests.by_value import tally_examples


class CodexContext(tally_examples.Examples):
    def test_codex_context(self):
        self.check_example("codex-deltas")


if __name__ == "__main__":
    unittest.main()
