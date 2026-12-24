"""The model backfill: the summary by value, late contexts and what stays as it was.

The core decision is tested by value. Which stored calls a late context names is decided by the shell, so
it is tested through the command. A test whose name says it pins behaviour passes on the base too.
"""

import tempfile
import unittest
from pathlib import Path

from tally.core import counts, records
from tests.by_value import tally_examples
from tests.by_value import test_tally_baseline as baseline
from tests.by_value import test_tally_codex_context_facts as context_facts

GREW = tally_examples.DATA / "codex-grew-file"


def summary(known, unresolved, distinct=False):
    """A summary of three calls whose counts and times are all different from one another."""
    return records.Summary(
        3, (11, 12, 13, 14, 15), "2040-01-01T00:00:01.000Z", "2040-01-01T00:00:09.000Z", known, distinct, unresolved
    )


def of_session(record, session):
    """The record with the session's own native ids."""
    key = "id" if record["type"] == "session_meta" else "thread_id"
    return record | {"payload": record["payload"] | {key: session, "session_id": session}}


class BackfillValues(unittest.TestCase):
    def test_resolved_calls_take_the_model(self):
        for name, before, model, resolved, after, stored in (
            ("one of two", summary(None, 2), "demo-x", 1, summary("demo-x", 1), None),
            ("two of two", summary(None, 2), "demo-x", 2, summary("demo-x", 0), "demo-x"),
            ("the known model", summary("demo-x", 1), "demo-x", 1, summary("demo-x", 0), "demo-x"),
            ("a different model", summary("demo-x", 1), "demo-y", 1, summary("demo-x", 0, True), "<mixed>"),
            ("none resolved", summary(None, 2), "demo-x", 0, summary(None, 2), None),
        ):
            with self.subTest(name):
                made = counts.backfill_summary(before, model, resolved)
                self.assertEqual(made, after)
                self.assertEqual(counts.stored_model(made), stored)

    def test_a_count_out_of_range_is_refused_pins_behaviour(self):
        for resolved in (-1, 3):
            with self.subTest(resolved=resolved):
                made = counts.backfill_summary(summary(None, 2), "demo-x", resolved)
                self.assertEqual(made, records.Error("INVALID_LINE"))


class BackfillCommand(baseline.Command):
    def run_files(self, **files):
        """Rollout files in a fresh root and database, named by the keyword; the command runs over them."""
        folder = Path(tempfile.mkdtemp(dir=self.work))
        root, db = folder / "root", folder / "tally.db"
        day = root / "2040" / "01" / "01"
        day.mkdir(parents=True)
        for name, lines in files.items():
            (day / f"rollout-{name}.jsonl").write_bytes(b"".join(baseline.line(record) for record in lines))
        return self.ingest(root=root, db=db, source="codex"), db

    def models(self, db):
        return self.query("SELECT session_key, call_key, model FROM turns ORDER BY session_key, call_key", db)

    def session_models(self, db):
        return self.query("SELECT session_key, model FROM sessions ORDER BY session_key", db)

    def check_late(self, lines, calls, session_model):
        result, db = self.run_files(late=[context_facts.header(), *lines])
        self.accepted(result, 1, len(calls))
        self.assertEqual(self.models(db), [("thread:delta", key, model) for key, model in calls])
        self.assertEqual(self.session_models(db), [("thread:delta", session_model)])

    def test_two_turns_with_two_models_are_mixed(self):
        usage, context = context_facts.usage, context_facts.context
        self.check_late(
            [usage("r1", "t1"), usage("r2", "t2"), context("t2", "demo-y"), context("t1", "demo-x")],
            [("r1", "demo-x"), ("r2", "demo-y")],
            "<mixed>",
        )

    def test_a_turn_without_a_context_stays_unresolved(self):
        usage, context = context_facts.usage, context_facts.context
        self.check_late(
            [usage("r1", "t1"), usage("r2", "t2"), context("t1", "demo-x")],
            [("r1", "demo-x"), ("r2", None)],
            None,
        )

    def test_two_calls_of_one_turn_are_both_named(self):
        usage, context = context_facts.usage, context_facts.context
        self.check_late(
            [usage("r1", "t1"), usage("r2", "t1"), context("t1", "demo-x")],
            [("r1", "demo-x"), ("r2", "demo-x")],
            "demo-x",
        )

    def test_a_context_names_no_call_of_another_session(self):
        header, usage = context_facts.header(), context_facts.usage()
        result, db = self.run_files(
            a=[of_session(header, "one"), of_session(usage, "one")],
            b=[of_session(header, "two"), of_session(usage, "two"), context_facts.context()],
        )
        self.accepted(result, 2, 2)
        self.assertEqual(self.models(db), [("thread:one", "r1", None), ("thread:two", "r1", "demo-x")])
        self.assertEqual(self.session_models(db), [("thread:one", None), ("thread:two", "demo-x")])

    def test_two_late_models_for_one_turn_store_nothing_pins_behaviour(self):
        result, db = self.run_files(
            late=[
                context_facts.header(),
                context_facts.usage(),
                context_facts.context(),
                context_facts.context(model="demo-y"),
            ]
        )
        self.refused(result, "CONFLICT", 1)
        self.assertEqual(self.everything(db), ([], []))

    def test_a_grown_file_is_still_refused_pins_behaviour(self):
        root = self.work / "grew"
        tally_examples.install(GREW / "snapshot-a", root)
        self.accepted(self.ingest(root=root, source="codex"), 1, 1)
        self.assertEqual(self.models(self.db), [("thread:join", "r9", None)])
        before = self.everything()
        tally_examples.append(GREW / "snapshot-b", root)
        self.refused(self.ingest(root=root, source="codex"), "CHANGED_FILE", 1)
        self.assertEqual(self.everything(), before)


if __name__ == "__main__":
    unittest.main()
