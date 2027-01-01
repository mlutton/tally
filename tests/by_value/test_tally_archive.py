"""Archived Codex sessions: a reverted thread and the archive folder, by value and through the command.

A test of unchanged behaviour says "pins" in its name.
"""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tally.core import admission, identity, records, report
from tally.shell import ingest, store
from tests.by_value import test_tally_baseline as baseline
from tests.by_value.test_tally_keep_going import ID_A, ID_B, Keep, rollout

try:
    from compression import zstd
except ImportError:
    zstd = None

DEMO = baseline.ROOT / "tests" / "data" / "demo" / "codex-archive"
ORIGINAL = f"rollout-2040-01-01T00-00-00-{ID_A}.jsonl"
REVERTED = f"rollout-2040-01-02T00-00-00-{ID_A}_{ID_B}.jsonl"
EARLIER_REVERTED = f"rollout-2039-12-31T00-00-00-{ID_A}_{ID_B}.jsonl"
ID_C = "33333333-3333-3333-3333-333333333333"
PART = f"thread:{ID_A}:{ID_B}"
THREAD = f"thread:{ID_A}"


def header(thread):
    return rollout(thread).split(b"\n")[0] + b"\n"


def usage(thread, response):
    return rollout(thread, response).split(b"\n")[1] + b"\n"


def key_of(thread, stem):
    """The session key `identity` writes for a Codex file of this name."""
    layout = records.Layout("codex_rollout", stem, None, None)
    facts = records.IdentityFacts(thread, None, None, False, None)
    return identity.session_identity("codex", layout, facts).key


class Places(unittest.TestCase):
    def test_the_place_of_an_archived_name(self):
        self.assertTrue(hasattr(records, "archived_place"), "records.archived_place is missing")
        refused = records.Error("INVALID_IDENTITY")
        for name, expected in (
            (ORIGINAL, f"2040/01/01/{ORIGINAL}"),
            ("rollout-2040-12-31T23-59-59-x.jsonl", "2040/12/31/rollout-2040-12-31T23-59-59-x.jsonl"),
            ("rollout-2040-01-01-x.jsonl", refused),  # no T after the date
            ("rollout-2040-01-0T00-x.jsonl", refused),
            ("rollout-x.jsonl", refused),
            ("rollout-", refused),
        ):
            with self.subTest(name):
                self.assertEqual(records.archived_place(name), expected)

    def test_the_place_is_the_path_the_root_listing_gives(self):
        self.assertTrue(hasattr(records, "archived_place"), "records.archived_place is missing")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "2040" / "01" / "01" / ORIGINAL
            path.parent.mkdir(parents=True)
            path.write_bytes(b"")
            listed = [found.relative_to(folder) for found, _ in ingest.discover_files(Path(folder), "codex")]
        self.assertEqual(listed, [Path(records.archived_place(ORIGINAL))])

    def test_the_listing_under_the_root_wins(self):
        self.assertTrue(hasattr(records, "archived_only"), "records.archived_only is missing")
        archived = (("rollout-a.jsonl", "rollout-a.jsonl.zst"), ("rollout-b.jsonl", "rollout-b.jsonl"))
        for under_root, expected in (
            ((), archived),
            (("rollout-a.jsonl",), archived[1:]),
            (("rollout-b.jsonl", "rollout-a.jsonl"), ()),
            (("rollout-c.jsonl",), archived),
        ):
            with self.subTest(under_root):
                self.assertEqual(records.archived_only(under_root, archived), expected)


class Admission(unittest.TestCase):
    def test_what_is_at_the_archive_path(self):
        self.assertTrue(hasattr(admission, "admit_archive"), "admission.admit_archive is missing")
        for name, facts, expected in (
            ("a real folder", (False, False, False, True, False), records.Read),
            ("nothing", (False, True, False, False, False), records.Absent),
            ("a link", (False, False, True, False, False), "INVALID_SOURCE"),
            ("a link to a folder", (False, False, True, True, False), "INVALID_SOURCE"),
            ("not a folder, or a step that is not one", (False, False, False, False, False), "INVALID_SOURCE"),
            ("an empty value", (True, False, False, False, False), "INVALID_SOURCE"),
            ("a database under it", (False, False, False, True, True), "INVALID_DATABASE"),
        ):
            with self.subTest(name):
                verdict = admission.admit_archive(records.ArchiveFacts(*facts))
                if isinstance(expected, str):
                    self.assertEqual(verdict, records.Error(expected))
                    self.assertIsInstance(verdict, records.Error)
                else:
                    self.assertIsInstance(verdict, expected)


