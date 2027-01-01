"""A Claude child started by another child: the sidecar's `parentAgentId` names the candidate file.

The two new decisions are tested by value; the linking, the accepted cases that link nothing and the names
a filesystem encoding cannot hold are tested through the command. A test whose name says it pins unchanged
behaviour passes on the base too; every other new case is red on the base by assertion.
"""

import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tally.core import environment, identity, records
from tally.shell import ingest
from tests.by_value import test_tally_baseline as baseline

LINKED = "session:s"
OMIT = object()


def use(tool_id):
    return {"type": "tool_use", "id": tool_id, "name": "Agent", "input": {}}


def parent_line(session="s", message_id="p1", ids=("t1",)):
    made = baseline.record(session, message_id)
    made["message"]["content"] = [use(tool_id) for tool_id in ids]
    return baseline.line(made)


def child_line(session="s", agent="a", message_id="c1", ids=()):
    made = baseline.record(session, message_id, isSidechain=True, agentId=agent)
    if ids:
        made["message"]["content"] = [use(tool_id) for tool_id in ids]
    return baseline.line(made)


def sidecar_bytes(tool_use_id="t1", parent_agent_id=OMIT):
    made = {"toolUseId": tool_use_id}
    if parent_agent_id is not OMIT:
        made["parentAgentId"] = parent_agent_id
    return json.dumps(made).encode()


class Facts(unittest.TestCase):
    def test_sidecar_parent_agent_id_is_the_value_as_written(self):
        self.assertTrue(hasattr(records, "sidecar_parent_agent_id"), "sidecar_parent_agent_id is missing")
        cases = (
            ("text", {"parentAgentId": "b"}, "b"),
            ("empty text", {"parentAgentId": ""}, ""),
            ("a number", {"parentAgentId": 7}, 7),
            ("null", {"parentAgentId": None}, None),
            ("no such key", {"toolUseId": "t1"}, None),
        )
        for name, sidecar, wanted in cases:
            with self.subTest(name):
                made = records.sidecar_parent_agent_id(sidecar)
                self.assertEqual((type(made), made), (type(wanted), wanted))

    def test_claude_parent_layout_names_the_one_candidate(self):
        self.assertTrue(hasattr(identity, "claude_parent_layout"), "claude_parent_layout is missing")
        child = records.Layout("claude_child", "agent-a", "s", "a")

        def agent(agent_id):
            return records.Layout("claude_child", f"agent-{agent_id}", "s", agent_id)

        main = records.Layout("claude_main", "s", None, None)
        linked = (
            ("no parentAgentId", None, main),
            ("text", "b", agent("b")),
            ("two dots", "..", agent("..")),
            ("a dot in the name", "a.b", agent("a.b")),
            ("escaped characters as written", "b%:x", agent("b%:x")),
            ("256 bytes", "x" * 256, agent("x" * 256)),
            ("a euro sign", "\u20ac", agent("\u20ac")),
        )
        for name, parent_agent_id, wanted in linked:
            with self.subTest(name):
                made = identity.claude_parent_layout(child, parent_agent_id)
                self.assertEqual((type(made), made), (type(wanted), wanted))
        refused = (
            ("the child's own id", "a"),
            ("a slash", "x/y"),
            ("dots and a slash", "../x"),
            ("a leading slash", "/x"),
            ("empty", ""),
            ("blank", "   "),
            ("257 bytes", "x" * 257),
            ("a control character", "a\x01b"),
            ("a lone surrogate", "\ud800"),
            ("a number", 7),
            ("true", True),
            ("a list", ["b"]),
            ("an object", {"a": "b"}),
        )
        for name, parent_agent_id in refused:
            with self.subTest(name):
                self.assertIsNone(identity.claude_parent_layout(child, parent_agent_id))

    def test_a_session_folder_that_is_no_valid_value_gives_no_candidate(self):
        self.assertTrue(hasattr(identity, "claude_parent_layout"), "claude_parent_layout is missing")
        folders = (("a lone surrogate", "s\ud800"), ("a control character", "s\x01"), ("only blanks", "   "))
        for name, session in folders:
            for parent_agent_id in (None, "b"):
                with self.subTest(name, parent_agent_id=parent_agent_id):
                    layout = records.Layout("claude_child", "agent-a", session, "a")
                    self.assertIsNone(identity.claude_parent_layout(layout, parent_agent_id))


