"""A refused file does not hold back the others: the decisions by value, then the command.

A test of unchanged behaviour says "pins" in its name.
"""

import json
import os
import sqlite3
import unittest

from tally.core import records
from tally.shell import ingest
from tests.by_value import test_tally_baseline as baseline

ID_A = "11111111-1111-1111-1111-111111111111"
ID_B = "22222222-2222-2222-2222-222222222222"
TWO_IDS = f"rollout-2040-01-01T00-00-00-{ID_A}_{ID_B}.jsonl"
ONE_ID = f"rollout-2040-01-01T00-00-00-{ID_A}.jsonl"
LONG = b"x" * 8388609 + b"\n"


def child_record(session, agent):
    return baseline.record(session, "k1", agentId=agent, isSidechain=True)


def rollout(session, response="r1"):
    header = {"type": "session_meta", "payload": {"id": session}}
    use = {
        "type": "token_usage_record",
        "timestamp": "2040-01-01T00:00:01.000Z",
        "payload": {
            "thread_id": session,
            "session_id": session,
            "response_id": response,
            "usage": {"input_tokens": 4, "output_tokens": 3},
        },
    }
    return baseline.line(header) + baseline.line(use)


class Decisions(unittest.TestCase):
    def test_each_reason_word_is_the_files_own_or_stops_the_run(self):
        for word, own in (
            ("CHANGED_FILE", True),
            ("INVALID_LINE", True),
            ("INVALID_IDENTITY", True),
            ("INVALID_USAGE", True),
            ("CONFLICT", True),
            ("LIMIT", True),
            ("NEEDS_ZSTD", True),
            ("INVALID_COMPRESSION", True),
            ("IO_ERROR", True),
            ("INVALID_DATABASE", False),
            ("INVALID_SOURCE", False),
            ("A_WORD_NOT_NAMED", False),
        ):
            with self.subTest(word):
                self.assertTrue(hasattr(records, "files_own_refusal"), "records.files_own_refusal is missing")
                self.assertIs(records.files_own_refusal(word), own)

    def test_the_exit_code(self):
        self.assertTrue(hasattr(records, "exit_code"), "records.exit_code is missing")
        for stopped, refused, code in ((False, 0, 0), (False, 1, 3), (False, 9, 3), (True, 0, 1), (True, 2, 1)):
            with self.subTest(stopped=stopped, refused=refused):
                self.assertEqual(records.exit_code(stopped, refused), code)

    def test_the_success_line_with_and_without_refusals(self):
        self.assertTrue(hasattr(records, "success_line"), "records.success_line is missing")
        self.assertEqual(
            records.success_line(3, 2, 0, ()), {"files": 3, "inserted_turns": 2, "pending_files": 0}
        )
        self.assertEqual(
            records.success_line(4, 2, 1, ("INVALID_LINE", "CONFLICT", "INVALID_LINE")),
            {
                "files": 4,
                "inserted_turns": 2,
                "pending_files": 1,
                "refused_files": {"INVALID_LINE": 2, "CONFLICT": 1},
            },
        )

    def test_which_names_hold_two_ids(self):
        self.assertTrue(hasattr(records, "reverted_ids"), "records.reverted_ids is missing")
        stem = f"rollout-2040-01-01T00-00-00-{ID_A}_{ID_B}"
        for name, expected in (
            (stem, (ID_A, ID_B)),
            (f"{ID_A}_{ID_B}", (ID_A, ID_B)),
            (f"rollout-2040-01-01T00-00-00-{ID_A}", None),
            (f"rollout-2040-01-01T00-00-00-{ID_A}_{ID_A}", None),
            (f"{ID_A[1:]}_{ID_B}", None),
            (f"rollout-{ID_A}_{ID_B[1:]}", None),
            (f"rollout-{ID_A}-{ID_B}", None),
        ):
            with self.subTest(name):
                self.assertEqual(records.reverted_ids(name), expected)

    def test_a_two_id_name_is_refused_only_for_a_file_not_stored(self):
        self.assertTrue(hasattr(records, "admit_file_name"), "records.admit_file_name is missing")
        two = TWO_IDS.removesuffix(".jsonl")
        one = ONE_ID.removesuffix(".jsonl")
        self.assertEqual(records.admit_file_name("codex", two, False), records.Error("INVALID_IDENTITY"))
        self.assertIsNone(records.admit_file_name("codex", two, True))
        self.assertIsNone(records.admit_file_name("codex", one, False))
        self.assertIsNone(records.admit_file_name("claude", two, False))

    def test_the_two_io_error_sentences(self):
        start = records.refusal_line("IO_ERROR", 0)
        self.assertTrue(
            start.endswith("nothing was stored; a source folder could not be listed or read."), start
        )
        later = records.refusal_line("IO_ERROR", 2)
        self.assertTrue(
            later.endswith("the file was not stored; it, or a file read with it, could not be read."), later
        )


