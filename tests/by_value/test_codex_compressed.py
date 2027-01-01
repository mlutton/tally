"""Compressed Codex session files: one session file under two names, and the limits on reading one.

A test of a name that may be missing asserts that it is there first, so that without it the test fails
by assertion. Tests that compress or unpack for real are skipped where `compression.zstd` is missing.
"""

import contextlib
import hashlib
import inspect
import io
import json
import os
import sqlite3
import unittest
from unittest import mock

from tally.core import progress, records
from tally.shell import cli, ingest, store
from tests.by_value import test_tally_baseline as baseline

try:
    from compression import zstd
except ImportError:
    zstd = None

NEEDS_REAL_ZSTD = unittest.skipIf(zstd is None, "compression.zstd is missing from this Python")
UNPACKED_LIMIT = 268435456


def header(session):
    return baseline.line({"type": "session_meta", "payload": {"id": session, "session_id": session}})


def call(session, response):
    usage = {
        "input_tokens": 10,
        "cached_input_tokens": 3,
        "cache_write_input_tokens": 0,
        "output_tokens": 4,
        "reasoning_output_tokens": 2,
        "total_tokens": 14,
    }
    payload = {"thread_id": session, "session_id": session, "turn_id": "t1", "response_id": response, "usage": usage}
    return baseline.line({"type": "token_usage_record", "timestamp": "2040-01-01T00:00:01.000Z", "payload": payload})


def session_bytes(session, *responses):
    return header(session) + b"".join(call(session, response) for response in responses)


class Rollouts(baseline.Command):
    def setUp(self):
        super().setUp()
        self.day = self.root / "2040" / "01" / "01"
        self.day.mkdir(parents=True)

    def plain(self, session="a"):
        return self.day / f"rollout-{session}.jsonl"

    def packed(self, session="a"):
        return self.day / f"rollout-{session}.jsonl.zst"

    def compress(self, session="a"):
        """As Codex does: publish the compressed file with the same time, then remove the plain one."""
        source = self.plain(session)
        facts = source.stat()
        self.packed(session).write_bytes(zstd.compress(source.read_bytes()))
        os.utime(self.packed(session), ns=(facts.st_atime_ns, facts.st_mtime_ns))
        source.unlink()

    def resume(self, session="a", more=b""):
        """As Codex does: unpack into a new plain file, remove the compressed one, then append."""
        self.plain(session).write_bytes(zstd.decompress(self.packed(session).read_bytes()))
        self.packed(session).unlink()
        with self.plain(session).open("ab") as handle:
            handle.write(more)

    def ingest(self):
        return self.run_cli("ingest", "--source", "codex", "--root", str(self.root), "--db", str(self.db))

    def succeeds(self, files, inserted):
        result = self.ingest()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout), {"files": files, "inserted_turns": inserted, "pending_files": 0})

    def refused(self, code, ordinal=1):
        result = self.ingest()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(json.loads(result.stdout)["refused_files"], {code: 1})
        self.assertTrue(result.stderr.startswith(f"ingest refused: {code} file={ordinal}: "), result.stderr)

    def rows(self, query):
        with contextlib.closing(sqlite3.connect(self.db)) as connection:
            return connection.execute(query).fetchall()

    def everything(self):
        return (self.rows("SELECT * FROM sessions ORDER BY session_key"),
                self.rows("SELECT * FROM turns ORDER BY session_key, call_key"))

    def calls(self):
        return [row[0] for row in self.rows("SELECT call_key FROM turns ORDER BY call_key")]


class DayFolder(unittest.TestCase):
    def decide(self, *names):
        self.assertTrue(hasattr(records, "read_day_folder"), "records.read_day_folder is missing")
        return records.read_day_folder(list(names))

    def test_plain_compressed_and_both_are_one_session_file(self):
        plain, packed = "rollout-a.jsonl", "rollout-a.jsonl.zst"
        for label, names, wanted in (
            ("plain only", (plain,), ((plain, plain),)),
            ("compressed only", (packed,), ((plain, packed),)),
            ("both, plain first", (plain, packed), ((plain, plain),)),
            ("both, compressed first", (packed, plain), ((plain, plain),)),
        ):
            with self.subTest(label):
                day = self.decide(*names)
                self.assertEqual((day.sessions, day.unread), (wanted, ()))

    def test_other_compressed_forms_are_counted_unread(self):
        day = self.decide("rollout-a.jsonl.gz", "rollout-a.jsonl.zst.bak")
        self.assertEqual((day.sessions, day.unread), ((), ("rollout-a.jsonl.gz", "rollout-a.jsonl.zst.bak")))

    def test_other_names_are_neither_read_nor_counted(self):
        day = self.decide(
            "rollout-a.json", "notes.jsonl.zst", "rollout-compress-locked-a.tmp", ".rollout-materialize-a"
        )
        self.assertEqual((day.sessions, day.unread), ((), ()))