class Grouping(unittest.TestCase):
    """The report reads the files of a reverted thread as one thread."""

    def build(self, sessions, calls):
        turns = tuple(("codex", key, "2040-01-01T00:00:01.000Z", None, 4, 0, 0, 3, 0) for key in calls)
        answer = report.build("2040-01-01T00:00:00.000Z", "2041-01-01T00:00:00.000Z", sessions, turns)
        self.assertNotIsInstance(answer, records.Error)
        return answer["vendors"]["codex"]["top_sessions"]

    def summary(self, tops):
        return [(top["session_key"], top["id"], top["calls"], top["subagent_sessions"]) for top in tops]

    def test_a_reverted_thread_is_one_session(self):
        part = key_of(ID_A, REVERTED.removesuffix(".jsonl"))
        self.assertEqual(part, PART)
        with_original = (("codex", THREAD, None), ("codex", part, None))
        for name, sessions, calls in (
            ("with the original", with_original, (THREAD, part)),
            ("with no original", (("codex", part, None),), (part, part)),
        ):
            with self.subTest(name):
                self.assertEqual(self.summary(self.build(sessions, calls)), [(THREAD, ID_A, 2, 0)])

    def test_the_parent_is_the_threads_own_else_the_first_part_that_has_one(self):
        other = f"thread:{ID_A}:{ID_C}"
        parents = (("codex", "thread:p", None), ("codex", "thread:q", None))
        for name, sessions, expected in (
            ("the thread's own", (("codex", THREAD, "thread:p"), ("codex", PART, "thread:q")), "thread:p"),
            ("a thread row with none", (("codex", THREAD, None), ("codex", PART, "thread:q")), "thread:q"),
            ("the first part in key order", (("codex", other, "thread:p"), ("codex", PART, "thread:q")), "thread:q"),
            ("a part with none first", (("codex", PART, None), ("codex", other, "thread:p")), "thread:p"),
        ):
            with self.subTest(name):
                calls = tuple(key for _, key, _ in sessions)
                tops = self.build(parents + sessions, calls)
                self.assertEqual(self.summary(tops), [(expected, expected.removeprefix("thread:"), 2, 1)])

    def test_a_child_of_a_reverted_thread_counts_under_it(self):
        sessions = (("codex", PART, None), ("codex", "thread:c", THREAD))
        self.assertEqual(self.summary(self.build(sessions, (PART, "thread:c"))), [(THREAD, ID_A, 2, 1)])

    def test_a_two_id_key_holds_two_unlike_ids_of_36_characters_pins_behaviour(self):
        for key in (f"thread:{ID_A}:{ID_A}", f"thread:{ID_A}:z", f"thread:a:{ID_B}", f"thread:{ID_A}:{ID_B}:{ID_C}"):
            with self.subTest(key):
                answer = report.build("a", "b", (("codex", key, None),), ())
                self.assertEqual(answer, records.Error("INVALID_DATABASE"))

    def test_a_parent_key_that_is_not_a_thread_is_refused_pins_behaviour(self):
        for parent in (PART, "nonsense"):
            with self.subTest(parent):
                answer = report.build("a", "b", (("codex", "thread:c", parent),), ())
                self.assertEqual(answer, records.Error("INVALID_DATABASE"))


class Archive(Keep):
    def setUp(self):
        super().setUp()
        self.archive = self.work / "archived_sessions"
        self.archive.mkdir()

    def day(self, name, data):
        path = self.root / "2040" / "01" / "01" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def archived(self, name, data):
        path = self.archive / name
        path.write_bytes(data)
        return path

    def run_codex(self, archive=None, db=None):
        arguments = ["ingest", "--source", "codex", "--root", str(self.root), "--db", str(db or self.db)]
        if archive is not False:
            arguments += ["--archive", str(self.archive if archive is None else archive)]
        return self.run_cli(*arguments)

    def done(self, result, files, inserted):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout), {"files": files, "inserted_turns": inserted, "pending_files": 0})

    def rows(self):
        connection = sqlite3.connect(self.db)
        try:
            return [list(connection.execute(f"SELECT * FROM {name} ORDER BY 1, 2, 3")) for name in ("sessions", "turns")]
        finally:
            connection.close()

    def calls(self):
        connection = sqlite3.connect(self.db)
        try:
            return sorted(connection.execute("SELECT session_key, call_key FROM turns"))
        finally:
            connection.close()