class Keep(baseline.Command):
    """Command runs over made-up files, where some of them are refused."""

    def words(self, result):
        """The (word, file number) of each refusal line, in order."""
        found = []
        for text in result.stderr.splitlines():
            if text.startswith("ingest refused: "):
                word, number = text.removeprefix("ingest refused: ").split(" file=")
                found.append((word, int(number.split(":")[0])))
        return found

    def finished_with(self, result, files, inserted, refused, pending=0):
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {"files": files, "inserted_turns": inserted, "pending_files": pending, "refused_files": refused},
        )

    def sessions(self):
        connection = sqlite3.connect(self.db)
        try:
            return [
                tuple(row)
                for row in connection.execute(
                    "SELECT session_key, parent_session_key, call_count FROM sessions ORDER BY session_key"
                )
            ]
        finally:
            connection.close()

    def keys(self):
        return [key for key, _, _ in self.sessions()]


class Refusals(Keep):
    def test_two_refused_files_among_good_ones(self):
        self.put("a.jsonl", baseline.line(baseline.record("a")))
        self.put("b.jsonl", b"{\n")
        self.put("c.jsonl", baseline.line(baseline.record("c")))
        self.put("d.jsonl", baseline.line(baseline.with_usage("d", input_tokens=-1)))
        self.put("e.jsonl", baseline.line(baseline.record("e")))
        result = self.ingest()
        self.finished_with(result, 5, 3, {"INVALID_LINE": 1, "INVALID_USAGE": 1})
        self.assertEqual(self.words(result), [("INVALID_LINE", 2), ("INVALID_USAGE", 4)])
        self.assertEqual(self.keys(), ["session:a", "session:c", "session:e"])

    def test_a_refused_file_stores_nothing_of_itself(self):
        self.put("a.jsonl", baseline.line(baseline.record("a")) + b"{\n")
        result = self.ingest()
        self.finished_with(result, 1, 0, {"INVALID_LINE": 1})
        self.assertEqual(self.keys(), [])

    def test_an_unreadable_file_is_io_error_and_the_next_is_stored(self):
        first = self.put("a.jsonl", baseline.line(baseline.record("a")))
        self.put("b.jsonl", baseline.line(baseline.record("b")))
        os.chmod(first, 0)
        self.addCleanup(os.chmod, first, 0o600)
        if os.access(first, os.R_OK):
            self.skipTest("this user reads a file with no read permission")
        result = self.ingest()
        self.finished_with(result, 2, 1, {"IO_ERROR": 1})
        self.assertEqual(self.words(result), [("IO_ERROR", 1)])
        self.assertEqual(self.keys(), ["session:b"])

    def test_a_changed_file_leaves_its_rows_and_the_others_are_stored(self):
        self.put("a.jsonl", baseline.line(baseline.record("a")))
        self.assertEqual(self.ingest().returncode, 0)
        before = self.sessions()
        self.put("a.jsonl", b"")
        self.put("b.jsonl", baseline.line(baseline.record("b")))
        result = self.ingest()
        self.finished_with(result, 2, 1, {"CHANGED_FILE": 1})
        self.assertEqual(self.sessions(), [*before, ("session:b", None, 1)])

    def test_a_database_error_stops_the_run_after_the_earlier_lines(self):
        self.put("b.jsonl", baseline.line(baseline.record("b")))
        self.assertEqual(self.ingest().returncode, 0)
        connection = sqlite3.connect(self.db)
        connection.execute("CREATE TRIGGER stop BEFORE INSERT ON turns BEGIN SELECT RAISE(ABORT, 'stop'); END")
        connection.commit()
        connection.close()
        self.put("a.jsonl", b"{\n")
        self.put("c.jsonl", baseline.line(baseline.record("c")))
        self.put("d.jsonl", baseline.line(baseline.record("d")))
        result = self.ingest()
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        self.assertEqual(self.words(result), [("INVALID_LINE", 1), ("INVALID_DATABASE", 3)])
        self.assertNotIn("new database", result.stderr)

    def test_the_unread_note_on_an_exit_3_run(self):
        day = self.root / "2040" / "01" / "01"
        day.mkdir(parents=True)
        (day / "rollout-a.jsonl").write_bytes(b"{\n")
        (day / "rollout-b.jsonl.bak").write_bytes(b"x")
        result = self.ingest(source="codex")
        self.finished_with(result, 1, 0, {"INVALID_LINE": 1})
        self.assertIn("ingest note: unread_files=1:", result.stderr)

    def test_a_folder_that_cannot_be_listed_stops_at_file_0_pins_behaviour(self):
        folder = self.root / "project"
        os.chmod(folder, 0)
        self.addCleanup(os.chmod, folder, 0o700)
        if os.access(folder, os.R_OK):
            self.skipTest("this user lists a folder with no read permission")
        result = self.ingest()
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        self.assertEqual(self.words(result), [("IO_ERROR", 0)])

    def test_the_output_of_an_exit_0_run_pins_behaviour(self):
        self.put("a.jsonl", baseline.line(baseline.record("a")))
        result = self.ingest()
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr),
            (0, '{"files": 1, "inserted_turns": 1, "pending_files": 0}\n', ""),
        )


