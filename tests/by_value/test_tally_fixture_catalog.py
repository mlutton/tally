"""The worked examples are the bytes the specification gives, their expected rows hang together,
and each task's template is ready to copy.

This holds whatever the ingester can do so far: the command runs only on examples whose behaviour
is already final.
"""

import ast
import contextlib
import hashlib
import inspect
import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from tests.by_value import tally_examples as examples
from tests.by_value import test_no_test_passes_the_callers_environment as environment_guard

JOIN = "2040/01/01/rollout-demo-join.jsonl"
AGENT = "project/parent/subagents/agent-"
BASE_LINE = (269, "799ad5d829902d0b09124d3a3db69c587930f5b1e80990190ee030f46d8c1cbe")
JOINED = (941, "d9fceda0b6f861af7682a5da33cc843b96257ae2b813e68ee22b3f81770606f4")
# example: {source file: (bytes, sha256)}. Pinned from docs/spec.md, "Worked examples".
SOURCES = {
    "baseline-single": {
        "project/base.jsonl": (269, "231e39241af15fb31d912c101f09db7f318be616a57a42fb9715942ea75dd16c"),
    },
    "claude-blocks": {
        "project/blocks.jsonl": (867, "1c73a1d922c430de01a97c3a41764232778887d2b8ce2515d60c2a702860679f"),
    },
    "claude-synthetic": {
        "project/synth.jsonl": (545, "ec0f82a3156f3bc665ba88af0675bdd3d66a1bb1c268e654e67238bb797b0539"),
    },
    "claude-child": {
        "project/parent.jsonl": (625, "d5cc6f211071c28b8ba1f6b0c17e638fe8debe7c24d1209f4f7844dfd6004acb"),
        AGENT + "tiny.jsonl": (307, "46c1232bfac587a2cd474b57d7d4a2f8305e1a9b6ca01d215e3b73f0957a26c1"),
        AGENT + "tiny.meta.json": (26, "5613384b264933cd3e93f3f980c026c7230a0de799492c193de9de5f542ed29d"),
        AGENT + "loose.jsonl": (308, "30abbae0f874d718f264a6c0d549d423ddbb9464436a32f575abc78331ee2fc6"),
        AGENT + "loose.meta.json": (27, "bc7ca73fc260e7c627a06a4e8c811b402027362b3501c01fd3ff2c8bec371fe9"),
    },
    "claude-attachment": {
        "project/attach.jsonl": (827, "9eceec97208b5947083dda2a76104e0cb88db3e87ae88c47320d306c4943d465"),
    },
    "claude-resume": {
        "project/resume.jsonl": (1298, "5d21f8e8a8d6cc7031949e76534c84837d74cca88e2452ff0e8f75af5f488d56"),
    },
    "partial-line": {
        "unterminated/project/partial.jsonl": (543, "e41efa003a10e973bf3de4fc5c28cbd386f69974bddd7b17e413d9861b61aed6"),
        "cut-object/project/partial.jsonl": (284, "de9da9f974ac3cbb892446d18ec07387f5654154537864725de3859e5276d115"),
    },
    "grew-file": {
        "snapshot-a/project/grow.jsonl": BASE_LINE,
        "snapshot-b/project/grow.jsonl": (825, "7aedad9418b07a553b4a2f26496d3b52450da0641030c2d7c25d90ece07ebbe5"),
    },
    "codex-deltas": {
        "2040/01/01/rollout-demo-delta.jsonl": (2384, "8ea230c6e958fc7115df5be940aa24e452c805fe21bfff6e7fea6bc1d4a9150b"),
    },
    "codex-context": {JOIN: JOINED},
    "replaced-file": {"snapshot-a/project/grow.jsonl": BASE_LINE, "snapshot-b/project/grow.jsonl": BASE_LINE},
    "truncated-file": {
        "snapshot-a/project/grow.jsonl": BASE_LINE,
        "snapshot-b/project/grow.jsonl": (0, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
    },
    "codex-grew-file": {
        "snapshot-a/" + JOIN: (817, "d67a8cf55513356c644d55453376643cfffb1996575e9d9284800cb122f25528"),
        "snapshot-b/" + JOIN: JOINED,
    },
}
TASKS = (
    "skip_synthetic", "duplicate_blocks", "claude_rollups", "claude_child", "claude_parent_link", "claude_lineage",
    "codex_deltas", "codex_context", "codex_model_backfill", "complete_lines", "append_progress",
)
NO_FINAL_NEWLINE = {
    ("partial-line", "unterminated/project/partial.jsonl"),
    ("partial-line", "cut-object/project/partial.jsonl"),
    ("truncated-file", "snapshot-b/project/grow.jsonl"),
}
PARTIAL_OFFSET = 272


def require_examples(test):
    """Fails by assertion, not by error, where the examples are not there."""
    test.assertTrue((examples.DATA / "claude-blocks").is_dir(), "the worked examples are missing")


class Bytes(unittest.TestCase):
    def setUp(self):
        require_examples(self)

    def test_the_folders_and_their_files(self):
        self.assertEqual(sorted(path.name for path in examples.DATA.iterdir()), sorted([*SOURCES, "templates"]))
        for example, files in SOURCES.items():
            with self.subTest(example):
                folder = examples.DATA / example
                found = [path.relative_to(folder).as_posix() for path in folder.rglob("*") if not path.is_dir()]
                self.assertEqual(sorted(found), sorted([*files, "expected.json"]))
        self.assertEqual(
            sorted(path.name for path in (examples.DATA / "templates").iterdir()),
            sorted(f"test_tally_{task}.py.in" for task in TASKS),
        )

    def test_each_source_file_is_the_specified_bytes(self):
        for example, files in SOURCES.items():
            for name, (size, digest) in files.items():
                with self.subTest(example=example, file=name):
                    data = (examples.DATA / example / name).read_bytes()
                    self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (size, digest))

    def test_each_line_file_ends_as_the_specification_says(self):
        for example, files in SOURCES.items():
            for name in files:
                if name.endswith(".jsonl"):
                    with self.subTest(example=example, file=name):
                        data = (examples.DATA / example / name).read_bytes()
                        self.assertEqual(data.endswith(b"\n"), (example, name) not in NO_FINAL_NEWLINE)

    def test_the_first_growth_snapshot_starts_the_second(self):
        for example, name in (("grew-file", "project/grow.jsonl"), ("codex-grew-file", JOIN)):
            with self.subTest(example):
                first = (examples.DATA / example / "snapshot-a" / name).read_bytes()
                second = (examples.DATA / example / "snapshot-b" / name).read_bytes()
                self.assertTrue(second.startswith(first) and len(second) > len(first))


