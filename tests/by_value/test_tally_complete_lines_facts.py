"""A last line without its newline is left for a later run and its file is counted as pending.

The two core decisions are tested by value. What the shell does with them is tested through the command.
"""

import json
import unittest

from tally.core import progress, records
from tests.by_value import test_tally_baseline as baseline
from tests.by_value import test_tally_codex_context_facts as context_facts

# next offset, snapshot end, has a fragment
FRAGMENTS = ((10, 11, True), (10, 10, False), (0, 1, True), (0, 0, False))
# stored size, observed size, nothing appended
APPENDS = ((12, 12, True), (12, 13, False))


class Decisions(unittest.TestCase):
    def test_a_read_that_stops_before_the_snapshot_end_has_a_fragment(self):
        self.assertTrue(hasattr(progress, "has_fragment"), "has_fragment is missing")
        for next_offset, snapshot_end, expected in FRAGMENTS:
            with self.subTest(next_offset=next_offset, snapshot_end=snapshot_end):
                self.assertIs(progress.has_fragment(next_offset, snapshot_end), expected)

    def test_nothing_is_appended_to_a_file_of_the_stored_size(self):
        self.assertTrue(hasattr(progress, "nothing_appended"), "nothing_appended is missing")
        for stored, size, expected in APPENDS:
            with self.subTest(stored=stored, observed=size):
                saved = records.SavedProgress("key", 1, 2, 10, "head", "tail", stored, 100)
                observed = records.ObservedFile("key", 1, 2, size, 100, "head", "tail")
                self.assertIs(progress.nothing_appended(saved, observed), expected)


class Fragments(baseline.Command):
    def printed(self, result, files, inserted, pending):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(
            json.loads(result.stdout), {"files": files, "inserted_turns": inserted, "pending_files": pending}
        )

    def stored_progress(self):
        return self.query("SELECT next_offset, observed_size, call_count FROM sessions")

    def add(self, path, data):
        with path.open("ab") as handle:
            handle.write(data)

    def test_an_unchanged_file_with_a_fragment_keeps_its_rows(self):
        fragment = baseline.line(baseline.record("part", "m2"))[:12]
        self.put("part.jsonl", baseline.line(baseline.record("part")) + fragment)
        self.printed(self.ingest(), 1, 1, 1)
        self.change(self.db, "UPDATE sessions SET ingested_at = 'marker'")
        before = self.everything()
        self.printed(self.ingest(), 1, 0, 1)
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.query("SELECT ingested_at FROM sessions"), [("marker",)])

    def test_a_fragment_that_grows_stays_pending_until_its_newline(self):
        first = baseline.line(baseline.record("grow"))
        second = baseline.line(baseline.record("grow", "m2"))
        path = self.put("grow.jsonl", first)
        self.printed(self.ingest(), 1, 1, 0)
        for start, end in ((0, 20), (20, len(second) - 1)):
            with self.subTest(end=end):
                self.add(path, second[start:end])
                self.printed(self.ingest(), 1, 0, 1)
                self.assertEqual(self.stored_progress(), [(len(first), len(first) + end, 1)])
        self.add(path, b"\n")
        self.printed(self.ingest(), 1, 1, 0)
        whole = len(first) + len(second)
        self.assertEqual(self.stored_progress(), [(whole, whole, 2)])

    def test_a_file_that_is_only_a_fragment_stores_nothing(self):
        self.put("part.jsonl", baseline.line(baseline.record("part"))[:-1])
        for run in (1, 2):
            with self.subTest(run=run):
                self.printed(self.ingest(), 1, 0, 1)
                self.assertEqual(self.everything(), ([], []))

    def test_pending_files_counts_each_file_with_a_fragment_and_the_run_goes_on(self):
        self.put("a.jsonl", baseline.line(baseline.record("a")) + b"{")
        self.put("b.jsonl", baseline.line(baseline.record("b"))[:-1])
        self.put("c.jsonl", baseline.line(baseline.record("c")))
        self.printed(self.ingest(), 3, 2, 2)

    def test_a_codex_usage_record_waits_for_its_newline(self):
        whole = (context_facts.header(), context_facts.context(), context_facts.usage())
        second = baseline.line(context_facts.usage("r2"))
        data = b"".join(baseline.line(value) for value in whole) + second[:-1]
        path = self.work / "codex" / "2040" / "01" / "01" / "rollout-delta.jsonl"
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        self.printed(self.ingest(root=self.work / "codex", source="codex"), 1, 1, 1)
        self.add(path, b"\n")
        self.printed(self.ingest(root=self.work / "codex", source="codex"), 1, 1, 0)


if __name__ == "__main__":
    unittest.main()
