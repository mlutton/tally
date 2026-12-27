"""How a Claude child is linked to its parent: by the sidecar's `toolUseId` and the parent's `Agent` call.

The core is tested by value, the linking through the command, and the parent reader in process. A test whose
name says it pins unchanged behaviour passes on the base too.
"""

import inspect
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path

from tally.core import identity, records
from tally.shell import ingest
from tests.by_value import test_tally_baseline as baseline

LIMIT = baseline.LINE_LIMIT
LINKED = "session:s"


def use(tool_id, name="Agent", kind="tool_use"):
    return {"type": kind, "id": tool_id, "name": name, "input": {}}


def parent_line(session="s", message_id="p1", ids=("t1",)):
    made = baseline.record(session, message_id)
    made["message"]["content"] = [use(tool_id) for tool_id in ids]
    return baseline.line(made)


def child_line(session="s", agent="a", message_id="c1"):
    return baseline.line(baseline.record(session, message_id, isSidechain=True, agentId=agent))


def sidecar_bytes(tool_id="t1", size=None):
    """A sidecar naming `tool_id`; with `size`, padded to exactly that many bytes."""
    made = {"toolUseId": tool_id}
    if size is not None:
        made["pad"] = ""
        made["pad"] = "x" * (size - len(json.dumps(made)))
    return json.dumps(made).encode()


def bind_socket(path):
    """A unix socket file at `path`, bound from its folder because a socket's address is short."""
    here = os.getcwd()
    os.chdir(path.parent)
    try:
        with socket.socket(socket.AF_UNIX) as made:
            made.bind(path.name)
    finally:
        os.chdir(here)


class Core(unittest.TestCase):
    def test_only_valid_agent_uses_of_an_assistant_message_are_invocations(self):
        def message(**changes):
            made = {"id": "m1", "content": [use("t1")]}
            made.update(changes)
            return made

        mixed = [
            use("t1"),
            use("bash", name="Bash"),
            use("text", kind="text"),
            "not an object",
            use(7),
            use("   "),
            use("x" * 257),
            use("t2"),
        ]
        two = (records.AgentInvocation("t1", "m1"), records.AgentInvocation("t2", "m1"))
        cases = (
            ("two valid uses among others", {"type": "assistant", "message": message(content=mixed)}, two),
            ("a user record", {"type": "user", "message": message()}, ()),
            ("no message id", {"type": "assistant", "message": {"content": [use("t1")]}}, ()),
            ("a number as message id", {"type": "assistant", "message": message(id=7)}, ()),
            ("a blank message id", {"type": "assistant", "message": message(id="  ")}, ()),
            ("text content", {"type": "assistant", "message": message(content="Agent")}, ()),
            ("a text message", {"type": "assistant", "message": "Agent"}, ()),
        )
        for name, record, wanted in cases:
            with self.subTest(name):
                made = records.project_agent_invocations(record)
                self.assertEqual((type(made), made), (tuple, wanted))

    def test_a_parent_is_chosen_only_on_one_distinct_match(self):
        one, other = records.AgentInvocation("t1", "m1"), records.AgentInvocation("t2", "m1")
        second = records.AgentInvocation("t1", "m2")
        cases = (
            ("one match", "t1", (one,), LINKED),
            ("the same pair twice", "t1", (one, one), LINKED),
            ("a match beside another id", "t1", (one, other), LINKED),
            ("no invocations", "t1", (), None),
            ("two message ids", "t1", (one, second), None),
            ("another id", "t9", (one,), None),
            ("no sidecar id", None, (one,), None),
        )
        for name, tool_id, matches, wanted in cases:
            with self.subTest(name):
                self.assertEqual(identity.claude_parent(LINKED, tool_id, matches), wanted)

    def test_a_sidecar_gives_only_a_text_tool_use_id(self):
        self.assertTrue(hasattr(records, "sidecar_tool_use_id"), "sidecar_tool_use_id is missing")
        cases = (
            ("text", {"toolUseId": "t1"}, "t1"),
            ("a number", {"toolUseId": 7}, None),
            ("no such key", {"other": "t1"}, None),
        )
        for name, sidecar, wanted in cases:
            with self.subTest(name):
                self.assertEqual(records.sidecar_tool_use_id(sidecar), wanted)

    def test_the_session_folder_is_the_topmost_one_that_holds_subagents(self):
        self.assertTrue(hasattr(identity, "session_folder_level"), "session_folder_level is missing")
        cases = (
            ("directly in subagents", ("subagents", "s", "project"), 1),
            ("in a workflow folder", ("wf", "workflows", "subagents", "s", "project"), 3),
            ("an inner folder named as the session", ("subagents", "s", "subagents", "s", "project"), 3),
            ("no subagents folder", ("other", "s", "project"), None),
            ("another session", ("subagents", "t", "project"), None),
        )
        for name, folder_names, wanted in cases:
            with self.subTest(name):
                self.assertEqual(identity.session_folder_level(folder_names, "s"), wanted)

    def test_only_a_child_with_no_parent_wants_one(self):
        self.assertTrue(hasattr(identity, "wants_parent"), "wants_parent is missing")
        cases = (
            ("a child with none", "claude_child", None, True),
            ("a child with one", "claude_child", LINKED, False),
            ("a main file", "claude_main", None, False),
            ("a rollout", "codex_rollout", None, False),
        )
        for name, kind, parent_key, wanted in cases:
            with self.subTest(name):
                layout = records.Layout(kind, "stem", "s", "a")
                self.assertIs(identity.wants_parent(layout, parent_key), wanted)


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


