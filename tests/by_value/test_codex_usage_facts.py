"""Codex usage edges: a thread unlike the session header, missing counts, `total_tokens`, and the
two bounds (cached tokens above input, reasoning tokens above output). Every test here pins
behaviour the change keeps; none of them is the change's own.
"""

import tempfile
import unittest
from pathlib import Path

from tests.by_value import test_tally_baseline as baseline


def header(thread="delta"):
    return {
        "type": "session_meta",
        "ordinal": 1,
        "timestamp": "2040-01-01T00:00:01.000Z",
        "payload": {"id": thread, "session_id": thread},
    }


def usage_record(usage, response_id="r1", thread="delta", session="delta", with_usage=True):
    payload = {"thread_id": thread, "session_id": session, "turn_id": "t1", "response_id": response_id}
    if with_usage:
        payload["usage"] = usage
    return {"type": "token_usage_record", "ordinal": 2, "timestamp": "2040-01-01T00:00:03.000Z", "payload": payload}


class UsageFacts(baseline.Command):
    def run_one(self, records):
        """One rollout file in a fresh root and database; the command runs over it."""
        folder = Path(tempfile.mkdtemp(dir=self.work))
        root, db = folder / "root", folder / "tally.db"
        path = root / "2040" / "01" / "01" / "rollout-usage.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"".join(baseline.line(record) for record in records))
        return self.ingest(root=root, db=db, source="codex"), db

    def test_a_usage_thread_unlike_the_header_is_refused(self):
        result, db = self.run_one([header("alpha"), usage_record({"input_tokens": 4, "output_tokens": 1}, thread="beta")])
        self.refused(result, "INVALID_IDENTITY", 1)
        self.assertEqual(self.everything(db), ([], []))

    def test_missing_counts_are_refused(self):
        for name, record in (
            ("no input", usage_record({"output_tokens": 4})),
            ("no output", usage_record({"input_tokens": 4})),
            ("no usage at all", usage_record(None, with_usage=False)),
            ("usage not an object", usage_record(3)),
        ):
            with self.subTest(name):
                result, db = self.run_one([header(), record])
                self.refused(result, "INVALID_USAGE", 1)
                self.assertEqual(self.everything(db), ([], []))

    def test_a_total_that_is_not_the_sum_is_refused(self):
        result, db = self.run_one([header(), usage_record({"input_tokens": 10, "output_tokens": 4, "total_tokens": 15})])
        self.refused(result, "INVALID_USAGE", 1)
        self.assertEqual(self.everything(db), ([], []))

    def test_a_matching_total_is_accepted(self):
        records = [
            header(),
            usage_record({"input_tokens": 10, "output_tokens": 4, "total_tokens": 14}),
            usage_record({"input_tokens": 6, "output_tokens": 3}, response_id="r2"),  # no total at all
        ]
        result, db = self.run_one(records)
        self.accepted(result, 1, 2)
        self.assertEqual(self.query("SELECT call_key FROM turns", db), [("r1",), ("r2",)])

    def test_cached_tokens_above_input_are_refused(self):
        result, db = self.run_one([header(), usage_record({"input_tokens": 4, "cached_input_tokens": 5, "output_tokens": 4})])
        self.refused(result, "INVALID_USAGE", 1)
        self.assertEqual(self.everything(db), ([], []))

    def test_reasoning_tokens_above_output_are_refused(self):
        result, db = self.run_one([header(), usage_record({"input_tokens": 4, "output_tokens": 3, "reasoning_output_tokens": 4})])
        self.refused(result, "INVALID_USAGE", 1)
        self.assertEqual(self.everything(db), ([], []))

    def test_the_bounds_equal_are_accepted(self):
        records = [
            header(),
            usage_record({"input_tokens": 5, "cached_input_tokens": 5, "output_tokens": 4, "reasoning_output_tokens": 4}),
        ]
        result, db = self.run_one(records)
        self.accepted(result, 1, 1)
        self.assertEqual(
            self.query("SELECT input_tokens, cache_read_tokens, output_tokens, reasoning_tokens FROM turns", db),
            [(5, 5, 4, 4)],
        )


if __name__ == "__main__":
    unittest.main()