class Expectations(unittest.TestCase):
    def setUp(self):
        require_examples(self)

    def steps(self):
        """Every step of every example, with the one before it in the same case."""
        for example in SOURCES:
            for case in examples.load(example)["cases"]:
                previous = None
                for step in case["steps"]:
                    yield example, case["label"], previous, step
                    previous = step

    def test_each_expected_file_has_the_layout(self):
        for example in SOURCES:
            with self.subTest(example):
                expected = examples.load(example)
                self.assertEqual(examples.layout_errors(expected), [])
                self.assertEqual(expected["source"], "codex" if example.startswith("codex") else "claude")

    def test_each_session_row_is_the_fold_of_its_turn_rows(self):
        for example, case, _, step in self.steps():
            with self.subTest(example=example, case=case, step=step["label"]):
                keys = [row["session_key"] for row in step["sessions"]]
                self.assertEqual(keys, sorted(set(keys)))
                calls = [(row["session_key"], row["call_key"]) for row in step["turns"]]
                self.assertEqual(calls, sorted(set(calls)))
                self.assertLessEqual({key for key, _ in calls}, set(keys))
                for session in step["sessions"]:
                    folded = examples.fold([row for row in step["turns"] if row["session_key"] == session["session_key"]])
                    self.assertEqual({column: session[column] for column in folded}, folded)

    def test_each_offset_is_past_the_last_newline_of_the_file_read(self):
        installed = {}
        for example, case, previous, step in self.steps():
            if previous is None:
                installed = {}
            if "from" in step:
                folder = examples.DATA / example / step["from"]
                for path, name in examples.snapshot_files(folder):
                    installed[name] = path.read_bytes()
            if step["run"]["exit"] != 0:
                continue
            with self.subTest(example=example, case=case, step=step["label"]):
                for session in step["sessions"]:
                    data = installed[session["file"]]
                    offset = PARTIAL_OFFSET if example == "partial-line" else len(data)
                    self.assertEqual((session["next_offset"], data.rfind(b"\n") + 1), (offset, offset))

    def test_a_refused_or_unchanged_step_repeats_the_rows_before_it(self):
        for example, case, previous, step in self.steps():
            if examples.leaves_rows(step):
                with self.subTest(example=example, case=case, step=step["label"]):
                    self.assertEqual((step["sessions"], step["turns"]), (previous["sessions"], previous["turns"]))

    def test_the_layout_check_names_what_is_wrong(self):
        good = examples.load("grew-file")
        self.assertEqual(examples.layout_errors(good), [])
        for name, change in (
            ("a missing source", lambda made: made.pop("source")),
            ("an unknown operation", lambda made: made["cases"][0]["steps"][1].update(operation="move")),
            ("no from", lambda made: made["cases"][0]["steps"][1].pop("from")),
            ("an install that is not first", lambda made: made["cases"][0]["steps"][1].update(operation="install")),
            ("a short run", lambda made: made["cases"][0]["steps"][0]["run"].pop("files")),
            ("a column missing", lambda made: made["cases"][0]["steps"][0]["turns"][0].pop("model")),
            ("four counts", lambda made: made["cases"][0]["steps"][0]["sessions"][0]["counts"].pop()),
            ("a label that is a number", lambda made: made["cases"][0].update(label=1)),
            ("a count of files in words", lambda made: made["cases"][0]["steps"][0]["run"].update(files="1")),
            ("a context that is not an object", lambda made: made["cases"][0]["steps"][0]["sessions"][0].update(context="")),
            ("a boolean offset", lambda made: made["cases"][0]["steps"][0]["sessions"][0].update(next_offset=True)),
            ("a count in words", lambda made: made["cases"][0]["steps"][0]["turns"][0].update(counts=["4", 2, 1, 3, 1])),
            ("a refused file named", lambda made: made["cases"][0]["steps"][1].update(
                run={"exit": 3, "refusal": "CHANGED_FILE", "file": "grow.jsonl", "files": 1,
                     "inserted_turns": 0, "pending_files": 0})),
        ):
            with self.subTest(name):
                made = json.loads(json.dumps(good))
                change(made)
                self.assertNotEqual(examples.layout_errors(made), [])

    def test_one_installed_file_keeps_only_its_session(self):
        step = examples.load("claude-child")["cases"][0]["steps"][0]
        one = examples.restrict(step, ["project/parent.jsonl"])
        self.assertEqual([row["session_key"] for row in one["sessions"]], ["session:parent"])
        self.assertEqual([row["call_key"] for row in one["turns"]], ["m4"])
        self.assertEqual(one["run"], {"exit": 0, "files": 1, "inserted_turns": 1, "pending_files": 0})

    def test_a_model_given_replaces_every_model(self):
        step = examples.load("codex-deltas")["cases"][0]["steps"][0]
        facts = {row["file"]: {} for row in step["sessions"]}
        sessions, turns = examples.expected_rows("codex", step, facts, None, model=None)
        self.assertEqual([row["model"] for row in sessions + turns], [None, None, None])