class Linking(Sources):
    def test_a_stored_child_is_linked_when_its_parent_grows_and_nothing_else_changes(self):
        parent = self.parent(data=baseline.line(baseline.record("s", "p0")))
        self.child()
        self.sidecar()
        self.ran(2, 2)
        before = self.row("agent:s:a")
        with parent.open("ab") as handle:
            handle.write(parent_line())
        self.ran(2, 1)
        after = self.row("agent:s:a")
        self.assertEqual(after[2], LINKED)
        self.assertEqual(after[:2] + after[3:], before[:2] + before[3:])

    def test_a_child_stored_before_its_sidecar_is_linked_and_its_fragment_stays_pending(self):
        self.parent()
        self.child(data=child_line() + b'{"type":')
        self.ran(2, 2, pending=1)
        self.sidecar()
        self.ran(2, 0, pending=1)
        self.assertEqual(self.parents()["agent:s:a"], LINKED)

    def test_a_stored_link_is_never_looked_for_again(self):
        self.parent()
        child = self.child()
        sidecar = self.sidecar()
        self.ran(2, 2)
        self.assertEqual(self.parents()["agent:s:a"], LINKED)
        self.closed(sidecar)
        self.ran(2, 0)
        with child.open("ab") as handle:
            handle.write(child_line(message_id="c2"))
        self.ran(2, 1)
        self.assertEqual(self.parents()["agent:s:a"], LINKED)

    def test_a_workflow_child_is_linked(self):
        self.parent()
        self.child(folder="subagents/workflows/wf_x")
        self.sidecar(folder="subagents/workflows/wf_x")
        self.ran(2, 2)
        self.assertEqual(self.parents(), {LINKED: None, "agent:s:a": LINKED})

    def test_two_invocations_link_two_children(self):
        self.parent(data=parent_line(ids=("t1", "t2")))
        for agent, tool_id in (("a", "t1"), ("b", "t2")):
            self.child(agent)
            self.sidecar(sidecar_bytes(tool_id), agent=agent)
        self.ran(3, 3)
        self.assertEqual(self.parents(), {LINKED: None, "agent:s:a": LINKED, "agent:s:b": LINKED})

    def test_the_parent_key_is_escaped_like_the_main_files_own_key(self):
        self.parent(session="s%:q")
        self.child(session="s%:q")
        self.sidecar(session="s%:q")
        self.ran(2, 2)
        self.assertEqual(self.parents()["agent:s%25%3Aq:a"], "session:s%25%3Aq")

    def test_a_sidecar_of_exactly_the_line_limit_links(self):
        self.parent()
        self.child()
        data = sidecar_bytes(size=LIMIT)
        self.assertEqual(len(data), LIMIT)
        self.sidecar(data)
        self.ran(2, 2)
        self.assertEqual(self.parents()["agent:s:a"], LINKED)

    def test_a_stored_child_that_grows_is_linked_once_its_sidecar_appears(self):
        self.parent()
        child = self.child()
        self.ran(2, 2)
        self.sidecar()
        with child.open("ab") as handle:
            handle.write(child_line(message_id="c2"))
        self.ran(2, 1)
        self.assertEqual(self.parents()["agent:s:a"], LINKED)