class Parents(Keep):
    def child(self, session, agent):
        folder = f"{session}/subagents"
        self.put(f"{folder}/agent-{agent}.jsonl", baseline.line(child_record(session, agent)))
        self.put(f"{folder}/agent-{agent}.meta.json", b'{"toolUseId":"t1"}')

    def test_a_refused_parent_leaves_its_child_stored_without_a_link(self):
        self.put("s.jsonl", LONG)
        self.child("s", "k")
        result = self.ingest()
        self.finished_with(result, 2, 1, {"LIMIT": 1})
        self.assertEqual(self.words(result), [("LIMIT", 1)])
        self.assertEqual(self.sessions(), [("agent:s:k", None, 1)])

    def test_a_refused_parent_is_read_once_in_a_run(self):
        parent = self.put("s.jsonl", LONG)
        self.child("s", "k")
        self.child("s", "m")
        layouts = {
            agent: (
                self.root / "project" / "s" / "subagents" / f"agent-{agent}.jsonl",
                records.Layout("claude_child", f"agent-{agent}", "s", agent),
            )
            for agent in ("k", "m")
        }
        scans = {}
        try:
            self.assertIsNone(ingest.read_claude_parent(*layouts["k"], scans))
        except ingest.Refused as refused:
            self.fail(f"a refused parent raises {refused.code}")
        call = baseline.record("s")
        call["message"]["content"] = [{"type": "tool_use", "name": "Agent", "id": "t1", "input": {}}]
        parent.write_bytes(baseline.line(call))
        self.assertEqual(ingest.read_claude_parent(*layouts["m"], {}), "session:s")
        self.assertIsNone(ingest.read_claude_parent(*layouts["m"], scans))

    def test_an_unreadable_parent_refuses_the_child(self):
        parent = self.put("s.jsonl", baseline.line(baseline.record("s")))
        self.child("s", "k")
        os.chmod(parent, 0)
        self.addCleanup(os.chmod, parent, 0o600)
        if os.access(parent, os.R_OK):
            self.skipTest("this user reads a file with no read permission")
        result = self.ingest()
        self.assertEqual(result.returncode, 3, result.stderr)
        lines = result.stderr.splitlines()
        self.assertEqual(self.words(result), [("IO_ERROR", 1), ("IO_ERROR", 2)])
        self.assertEqual(lines[1], records.refusal_line("IO_ERROR", 2))
        self.assertTrue(lines[1].endswith("it, or a file read with it, could not be read."))


class RevertedThreads(Keep):
    def day(self, name, data):
        path = self.root / "2040" / "01" / "01" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_a_two_id_file_not_stored_is_stored_as_its_own_session(self):
        self.day(TWO_IDS, rollout(ID_A, "r2"))
        self.day("rollout-z.jsonl", rollout("z"))
        result = self.ingest(source="codex")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.keys(), [f"thread:{ID_A}:{ID_B}", "thread:z"])

    def test_it_is_stored_also_when_its_original_was_refused_on_that_run(self):
        original = self.day(ONE_ID, b"{\n")
        self.day(TWO_IDS, rollout(ID_A, "r2"))
        result = self.ingest(source="codex")
        self.finished_with(result, 2, 1, {"INVALID_LINE": 1})
        original.write_bytes(rollout(ID_A))
        result = self.ingest(source="codex")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.keys(), [f"thread:{ID_A}", f"thread:{ID_A}:{ID_B}"])

    def test_one_already_stored_grows_under_its_stored_key_pins_behaviour(self):
        path = self.day(ONE_ID, rollout(ID_A))
        self.assertEqual(self.ingest(source="codex").returncode, 0)
        moved = path.with_name(TWO_IDS)
        path.rename(moved)
        connection = sqlite3.connect(self.db)
        key = ingest._file_key("codex", moved)
        connection.execute("UPDATE sessions SET file_key = ?", (key,))
        connection.commit()
        connection.close()
        with moved.open("ab") as handle:
            handle.write(rollout(ID_A, "r2").split(b"\n", 1)[1])
        result = self.ingest(source="codex")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.sessions(), [(f"thread:{ID_A}", None, 2)])


if __name__ == "__main__":
    unittest.main()