class TwoPlaces(Archive):
    def test_the_demonstration_fixtures(self):
        result = self.run_cli(
            "ingest", "--source", "codex", "--root", str(DEMO / "sessions"),
            "--archive", str(DEMO / "archived_sessions"), "--db", str(self.db),
        )
        self.done(result, 2, 2)

    def test_a_stored_file_moved_to_the_archive_and_back_is_the_same_file(self):
        path = self.day(ORIGINAL, rollout(ID_A))
        self.done(self.run_codex(), 1, 1)
        before = self.rows()
        moved = path.rename(self.archive / ORIGINAL)
        self.done(self.run_codex(), 1, 0)
        self.assertEqual(self.rows(), before)
        moved.rename(path)
        self.done(self.run_codex(), 1, 0)
        self.assertEqual(self.rows(), before)

    def test_a_stored_file_compressed_in_the_archive_is_the_same_file(self):
        if zstd is None:
            self.skipTest("this Python has no zstd")
        path = self.day(ORIGINAL, rollout(ID_A))
        self.done(self.run_codex(), 1, 1)
        before = self.rows()
        self.archived(ORIGINAL + ".zst", zstd.compress(path.read_bytes()))
        path.unlink()
        self.done(self.run_codex(), 1, 0)
        self.assertEqual(self.rows(), before)

    def test_one_name_in_both_places_reads_the_one_under_the_root(self):
        self.day(ORIGINAL, rollout(ID_A, "root"))
        self.archived(ORIGINAL, rollout(ID_A, "archive"))
        self.done(self.run_codex(), 1, 1)
        self.assertEqual(self.calls(), [(THREAD, "root")])

    def test_without_the_flag_the_archive_is_not_read_pins_behaviour(self):
        self.day(ORIGINAL, rollout(ID_A))
        self.archived("rollout-2040-01-02T00-00-00-z.jsonl", rollout("z"))
        self.done(self.run_codex(archive=False), 1, 1)

    def test_nothing_at_the_path_reads_no_archived_files(self):
        self.day(ORIGINAL, rollout(ID_A))
        self.done(self.run_codex(archive=self.work / "none"), 1, 1)

    def test_a_link_a_file_an_empty_value_or_a_file_step_is_refused(self):
        self.day(ORIGINAL, rollout(ID_A))
        file = self.work / "file"
        file.write_bytes(b"x")
        link = self.work / "link"
        link.symlink_to(self.archive)
        loop = self.work / "loop"
        loop.symlink_to(loop)
        for name, archive in (
            ("a link", link), ("a file", file), ("empty", ""), ("a file step", file / "x"),
            ("a looping step", loop / "x"),
        ):
            with self.subTest(name):
                result = self.run_codex(archive=archive)
                self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
                self.assertEqual(self.words(result), [("INVALID_SOURCE", 0)])
                self.assertFalse(self.db.exists())

    def test_a_folder_that_cannot_be_listed_is_io_error_before_the_first_file(self):
        os.chmod(self.archive, 0)
        self.addCleanup(os.chmod, self.archive, 0o700)
        if os.access(self.archive, os.R_OK):
            self.skipTest("this user lists a folder with no read permission")
        result = self.run_codex()
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        self.assertEqual(self.words(result), [("IO_ERROR", 0)])

    def test_a_database_under_the_archive_is_refused(self):
        result = self.run_codex(db=self.archive / "tally.db")
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        self.assertEqual(self.words(result), [("INVALID_DATABASE", 0)])
        self.assertFalse((self.archive / "tally.db").exists())

    def test_a_name_with_no_date_refuses_only_itself(self):
        self.day(ORIGINAL, rollout(ID_A))
        self.archived("rollout-z.jsonl", rollout("z"))
        result = self.run_codex()
        self.finished_with(result, 2, 1, {"INVALID_IDENTITY": 1})
        self.assertEqual(self.words(result), [("INVALID_IDENTITY", 2)])
        self.assertEqual(self.keys(), [THREAD])

    def test_an_unread_form_in_the_archive_is_counted_in_the_note(self):
        self.archived("rollout-a.jsonl.bak", b"x")
        result = self.run_codex()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ingest note: unread_files=1:", result.stderr)

    def test_the_flag_twice_is_a_usage_error(self):
        result = self.run_cli(
            "ingest", "--source", "codex", "--root", str(self.root), "--db", str(self.db),
            "--archive", str(self.archive), "--archive", str(self.archive),
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("--archive may be given only once", result.stderr)

    def test_the_flag_with_claude_is_a_usage_error_pins_behaviour(self):
        result = self.run_cli(
            "ingest", "--source", "claude", "--root", str(self.root), "--db", str(self.db), "--archive", str(self.archive)
        )
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_a_listed_file_gone_from_the_archive_raises_pins_behaviour(self):
        connection = store.connect(str(self.db), create=True)
        self.addCleanup(connection.close)
        store.create_schema(connection)
        store.admitted(connection)
        layout = records.Layout("codex_rollout", ORIGINAL.removesuffix(".jsonl"), None, None)
        with self.assertRaises(FileNotFoundError):
            ingest.ingest_file(connection, "codex", self.archive / ORIGINAL, layout, baseline.stamp(), {})


class Reverted(Archive):
    def test_an_original_and_a_reverted_file_in_either_place_and_order(self):
        for name, reverted in (("later", REVERTED), ("earlier", EARLIER_REVERTED)):
            for original_place, reverted_place in (
                (self.day, self.archived), (self.archived, self.day), (self.day, self.day),
                (self.archived, self.archived),
            ):
                with self.subTest(name, original=original_place.__name__, reverted=reverted_place.__name__):
                    self.db = self.work / f"{name}-{original_place.__name__}-{reverted_place.__name__}.db"
                    first = original_place(ORIGINAL, rollout(ID_A, "r1"))
                    second = reverted_place(reverted, rollout(ID_A, "r2"))
                    self.done(self.run_codex(), 2, 2)
                    self.assertEqual(self.calls(), [(THREAD, "r1"), (PART, "r2")])
                    first.unlink()
                    second.unlink()

    def test_a_header_or_a_record_naming_another_thread_is_refused(self):
        for name, data in (
            ("the header", rollout("other")),
            ("a record", header(ID_A) + usage("other", "r1")),
        ):
            with self.subTest(name):
                self.archived(REVERTED, data)
                result = self.run_codex()
                self.finished_with(result, 1, 0, {"INVALID_IDENTITY": 1})
                self.assertEqual(self.keys(), [])

    def test_a_rollout_id_that_is_not_text_is_refused_and_the_rest_are_stored(self):
        for name, rollout_id in (("not UTF-8", "\udcff" * 36), ("a newline", "\n" * 36)):
            with self.subTest(name):
                layout = records.Layout("codex_rollout", f"{ID_A}_{rollout_id}", None, None)
                facts = records.IdentityFacts(ID_A, None, None, False, None)
                verdict = identity.session_identity("codex", layout, facts)
                self.assertEqual(verdict, records.Error("INVALID_IDENTITY"))
        self.day(ORIGINAL, rollout(ID_A))
        self.archived(os.fsdecode(f"rollout-2040-01-02T00-00-00-{ID_A}_".encode() + b"\xff" * 36 + b".jsonl"),
                      rollout(ID_A, "r2"))
        result = self.run_codex()
        self.finished_with(result, 2, 1, {"INVALID_IDENTITY": 1})
        self.assertEqual(self.keys(), [THREAD])

    def test_one_stored_under_the_thread_key_grows_under_it(self):
        path = self.day(ORIGINAL, rollout(ID_A))
        self.done(self.run_codex(), 1, 1)
        moved = self.archive / REVERTED
        path.rename(moved)
        connection = sqlite3.connect(self.db)
        key = ingest._file_key("codex", self.root / records.archived_place(REVERTED))
        connection.execute("UPDATE sessions SET file_key = ?", (key,))
        connection.commit()
        connection.close()
        with moved.open("ab") as handle:
            handle.write(usage(ID_A, "r2"))
        self.done(self.run_codex(), 1, 1)
        self.assertEqual(self.calls(), [(THREAD, "r1"), (THREAD, "r2")])

    def test_one_stored_under_its_own_key_grows_under_it(self):
        path = self.archived(REVERTED, rollout(ID_A, "r1"))
        self.done(self.run_codex(), 1, 1)
        with path.open("ab") as handle:
            handle.write(usage(ID_A, "r2"))
        self.done(self.run_codex(), 1, 1)
        self.assertEqual(self.calls(), [(PART, "r1"), (PART, "r2")])

    def test_the_report_shows_one_session(self):
        for name, files in (("with the original", (ORIGINAL, REVERTED)), ("with no original", (REVERTED,))):
            with self.subTest(name):
                self.db = self.work / f"{len(files)}.db"
                for left in self.archive.iterdir():
                    left.unlink()
                for number, file in enumerate(files):
                    self.archived(file, rollout(ID_A, f"r{number}"))
                self.done(self.run_codex(), len(files), len(files))
                result = self.run_cli("report", "--db", str(self.db), "--from", "2208988800", "--to", "2240524800")
                self.assertEqual(result.returncode, 0, result.stderr)
                tops = json.loads(result.stdout)["vendors"]["codex"]["top_sessions"]
                self.assertEqual(
                    [(top["id"], top["calls"], top["subagent_sessions"]) for top in tops], [(ID_A, len(files), 0)]
                )


if __name__ == "__main__":
    unittest.main()
