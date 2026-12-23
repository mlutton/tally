"""Each Codex usage record is one call.

Copy this file to tests/by_value/test_tally_codex_deltas.py. Copy it; do not move it.
This task deletes tests/by_value/test_tally_deferred_codex_deltas.py.
"""

import unittest

from tests.by_value import tally_examples

MODEL = "demo-x"


class CodexDeltas(tally_examples.Examples):
    def test_codex_deltas(self):
        self.check_example("codex-deltas", model=MODEL, skip=("context_json",))


if __name__ == "__main__":
    unittest.main()
