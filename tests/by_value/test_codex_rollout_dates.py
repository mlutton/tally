"""Codex discovery reads `<root>/YYYY/MM/DD/rollout-*.jsonl` only: the year folder must be four
ASCII digits and the month and day folders two each. This test pins the change that checks the
folder names.
"""

import unittest

from tests.by_value import test_tally_baseline as baseline


def rollout_records(thread):
    return [
        {
            "type": "session_meta",
            "ordinal": 1,
            "timestamp": "2040-01-01T00:00:01.000Z",
            "payload": {"id": thread, "session_id": thread},
        },
        {
            "type": "token_usage_record",
            "ordinal": 2,
            "timestamp": "2040-01-01T00:00:03.000Z",
            "payload": {
                "thread_id": thread,
                "session_id": thread,
                "turn_id": "t1",
                "response_id": "r1",
                "usage": {"input_tokens": 10, "output_tokens": 4},
            },
        },
    ]


class RolloutDates(baseline.Command):
    def put_rollout(self, name, *levels):
        path = self.root.joinpath(*levels, f"rollout-{name}.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"".join(baseline.line(record) for record in rollout_records(f"dates-{name}")))
        return path

    def ingest_codex(self):
        return self.ingest(source="codex")

    def test_a_level_that_is_not_four_digits_is_not_read(self):
        for name, levels in (
            ("a-year-not-a-date", ("2040-01-01",)),
            ("a-three-digit-year", ("204", "01", "01")),
            ("a-month-not-a-date", ("2040", "1n", "01")),
            ("a-one-digit-month", ("2040", "1", "01")),
            ("a-day-not-a-date", ("2040", "01", "0d")),
            ("a-name-under-the-root", ("notes", "01", "01")),
        ):
            with self.subTest(name):
                folder_name = "-".join(levels)
                self.put_rollout(folder_name, *levels)
                result = self.ingest_codex()
                self.accepted(result, 0, 0)
                self.assertEqual(self.everything(), ([], []))

    def test_a_date_path_is_read(self):
        self.put_rollout("ok", "2040", "01", "01")
        self.accepted(self.ingest_codex(), 1, 1)
        self.assertEqual(self.query("SELECT session_key, call_key FROM turns"), [("thread:dates-ok", "r1")])


if __name__ == "__main__":
    unittest.main()