"""A Claude call with no tokens: input, cache read, cache write and output all 0.

Every count is still checked for validity, then the call is stored with reasoning 0, whatever the
file's thinking count says. The core decision is tested by value; what is stored is tested through
the command.
"""

import unittest

from tally.core import records
from tests.by_value import test_tally_baseline as baseline

MAX = 9223372036854775807
AT = "2040-01-01T00:00:01.000Z"
LATER = "2040-01-01T00:00:02.000Z"


def claude_record(usage, session="zero", message_id="m0", timestamp=AT):
    return {
        "type": "assistant",
        "sessionId": session,
        "timestamp": timestamp,
        "message": {"id": message_id, "model": "demo-c", "usage": usage},
    }


def zero_usage(thinking=0, **changes):
    """The four counts 0, with the given thinking count."""
    usage = {
        "input_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "output_tokens": 0,
        "output_tokens_details": {"thinking_tokens": thinking},
    }
    usage.update(changes)
    return usage


def codex_record(usage):
    return {
        "type": "token_usage_record",
        "timestamp": AT,
        "payload": {
            "thread_id": "zero",
            "session_id": "zero",
            "turn_id": "t1",
            "response_id": "r1",
            "usage": usage,
        },
    }


class Projected(unittest.TestCase):
    def counts_of(self, record):
        made = records.project_record("claude", record)
        self.assertIsInstance(made, records.ClaudeCall)
        return made.call.counts

    def refuses(self, record):
        self.assertEqual(records.project_record("claude", record), records.Error("INVALID_USAGE"))

    def test_an_all_zero_call_stores_reasoning_zero(self):
        for thinking in (1, 19, MAX):
            with self.subTest(thinking=thinking):
                self.assertEqual(self.counts_of(claude_record(zero_usage(thinking))), (0, 0, 0, 0, 0))

    def test_an_all_zero_call_without_cache_keys_stores_reasoning_zero(self):
        usage = {"input_tokens": 0, "output_tokens": 0, "output_tokens_details": {"thinking_tokens": 19}}
        self.assertEqual(self.counts_of(claude_record(usage)), (0, 0, 0, 0, 0))

    def test_pins_an_invalid_thinking_count_on_an_all_zero_call(self):
        for thinking in (-1, True, False, "19", 19.0, None, MAX + 1):
            with self.subTest(thinking=thinking):
                self.refuses(claude_record(zero_usage(thinking)))

    def test_pins_reasoning_above_output_when_any_of_the_four_counts_is_one(self):
        for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"):
            with self.subTest(key=key):
                self.refuses(claude_record(zero_usage(19, **{key: 1})))

    def test_pins_an_invalid_count_beside_a_thinking_count_on_an_all_zero_call(self):
        for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"):
            for value in (False, 0.0, None):
                with self.subTest(key=key, value=value):
                    self.refuses(claude_record(zero_usage(19, **{key: value})))

    def test_pins_a_codex_call_with_no_tokens(self):
        made = records.project_record("codex", codex_record({"input_tokens": 0, "output_tokens": 0, "reasoning_output_tokens": 19}))
        self.assertEqual(made, records.Error("INVALID_USAGE"))


class Stored(baseline.Command):
    def put_zero(self, *records):
        self.put("zero.jsonl", b"".join(baseline.line(record) for record in records))

    def test_an_all_zero_call_after_a_called_turn_is_a_call_of_its_own(self):
        self.put_zero(baseline.record("zero"), claude_record(zero_usage(19), timestamp=LATER),
                      claude_record(zero_usage(19), timestamp=LATER))
        self.accepted(self.ingest(), 1, 2)
        self.assertEqual(
            self.query(
                "SELECT call_count, input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, "
                "reasoning_tokens, ended_at FROM sessions"
            ),
            [(2, 4, 2, 1, 3, 1, LATER)],
        )
        self.assertEqual(
            self.query("SELECT call_key, timestamp, reasoning_tokens FROM turns ORDER BY call_key"),
            [("m0", LATER, 0), ("m1", AT, 1)],
        )

    def test_two_records_of_one_all_zero_call_are_one_turn_with_reasoning_zero(self):
        self.put_zero(claude_record(zero_usage(19)), claude_record(zero_usage(7)))
        self.accepted(self.ingest(), 1, 1)
        self.assertEqual(
            self.query("SELECT call_key, reasoning_tokens FROM turns"), [("m0", 0)]
        )

    def test_an_all_zero_call_repeated_with_other_stored_counts_is_a_conflict(self):
        self.put_zero(claude_record(zero_usage(19)), claude_record(zero_usage(0, output_tokens=5)))
        self.refused(self.ingest(), "CONFLICT", 1)
        self.assertEqual(self.everything(), ([], []))


if __name__ == "__main__":
    unittest.main()