class CodexRule(unittest.TestCase):
    saved = records.SavedProgress("key", 1, 2, 10, "head", "tail", 10, 100)

    def plan(self, **changes):
        self.assertIn("rewritable", inspect.signature(progress.plan_read).parameters)
        facts = {"file_key": "key", "device": 8, "inode": 9, "size": 10, "mtime_ns": 999,
                 "head_sha256": "head", "tail_sha256": "tail"}
        facts.update(changes)
        return progress.plan_read(self.saved, records.ObservedFile(**facts), rewritable=True)

    def test_another_device_inode_and_time_continue(self):
        for size in (10, 11):
            with self.subTest(size=size):
                result = self.plan(size=size)
                self.assertIsInstance(result, records.Continue)
                self.assertEqual(result.offset, 10)

    def test_other_bytes_another_path_or_a_smaller_size_are_a_changed_file(self):
        for changes in ({"head_sha256": "x"}, {"tail_sha256": "x"}, {"file_key": "other"}, {"size": 9}):
            with self.subTest(changes=changes):
                self.assertIsInstance(self.plan(**changes), records.ChangedFile)

    def test_the_unpacked_limit(self):
        self.assertTrue(hasattr(progress, "unpacked_limit"), "progress.unpacked_limit is missing")
        self.assertIsNone(progress.unpacked_limit(UNPACKED_LIMIT))
        self.assertEqual(progress.unpacked_limit(UNPACKED_LIMIT + 1), records.Error("LIMIT"))


class Sentences(unittest.TestCase):
    def test_the_three_sentences(self):
        for code, sentence in (
            ("LIMIT", "the file was not stored; a line is over 8388608 bytes, a turn map over 4194304 bytes, "
                      "or a compressed file over 268435456 bytes unpacked."),
            ("NEEDS_ZSTD", "the compressed file was not stored; run tally with Python 3.14 or later built with zstd."),
            ("INVALID_COMPRESSION", "the compressed file was not stored; it cannot be unpacked to its end: "
                                    "it is damaged, cut short, empty or not zstd data."),
        ):
            with self.subTest(code):
                self.assertEqual(records.REFUSAL_FIXES.get(code), sentence)


@NEEDS_REAL_ZSTD
class TwoForms(Rollouts):
    def test_one_session_counts_once_through_every_change_of_form(self):
        self.plain("a").write_bytes(session_bytes("a", "r1"))
        self.plain("b").write_bytes(session_bytes("b", "s1"))
        self.succeeds(2, 2)
        before = self.everything()
        self.compress("b")
        self.succeeds(2, 0)
        self.assertEqual(self.everything(), before)
        self.resume("b")
        self.succeeds(2, 0)
        with self.plain("b").open("ab") as handle:
            handle.write(call("b", "s2"))
        self.succeeds(2, 1)
        self.compress("b")
        self.succeeds(2, 0)
        self.assertEqual(self.calls(), ["r1", "s1", "s2"])

    def test_a_session_first_met_compressed_gets_only_the_new_call_after_a_resume(self):
        self.plain().write_bytes(session_bytes("a", "r1"))
        self.compress()
        self.succeeds(1, 1)
        self.resume(more=call("a", "r2"))
        self.succeeds(1, 1)
        self.assertEqual(self.calls(), ["r1", "r2"])

    def test_with_both_forms_the_compressed_one_is_not_opened(self):
        """Pins behaviour: the base reads only the plain file."""
        self.plain().write_bytes(session_bytes("a", "r1"))
        self.packed().write_bytes(b"junk")
        self.succeeds(1, 1)

    def test_a_shorter_or_differently_begun_codex_file_is_still_a_changed_file(self):
        """Pins behaviour: the looser rule keeps the size and digest limits."""
        first = session_bytes("a", "r1", "r2")
        for label, second in (("shorter", session_bytes("a", "r1")), ("other first bytes", b" " + first)):
            with self.subTest(label):
                self.db.unlink(missing_ok=True)
                self.plain().write_bytes(first)
                self.succeeds(1, 2)
                self.plain().write_bytes(second)
                self.refused("CHANGED_FILE")


