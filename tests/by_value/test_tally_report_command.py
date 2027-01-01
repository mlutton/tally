"""The `report` command, run as a caller runs it: the success line, each refusal, and the two fixtures.

On the commit before the command, argparse refuses `report`, so the tests that check content fail by
assertion. The usage tests check that the error is not the refusal of the whole command, so they fail
on the base commit too.
"""

import hashlib
import importlib.util
import inspect
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from tally.core import admission, environment
from tests.by_value import test_tally_baseline as baseline

ROOT = baseline.ROOT
FIXTURES = ROOT / "tests" / "data" / "tally"
FROM = "2208988800"
TO = "2209593600"

UNFINISHED_WRITE_LINE = ("report refused: UNFINISHED_WRITE: no report was made; a writer stopped in the "
                         "middle of a write, and the next ingest on this database repairs it.")
BUSY_LINE = "report refused: BUSY: no report was made; another process holds the database locked."
INVALID_DATABASE_LINE = ("report refused: INVALID_DATABASE: no report was made; the database could not be "
                         "read, or is not a tally database of this version.")

# The two fixtures' calls in the range 2040-01-01 to 2040-01-08, as one report.
EXPECTED = {
    "version": 1,
    "from": "2040-01-01T00:00:00.000Z",
    "to": "2040-01-08T00:00:00.000Z",
    "vendors": {
        "claude": {
            "first_stored_call": "2040-01-01T00:00:01.000Z",
            "last_stored_call": "2040-01-01T00:00:04.000Z",
            "totals": {"sessions": 1, "calls": 3, "input_tokens": 13, "cache_read_tokens": 5,
                       "cache_write_tokens": 3, "output_tokens": 8, "reasoning_tokens": 2},
            "models": [{"model": "demo-c", "sessions": 1, "calls": 3, "input_tokens": 13,
                        "cache_read_tokens": 5, "cache_write_tokens": 3, "output_tokens": 8,
                        "reasoning_tokens": 2}],
            "top_sessions": [{
                "session_key": "session:parent", "id": "parent",
                "first_call": "2040-01-01T00:00:01.000Z", "last_call": "2040-01-01T00:00:04.000Z",
                "models": ["demo-c"], "calls": 3, "input_tokens": 13, "cache_read_tokens": 5,
                "cache_write_tokens": 3, "output_tokens": 8, "reasoning_tokens": 2,
                "subagent_sessions": 2,
            }],
        },
        "codex": {
            "first_stored_call": "2040-01-01T00:00:02.000Z",
            "last_stored_call": "2040-01-01T00:00:02.000Z",
            "totals": {"sessions": 1, "calls": 1, "input_tokens": 10, "cache_read_tokens": 3,
                       "cache_write_tokens": 0, "output_tokens": 4, "reasoning_tokens": 2},
            "models": [{"model": "demo-joined", "sessions": 1, "calls": 1, "input_tokens": 10,
                        "cache_read_tokens": 3, "cache_write_tokens": 0, "output_tokens": 4,
                        "reasoning_tokens": 2}],
            "top_sessions": [{
                "session_key": "thread:join", "id": "join",
                "first_call": "2040-01-01T00:00:02.000Z", "last_call": "2040-01-01T00:00:02.000Z",
                "models": ["demo-joined"], "calls": 1, "input_tokens": 10, "cache_read_tokens": 3,
                "cache_write_tokens": 0, "output_tokens": 4, "reasoning_tokens": 2,
                "subagent_sessions": 0,
            }],
        },
    },
}

# A writer that opens a transaction, writes more than its cache holds, says so, then waits to be killed.
WRITER = (
    "import sqlite3, time\n"
    "c = sqlite3.connect({db!r}, isolation_level=None)\n"
    'c.execute("PRAGMA cache_size = 1")\n'
    'c.execute("BEGIN IMMEDIATE")\n'
    "for i in range(3000):\n"
    "    c.execute(\"INSERT INTO turns (source, session_key, call_key, source_turn_id, timestamp, model, "
    "input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, reasoning_tokens) "
    "VALUES ('claude', 'session:base', ?, NULL, '2040-01-01T00:00:01.000Z', 'demo-c', 1, 0, 0, 1, 0)\", "
    "(f\"k{{i}}\",))\n"
    "print('spilled', flush=True)\n"
    "time.sleep(60)\n"
)


