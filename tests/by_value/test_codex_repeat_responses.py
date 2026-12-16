"""A repeated Codex response id: a skip when the identity facts and counts agree, a conflict otherwise.

The decision is the same on every invocation, because it is made on the stored call alone; the
core-level tests below stand in for a repeat that arrives in a later run, which the append-progress
work has not made possible through the command yet.

The equal-repeat skip is Codex-only. A Claude equal repeat is still a conflict, pinned by
tests/by_value/test_tally_deferred_duplicate_blocks.py, which a later task owns.
"""

import importlib
import unittest

from tests.by_value import test_tally_baseline as baseline


def header(thread="delta"):
    """The session header of a rollout file."""
    return {
        "type": "session_meta",
        "ordinal": 1,
        "timestamp": "2040-01-01T00:00:01.000Z",
        "payload": {"id": thread, "session_id": thread},
    }


def response(response_id="r1", thread="delta", session="delta", turn="t1", at="2040-01-01T00:00:03.000Z", **usage):
    """One token usage record; `usage` replaces the default counters."""
    counts = {
        "input_tokens": 10,
        "cached_input_tokens": 3,
        "cache_write_input_tokens": 0,
        "output_tokens": 4,
        "reasoning_output_tokens": 2,
    }
    counts.update(usage)
    counts["total_tokens"] = counts["input_tokens"] + counts["output_tokens"]
    return {
        "type": "token_usage_record",
        "ordinal": 2,
        "timestamp": at,
        "payload": {
            "thread_id": thread,
            "session_id": session,
            "turn_id": turn,
            "response_id": response_id,
            "usage": counts,
        },
    }


class Repeats(baseline.Command):
    """Codex runs of one rollout file under `<root>/2040/01/01/`."""

    def rollout(self, name, records):
        path = self.root / "2040" / "01" / "01" / f"rollout-{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"".join(baseline.line(record) for record in records))
        return path

    def ingest(self):
        return super().ingest(source="codex")

    def test_an_equal_repeat_in_one_file_is_a_skip(self):
        self.rollout("rep", [header(), response(), response()])
        self.accepted(self.ingest(), 1, 1)
        self.assertEqual(self.query("SELECT session_key, call_key FROM turns"), [("thread:delta", "r1")])
        self.assertEqual(self.query("SELECT call_count, input_tokens, output_tokens FROM sessions"), [(1, 10, 4)])

    def test_an_equal_repeat_with_a_later_timestamp_is_still_a_skip(self):
        # The facts and the counts agree; the timestamp is not an identity fact.
        self.rollout("later", [header(), response(), response(at="2040-01-01T00:00:09.000Z")])
        self.accepted(self.ingest(), 1, 1)
        self.assertEqual(self.query("SELECT call_key FROM turns"), [("r1",)])

    def test_a_repeat_with_other_counts_is_a_conflict(self):
        self.rollout("conf", [header(), response(), response(input_tokens=9)])
        self.refused(self.ingest(), "CONFLICT", 1)
        self.assertEqual(self.everything(), ([], []))


class RepeatDecision(unittest.TestCase):
    """The core's decision on a stored call: the same whatever the run that brings the repeat."""

    def test_a_stored_call_with_agreeing_facts_and_counts_is_a_skip(self):
        records = importlib.import_module("tally.core.records")
        counts = importlib.import_module("tally.core.counts")
        call = records.Call("r1", "t1", "2040-01-01T00:00:03.000Z", None, (10, 3, 0, 4, 2), "delta", "delta")
        repeat = call._replace(timestamp="2040-01-01T00:00:09.000Z")  # a later time is not a fact
        self.assertIsInstance(counts.accept_call(repeat, call, "codex"), records.Skip)

    def test_a_stored_call_with_any_other_fact_is_a_conflict(self):
        records = importlib.import_module("tally.core.records")
        counts = importlib.import_module("tally.core.counts")
        call = records.Call("r1", "t1", "2040-01-01T00:00:03.000Z", None, (10, 3, 0, 4, 2), "delta", "delta")
        changed_calls = (
            call._replace(counts=(9, 3, 0, 4, 2)),
            call._replace(source_turn_id="t2"),
            call._replace(session_native_id="other"),
            call._replace(thread_id="other"),
            call._replace(model="demo-x"),
        )
        for changed in changed_calls:
            with self.subTest(changed=changed):
                result = counts.accept_call(changed, call, "codex")
                self.assertIsInstance(result, records.Conflict)
                self.assertEqual(result.code, "CONFLICT")


if __name__ == "__main__":
    unittest.main()