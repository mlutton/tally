"""The refusal facts: the stored turn map's one reader, and a quota request that could not be read.

The cases of the refusal ticket: AC41 to AC43. The core decisions are tested by value; the two
refusals are tested through the command, run as a caller runs it. A new name is asserted present
before use, so each new case is red on the base commit by assertion; a test whose name says it pins
behaviour passes on the base commit too, and holds the behaviour it names.
"""

import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tally.core import environment, quota_request, records
from tests.by_value import test_tally_baseline as baseline

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "data" / "tally" / "codex-grew-file"
FILE = "2040/01/01/rollout-demo-join.jsonl"
IO_ERROR_LINE = "quota refused: IO_ERROR: no quota was answered; the request could not be read from standard input."


class StoredMapValues(unittest.TestCase):
    """AC41: read_context_map by value, type compared."""

    def map_of(self, stored):
        self.assertTrue(hasattr(records, "read_context_map"), "read_context_map is missing")
        return records.read_context_map(stored)

    def test_an_empty_map_gives_no_context(self):
        self.assertEqual(self.map_of("{}"), ())
        self.assertIsInstance(self.map_of("{}"), tuple)

    def test_two_entries_give_their_contexts_in_the_text_order(self):
        found = self.map_of('{"t2":"demo-b","t1":"demo-a"}')
        self.assertEqual(
            found,
            (records.CodexContext("t2", "demo-b"), records.CodexContext("t1", "demo-a")),
        )
        self.assertIsInstance(found, tuple)

    def test_a_wide_turn_id_and_a_model_at_256_bytes(self):
        found = self.map_of(json.dumps({"€€€": "m" * 256}))
        self.assertEqual(found, (records.CodexContext("€€€", "m" * 256),))
        self.assertIsInstance(found, tuple)

    def test_every_other_text_is_invalid_database(self):
        cases = {
            "text that is not JSON": "not json",
            "empty text": "",
            "a list": "[]",
            "a JSON string": '"demo"',
            "a number as model": '{"t1":5}',
            "null as model": '{"t1":null}',
            "an object as model": '{"t1":{}}',
            "a blank model": '{"t1":""}',
            "a mixed model": '{"t1":"<mixed>"}',
            "a blank turn id": '{"":"demo"}',
            "a control character in a turn id": '{"t\\u0001x":"demo"}',
            "a 257-byte turn id": '{"' + "t" * 257 + '":"demo"}',
            "a lone surrogate escape": '{"\\ud800":"demo"}',
            "a raw lone surrogate in text": '{"\ud800":"demo"}',
            "a repeated key": '{"t1":"demo-a","t1":"demo-b"}',
            "a hundred thousand opens": "[" * 100000,
        }
        for name, stored in cases.items():
            with self.subTest(name):
                found = self.map_of(stored)
                self.assertEqual(found, records.Error("INVALID_DATABASE"))
                self.assertIsInstance(found, records.Error)

    def test_a_value_that_is_not_text_is_invalid_database(self):
        cases = {
            "a list": [],
            "a raw lone surrogate in a str": {"\ud800": "demo"},
            "a str holding a raw lone surrogate": "\ud800",
            "a bytes value": b"{}",
            "None": None,
        }
        for name, stored in cases.items():
            with self.subTest(name):
                found = self.map_of(stored)
                self.assertEqual(found, records.Error("INVALID_DATABASE"))
                self.assertIsInstance(found, records.Error)