class Command(baseline.Command):
    def run_report(self, *arguments):
        return self.run_cli("report", *arguments)

    def assert_refused(self, result, line):
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        self.assertEqual(result.stderr, line + "\n")

    def digest(self, path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def fill(self, db=None):
        """One baseline call stored, so a report has something to count."""
        self.put("base.jsonl", self.baseline_bytes())
        self.accepted(self.ingest(db=db), 1, 1)

    def hold_a_lock(self):
        """A connection that holds the database exclusive until the test ends it."""
        holder = sqlite3.connect(self.db)
        holder.execute("BEGIN EXCLUSIVE")
        self.addCleanup(lambda: (holder.rollback(), holder.close()))
        return holder


class TheCommand(Command):
    def test_the_command_is_there(self):
        result = self.run_cli("report", "--help")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn("--from", result.stdout)

    def test_a_report_is_one_json_line(self):
        self.fill()
        result = self.run_report("--db", str(self.db), "--from", FROM, "--to", TO)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout.count("\n"), 1)
        got = json.loads(result.stdout)
        self.assertEqual(got["version"], 1)
        self.assertEqual(got["from"], "2040-01-01T00:00:00.000Z")
        self.assertEqual(got["to"], "2040-01-08T00:00:00.000Z")
        self.assertEqual(sorted(got["vendors"]), ["claude", "codex"])

    def test_a_report_leaves_the_database_as_it_was(self):
        self.fill()
        before = self.digest(self.db)
        result = self.run_report("--db", str(self.db), "--from", FROM, "--to", TO)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.digest(self.db), before)

    def test_a_missing_database_is_refused_and_not_made(self):
        missing = self.work / "missing.db"
        result = self.run_report("--db", str(missing), "--from", FROM, "--to", TO)
        self.assert_refused(result, INVALID_DATABASE_LINE)
        self.assertFalse(missing.exists())

    def test_a_file_that_is_not_a_database_is_refused(self):
        junk = self.work / "junk.db"
        junk.write_bytes(b"not a database at all" * 8)
        before = self.digest(junk)
        result = self.run_report("--db", str(junk), "--from", FROM, "--to", TO)
        self.assert_refused(result, INVALID_DATABASE_LINE)
        self.assertEqual(self.digest(junk), before)

    def test_another_version_and_a_symlinked_database_are_refused(self):
        self.fill()
        link = self.work / "link.db"
        link.symlink_to(self.db)
        before = self.digest(self.db)
        self.assert_refused(
            self.run_report("--db", str(link), "--from", FROM, "--to", TO), INVALID_DATABASE_LINE
        )
        self.assertEqual(self.digest(self.db), before)
        self.change(self.db, "PRAGMA user_version = 2")
        before = self.digest(self.db)
        self.assert_refused(
            self.run_report("--db", str(self.db), "--from", FROM, "--to", TO), INVALID_DATABASE_LINE
        )
        self.assertEqual(self.digest(self.db), before)

    def test_a_database_of_the_wrong_shape_is_refused(self):
        wrong = self.work / "wrong.db"
        connection = sqlite3.connect(wrong)
        try:
            connection.execute(f"PRAGMA user_version = {admission.USER_VERSION:d}")
            connection.execute(f"PRAGMA application_id = {admission.APPLICATION_ID:d}")
            connection.execute("CREATE TABLE other (x INTEGER)")
            connection.commit()
        finally:
            connection.close()
        before = self.digest(wrong)
        result = self.run_report("--db", str(wrong), "--from", FROM, "--to", TO)
        self.assert_refused(result, INVALID_DATABASE_LINE)
        self.assertEqual(self.digest(wrong), before)

    def test_a_stored_value_of_the_wrong_shape_is_refused(self):
        statements = ("UPDATE turns SET input_tokens = -1",
                      "UPDATE turns SET output_tokens = 4.5",
                      "UPDATE turns SET session_key = 'bogus'",
                      "UPDATE turns SET timestamp = '2040-1-1T00:00:00.000Z'")
        for number, statement in enumerate(statements):
            with self.subTest(statement=statement):
                db = self.work / f"t{number}.db"
                self.fill(db=db)
                self.change(db, statement)
                before = self.digest(db)
                result = self.run_report("--db", str(db), "--from", FROM, "--to", TO)
                self.assert_refused(result, INVALID_DATABASE_LINE)
                self.assertEqual(self.digest(db), before)

    def test_a_refused_file_leaves_no_record(self):
        self.put("base.jsonl", self.baseline_bytes())
        self.put("broken.jsonl", b"not json\n")
        result = self.ingest()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(json.loads(result.stdout)["refused_files"], {"INVALID_LINE": 1})
        report_result = self.run_report("--db", str(self.db), "--from", FROM, "--to", TO)
        self.assertEqual(report_result.returncode, 0, report_result.stderr)
        got = json.loads(report_result.stdout)
        self.assertEqual(got["vendors"]["claude"]["totals"]["calls"], 1)
        self.assertEqual([top["session_key"] for top in got["vendors"]["claude"]["top_sessions"]], ["session:base"])


