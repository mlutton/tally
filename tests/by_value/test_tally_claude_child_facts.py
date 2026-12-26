"""Claude subagent files: which are found, what each is keyed as, and what they leave alone.

The key is tested by value and the discovery and storage through the command. A test whose name says it
pins behaviour passes on the base too.
"""

import os
import unittest
from pathlib import Path

from tally.core import records
from tally.core.identity import session_identity
from tests.by_value import test_tally_baseline as baseline

BAD = b"not json\n"


def facts(native_id, agent_id=None, sidechain=False):
    return records.IdentityFacts(native_id, None, agent_id, sidechain, None)


def layout(parent, agent):
    return records.Layout("claude_child", f"agent-{agent}", parent, agent)


def child(session, agent, message_id="m1"):
    return baseline.line(baseline.record(session, message_id, isSidechain=True, agentId=agent))


# name, parent folder, agent in the file name, the record's facts, the key
KEYED = (
    ("no agentId", "s", "a", facts("s"), "agent:s:a"),
    ("the file's agentId", "s", "a", facts("s", "a"), "agent:s:a"),
    ("a sidechain record", "s", "a", facts("s", sidechain=True), "agent:s:a"),
    ("a name of 256 bytes", "s", "a" * 256, facts("s"), "agent:s:" + "a" * 256),
    ("separators in both parts", "p%:q", "a:%b", facts("p%:q", "a:%b"), "agent:p%25%3Aq:a%3A%25b"),
)

# name, source, parent folder, agent in the file name, the record's facts
REFUSED = (
    ("another sessionId", "claude", "s", "a", facts("other")),
    ("another agentId", "claude", "s", "a", facts("s", "b")),
    ("an empty name", "claude", "s", "", facts("s")),
    ("a blank name", "claude", "s", "   ", facts("s")),
    ("a name with a control character", "claude", "s", "a\x01b", facts("s")),
    ("a name of 257 bytes", "claude", "s", "a" * 257, facts("s")),
    ("a name with a lone surrogate", "claude", "s", "a\udcff", facts("s")),
    ("the codex source", "codex", "s", "a", facts("s")),
)


class Keys(unittest.TestCase):
    def check(self, source, parent, agent, held, kind, fields):
        made = session_identity(source, layout(parent, agent), held)
        self.assertEqual((type(made), tuple(made)), (kind, fields))

    def test_a_child_is_keyed_by_its_parent_and_its_agent_with_no_parent_key(self):
        for name, parent, agent, held, key in KEYED:
            with self.subTest(name):
                self.check("claude", parent, agent, held, records.SessionIdentity, (key, None))

    def test_a_child_that_disagrees_is_refused_pins_unchanged_behaviour(self):
        for name, source, parent, agent, held in REFUSED:
            with self.subTest(name):
                self.check(source, parent, agent, held, records.Error, ("INVALID_IDENTITY",))


class Stored(baseline.Command):
    def keys(self):
        return [row[0] for row in self.query("SELECT session_key FROM sessions ORDER BY session_key")]

    def test_children_are_found_at_any_depth_without_a_parent_file(self):
        for name, agent in (
            ("s/subagents/agent-a.jsonl", "a"),
            ("s/subagents/workflows/wf_x/agent-b.jsonl", "b"),
            ("s/subagents/workflows/wf_x/inner/agent-c.jsonl", "c"),
        ):
            self.put(name, child("s", agent))
        self.accepted(self.ingest(), 3, 3)
        self.assertEqual(self.keys(), ["agent:s:a", "agent:s:b", "agent:s:c"])

    def test_only_regular_agent_files_below_a_real_subagents_folder_are_read(self):
        self.put("s/subagents/agent-a.jsonl", child("s", "a"))
        for name in (
            "s/subagents/agent-a.meta.json",
            "s/subagents/workflows/wf_x/journal.jsonl",
            "s/subagents/other.jsonl",
            "s/subagents/model-calls/calls.jsonl.record",
            "s/agent-x.jsonl",
            "s/other/agent-x.jsonl",
        ):
            self.put(name, BAD)
        outside = self.work / "outside"
        self.put("agent-z.jsonl", BAD, root=outside, project="folder")
        self.put("subagents/agent-z.jsonl", BAD, root=outside, project="session")
        os.mkfifo(self.root / "project" / "s" / "subagents" / "agent-pipe.jsonl")
        (self.root / "project" / "s" / "subagents" / "agent-link.jsonl").symlink_to(outside / "folder" / "agent-z.jsonl")
        (self.root / "project" / "s" / "subagents" / "linked").symlink_to(outside / "folder")
        (self.root / "project" / "t").mkdir()
        (self.root / "project" / "t" / "subagents").symlink_to(outside / "folder")
        (self.root / "project" / "u").symlink_to(outside / "session")
        self.accepted(self.ingest(), 1, 1)
        self.assertEqual(self.keys(), ["agent:s:a"])

    def test_one_agent_name_in_two_folders_of_a_session_is_refused(self):
        self.put("s/subagents/agent-a.jsonl", child("s", "a"))
        self.put("s/subagents/workflows/wf_x/agent-a.jsonl", child("s", "a", "m2"))
        self.refused(self.ingest(), "INVALID_IDENTITY", 2)

    def test_a_folder_that_cannot_be_listed_stops_the_run_before_any_row(self):
        for name, closed in (("below subagents", "s/subagents/workflows"), ("a session folder", "s")):
            with self.subTest(name):
                root = Path(self.work / name)
                self.put("base.jsonl", self.baseline_bytes(), root=root)
                self.put("s/subagents/workflows/agent-a.jsonl", child("s", "a"), root=root)
                folder = root / "project" / closed
                folder.chmod(0)
                try:
                    result = self.ingest(root=root, db=self.work / f"{name}.db")
                finally:
                    folder.chmod(0o755)
                self.refused(result, "IO_ERROR", 0)
                self.assertFalse((self.work / f"{name}.db").exists())

    def test_main_and_child_files_are_read_as_one_list_in_path_order(self):
        self.put("s/subagents/agent-a.jsonl", child("s", "a"))
        self.put("t.jsonl", BAD)
        self.refused(self.ingest(), "INVALID_LINE", 2)
        self.assertEqual(self.keys(), ["agent:s:a"])

    def test_a_new_child_is_counted_and_its_parents_row_is_left_as_it_was(self):
        self.put("s.jsonl", baseline.line(baseline.record("s")))
        self.accepted(self.ingest(), 1, 1)
        parent = self.query("SELECT * FROM sessions")
        self.put("s/subagents/agent-a.jsonl", child("s", "a"))
        self.accepted(self.ingest(), 2, 1)
        self.assertEqual(self.query("SELECT * FROM sessions WHERE session_key = 'session:s'"), parent)

    def test_a_child_that_names_another_session_or_agent_refuses_only_itself(self):
        for name, data in (("session", child("other", "a")), ("agent", child("s", "b"))):
            with self.subTest(name):
                root, db = self.work / name, self.work / f"{name}.db"
                self.put("s.jsonl", baseline.line(baseline.record("s")), root=root)
                self.put("s/subagents/agent-a.jsonl", data, root=root)
                self.refused(self.ingest(root=root, db=db), "INVALID_IDENTITY", 2)
                self.assertEqual(self.query("SELECT session_key FROM sessions", db), [("session:s",)])


if __name__ == "__main__":
    unittest.main()