class Unlinked(Sources):
    """Each case is accepted, stores every session's calls and leaves every parent null."""

    def check(self, name, build, sessions):
        with self.subTest(name):
            folder = Path(tempfile.mkdtemp(dir=self.work))
            self.root, self.db = folder / "root", folder / "tally.db"
            (self.root / "project").mkdir(parents=True)
            build()
            result = self.ingest()
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            self.assertEqual(self.parents(), dict.fromkeys(sessions))
            self.assertEqual(self.query("SELECT min(call_count), count(*) FROM sessions"), [(1, len(sessions))])

    def outside(self, data):
        path = self.root.parent / "target"
        path.write_bytes(data)
        return path

    def at(self, name):
        path = self.root / "project" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def test_a_sidecar_that_names_no_call_pins_unchanged_behaviour(self):
        meta = "s/subagents/agent-a.meta.json"
        cases = (
            ("absent", lambda: None),
            ("not JSON", lambda: self.sidecar(b"not json")),
            ("a list", lambda: self.sidecar(b'["t1"]')),
            ("a duplicate key", lambda: self.sidecar(b'{"toolUseId":"t1","toolUseId":"t1"}')),
            ("a number as toolUseId", lambda: self.sidecar(b'{"toolUseId":7}')),
            ("no toolUseId", lambda: self.sidecar(b'{"other":"t1"}')),
            ("an unmatched id", lambda: self.sidecar(sidecar_bytes("t9"))),
            ("over the limit", lambda: self.sidecar(sidecar_bytes(size=LIMIT + 1))),
            ("a link", lambda: self.at(meta).symlink_to(self.outside(sidecar_bytes()))),
            ("a pipe", lambda: os.mkfifo(self.at(meta))),
            ("a socket", lambda: bind_socket(self.at(meta))),
            ("a folder", lambda: self.at(meta).mkdir()),
        )
        for name, make in cases:

            def build(make=make):
                self.parent()
                self.child()
                make()

            self.check(name, build, (LINKED, "agent:s:a"))

    def test_a_parent_file_that_is_no_regular_file_pins_unchanged_behaviour(self):
        cases = (
            ("absent", lambda: None),
            ("a link", lambda: self.at("s.jsonl").symlink_to(self.outside(parent_line()))),
            ("a socket", lambda: bind_socket(self.at("s.jsonl"))),
            ("a folder", lambda: self.at("s.jsonl").mkdir()),
        )
        for name, make in cases:

            def build(make=make):
                self.child()
                self.sidecar()
                make()

            self.check(name, build, ("agent:s:a",))

    def test_a_call_outside_the_main_file_pins_unchanged_behaviour(self):
        def nested():
            self.parent(data=baseline.line(baseline.record("s", "p0")))
            made = baseline.record("s", "c1", isSidechain=True, agentId="a")
            made["message"]["content"] = [use("t2")]
            self.child(data=baseline.line(made))
            self.child("b")
            self.sidecar(sidecar_bytes("t2"), agent="b")

        def other_project():
            self.parent()
            self.child(project="other")
            self.sidecar(project="other")

        def inner_session_name():
            self.child(folder="subagents/s/subagents")
            self.sidecar(folder="subagents/s/subagents")
            self.put("s/subagents/s.jsonl", parent_line())

        self.check("a nested child", nested, (LINKED, "agent:s:a", "agent:s:b"))
        self.check("another project's session", other_project, (LINKED, "agent:s:a"))
        self.check("an inner folder named as the session", inner_session_name, ("agent:s:a",))

    def test_a_name_too_long_to_exist_pins_unchanged_behaviour(self):
        agent, session = "a" * 241, "s" * 250

        def long_agent():
            self.parent()
            self.child(agent)

        def long_session():
            self.child(session=session)
            self.sidecar(session=session)

        self.check("a sidecar name", long_agent, (LINKED, f"agent:s:{agent}"))
        self.check("a parent file name", long_session, (f"agent:{session}:a",))


class Unreadable(Sources):
    def test_a_new_child_with_an_unreadable_sidecar_stops_the_run(self):
        self.parent()
        self.child()
        self.closed(self.sidecar())
        self.refused(self.ingest(), "IO_ERROR", 2)
        self.assertEqual(self.parents(), {LINKED: None})

    def test_a_stored_child_with_an_unreadable_sidecar_stops_the_run(self):
        self.parent()
        self.child()
        self.ran(2, 2)
        before = self.everything()
        self.closed(self.sidecar())
        self.refused(self.ingest(), "IO_ERROR", 2)
        self.assertEqual(self.everything(), before)


class Reader(Sources):
    LAYOUT = records.Layout("claude_child", "agent-a", "s", "a")

    def read(self, child, scans):
        self.assertEqual(len(inspect.signature(ingest.read_claude_parent).parameters), 3)
        return ingest.read_claude_parent(child, self.LAYOUT, scans)

    def test_a_parent_file_is_read_once_for_one_scans(self):
        parent = self.parent()
        child = self.child()
        self.sidecar()
        scans = {}
        self.assertEqual(self.read(child, scans), LINKED)
        parent.unlink()
        self.assertEqual(self.read(child, scans), LINKED)

    def test_only_complete_lines_that_decode_give_a_link(self):
        child = self.child()
        self.sidecar()
        for name, data, wanted in (
            ("after a line that is not JSON", b"not json\n" + parent_line(), LINKED),
            ("with no newline", parent_line().removesuffix(b"\n"), None),
        ):
            with self.subTest(name):
                self.parent(data=data)
                self.assertEqual(self.read(child, {}), wanted)

    def test_an_unreadable_parent_file_is_raised(self):
        parent = self.parent()
        child = self.child()
        self.sidecar()
        self.closed(parent)
        self.assertEqual(len(inspect.signature(ingest.read_claude_parent).parameters), 3)
        with self.assertRaises(PermissionError):
            self.read(child, {})


if __name__ == "__main__":
    unittest.main()