class TheUsage(Command):
    def test_each_usage_error_is_exit_two(self):
        self.fill()
        cases = (("--db", str(self.db), "--from", FROM, "--from", "1", "--to", TO),
                 ("--db", str(self.db), "--from", FROM),
                 ("--db", str(self.db), "--from", "abc", "--to", TO),
                 ("--db", str(self.db), "--from", "1.5", "--to", TO),
                 ("--db", str(self.db), "--from", TO, "--to", FROM),
                 ("--db", str(self.db), "--from", "5", "--to", "5"),
                 ("--db", str(self.db), "--from", "-1", "--to", TO),
                 ("--db", str(self.db), "--from", "0", "--to", "253402300800"),
                 ("--db", str(self.db), "--fr", FROM, "--to", TO),
                 ("--db", str(self.db), "--from", FROM, "--to", TO, "--extra", "1"))
        before = self.digest(self.db)
        for number, arguments in enumerate(cases):
            with self.subTest(number=number):
                result = self.run_report(*arguments)
                self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                self.assertNotIn("invalid choice", result.stderr, result.stderr)
                self.assertEqual(self.digest(self.db), before)


class TheLocks(Command):
    def test_a_held_lock_is_busy(self):
        self.fill()
        spec = importlib.util.find_spec("tally.core.report")
        self.assertIsNotNone(spec, "tally.core.report is missing")
        from tally.core import report
        from tally.shell import store
        self.assertTrue(hasattr(store, "connect_report"), "connect_report is missing")
        self.assertTrue(hasattr(store, "report_rows"), "report_rows is missing")
        self.assertEqual(store.LOCK_WAIT_SECONDS, 30)
        self.assertEqual(inspect.signature(store.connect_report).parameters["wait_seconds"].default, 30)
        self.hold_a_lock()
        connection = store.connect_report(str(self.db), wait_seconds=0)
        try:
            with self.assertRaises(sqlite3.OperationalError) as caught:
                store.report_rows(connection)
        finally:
            connection.close()
        self.assertEqual(caught.exception.sqlite_errorname, "SQLITE_BUSY")
        self.assertEqual(report.refusal_word(caught.exception.sqlite_errorname), "BUSY")
        self.assertEqual(report.refusal_line("BUSY"), BUSY_LINE)

    def test_a_stopped_writer_is_unfinished_write(self):
        self.fill()
        db = str(self.db)
        journal = db + "-journal"
        committed = self.digest(self.db)
        env = environment.git_environment(os.environ, os.devnull)
        proc = subprocess.Popen(
            [sys.executable, "-B", "-c", WRITER.format(db=db)], env=env, stdout=subprocess.PIPE, text=True
        )
        try:
            self.assertEqual(proc.stdout.readline(), "spilled\n")
        finally:
            proc.send_signal(signal.SIGKILL)
            proc.wait(timeout=30)
            proc.stdout.close()
        before = (self.digest(self.db), self.digest(Path(journal)))
        self.assertNotEqual(before[0], committed, "the writer never wrote into the database file")
        result = self.run_report("--db", db, "--from", FROM, "--to", TO)
        self.assert_refused(result, UNFINISHED_WRITE_LINE)
        self.assertEqual((self.digest(self.db), self.digest(Path(journal))), before)
        again = self.ingest()
        self.assertEqual(again.returncode, 0, again.stderr)
        answered = self.run_report("--db", db, "--from", FROM, "--to", TO)
        self.assertEqual((answered.returncode, answered.stderr), (0, ""))
        self.assertEqual(json.loads(answered.stdout)["vendors"]["claude"]["totals"]["calls"], 1)


class TheFixtures(Command):
    def test_the_two_fixtures_give_their_exact_figures(self):
        self.accepted(self.ingest(root=FIXTURES / "claude-child"), 3, 3)
        self.accepted(self.ingest(root=FIXTURES / "codex-context", source="codex"), 1, 1)
        result = self.run_report("--db", str(self.db), "--from", FROM, "--to", TO)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout), EXPECTED)