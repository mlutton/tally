"""Temporary: a final fragment refuses its file until reading stops before it. That task deletes this file."""

import unittest

from tests.by_value import test_tally_baseline as baseline


class FinalFragmentRefused(baseline.Command):
    def test_a_last_line_without_a_newline_refuses_its_file(self):
        self.plain()
        second = baseline.line(baseline.record("part", "m2"))
        for number, fragment in enumerate((second[:-1], second[:12])):
            with self.subTest(fragment=fragment[:12], length=len(fragment)):
                root, db = self.work / f"root{number}", self.work / f"{number}.db"
                self.put("part.jsonl", baseline.line(baseline.record("part")) + fragment, root=root)
                self.refused(self.ingest(root=root, db=db), "INVALID_LINE", 1)
                self.assertEqual(self.everything(db), ([], []))


if __name__ == "__main__":
    unittest.main()
