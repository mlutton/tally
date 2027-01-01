"""The command, run as a user runs it: behaviour that lasts. Other test modules reuse `Command` from here.

A command test first sees a plain input accepted, so that without the command it fails by assertion.
"""

import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from tally.core import environment

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "tests" / "data" / "tally" / "baseline-single" / "project" / "base.jsonl"
LINE_LIMIT = 8388608
MAX = 9223372036854775807


def record(session, message_id="m1", **changes):
    """A plain assistant record carrying usage; a change replaces a top-level key."""
    usage = {
        "input_tokens": 4,
        "cache_read_input_tokens": 2,
        "cache_creation_input_tokens": 1,
        "output_tokens": 3,
        "output_tokens_details": {"thinking_tokens": 1},
    }
    made = {
        "type": "assistant",
        "sessionId": session,
        "timestamp": "2040-01-01T00:00:01.000Z",
        "message": {"id": message_id, "model": "demo-c", "usage": usage},
    }
    made.update(changes)
    return made


def with_usage(session, message_id="m1", **usage):
    made = record(session, message_id)
    made["message"]["usage"].update(usage)
    return made


def line(value):
    return json.dumps(value, separators=(",", ":")).encode() + b"\n"


def padded(session, length):
    """One call line of exactly `length` bytes, newline included."""
    empty = line(record(session, pad=""))
    return line(record(session, pad="x" * (length - len(empty))))