class Sources(baseline.Command):
    def parent(self, data=None, session="s", project="project"):
        return self.put(f"{session}.jsonl", parent_line(session) if data is None else data, project=project)

    def child(self, agent="a", session="s", folder="subagents", data=None, project="project"):
        data = child_line(session, agent) if data is None else data
        return self.put(f"{session}/{folder}/agent-{agent}.jsonl", data, project=project)

    def sidecar(self, data=None, agent="a", session="s", folder="subagents", project="project"):
        data = sidecar_bytes() if data is None else data
        return self.put(f"{session}/{folder}/agent-{agent}.meta.json", data, project=project)

    def parents(self):
        return dict(self.query("SELECT session_key, parent_session_key FROM sessions"))

    def row(self, key):
        (row,) = self.query(f"SELECT * FROM sessions WHERE session_key = '{key}'")
        return row

    def ran(self, files, inserted, pending=0):
        result = self.ingest()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout), {"files": files, "inserted_turns": inserted, "pending_files": pending})

    def closed(self, path):
        """Take every permission off `path`, giving them back when the test ends."""
        path.chmod(0)
        self.addCleanup(path.chmod, 0o644)

    def fresh(self):
        """An empty root and database of their own, inside the test's own work folder."""
        folder = Path(tempfile.mkdtemp(dir=self.work))
        self.root, self.db = folder / "root", folder / "tally.db"
        (self.root / "project").mkdir(parents=True)


class Nested(Sources):
    def test_a_chain_of_three_links_each_child_one_level_up(self):
        self.parent(data=parent_line(ids=("t-a",)))
        self.child("a", data=child_line("s", "a", "m-a", ids=("t-b",)))
        self.sidecar(sidecar_bytes("t-a"), agent="a")
        self.child("b", data=child_line("s", "b", "m-b", ids=("t-c",)))
        self.sidecar(sidecar_bytes("t-b", "a"), agent="b")
        self.child("c", data=child_line("s", "c", "m-c"))
        self.sidecar(sidecar_bytes("t-c", "b"), agent="c")
        self.ran(4, 4)
        self.assertEqual(
            self.parents(),
            {LINKED: None, "agent:s:a": LINKED, "agent:s:b": "agent:s:a", "agent:s:c": "agent:s:b"},
        )

    def test_a_parent_agent_file_that_sorts_after_its_child_gives_the_link(self):
        self.child("a", data=child_line("s", "a", "m-a"))
        self.sidecar(sidecar_bytes("t1", "z"), agent="a")
        self.put("s/subagents/agent-z.jsonl", parent_line(ids=("t1",)))
        self.ran(2, 2)
        self.assertEqual(self.parents(), {"agent:s:a": "agent:s:z", "agent:s:z": None})

    def test_two_children_in_one_workflow_folder_are_linked(self):
        folder = "subagents/workflows/wf_x"
        self.child("p", folder=folder, data=child_line("s", "p", "m-p", ids=("t1",)))
        self.child("c", folder=folder, data=child_line("s", "c", "m-c"))
        self.sidecar(sidecar_bytes("t1", "p"), agent="c", folder=folder)
        self.ran(2, 2)
        self.assertEqual(self.parents(), {"agent:s:p": None, "agent:s:c": "agent:s:p"})

    def test_an_escaped_parent_agent_id_gives_the_key_of_the_parents_own_row(self):
        self.put("s%:q/subagents/agent-p%:x.jsonl", parent_line(session="s%:q", ids=("t1",)))
        self.child("c", session="s%:q", data=child_line("s%:q", "c", "m-c"))
        self.sidecar(sidecar_bytes("t1", "p%:x"), session="s%:q", agent="c")
        self.ran(2, 2)
        self.assertEqual(
            self.parents(),
            {"agent:s%25%3Aq:c": "agent:s%25%3Aq:p%25%3Ax", "agent:s%25%3Aq:p%25%3Ax": None},
        )

    def test_a_nested_child_stored_with_no_parent_is_linked_when_its_sidecar_appears(self):
        folder = "subagents/wf_x"
        self.parent(data=parent_line(ids=("t1",)))
        self.child("p", folder=folder, data=child_line("s", "p", "m-p", ids=("t2",)))
        self.child("n", folder=folder, data=child_line("s", "n", "m-n"))
        self.ran(3, 3)
        self.assertIsNone(self.parents()["agent:s:n"])
        before = self.row("agent:s:n")
        self.sidecar(sidecar_bytes("t2", "p"), agent="n", folder=folder)
        result = self.ingest()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout)["inserted_turns"], 0)
        after = self.row("agent:s:n")
        self.assertEqual(after[2], "agent:s:p")
        self.assertEqual(after[:2] + after[3:], before[:2] + before[3:])

    def test_two_children_that_name_each_other_are_each_the_others_parent(self):
        self.child("a", data=child_line("s", "a", "m-a", ids=("t-a",)))
        self.child("b", data=child_line("s", "b", "m-b", ids=("t-b",)))
        self.sidecar(sidecar_bytes("t-b", "b"), agent="a")
        self.sidecar(sidecar_bytes("t-a", "a"), agent="b")
        self.ran(2, 2)
        self.assertEqual(self.parents(), {"agent:s:a": "agent:s:b", "agent:s:b": "agent:s:a"})


