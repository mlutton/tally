"""A file that grew is read from where it was left; a replaced or cut file is still refused.

Copy this file to tests/by_value/test_tally_append_progress.py. Copy it; do not move it.
This task deletes tests/by_value/test_tally_deferred_append_progress.py.
"""

import unittest

from tests.by_value import tally_examples


class AppendProgress(tally_examples.Examples):
    def test_append_progress(self):
        for example in ("grew-file", "replaced-file", "truncated-file", "codex-grew-file"):
            self.check_example(example)


if __name__ == "__main__":
    unittest.main()
