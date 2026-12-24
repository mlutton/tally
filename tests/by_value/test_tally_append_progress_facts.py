"""Appends: where a grown file is read from, and what a continued read takes from the stored rows.

The core decision is tested by value. What the shell loads for a continued read is tested through the
command, each case running it again over a file that has grown. A test whose name says it pins
behaviour passes on the base too.
"""

import json
import tempfile
import unittest
from pathlib import Path

from tally.core import progress, records
from tests.by_value import test_tally_baseline as baseline
from tests.by_value import test_tally_codex_context_facts as context_facts

LIMIT = context_facts.LIMIT


# name, the stored offset and size, what is observed that differs from the stored facts, continues
PLANS = (
    ("grown with a new time", 10, 10, {"size": 11, "mtime_ns": 101}, True),
    ("grown with the same time", 10, 10, {"size": 11}, True),
    ("partly read and unchanged", 10, 12, {}, True),
    ("partly read and grown", 10, 12, {"size": 13, "mtime_ns": 101}, True),
    ("cut below the size, above the offset", 10, 12, {"size": 11}, False),
    ("cut below the offset", 10, 12, {"size": 9}, False),
    ("same size with a new time", 10, 10, {"mtime_ns": 101}, False),
    ("partly read, same size with a new time", 10, 12, {"mtime_ns": 101}, False),
    ("grown with another head", 10, 10, {"size": 11, "head_sha256": "x"}, False),
    ("grown with another tail", 10, 10, {"size": 11, "tail_sha256": "x"}, False),
    ("grown with another inode", 10, 10, {"size": 11, "inode": 9}, False),
    ("grown with another device", 10, 10, {"size": 11, "device": 9}, False),
    ("grown with another file key", 10, 10, {"size": 11, "file_key": "other"}, False),
)


class PlanRead(unittest.TestCase):
    def check(self, continues):
        for name, offset, size, changes, expected in PLANS:
            if expected is not continues:
                continue
            with self.subTest(name):
                saved = records.SavedProgress("key", 1, 2, offset, "head", "tail", size, 100)
                facts = {"file_key": "key", "device": 1, "inode": 2, "size": size, "mtime_ns": 100}
                facts |= {"head_sha256": "head", "tail_sha256": "tail"} | changes
                made = progress.plan_read(saved, records.ObservedFile(**facts))
                self.assertEqual(
                    (type(made), tuple(made)),
                    (records.Continue, (offset,)) if continues else (records.ChangedFile, ()),
                )

    def test_a_grown_or_partly_read_file_continues_at_the_stored_offset(self):
        self.check(True)

    def test_a_cut_rewritten_or_replaced_file_is_changed_pins_behaviour(self):
        self.check(False)


def lines(*values):
    return b"".join(baseline.line(value) for value in values)


class Appends(baseline.Command):
    def stored(self, source, *values):
        """A file of `values` in a fresh root and database, run once. Returns what a later run needs."""
        folder = Path(tempfile.mkdtemp(dir=self.work))
        root, db = folder / "root", folder / "tally.db"
        day = "2040/01/01/rollout-delta.jsonl" if source == "codex" else "project/grow.jsonl"
        path = root / day
        path.parent.mkdir(parents=True)
        path.write_bytes(lines(*values))
        first = self.ingest(root=root, db=db, source=source)
        calls = sum(value["type"] in ("assistant", "token_usage_record") for value in values)
        self.accepted(first, 1, calls)
        return path, db, lambda: self.ingest(root=root, db=db, source=source)

    def add(self, path, data):
        with path.open("ab") as handle:
            handle.write(data)

    def models(self, db):
        return self.query("SELECT call_key, model FROM turns ORDER BY call_key", db)

    def session(self, db, column):
        return self.query(f"SELECT {column} FROM sessions", db)

    def test_an_appended_call_takes_its_model_from_the_stored_map(self):
        header, context, usage = context_facts.header, context_facts.context, context_facts.usage
        path, db, run = self.stored("codex", header(), context())
        self.add(path, lines(usage()))
        self.accepted(run(), 1, 1)
        self.assertEqual(self.models(db), [("r1", "demo-x")])
        self.assertEqual(self.session(db, "model, context_json"), [("demo-x", '{"t1":"demo-x"}')])

    def test_appended_contexts_extend_the_stored_map(self):
        header, context = context_facts.header, context_facts.context
        path, db, run = self.stored("codex", header(), context())
        self.add(path, lines(context(), context("t2", "demo-y")))
        self.accepted(run(), 1, 0)
        self.assertEqual(self.session(db, "context_json"), [('{"t1":"demo-x","t2":"demo-y"}',)])

    def test_loading_the_stored_map_fills_no_stored_row(self):
        header, context, usage = context_facts.header, context_facts.context, context_facts.usage
        path, db, run = self.stored("codex", header(), usage(), context())
        self.change(db, "UPDATE turns SET model = NULL", "UPDATE sessions SET model = NULL")
        self.add(path, lines(usage("r2")))
        self.accepted(run(), 1, 1)
        self.assertEqual(self.models(db), [("r1", None), ("r2", "demo-x")])
        self.assertEqual(self.session(db, "model"), [(None,)])

    def test_an_appended_record_that_contradicts_what_is_stored_is_refused(self):
        header, context, usage = context_facts.header, context_facts.context, context_facts.usage
        for name, source, first, added, word in (
            ("another model for a turn", "codex", (header(), usage(), context()), context(model="demo-y"), "CONFLICT"),
            ("another parent", "codex", (header("p"),), header("q"), "INVALID_IDENTITY"),
            (
                "other counts for a message",
                "claude",
                (baseline.record("grow"),),
                baseline.with_usage("grow", output_tokens=9),
                "CONFLICT",
            ),
        ):
            with self.subTest(name):
                path, db, run = self.stored(source, *first)
                before = self.everything(db)
                self.add(path, lines(added))
                self.refused(run(), word, 1)
                self.assertEqual(self.everything(db), before)

    def test_the_stored_entries_count_toward_the_map_limit(self):
        header, context = context_facts.header, context_facts.context
        made = context_facts.turn_map(LIMIT)
        path, db, run = self.stored("codex", header(), *(context(turn, model) for turn, model in made.items()))
        ((stored,),) = self.session(db, "context_json")
        self.assertEqual(len(stored.encode("utf-8")), LIMIT)
        self.assertEqual(json.loads(stored), made)
        before = self.everything(db)
        self.add(path, lines(context("over", "demo-y")))
        self.refused(run(), "LIMIT", 1)
        self.assertEqual(self.everything(db), before)

    def test_a_half_written_line_is_refused_and_read_once_it_is_whole(self):
        path, db, run = self.stored("claude", baseline.record("grow"))
        before = self.everything(db)
        second = lines(baseline.record("grow", "m2"))
        self.add(path, second[:20])
        self.refused(run(), "INVALID_LINE", 1)
        self.assertEqual(self.everything(db), before)
        self.add(path, second[20:])
        self.accepted(run(), 1, 1)
        self.assertEqual(self.session(db, "call_count"), [(2,)])

    def test_a_continued_read_starts_at_the_stored_offset(self):
        path, db, run = self.stored("claude", baseline.record("grow"))
        self.change(db, "DELETE FROM turns")
        self.add(path, lines(baseline.record("grow", "m2")))
        self.accepted(run(), 1, 1)
        self.assertEqual(self.query("SELECT call_key FROM turns", db), [("m2",)])


if __name__ == "__main__":
    unittest.main()