class StoredMapCommand(baseline.Command):
    """AC42: a stored turn map that cannot be read refuses the run over a stored file that has grown."""

    def case(self):
        """A fresh codex root holding snapshot A of the fixture, and a database beside it."""
        folder = Path(tempfile.mkdtemp(dir=self.work))
        root = folder / "root"
        target = root / "2040" / "01" / "01" / "rollout-demo-join.jsonl"
        target.parent.mkdir(parents=True)
        shutil.copyfile(FIXTURE / "snapshot-a" / FILE, target)
        return root, folder / "tally.db", target

    def damage(self, db, text):
        """Set the session's stored turn map to `text`, as a damaged database would hold it."""
        connection = sqlite3.connect(db)
        try:
            connection.execute("UPDATE sessions SET context_json = ?", (text,))
            connection.commit()
        finally:
            connection.close()

    def test_a_damaged_map_refuses_the_run_over_a_grown_file(self):
        for name, text in (("not JSON", "x"), ("a list", "[]"), ("a number as model", '{"t1":5}')):
            with self.subTest(name):
                root, db, target = self.case()
                self.accepted(self.ingest(root=root, db=db, source="codex"), 1, 1)
                self.damage(db, text)
                # Snapshot B is the append: the same path, the same inode, one line more.
                target.write_bytes((FIXTURE / "snapshot-b" / FILE).read_bytes())
                before = self.everything(db)
                result = self.ingest(root=root, db=db, source="codex")
                self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
                self.assertEqual(result.stderr, records.refusal_line("INVALID_DATABASE", 1) + "\n")
                self.assertEqual(self.everything(db), before)

    def test_a_damaged_map_with_nothing_appended_still_exits_0_pins_behaviour(self):
        """Pins unchanged behaviour: the map is read when a stored file has grown, and not otherwise."""
        root, db, _ = self.case()
        self.accepted(self.ingest(root=root, db=db, source="codex"), 1, 1)
        self.damage(db, "x")
        before = self.everything(db)
        result = self.ingest(root=root, db=db, source="codex")
        self.accepted(result, 1, 0)
        self.assertEqual(self.everything(db), before)


class ReplyWithoutARequest(unittest.TestCase):
    """AC43: a request that could not be read is IO_ERROR, before every other check."""

    def test_reply_with_no_request_is_io_error(self):
        self.assertIn("IO_ERROR", quota_request.REFUSAL_SENTENCES)
        self.assertEqual(quota_request.reply(None, 1.0), records.Error("IO_ERROR"))
        self.assertIsInstance(quota_request.reply(None, 1.0), records.Error)
        self.assertEqual(quota_request.refusal_line("IO_ERROR"), IO_ERROR_LINE)


class UnreadableRequest(unittest.TestCase):
    """AC43: the three ways standard input cannot be read, each through the command."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def environment(self):
        env = environment.git_environment(os.environ, os.devnull)
        env["PYTHONPATH"] = str(ROOT)
        return env

    def run_quota(self, stdin):
        return subprocess.run(
            [sys.executable, "-B", "-m", "tally.shell.cli", "quota", "--now", "1"],
            stdin=stdin,
            capture_output=True,
            env=self.environment(),
            cwd=self.work,
            timeout=60,
        )

    def assert_io_error(self, result):
        self.assertEqual((result.returncode, result.stdout), (1, b""), result.stderr)
        self.assertEqual(result.stderr, IO_ERROR_LINE.encode() + b"\n")

    def test_closed_standard_input(self):
        # A shell closes standard input before the run, as `<&-` does at a prompt.
        result = subprocess.run(
            ["sh", "-c", f"exec {shlex.quote(sys.executable)} -B -m tally.shell.cli quota --now 1 <&-"],
            capture_output=True,
            env=self.environment(),
            cwd=self.work,
            timeout=60,
        )
        self.assert_io_error(result)

    def test_standard_input_opened_write_only(self):
        path = self.work / "write-only"
        path.write_bytes(b"")
        descriptor = os.open(path, os.O_WRONLY)
        try:
            self.assert_io_error(self.run_quota(descriptor))
        finally:
            os.close(descriptor)

    def test_a_non_blocking_pipe_with_nothing_written(self):
        read_descriptor, write_descriptor = os.pipe()
        os.set_blocking(read_descriptor, False)
        try:
            self.assert_io_error(self.run_quota(read_descriptor))
        finally:
            os.close(read_descriptor)
            os.close(write_descriptor)

    def test_empty_standard_input_is_invalid_request_pins_behaviour(self):
        """Pins unchanged behaviour: an empty request is read, and refused as INVALID_REQUEST."""
        with open(os.devnull, "rb") as handle:
            result = self.run_quota(handle.fileno())
        self.assertEqual((result.returncode, result.stdout), (1, b""), result.stderr)
        self.assertEqual(result.stderr, quota_request.refusal_line("INVALID_REQUEST").encode() + b"\n")


if __name__ == "__main__":
    unittest.main()