class NotLinked(Sources):
    """Accepted runs: every session's calls stored, the child's parent null."""

    def accepted_null(self):
        result = self.ingest()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        parents = self.parents()
        self.assertEqual(set(parents.values()), {None}, parents)
        self.assertEqual(self.row("agent:s:a")[6], 1)  # call_count

    def test_a_parent_agent_id_that_gives_no_candidate_links_nothing(self):
        cases = (
            ("a missing agent", sidecar_bytes("t1", "z")),
            ("a number", sidecar_bytes("t1", 7)),
            ("the child's own id", sidecar_bytes("t1", "a")),
            ("a slash", sidecar_bytes("t1", "x/y")),
        )
        for name, data in cases:
            with self.subTest(name):
                self.fresh()
                self.parent(data=parent_line(ids=("t1",)))
                self.child("a", data=child_line("s", "a", "m-a"))
                self.sidecar(data, agent="a")
                self.accepted_null()
                self.assertEqual(self.query("SELECT count(*) FROM sessions"), [(2,)])

    def test_a_candidate_file_that_holds_no_unique_call_pins_unchanged_behaviour(self):
        def path_joining():
            self.child("a", data=child_line("s", "a", "m-a"))
            (self.root / "project" / "s" / "subagents" / "agent-x").mkdir()
            self.put("s/subagents/agent-c.jsonl", parent_line(ids=("t1",)))
            self.sidecar(sidecar_bytes("t1", "x/../agent-c"), agent="a")

        def own_id():
            self.child("a", data=child_line("s", "a", "m-a", ids=("t1",)))
            self.sidecar(sidecar_bytes("t1", "a"), agent="a")

        def no_such_file():
            self.child("a")
            self.sidecar(sidecar_bytes("t1", "z"), agent="a")

        def a_link():
            target = self.work / "target.jsonl"
            target.write_bytes(parent_line(ids=("t1",)))
            self.child("a")
            (self.root / "project" / "s" / "subagents" / "agent-z.jsonl").symlink_to(target)
            self.sidecar(sidecar_bytes("t1", "z"), agent="a")

        def a_folder():
            self.child("a")
            (self.root / "project" / "s" / "subagents" / "agent-z.jsonl").mkdir()
            self.sidecar(sidecar_bytes("t1", "z"), agent="a")

        def no_call_in_the_file():
            self.child("a")
            self.put("s/subagents/agent-z.jsonl", child_line("s", "z", "m-z"))
            self.sidecar(sidecar_bytes("t1", "z"), agent="a")

        def two_messages_with_the_call():
            self.child("a")
            self.put(
                "s/subagents/agent-z.jsonl",
                parent_line(ids=("t1",)) + parent_line(message_id="p2", ids=("t1",)),
            )
            self.sidecar(sidecar_bytes("t1", "z"), agent="a")

        def a_call_in_another_folder():
            self.child("a")
            self.put("s/subagents/wf/agent-z.jsonl", parent_line(ids=("t1",)))
            self.sidecar(sidecar_bytes("t1", "z"), agent="a")

        cases = (
            ("a name that would reach a call if joined as a path", path_joining),
            ("the child's own id where the child's own file holds the call", own_id),
            ("no such file", no_such_file),
            ("a link to a file holding the call", a_link),
            ("a folder", a_folder),
            ("a file without the call", no_call_in_the_file),
            ("two messages with the call", two_messages_with_the_call),
            ("the call in an agent file in another folder", a_call_in_another_folder),
        )
        for name, build in cases:
            with self.subTest(name):
                self.fresh()
                build()
                self.accepted_null()