@NEEDS_REAL_ZSTD
class GoneWhenOpened(Rollouts):
    """`ingest_file` is called here: the command cannot be made to lose a file between listing and opening."""

    def store_file(self, path):
        connection = store.connect(str(self.db), create=True)
        self.addCleanup(connection.close)
        store.create_schema(connection)
        store.admitted(connection)
        layout = records.Layout("codex_rollout", "rollout-a", None, None)
        try:
            return ingest.ingest_file(connection, "codex", path, layout, baseline.stamp(), {})
        except OSError as error:
            self.fail(f"the other form was not opened: {error!r}")

    def expected_key(self):
        name = os.path.join(os.path.realpath(self.day), "rollout-a.jsonl")
        return hashlib.sha256(b"codex\0" + os.fsencode(name)).hexdigest()

    def check(self, listed):
        self.assertEqual(self.store_file(listed), ingest.FileResult(1, False))
        self.assertEqual(self.rows("SELECT file_key FROM sessions"), [(self.expected_key(),)])

    def test_a_plain_file_that_became_compressed(self):
        self.plain().write_bytes(session_bytes("a", "r1"))
        self.compress()
        self.check(self.plain())

    def test_a_compressed_file_that_became_plain(self):
        self.plain().write_bytes(session_bytes("a", "r1"))
        self.check(self.packed())

    def test_neither_form_is_an_os_error(self):
        """Pins behaviour: the command answers an `OSError` with IO_ERROR."""
        connection = store.connect(str(self.db), create=True)
        self.addCleanup(connection.close)
        store.create_schema(connection)
        store.admitted(connection)
        layout = records.Layout("codex_rollout", "rollout-a", None, None)
        with self.assertRaises(FileNotFoundError):
            ingest.ingest_file(connection, "codex", self.plain(), layout, baseline.stamp(), {})


@NEEDS_REAL_ZSTD
class CannotUnpack(Rollouts):
    def refuses_second_file(self, data, code):
        """The second file is refused, leaves no row, and the first stays stored."""
        self.db.unlink(missing_ok=True)
        self.plain("a").write_bytes(session_bytes("a", "r1"))
        self.packed("b").write_bytes(data)
        self.refused(code, ordinal=2)
        self.assertEqual(self.calls(), ["r1"])
        self.assertEqual(len(self.rows("SELECT * FROM sessions")), 1)

    def test_damaged_files_are_invalid_compression(self):
        frame = zstd.compress(session_bytes("b", "s1"))
        for label, data in (
            ("cut short", frame[:-3]),
            ("not zstd", session_bytes("b", "s1")),
            ("empty", b""),
            ("junk after a frame", frame + b"junk"),
        ):
            with self.subTest(label):
                self.refuses_second_file(data, "INVALID_COMPRESSION")

    def test_unpacking_stops_at_the_limit(self):
        """The junk is past the limit: a reader that unpacks that far says INVALID_COMPRESSION instead."""
        empty = baseline.line({"type": "event_msg", "pad": ""})
        row = baseline.line({"type": "event_msg", "pad": "x" * (1048576 - len(empty))})
        compressor = zstd.ZstdCompressor()
        parts = [compressor.compress(row) for _ in range(258)]
        parts.append(compressor.flush())
        self.refuses_second_file(b"".join(parts) + b"junk", "LIMIT")

    def test_two_frames_read_as_one_stream(self):
        self.packed().write_bytes(zstd.compress(session_bytes("a", "r1")) + zstd.compress(call("a", "r2")))
        self.succeeds(1, 2)
        self.assertEqual(self.calls(), ["r1", "r2"])


class WithoutZstd(Rollouts):
    def test_a_compressed_file_needs_zstd(self):
        self.packed().write_bytes(b"any bytes")
        if zstd is None:
            self.refused("NEEDS_ZSTD")
            return
        self.assertTrue(hasattr(ingest, "zstd"), "ingest.zstd is missing")
        arguments = ["ingest", "--source", "codex", "--root", str(self.root), "--db", str(self.db)]
        errors, output = io.StringIO(), io.StringIO()
        with mock.patch.object(ingest, "zstd", None), contextlib.redirect_stderr(errors):
            with contextlib.redirect_stdout(output):
                status = cli.main(arguments)
        self.assertEqual(status, 3)
        self.assertEqual(json.loads(output.getvalue())["refused_files"], {"NEEDS_ZSTD": 1})
        self.assertTrue(errors.getvalue().startswith("ingest refused: NEEDS_ZSTD file=1: "), errors.getvalue())

    def test_plain_files_alone_need_no_zstd(self):
        """Pins behaviour."""
        self.plain().write_bytes(session_bytes("a", "r1"))
        self.succeeds(1, 1)


class UnreadForms(Rollouts):
    def test_an_unread_form_is_noted_on_standard_error(self):
        self.plain().write_bytes(session_bytes("a", "r1"))
        (self.day / "rollout-b.jsonl.gz").write_bytes(b"x")
        result = self.ingest()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"files": 1, "inserted_turns": 1, "pending_files": 0})
        self.assertEqual(
            result.stderr,
            "ingest note: unread_files=1: rollout files in a form tally does not read were not counted.\n",
        )

    def test_with_no_unread_form_standard_error_is_empty(self):
        """Pins behaviour."""
        self.plain().write_bytes(session_bytes("a", "r1"))
        self.succeeds(1, 1)


if __name__ == "__main__":
    unittest.main()