def stamp():
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Command(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.root = self.work / "root"
        (self.root / "project").mkdir(parents=True)
        self.db = self.work / "tally.db"

    def put(self, name, data, root=None, project="project"):
        path = (root or self.root) / project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def baseline_bytes(self):
        self.assertTrue(BASELINE.is_file(), f"{BASELINE.name} is missing")
        return BASELINE.read_bytes()

    def run_cli(self, *arguments):
        env = environment.git_environment(os.environ, os.devnull)
        env["PYTHONPATH"] = str(ROOT)
        return subprocess.run(
            [sys.executable, "-B", "-m", "tally.shell.cli", *arguments],
            capture_output=True,
            text=True,
            cwd=self.work,
            env=env,
            timeout=60,
        )

    def ingest(self, root=None, db=None, source="claude"):
        return self.run_cli("ingest", "--source", source, "--root", str(root or self.root), "--db", str(db or self.db))

    def accepted(self, result, files, inserted):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(result.stdout.count("\n"), 1)
        self.assertEqual(json.loads(result.stdout), {"files": files, "inserted_turns": inserted, "pending_files": 0})

    def refused(self, result, word, ordinal):
        """One refusal line. One that stops the run exits 1 with no success line; a file's own exits 3."""
        if ordinal == 0 or word == "INVALID_DATABASE":
            self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        else:
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertEqual(result.stdout.count("\n"), 1)
            self.assertEqual(json.loads(result.stdout)["refused_files"], {word: 1})
        self.assertEqual(result.stderr.count("\n"), 1, result.stderr)
        start = f"ingest refused: {word} file={ordinal}: "
        self.assertTrue(result.stderr.startswith(start), result.stderr)

    def plain(self):
        """A plain input is accepted, in folders of its own."""
        folder = Path(tempfile.mkdtemp(dir=self.work))
        self.put("base.jsonl", self.baseline_bytes(), root=folder / "root")
        self.accepted(self.ingest(root=folder / "root", db=folder / "tally.db"), 1, 1)
        return folder

    def query(self, sql, db=None):
        connection = sqlite3.connect(db or self.db)
        try:
            return connection.execute(sql).fetchall()
        finally:
            connection.close()

    def change(self, db, *statements):
        connection = sqlite3.connect(db)
        try:
            for statement in statements:
                connection.execute(statement)
            connection.commit()
        finally:
            connection.close()

    def everything(self, db=None):
        return (
            self.query("SELECT * FROM sessions ORDER BY session_key", db),
            self.query("SELECT * FROM turns ORDER BY session_key, call_key", db),
        )


class Baseline(Command):
    def setUp(self):
        super().setUp()
        self.source_file = self.put("base.jsonl", self.baseline_bytes())

    def test_the_fixture_is_the_specified_bytes(self):
        """Pins the fixture, which is new with these tests."""
        self.assertEqual(
            hashlib.sha256(self.baseline_bytes()).hexdigest(),
            "231e39241af15fb31d912c101f09db7f318be616a57a42fb9715942ea75dd16c",
        )

    def test_one_call_is_stored_with_its_session(self):
        before = stamp()
        result = self.ingest()
        after = stamp()
        self.accepted(result, 1, 1)
        self.assertEqual(
            self.query("SELECT * FROM turns"),
            [("claude", "session:base", "m1", None, "2040-01-01T00:00:01.000Z", "demo-c", 4, 2, 1, 3, 1)],
        )
        (session,) = self.query(
            "SELECT source, session_key, parent_session_key, model, started_at, ended_at, call_count, "
            "input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, reasoning_tokens, "
            "next_offset, observed_size, context_json FROM sessions"
        )
        at = "2040-01-01T00:00:01.000Z"
        self.assertEqual(session, ("claude", "session:base", None, "demo-c", at, at, 1, 4, 2, 1, 3, 1, 269, 269, "{}"))
        facts = self.source_file.stat()
        digest = hashlib.sha256(BASELINE.read_bytes()).hexdigest()
        path_key = hashlib.sha256(b"claude\0" + os.fsencode(os.path.realpath(self.source_file))).hexdigest()
        self.assertEqual(
            self.query("SELECT file_key, device, inode, head_sha256, tail_sha256, observed_mtime_ns FROM sessions"),
            [(path_key, facts.st_dev, facts.st_ino, digest, digest, facts.st_mtime_ns)],
        )
        ((ingested_at,),) = self.query("SELECT ingested_at FROM sessions")
        self.assertRegex(ingested_at, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
        self.assertTrue(before <= ingested_at <= after, (before, ingested_at, after))

    def test_the_database_has_the_two_tables_and_its_header_values(self):
        self.accepted(self.ingest(), 1, 1)
        text, number = ("TEXT", 1), ("INTEGER", 1)
        optional = ("TEXT", 0)
        tokens = [
            (name, *number)
            for name in (
                "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "reasoning_tokens"
            )
        ]
        sessions = [
            ("source", *text), ("session_key", *text), ("parent_session_key", *optional), ("model", *optional),
            ("started_at", *optional), ("ended_at", *optional), ("call_count", *number), *tokens,
            ("file_key", *text), ("device", *number), ("inode", *number), ("next_offset", *number),
            ("head_sha256", *text), ("tail_sha256", *text), ("observed_size", *number),
            ("observed_mtime_ns", *number), ("context_json", *text), ("ingested_at", *text),
        ]
        turns = [
            ("source", *text), ("session_key", *text), ("call_key", *text), ("source_turn_id", *optional),
            ("timestamp", *text), ("model", *optional), *tokens,
        ]
        self.assertEqual(
            self.query("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"), [("sessions",), ("turns",)]
        )
        for table, columns in (("sessions", sessions), ("turns", turns)):
            with self.subTest(table):
                found = [(row[1], row[2], row[3]) for row in self.query(f"PRAGMA table_info({table})")]
                self.assertEqual(found, columns)
        self.assertEqual(self.query("PRAGMA application_id"), [(0x54414C59,)])
        self.assertEqual(self.query("PRAGMA user_version"), [(1,)])

    def test_a_second_unchanged_run_stores_nothing(self):
        self.accepted(self.ingest(), 1, 1)
        rows = self.everything()
        self.accepted(self.ingest(), 1, 0)
        self.assertEqual(self.everything(), rows)

    def test_the_source_file_is_left_as_it_was(self):
        before = (self.source_file.read_bytes(), self.source_file.stat().st_mtime_ns)
        self.accepted(self.ingest(), 1, 1)
        self.assertEqual((self.source_file.read_bytes(), self.source_file.stat().st_mtime_ns), before)

    def test_a_relative_database_path_works(self):
        self.accepted(self.ingest(db="relative.db"), 1, 1)
        self.assertEqual(self.query("SELECT call_count FROM sessions", self.work / "relative.db"), [(1,)])


class Files(Command):
    def test_trailing_ignored_lines_are_read_once(self):
        data = line(record("tail")) + line({"type": "summary"}) + line({"type": "summary"})
        self.put("tail.jsonl", data)
        self.accepted(self.ingest(), 1, 1)
        self.assertEqual(self.query("SELECT next_offset FROM sessions"), [(len(data),)])
        rows = self.everything()
        self.accepted(self.ingest(), 1, 0)
        self.assertEqual(self.everything(), rows)

    def test_a_session_with_no_call_gets_a_row_and_a_file_with_no_session_none(self):
        self.put("quiet.jsonl", line({"type": "user", "sessionId": "quiet"}))
        self.put("nobody.jsonl", line({"type": "summary"}))
        self.put("empty.jsonl", b"")
        self.accepted(self.ingest(), 3, 0)
        self.assertEqual(
            self.query(
                "SELECT session_key, model, started_at, ended_at, call_count, input_tokens, output_tokens FROM sessions"
            ),
            [("session:quiet", None, None, None, 0, 0, 0)],
        )

    def test_calls_of_one_file_are_summed_and_a_second_model_is_mixed(self):
        second = record("two", "m2", timestamp="2040-01-01T00:00:05.000Z")
        second["message"]["model"] = "demo-d"
        self.put("two.jsonl", line(record("two")) + line(second))
        self.accepted(self.ingest(), 1, 2)
        self.assertEqual(
            self.query(
                "SELECT model, started_at, ended_at, call_count, input_tokens, cache_read_tokens, "
                "cache_write_tokens, output_tokens, reasoning_tokens FROM sessions"
            ),
            [("<mixed>", "2040-01-01T00:00:01.000Z", "2040-01-01T00:00:05.000Z", 2, 8, 4, 2, 6, 2)],
        )

    def test_files_in_several_projects_are_all_read_and_other_things_are_not(self):
        self.put("a.jsonl", line(record("a")), project="one")
        target = self.put("b.jsonl", line(record("b")), project="two")
        self.put("notes.txt", b"not a source file")
        self.put("c.jsonl", b"not read\n", project="..hidden/deeper")
        (self.root / "loose.jsonl").write_bytes(b"not read\n")
        (self.root / "project" / "folder.jsonl").mkdir()
        os.mkfifo(self.root / "project" / "pipe.jsonl")
        (self.root / "project" / "b.jsonl").symlink_to(target)
        (self.root / "linked").symlink_to(self.root / "one", target_is_directory=True)
        self.accepted(self.ingest(), 2, 2)
        self.assertEqual(
            self.query("SELECT session_key FROM sessions ORDER BY session_key"), [("session:a",), ("session:b",)]
        )

    def test_a_line_of_exactly_the_limit_is_accepted(self):
        data = padded("big", LINE_LIMIT)
        self.assertEqual(len(data), LINE_LIMIT)
        path = self.put("big.jsonl", data)
        self.addCleanup(path.unlink)
        self.accepted(self.ingest(), 1, 1)


class Refusals(Command):
    def one_bad_file(self, data, word, name="bad.jsonl"):
        self.plain()
        path = self.put(name, data)
        self.refused(self.ingest(), word, 1)
        self.assertEqual(self.everything(), ([], []))
        return path

    def each(self, word, rows):
        self.plain()
        for name, data in rows:
            with self.subTest(name):
                folder = Path(tempfile.mkdtemp(dir=self.work))
                self.put("bad.jsonl", data, root=folder / "root")
                self.refused(self.ingest(root=folder / "root", db=folder / "tally.db"), word, 1)
                self.assertEqual(self.everything(folder / "tally.db"), ([], []))

    def test_each_line_that_is_not_one_json_object(self):
        self.each(
            "INVALID_LINE",
            (
                ("not UTF-8", b'{"a":"\xff"}\n'),
                ("not JSON", b"{\n"),
                ("duplicate key", b'{"a":1,"a":2}\n'),
                ("nonstandard constant", b'{"a":NaN}\n'),
                ("not an object", b"[]\n"),
                ("nested too deep", b"[" * 100000 + b"]" * 100000 + b"\n"),
                ("a number Python will not read", b'{"a":' + b"1" * 10000 + b"}\n"),
            ),
        )

    def test_a_call_without_a_usable_id_model_or_time(self):
        no_id = record("bad")
        del no_id["message"]["id"]
        no_model = record("bad")
        no_model["message"]["model"] = " "
        self.each(
            "INVALID_LINE",
            (("id", line(no_id)), ("model", line(no_model)), ("time", line(record("bad", timestamp="2040-01-01")))),
        )

    def test_each_wrong_identity(self):
        no_session = record("bad")
        del no_session["sessionId"]
        self.each(
            "INVALID_IDENTITY",
            (
                ("blank sessionId", line(record(" "))),
                ("no sessionId on a call", line(no_session)),
                ("a call unlike the file name", line(record("other"))),
                ("a record unlike the file name", line({"type": "user", "sessionId": "other"})),
                ("agentId not a string", line(record("bad", agentId=1))),
                ("isSidechain not a boolean", line(record("bad", isSidechain="no"))),
                ("agentId in a main file", line(record("bad", agentId="a1"))),
                ("sidechain in a main file", line(record("bad", isSidechain=True))),
            ),
        )

    def test_each_wrong_usage(self):
        missing = record("bad")
        del missing["message"]["usage"]["output_tokens"]
        not_object = record("bad")
        not_object["message"]["usage"] = 3
        self.each(
            "INVALID_USAGE",
            (
                ("not an object", line(not_object)),
                ("a count missing", line(missing)),
                ("negative", line(with_usage("bad", input_tokens=-1))),
                ("a fraction", line(with_usage("bad", input_tokens=1.5))),
                ("a boolean", line(with_usage("bad", input_tokens=True))),
                ("too large", line(with_usage("bad", input_tokens=MAX + 1))),
                ("details not an object", line(with_usage("bad", output_tokens_details=1))),
                ("reasoning above output", line(with_usage("bad", output_tokens_details={"thinking_tokens": 4}))),
                ("a sum too large", line(with_usage("bad", "m1", input_tokens=MAX)) + line(record("bad", "m2"))),
            ),
        )

    def test_a_repeated_message_id_with_other_counts(self):
        self.one_bad_file(line(record("bad")) + line(with_usage("bad", input_tokens=9)), "CONFLICT")

    def test_a_second_file_claiming_a_stored_session(self):
        self.plain()
        self.put("same.jsonl", line(record("same")), project="a")
        self.put("same.jsonl", line(record("same", "m2")), project="b")
        self.refused(self.ingest(), "INVALID_IDENTITY", 2)
        self.assertEqual(self.query("SELECT call_key FROM turns"), [("m1",)])

    def test_a_refused_file_stores_nothing_and_earlier_files_stay(self):
        self.plain()
        self.put("a.jsonl", line(record("a")))
        self.put("b.jsonl", line(record("b")) + b'{"private-text":\n')
        self.put("c.jsonl", line(record("c")))
        result = self.ingest()
        self.refused(result, "INVALID_LINE", 2)
        for text in (str(self.work), "b.jsonl", "private-text", "demo-c"):
            self.assertNotIn(text, result.stderr)
        self.assertEqual(self.query("SELECT session_key FROM sessions"), [("session:a",), ("session:c",)])
        self.assertEqual(self.query("SELECT session_key FROM turns"), [("session:a",), ("session:c",)])

    def test_a_line_over_the_limit(self):
        for name, data in (
            ("with a newline", padded("big", LINE_LIMIT + 1)),
            ("without one", b"x" * (LINE_LIMIT + 1)),
        ):
            with self.subTest(name):
                self.assertEqual(len(data), LINE_LIMIT + 1)
                path = self.put("big.jsonl", data)
                self.addCleanup(path.unlink, missing_ok=True)
                self.plain()
                self.refused(self.ingest(), "LIMIT", 1)
                self.assertEqual(self.everything(), ([], []))

    def changed(self, change):
        data = line(record("grow"))
        path = self.put("grow.jsonl", data)
        self.accepted(self.ingest(), 1, 1)
        rows = self.everything()
        change(path, data)
        self.refused(self.ingest(), "CHANGED_FILE", 1)
        self.assertEqual(self.everything(), rows)

    def test_a_stored_file_rewritten_at_the_same_size(self):
        def rewrite(path, data):
            path.write_bytes(data.replace(b'"m1"', b'"m9"'))

        self.changed(rewrite)

    def test_a_stored_file_truncated(self):
        self.changed(lambda path, data: path.write_bytes(b""))

    def test_a_stored_file_replaced_by_another_inode(self):
        def replace(path, data):
            other = path.with_name("grow.new")
            other.write_bytes(data)
            shutil.copystat(path, other)
            os.replace(other, path)

        self.changed(replace)

    def test_each_root_that_is_not_a_real_folder(self):
        folder = self.plain()
        linked = self.work / "linked"
        linked.symlink_to(folder / "root", target_is_directory=True)
        for name, root in (
            ("missing", str(self.work / "nowhere")),
            ("a file", str(folder / "root" / "project" / "base.jsonl")),
            ("a link", str(linked)),
            ("a link with a slash", f"{linked}/"),
            ("empty", ""),
        ):
            with self.subTest(name):
                result = self.run_cli("ingest", "--source", "claude", "--root", root, "--db", str(self.db))
                self.refused(result, "INVALID_SOURCE", 0)
                self.assertFalse(self.db.exists())

    def test_a_folder_that_cannot_be_listed_stops_before_any_file(self):
        self.plain()
        self.put("a.jsonl", line(record("a")), project="a")
        closed = self.root / "z"
        closed.mkdir()
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        self.refused(self.ingest(), "IO_ERROR", 0)
        self.assertFalse(self.db.exists())

    def test_a_file_that_cannot_be_read(self):
        self.plain()
        self.put("a.jsonl", line(record("a")))
        closed = self.put("b.jsonl", line(record("b")))
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o600)
        self.refused(self.ingest(), "IO_ERROR", 2)
        self.assertEqual(self.query("SELECT session_key FROM sessions"), [("session:a",)])


class Databases(Command):
    def setUp(self):
        super().setUp()
        self.put("base.jsonl", self.baseline_bytes())

    def refused_and_unchanged(self, db):
        before = Path(db).read_bytes()
        self.refused(self.ingest(db=db), "INVALID_DATABASE", 0)
        self.assertEqual(Path(db).read_bytes(), before)

    def stored(self, name="made.db"):
        """A tally database the command made."""
        db = self.work / name
        self.accepted(self.ingest(db=db), 1, 1)
        return db

    def test_a_file_that_is_not_a_database_or_is_empty(self):
        self.stored()
        for name, data in (("foreign", b"some other file\n" * 20), ("empty", b"")):
            with self.subTest(name):
                self.db.write_bytes(data)
                self.refused_and_unchanged(self.db)

    def test_another_programs_database(self):
        self.stored()
        self.change(self.db, "CREATE TABLE theirs (x)")
        self.refused_and_unchanged(self.db)

    def test_another_user_version_or_application_id(self):
        for pragma in ("user_version = 2", "application_id = 7"):
            with self.subTest(pragma):
                db = self.stored(f"{pragma.split()[0]}.db")
                self.change(db, f"PRAGMA {pragma}")
                self.refused_and_unchanged(db)

    def test_another_schema(self):
        for name, statement in (
            ("an added table", "CREATE TABLE extra (x)"),
            ("an added column", "ALTER TABLE turns ADD COLUMN extra TEXT"),
            ("a missing table", "DROP TABLE turns"),
        ):
            with self.subTest(name):
                db = self.stored(f"{name.replace(' ', '-')}.db")
                self.change(db, statement)
                self.refused_and_unchanged(db)

    def test_a_link_to_a_database(self):
        target = self.stored()
        self.db.symlink_to(target)
        self.refused_and_unchanged(self.db)

    def test_a_link_to_nothing(self):
        self.stored()
        self.db.symlink_to(self.work / "nowhere.db")
        self.refused(self.ingest(), "INVALID_DATABASE", 0)
        self.assertFalse((self.work / "nowhere.db").exists())

    def test_a_database_under_the_source_root(self):
        self.stored()
        inside = self.work / "inside"
        inside.symlink_to(self.root / "project", target_is_directory=True)
        for name, db in (
            ("directly", self.root / "tally.db"),
            ("below", self.root / "project" / "tally.db"),
            ("through a linked folder", inside / "tally.db"),
        ):
            with self.subTest(name):
                self.refused(self.ingest(db=db), "INVALID_DATABASE", 0)
                self.assertFalse(Path(db).exists())

    def test_a_folder_beside_the_root_whose_name_starts_the_same_is_outside(self):
        (self.work / "root-data").mkdir()
        self.accepted(self.ingest(db=self.work / "root-data" / "tally.db"), 1, 1)

    def test_a_path_that_cannot_hold_a_database(self):
        self.stored()
        for name, db in (
            ("no such folder", str(self.work / "nowhere" / "tally.db")),
            ("below a file", str(self.work / "made.db" / "tally.db")),
            ("a folder", str(self.work)),
            ("a trailing slash", f"{self.db}/"),
            ("a trailing dot", f"{self.work / 'made.db'}/."),
            ("empty", ""),
        ):
            with self.subTest(name):
                result = self.run_cli("ingest", "--source", "claude", "--root", str(self.root), "--db", db)
                self.refused(result, "INVALID_DATABASE", 0)
                self.assertFalse(self.db.exists())

    def theirs(self, name="other.db"):
        """Another program's database."""
        db = self.work / name
        self.change(db, "CREATE TABLE theirs (x)")
        return db

    def test_a_missing_folder_before_two_dots_reaches_no_other_file(self):
        self.stored()
        other = self.theirs()
        (self.work / "link.db").symlink_to(other)
        (self.work / "plain.db").write_bytes(b"some other file\n" * 20)
        before = {path: path.read_bytes() for path in (other, self.work / "plain.db")}
        for name, db in (
            ("another program's", f"{self.work}/nowhere/../other.db"),
            ("a link", f"{self.work}/nowhere/../link.db"),
            ("not a database", f"{self.work}/nowhere/../plain.db"),
            ("a new name", f"{self.work}/nowhere/../tally.db"),
            ("a new name after a file", f"{self.work}/made.db/../tally.db"),
            ("a file before the dots", f"{self.work}/made.db/../other.db"),
            ("relative", "nowhere/../other.db"),
        ):
            with self.subTest(name):
                result = self.run_cli("ingest", "--source", "claude", "--root", str(self.root), "--db", db)
                self.refused(result, "INVALID_DATABASE", 0)
                self.assertEqual({path: path.read_bytes() for path in before}, before)
                self.assertFalse(self.db.exists())

    def test_two_dots_after_a_linked_folder_name_the_file_the_system_names(self):
        """Pins behaviour the one database path kept: the system's own reading of the dots."""
        (self.work / "far" / "deep").mkdir(parents=True)
        (self.work / "near").symlink_to(self.work / "far" / "deep", target_is_directory=True)
        other = self.theirs("tally.db")
        before = other.read_bytes()
        self.accepted(self.ingest(db=f"{self.work}/near/../tally.db"), 1, 1)
        self.assertEqual(self.query("SELECT call_count FROM sessions", self.work / "far" / "tally.db"), [(1,)])
        self.assertEqual(other.read_bytes(), before)

    def test_a_name_with_characters_a_uri_would_read_is_that_file(self):
        """Pins behaviour the one database path kept: no character of a name is read as part of a URI."""
        for name in ("a?mode=ro.db", "b#c.db", "d%20e.db", "f g.db", ":memory:"):
            with self.subTest(name):
                self.accepted(self.ingest(db=f"./{name}"), 1, 1)
                self.assertTrue((self.work / name).is_file())
                self.accepted(self.ingest(db=name), 1, 0)

    def test_a_version_that_only_the_log_holds_is_refused_and_the_file_left(self):
        db = self.stored()
        writer = (
            "import os, signal, sqlite3, sys\n"
            "c = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
            "c.execute('PRAGMA journal_mode = WAL')\n"
            "c.execute('PRAGMA wal_autocheckpoint = 0')\n"
            "c.execute('PRAGMA user_version = 2')\n"
            "os.kill(os.getpid(), signal.SIGKILL)\n"
        )
        done = subprocess.run(
            [sys.executable, "-c", writer, str(db)],
            env=environment.git_environment(os.environ, os.devnull),
            timeout=60,
        )
        self.assertEqual(done.returncode, -signal.SIGKILL)
        log = db.with_name(db.name + "-wal")
        self.assertEqual(db.read_bytes()[60:64], (1).to_bytes(4, "big"))  # the file alone looks current
        before = (db.read_bytes(), log.read_bytes())
        self.put("new.jsonl", line(record("new")))
        self.refused(self.ingest(db=db), "INVALID_DATABASE", 0)
        self.assertEqual((db.read_bytes(), log.read_bytes()), before)

    def test_a_database_left_with_a_journal_by_a_killed_writer_is_recovered(self):
        db = self.stored()
        writer = (
            "import sqlite3, sys, time\n"
            "c = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
            "c.execute('PRAGMA cache_size = 1')\n"
            "c.execute('BEGIN IMMEDIATE')\n"
            "for n in range(2000):\n"
            "    c.execute('INSERT INTO turns VALUES (?,?,?,?,?,?,0,0,0,0,0)',"
            " ('claude', 'session:base', 'x%d' % n, None, 't' * 100, None))\n"
            "print('written', flush=True)\n"
            "time.sleep(60)\n"
        )
        child = subprocess.Popen(
            [sys.executable, "-c", writer, str(db)],
            stdout=subprocess.PIPE,
            text=True,
            env=environment.git_environment(os.environ, os.devnull),
        )
        try:
            self.assertEqual(child.stdout.readline(), "written\n")
        finally:
            child.kill()
            child.wait()
            child.stdout.close()
        journal = db.with_name(db.name + "-journal")
        self.assertTrue(journal.exists())
        self.accepted(self.ingest(db=db), 1, 0)
        self.assertFalse(journal.exists())
        self.assertEqual(self.query("SELECT call_key FROM turns", db), [("m1",)])


class Usage(Command):
    def test_each_usage_fault(self):
        self.put("base.jsonl", self.baseline_bytes())
        self.accepted(self.ingest(), 1, 1)
        source, root, db = ("--source", "claude"), ("--root", str(self.root)), ("--db", str(self.work / "other.db"))
        for name, arguments in (
            ("a flag missing", ("ingest", *source, *root)),
            ("a flag repeated", ("ingest", *source, *root, *root, *db)),
            ("a flag abbreviated", ("ingest", "--sou", "claude", *root, *db)),
            ("an unknown source", ("ingest", "--source", "other", *root, *db)),
            ("an unknown flag", ("ingest", *source, *root, *db, "--now", "2040")),
            ("no command", ()),
            ("an abbreviation before the command", ("--he",)),  # pins a parser setting, unchanged
        ):
            with self.subTest(name):
                result = self.run_cli(*arguments)
                self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                self.assertIn("usage:", result.stderr)
                self.assertFalse((self.work / "other.db").exists())


if __name__ == "__main__":
    unittest.main()