class Encoding(Sources):
    """Runs under LC_ALL=C and PYTHONUTF8=0, where the filesystem encoding is ascii."""

    def ascii_env(self):
        env = environment.git_environment(os.environ, os.devnull)
        env["PYTHONPATH"] = str(baseline.ROOT)
        env["LC_ALL"] = "C"
        env["PYTHONUTF8"] = "0"
        return env

    def run_python(self, *code):
        return subprocess.run(
            [sys.executable, "-B", *code],
            capture_output=True,
            text=True,
            cwd=self.work,
            env=self.ascii_env(),
            timeout=60,
        )

    def python_reports_ascii(self):
        result = self.run_python("-c", "import sys; print(sys.getfilesystemencoding())")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "ascii"))

    def ingest_ascii(self):
        return self.run_python(
            "-m", "tally.shell.cli", "ingest", "--source", "claude", "--root", str(self.root), "--db", str(self.db)
        )

    def test_a_parent_agent_id_the_filesystem_encoding_cannot_hold_links_nothing(self):
        self.python_reports_ascii()
        self.parent(data=parent_line(ids=("t1",)))
        self.child("a", data=child_line("s", "a", "m-a"))
        self.sidecar(sidecar_bytes("t1", "\u20ac"), agent="a")
        result = self.ingest_ascii()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(self.parents(), {LINKED: None, "agent:s:a": None})
        self.assertEqual(self.query("SELECT min(call_count), count(*) FROM sessions"), [(1, 2)])

    def test_a_direct_child_in_a_session_folder_the_ascii_filesystem_cannot_hold(self):
        self.python_reports_ascii()
        session = "s\u00e9"
        self.put(f"{session}.jsonl", parent_line(session=session, ids=("t1",)))
        self.child("a", session=session)
        self.ran(2, 2)
        before = self.everything()
        self.sidecar(session=session)
        result = self.ingest_ascii()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout)["inserted_turns"], 0)
        self.assertEqual(self.everything(), before)

    def test_a_nested_child_in_a_session_folder_the_ascii_filesystem_cannot_hold_pins_unchanged_behaviour(self):
        self.python_reports_ascii()
        session = "s\u00e9"
        self.child("a", session=session, folder="subagents/wf")
        self.ran(1, 1)
        before = self.everything()
        self.sidecar(sidecar_bytes("t1", "p"), session=session, folder="subagents/wf")
        result = self.ingest_ascii()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout)["inserted_turns"], 0)
        self.assertEqual(self.everything(), before)


class ScansAndRefusals(Sources):
    def read(self, child, layout, scans):
        self.assertEqual(len(inspect.signature(ingest.read_claude_parent).parameters), 3)
        return ingest.read_claude_parent(child, layout, scans)

    def test_an_unreadable_parent_agent_file_sorting_after_its_child_refuses_both(self):
        self.parent(data=parent_line(ids=("t1",)))
        self.child("a", data=child_line("s", "a", "m-a"))
        self.sidecar(sidecar_bytes("t1", "b"), agent="a")
        unreadable = self.put("s/subagents/agent-b.jsonl", parent_line(ids=("t1",)))
        self.closed(unreadable)
        result = self.ingest()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(json.loads(result.stdout)["refused_files"], {"IO_ERROR": 2})
        self.assertEqual(
            [line.split(": ")[1] for line in result.stderr.splitlines()], ["IO_ERROR file=2", "IO_ERROR file=3"]
        )
        self.assertEqual(self.query("SELECT session_key, parent_session_key FROM sessions"), [(LINKED, None)])

    def test_two_children_naming_one_parent_agent_share_one_scan(self):
        parent = self.put("s/subagents/agent-p.jsonl", parent_line(ids=("t1",)))
        first = self.child("a", data=child_line("s", "a", "m-a"))
        self.sidecar(sidecar_bytes("t1", "p"), agent="a")
        second = self.child("b", data=child_line("s", "b", "m-b"))
        self.sidecar(sidecar_bytes("t1", "p"), agent="b")
        scans = {}
        layout_a = records.Layout("claude_child", "agent-a", "s", "a")
        layout_b = records.Layout("claude_child", "agent-b", "s", "b")
        self.assertEqual(self.read(first, layout_a, scans), "agent:s:p")
        parent.unlink()
        self.assertEqual(self.read(second, layout_b, scans), "agent:s:p")
        self.assertEqual(len(scans), 1)


if __name__ == "__main__":
    unittest.main()