class FileOperations(unittest.TestCase):
    """The four operations, on files alone."""

    def setUp(self):
        require_examples(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.first = examples.DATA / "grew-file" / "snapshot-a"
        self.second = examples.DATA / "grew-file" / "snapshot-b"
        self.name = "project/grow.jsonl"
        self.path = self.root / self.name

    def installed(self):
        """The first snapshot in place, with an old modification time that no new write would give."""
        examples.install(self.first, self.root)
        os.utime(self.path, ns=(1_000_000_000, 1_000_000_000))
        return self.path.stat()

    def test_install_copies_the_snapshot_and_not_the_expected_file(self):
        examples.install(examples.DATA / "claude-blocks", self.root)
        found = [path.relative_to(self.root).as_posix() for path in self.root.rglob("*") if path.is_file()]
        self.assertEqual(found, ["project/blocks.jsonl"])

    def test_install_can_take_one_file(self):
        examples.install(examples.DATA / "claude-child", self.root, only=["project/parent.jsonl"])
        found = [path.relative_to(self.root).as_posix() for path in self.root.rglob("*") if path.is_file()]
        self.assertEqual(found, ["project/parent.jsonl"])

    def test_append_adds_the_rest_to_the_same_inode(self):
        before = self.installed()
        examples.append(self.second, self.root)
        self.assertEqual(self.path.read_bytes(), (self.second / self.name).read_bytes())
        self.assertEqual(self.path.stat().st_ino, before.st_ino)

    def test_append_refuses_bytes_that_do_not_continue_the_installed_file(self):
        self.installed()
        self.path.write_bytes(b"other\n")
        with self.assertRaises(AssertionError):
            examples.append(self.second, self.root)
        self.assertEqual(self.path.read_bytes(), b"other\n")

    def test_replace_puts_a_new_inode_with_the_old_times(self):
        before = self.installed()
        examples.replace(self.second, self.root)
        after = self.path.stat()
        self.assertEqual(self.path.read_bytes(), (self.second / self.name).read_bytes())
        self.assertNotEqual(after.st_ino, before.st_ino)
        self.assertEqual(after.st_mtime_ns, before.st_mtime_ns)
        self.assertEqual([path.name for path in self.path.parent.iterdir()], ["grow.jsonl"])

    def test_truncate_cuts_the_same_inode(self):
        before = self.installed()
        examples.truncate(examples.DATA / "truncated-file" / "snapshot-b", self.root)
        self.assertEqual(self.path.read_bytes(), b"")
        self.assertEqual(self.path.stat().st_ino, before.st_ino)


class FinalBehaviour(examples.Examples):
    """The examples whose behaviour no later task changes, run through the command. The runs pin
    unchanged behaviour of the command; the test of the comparison tests the new helper.
    """

    def setUp(self):
        require_examples(self)
        super().setUp()

    def test_one_call_and_an_unchanged_second_run(self):
        self.check_example("baseline-single")

    def test_a_replaced_file(self):
        self.check_example("replaced-file")

    def test_a_truncated_file(self):
        self.check_example("truncated-file")

    def test_the_first_snapshot_of_a_growing_file(self):
        self.check_example("grew-file", steps=1)

    def test_the_comparison_reports_each_column(self):
        expected = examples.load("baseline-single")
        step = expected["cases"][0]["steps"][0]
        first = examples.baseline.stamp()
        root, db = self.check_case("baseline-single", "claude", expected["cases"][0], steps=1)
        window = examples.Between(first, examples.baseline.stamp())
        facts = {
            row["file"]: examples.file_facts("claude", root / row["file"], row["next_offset"])
            for row in step["sessions"]
        }
        wanted = dict(zip(("sessions", "turns"), examples.expected_rows("claude", step, facts, window), strict=True))
        actual = dict(zip(("sessions", "turns"), examples.read_tables(db), strict=True))
        for table, rows in actual.items():
            self.assertEqual(examples.mismatches(table, wanted[table], rows), [])
            self.assertNotEqual(examples.mismatches(table, wanted[table], []), [])
            for column, value in rows[0].items():
                with self.subTest(table=table, column=column):
                    if column == "ingested_at":
                        other = "2000-01-01T00:00:00.000Z"
                    elif column == "context_json":
                        other = '{"t":"other"}'
                    else:
                        other = value + 1 if isinstance(value, int) else f"{value}x"
                    changed = [rows[0] | {column: other}]
                    self.assertNotEqual(examples.mismatches(table, wanted[table], changed), [])
                    self.assertEqual(examples.mismatches(table, wanted[table], changed, skip=(column,)), [])
                    missing = [{name: held for name, held in rows[0].items() if name != column}]
                    self.assertNotEqual(examples.mismatches(table, wanted[table], missing), [])


class HelperFailures(examples.Examples):
    """The helper's checks through the command: each fails when it should, says why, and is handed the
    caller's options.
    """

    def setUp(self):
        require_examples(self)
        super().setUp()
        self.case = examples.load("baseline-single")["cases"][0]
        self.installed, self.again = self.case["steps"]
        self.first = examples.baseline.stamp()
        self.root_used, self.db_used = self.check_case("baseline-single", "claude", self.case, steps=1)
        self.window = examples.Between(self.first, examples.baseline.stamp())

    def failure(self, check, *arguments):
        """The message `check` fails with; the test fails when it passes."""
        try:
            check(*arguments)
        except AssertionError as error:
            return str(error)
        self.fail("the check passed")

    def compared(self):
        self.compare("claude", self.installed, self.root_used, self.db_used, self.window)

    def test_a_change_to_any_stored_column_fails_the_comparison(self):
        self.compared()
        for table, rows in zip(("sessions", "turns"), examples.read_tables(self.db_used), strict=True):
            for column, value in rows[0].items():
                with self.subTest(table=table, column=column):
                    other = value + 1 if isinstance(value, int) else f"{value}x"
                    self.change(self.db_used, f"UPDATE {table} SET {column} = {_sql(other)}")
                    self.assertIn(column, self.failure(self.compared))
                    self.change(self.db_used, f"UPDATE {table} SET {column} = {_sql(value)}")
        self.compared()

    def test_a_failed_comparison_lists_every_differing_column(self):
        (row,) = examples.read_tables(self.db_used)[0]
        for column, value in row.items():
            other = value + 1 if isinstance(value, int) else f"{value}x"
            self.change(self.db_used, f"UPDATE sessions SET {column} = {_sql(other)}")
        message = self.failure(self.compared)
        for column in row:
            self.assertIn(f"sessions row 1: {column} is ", message)

    def after_the_command(self, *statements):
        """Make the command also run `statements` on the database, as a wrong ingester might."""
        command = self.ingest

        def changing(**arguments):
            result = command(**arguments)
            self.change(arguments["db"], *statements)
            return result

        self.ingest = changing

    def test_an_unchanged_step_that_rewrites_a_row_fails_and_names_the_column(self):
        self.check_step("claude", self.again, self.root_used, self.db_used)
        self.after_the_command("UPDATE turns SET model = 'other'")
        message = self.failure(self.check_step, "claude", self.again, self.root_used, self.db_used)
        self.assertIn("turns row 1: model is 'other', expected 'demo-c'", message)

    def test_an_accepted_step_that_stores_a_wrong_row_fails(self):
        self.after_the_command("UPDATE turns SET output_tokens = 9")
        message = self.failure(self.check_case, "baseline-single", "claude", self.case)
        self.assertIn("turns row 1: output_tokens is 9, expected 3", message)

    def test_a_stored_time_from_outside_the_run_fails(self):
        plain = self.ingest
        for when in ("2000-01-01T00:00:00.000Z", "2999-01-01T00:00:00.000Z"):
            with self.subTest(when):
                self.ingest = plain
                self.after_the_command(f"UPDATE sessions SET ingested_at = '{when}'")
                message = self.failure(self.check_case, "baseline-single", "claude", self.case)
                self.assertIn(f"sessions row 1: ingested_at is '{when}'", message)

    def test_a_step_that_should_be_refused_and_is_accepted_fails(self):
        run = {"exit": 3, "refusal": "CHANGED_FILE", "file": 1, "files": 1, "inserted_turns": 0, "pending_files": 0}
        refused = self.again | {"run": run}
        message = self.failure(self.check_step, "claude", refused, self.root_used, self.db_used)
        self.assertIn("exit 0, expected 3", message)

    def test_the_options_reach_the_step(self):
        message = self.failure(lambda: self.check_case("baseline-single", "claude", self.case, model="other"))
        self.assertIn("expected 'other'", message)
        wrong = json.loads(json.dumps(self.case))
        wrong["steps"][0]["sessions"][0]["parent_session_key"] = "session:other"
        self.failure(self.check_case, "baseline-single", "claude", wrong)
        self.check_case("baseline-single", "claude", wrong, skip=("parent_session_key",))

    def test_only_and_steps_choose_what_is_installed_and_run(self):
        """No command runs here: `check_step` is replaced by a record of what it was handed."""
        handed = []

        def record(source, step, root, db, *options):
            installed = [name for _, name in examples.snapshot_files(root)]
            handed.append((step["label"], installed, [row["file"] for row in step["sessions"]]))

        self.check_step = record
        self.check_case("baseline-single", "claude", self.case, steps=1)
        self.assertEqual([label for label, _, _ in handed], ["installed"])
        handed.clear()
        child = examples.load("claude-child")["cases"][0]
        self.check_case("claude-child", "claude", child, only=["project/parent.jsonl"])
        ((_, installed, rows),) = handed
        self.assertEqual((installed, rows), (["project/parent.jsonl"], ["project/parent.jsonl"]))

    def test_a_failed_case_names_its_step(self):
        wrong = json.loads(json.dumps(self.case))
        wrong["steps"][1]["run"]["inserted_turns"] = 1
        self.assertIn(
            "step 'unchanged'", self.failure(self.check_case, "baseline-single", "claude", wrong)
        )

    def test_an_example_runs_each_of_its_cases(self):
        ran = []
        self.check_case = lambda example, source, case, **options: ran.append((case["label"], options))
        self.check_example("partial-line", steps=1)
        self.assertEqual(ran, [("unterminated", {"steps": 1}), ("cut-object", {"steps": 1})])


class HandedOn(examples.Examples):
    """What `check_example`, `check_case` and `check_step` hand to each call they make.

    The calls are replaced by records that answer with chosen values, so no command runs and no file is
    installed. A record binds a call to the real signature, so a row names a parameter, not a position.
    Pins unchanged behaviour of the helper.
    """

    def setUp(self):
        require_examples(self)
        super().setUp()
        self.calls = {}

    def record(self, scenario, owner, name, answer=lambda arguments: None, bind=True):
        """Replace `owner.name` until the returned context ends, keeping what each call was handed.
        With `bind` false the arguments are kept as given, under "args".
        """
        signature = inspect.signature(getattr(owner, name)) if bind else None
        calls = self.calls.setdefault((scenario, name), [])

        def recorded(*args, **kwargs):
            if signature is None:
                arguments = {"args": args}
            else:
                bound = signature.bind(*args, **kwargs)
                bound.apply_defaults()
                arguments = dict(bound.arguments)
                arguments.update(arguments.pop("params", {}))
            calls.append(arguments)
            return answer(arguments)

        return mock.patch.object(owner, name, recorded)

    def run_check_example(self):
        loaded = {"source": "the source", "cases": [{"label": "one"}, {"label": "two"}]}
        with (
            self.record("example", examples, "load", lambda _: loaded),
            self.record("example", self, "subTest", lambda _: contextlib.nullcontext()),
            self.record("example", self, "check_case"),
        ):
            self.check_example("the example", only="the only", steps="the steps", skip="the skip", model="the model")
        return loaded["cases"]

    def run_check_case(self):
        """Two steps; the second fails, so that the message of the failure is made."""
        made = self.work / "made"
        made.mkdir()
        steps = [{"label": "first"}, {"label": "second"}]

        def check_step(arguments):
            if len(self.calls["case", "check_step"]) == 2:
                raise AssertionError("the step's own")

        with (
            self.record("case", examples.tempfile, "mkdtemp", lambda _: "the folder made"),
            self.record("case", examples, "Path", lambda _: made, bind=False),
            self.record("case", examples, "apply"),
            self.record("case", examples, "restrict", lambda _: "restricted"),
            self.record("case", self, "check_step", check_step),
            self.record("case", self, "failureException", lambda a: AssertionError(*a["args"]), bind=False),
        ):
            try:
                self.check_case(
                    "the example", "the source", {"steps": steps}, only="the only", skip="the skip", model="the model"
                )
            except AssertionError:
                pass
        return made, steps

    def run_check_step(self, scenario, step):
        """One step. The command changes what a read of the tables and a stamp answer from then on."""
        result = types.SimpleNamespace(returncode="the code", stdout="the output", stderr="the errors")
        when = ["before"]

        def ingest(_):
            when[0] = "after"
            return result

        leaves_rows = examples.leaves_rows
        with (
            self.record(scenario, examples, "leaves_rows", lambda a: leaves_rows(a["step"])),
            self.record(scenario, examples, "read_tables", lambda _: f"tables {when[0]}"),
            self.record(scenario, examples.baseline, "stamp", lambda _: f"stamp {when[0]}"),
            self.record(scenario, self, "ingest", ingest),
            self.record(scenario, examples, "run_faults", lambda _: "run faults"),
            self.record(scenario, self, "fail_on"),
            self.record(scenario, examples, "table_faults", lambda _: "table faults"),
            self.record(scenario, examples, "Between", lambda _: "the window"),
            self.record(scenario, self, "compare"),
        ):
            self.check_step("the source", step, "the root", "the db", "the skip", "the model")

    def run_a_codex_example(self):
        """All three levels as written; only what reaches the files and the command is replaced."""
        step = {"label": "s", "operation": "install", "run": {"exit": 0}, "sessions": [], "turns": []}
        loaded = {"source": "codex", "cases": [{"label": "c", "steps": [step]}]}
        with (
            self.record("codex", examples, "load", lambda _: loaded),
            self.record("codex", examples, "apply"),
            self.record("codex", self, "ingest", lambda _: types.SimpleNamespace(returncode=0, stdout="", stderr="")),
            self.record("codex", examples, "run_faults", lambda _: []),
            self.record("codex", self, "compare"),
        ):
            self.check_example("the example")

    def test_each_call_is_handed_what_it_was_given(self):
        cases = self.run_check_example()
        made, steps = self.run_check_case()
        accepted = {"operation": "append", "run": {"exit": 0}}
        refused = {"operation": "replace", "run": {"exit": 1}}
        self.run_check_step("accepted", accepted)
        self.run_check_step("refused", refused)
        self.run_a_codex_example()
        twice = lambda value: [value, value]
        rows = [
            # scenario, call, parameter, the value at each call in order
            ("example", "load", "example", ["the example"]),
            ("example", "subTest", "example", twice("the example")),
            ("example", "subTest", "case", ["one", "two"]),
            ("example", "check_case", "example", twice("the example")),
            ("example", "check_case", "source", twice("the source")),
            ("example", "check_case", "case", cases),
            ("example", "check_case", "only", twice("the only")),
            ("example", "check_case", "steps", twice("the steps")),
            ("example", "check_case", "skip", twice("the skip")),
            ("example", "check_case", "model", twice("the model")),
            ("case", "mkdtemp", "dir", [self.work]),
            ("case", "Path", "args", [("the folder made",)]),
            ("case", "apply", "example", twice("the example")),
            ("case", "apply", "step", steps),
            ("case", "apply", "root", twice(made / "root")),
            ("case", "apply", "only", twice("the only")),
            ("case", "restrict", "step", steps),
            ("case", "restrict", "only", twice("the only")),
            ("case", "check_step", "source", twice("the source")),
            ("case", "check_step", "step", twice("restricted")),
            ("case", "check_step", "root", twice(made / "root")),
            ("case", "check_step", "db", twice(made / "tally.db")),
            ("case", "check_step", "skip", twice("the skip")),
            ("case", "check_step", "model", twice("the model")),
            ("case", "failureException", "args", [("step 'second': the step's own",)]),
            ("accepted", "leaves_rows", "step", [accepted]),
            ("accepted", "ingest", "root", ["the root"]),
            ("accepted", "ingest", "db", ["the db"]),
            ("accepted", "ingest", "source", ["the source"]),
            ("accepted", "run_faults", "run", [accepted["run"]]),
            ("accepted", "run_faults", "returncode", ["the code"]),
            ("accepted", "run_faults", "stdout", ["the output"]),
            ("accepted", "run_faults", "stderr", ["the errors"]),
            ("accepted", "fail_on", "heading", ["the command did not run as expected"]),
            ("accepted", "fail_on", "found", ["run faults"]),
            ("accepted", "Between", "first", ["stamp before"]),
            ("accepted", "Between", "last", ["stamp after"]),
            ("accepted", "compare", "source", ["the source"]),
            ("accepted", "compare", "step", [accepted]),
            ("accepted", "compare", "root", ["the root"]),
            ("accepted", "compare", "db", ["the db"]),
            ("accepted", "compare", "window", ["the window"]),
            ("accepted", "compare", "skip", ["the skip"]),
            ("accepted", "compare", "model", ["the model"]),
            ("refused", "leaves_rows", "step", [refused]),
            ("refused", "read_tables", "db", twice("the db")),
            ("refused", "ingest", "root", ["the root"]),
            ("refused", "ingest", "db", ["the db"]),
            ("refused", "ingest", "source", ["the source"]),
            ("refused", "run_faults", "run", [refused["run"]]),
            ("refused", "run_faults", "returncode", ["the code"]),
            ("refused", "run_faults", "stdout", ["the output"]),
            ("refused", "run_faults", "stderr", ["the errors"]),
            (
                "refused",
                "fail_on",
                "heading",
                ["the command did not run as expected", "this run must leave every row as it was"],
            ),
            ("refused", "fail_on", "found", ["run faults", "table faults"]),
            ("refused", "table_faults", "expected", ["tables before"]),
            ("refused", "table_faults", "actual", ["tables after"]),
            ("refused", "table_faults", "skip", [()]),
            ("codex", "ingest", "source", ["codex"]),
            ("codex", "compare", "source", ["codex"]),
        ]
        for scenario, call, parameter, values in rows:
            with self.subTest(scenario=scenario, call=call, parameter=parameter):
                self.assertEqual([arguments.get(parameter) for arguments in self.calls[scenario, call]], values)


def _sql(value):
    """A stored value written as an SQL literal."""
    if value is None:
        return "NULL"
    return str(value) if isinstance(value, int) else "'" + value.replace("'", "''") + "'"


class Judging(unittest.TestCase):
    """The two judgements a step makes, by value: each way of being wrong gives a line."""

    def setUp(self):
        require_examples(self)

    def test_each_wrong_exit_or_output(self):
        accepted = {"exit": 0, "files": 1, "inserted_turns": 1, "pending_files": 0}
        printed = '{"files": 1, "inserted_turns": 1, "pending_files": 0}\n'
        refused = {"exit": 3, "refusal": "CHANGED_FILE", "file": 1, "files": 1, "inserted_turns": 0, "pending_files": 0}
        line = "ingest refused: CHANGED_FILE file=1: a fix.\n"
        counted = '{"files": 1, "inserted_turns": 0, "pending_files": 0, "refused_files": {"CHANGED_FILE": 1}}\n'
        self.assertEqual(examples.run_faults(accepted, 0, printed, ""), [])
        self.assertEqual(examples.run_faults(refused, 3, counted, line), [])
        for name, run, returncode, stdout, stderr in (
            ("accepted, wrong exit", accepted, 1, printed, ""),
            ("accepted, something on standard error", accepted, 0, printed, "warning\n"),
            ("accepted, other counts", accepted, 0, printed.replace('"files": 1', '"files": 2'), ""),
            ("accepted, true for a count", accepted, 0, printed.replace('"files": 1', '"files": true'), ""),
            ("accepted, a count with a fraction", accepted, 0, printed.replace('"files": 1', '"files": 1.0'), ""),
            ("accepted, not JSON", accepted, 0, "done\n", ""),
            ("accepted, no newline", accepted, 0, printed.rstrip(), ""),
            ("refused, wrong exit", refused, 2, counted, line),
            ("refused, another success line", refused, 3, printed, line),
            ("refused, no success line", refused, 3, "", line),
            ("refused, another word", refused, 3, counted, line.replace("CHANGED_FILE", "CONFLICT")),
            ("refused, another file", refused, 3, counted, line.replace("file=1", "file=2")),
            ("refused, a second line", refused, 3, counted, line + "more\n"),
        ):
            with self.subTest(name):
                self.assertEqual(len(examples.run_faults(run, returncode, stdout, stderr)), 1)

    def test_each_way_two_sets_of_rows_differ(self):
        session = {"session_key": "s", "model": "demo-c", "context_json": "{}"}
        turn = {"call_key": "m1", "input_tokens": 1}
        tables = ([session], [turn, turn])
        self.assertEqual(examples.table_faults(tables, tables), [])
        for name, got in (
            ("a session value", ([session | {"model": None}], [turn, turn])),
            ("a stored context rewritten", ([session | {"context_json": "{ }"}], [turn, turn])),
            ("the second turn", ([session], [turn, turn | {"input_tokens": 2}])),
            ("a boolean for a number", ([session], [turn, turn | {"input_tokens": True}])),
            ("an added column", ([session], [turn, turn | {"extra": None}])),
            ("a dropped column", ([session], [turn, {"call_key": "m1"}])),
            ("a turn too few", ([session], [turn])),
            ("a session too many", ([session, session], [turn, turn])),
        ):
            with self.subTest(name):
                self.assertEqual(len(examples.table_faults(tables, got)), 1)
        changed = ([session | {"model": None}], [turn, turn])
        self.assertEqual(examples.table_faults(tables, changed, skip=("model",)), [])
        self.assertEqual(len(examples.table_faults(tables, ([session], [turn, turn | {"call_key": "x"}]), skip=("call_key",))), 1)

    def test_a_time_is_judged_by_its_window_and_form(self):
        window = examples.Between("2040-01-01T00:00:01.000Z", "2040-01-01T00:00:02.000Z")
        expected = [{"ingested_at": window}]
        self.assertEqual(examples.mismatches("sessions", expected, [{"ingested_at": window.last}]), [])
        for name, value in (
            ("before", "2040-01-01T00:00:00.999Z"),
            ("after", "2040-01-01T00:00:02.001Z"),
            ("without milliseconds", "2040-01-01T00:00:01Z"),
            ("not text", None),
        ):
            with self.subTest(name):
                self.assertEqual(len(examples.mismatches("sessions", expected, [{"ingested_at": value}])), 1)

    def test_a_refused_or_none_step_leaves_the_rows(self):
        for operation, code, leaves in (("none", 0, True), ("replace", 1, True), ("append", 0, False)):
            with self.subTest(operation=operation, code=code):
                self.assertIs(examples.leaves_rows({"operation": operation, "run": {"exit": code}}), leaves)


class Templates(unittest.TestCase):
    def setUp(self):
        require_examples(self)

    def test_each_template_is_ready_to_copy(self):
        for task in TASKS:
            with self.subTest(task):
                path = examples.DATA / "templates" / f"test_tally_{task}.py.in"
                source = path.read_text(encoding="utf-8")
                compile(source, path.name, "exec")
                methods = [
                    item.name
                    for node in ast.parse(source).body
                    if isinstance(node, ast.ClassDef)
                    for item in node.body
                    if isinstance(item, ast.FunctionDef)
                ]
                self.assertIn(f"test_{task}", methods)
                self.assertEqual(environment_guard.violations(source), [])


if __name__ == "__main__":
    unittest.main()
