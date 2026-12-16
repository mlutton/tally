"""A Codex file's session key comes from its session header. A usage record that arrives before any
header, or a file that ends with none, is a refusal: the key is not taken from the usage record.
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


def response(response_id="r1", thread="delta"):
    return {
        "type": "token_usage_record",
        "ordinal": 2,
        "timestamp": "2040-01-01T00:00:03.000Z",
        "payload": {
            "thread_id": thread,
            "session_id": thread,
            "turn_id": "t1",
            "response_id": response_id,
            "usage": {"input_tokens": 10, "output_tokens": 4},
        },
    }


def turn_context():
    return {
        "type": "turn_context",
        "ordinal": 2,
        "timestamp": "2040-01-01T00:00:02.000Z",
        "payload": {"turn_id": "t1", "model": "demo-x"},
    }


class NeedsHeader(baseline.Command):
    def run_one(self, records):
        folder = Path(tempfile.mkdtemp(dir=self.work))
        root, db = folder / "root", folder / "tally.db"
        path = root / "2040" / "01" / "01" / "rollout-header.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"".join(baseline.line(record) for record in records))
        return self.ingest(root=root, db=db, source="codex"), db

    def test_a_usage_record_before_the_header_is_refused(self):
        result, db = self.run_one([response(), header()])
        self.refused(result, "INVALID_IDENTITY", 1)
        self.assertEqual(self.everything(db), ([], []))

    def test_a_file_of_usage_records_with_no_header_is_refused(self):
        result, db = self.run_one([response(), response("r2")])
        self.refused(result, "INVALID_IDENTITY", 1)
        self.assertEqual(self.everything(db), ([], []))

    def test_a_file_with_no_usage_and_no_header_writes_nothing(self):
        # The spec keeps this: a file without established identity and without a complete
        # relevant record writes nothing and is counted as considered.
        result, db = self.run_one([turn_context()])
        self.accepted(result, 1, 0)
        self.assertEqual(self.everything(db), ([], []))


if __name__ == "__main__":
    unittest.main()