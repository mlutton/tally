"""Run a worked example and compare both tables with its expected.json.

A test subclasses `Examples` and calls `check_example` with the name of a folder under
tests/data/tally/. The functions above `Examples` that take only values are pure judging; the ones
that name a path or a database read or change files.
"""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import NamedTuple

from tally.core.counts import new_summary, stored_model, update_summary
from tally.core.records import Call, Error
from tests.by_value import test_tally_baseline as baseline

DATA = baseline.ROOT / "tests" / "data" / "tally"
ANCHOR_BYTES = 4096
AS_WRITTEN = object()  # "expect the model the file states"; None is itself a model value
COUNT_COLUMNS = ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "reasoning_tokens")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
OPERATIONS = ("install", "append", "replace", "truncate", "none")
SESSION_KEYS = {
    "session_key", "parent_session_key", "model", "started_at", "ended_at", "call_count", "counts", "file",
    "next_offset", "context",
}
TURN_KEYS = {"session_key", "call_key", "source_turn_id", "timestamp", "model", "counts"}
TEXT, OPTIONAL_TEXT, NUMBER = (str,), (str, type(None)), (int,)
# The JSON type of each value but counts, which is five integers.
TYPES = {
    "label": TEXT, "from": TEXT, "refusal": TEXT, "session_key": TEXT, "call_key": TEXT, "file": TEXT,
    "timestamp": TEXT, "parent_session_key": OPTIONAL_TEXT, "model": OPTIONAL_TEXT, "started_at": OPTIONAL_TEXT,
    "ended_at": OPTIONAL_TEXT, "source_turn_id": OPTIONAL_TEXT, "context": (dict,), "call_count": NUMBER,
    "next_offset": NUMBER, "exit": NUMBER, "files": NUMBER, "inserted_turns": NUMBER, "pending_files": NUMBER,
}


class Between(NamedTuple):
    """An expected time: written in the stored form, from `first` to `last`."""

    first: str
    last: str


# Judging: values in, values out.


def layout_errors(expected):
    """What is wrong with the shape of a parsed expected.json; an empty list when nothing is."""
    if not isinstance(expected, dict) or set(expected) != {"source", "cases"}:
        return ["the top level holds exactly source and cases"]
    errors = [] if expected["source"] in ("claude", "codex") else ["source is claude or codex"]
    if not expected["cases"]:
        errors.append("there is at least one case")
    for case in expected["cases"]:
        if set(case) != {"label", "steps"} or not case["steps"]:
            errors.append("a case holds exactly label and at least one step")
            continue
        errors.extend(_type_errors({"label": case["label"]}))
        for number, step in enumerate(case["steps"]):
            where = f"{case['label']} step {number + 1}"
            errors.extend(f"{where}: {error}" for error in _step_errors(step, number))
    return errors


def _type_errors(values):
    """One line for each value that has the wrong JSON type for its name. A boolean is not a number."""
    return [f"{name} has the wrong type" for name, value in values.items() if name in TYPES and type(value) not in TYPES[name]]


def _step_errors(step, number):
    """What is wrong with one step; `number` is its place in the case, from 0."""
    operation = step.get("operation")
    if operation not in OPERATIONS:
        return ["operation is not one of the five"]
    keys = {"label", "operation", "run", "sessions", "turns"} | (set() if operation == "none" else {"from"})
    if set(step) != keys:
        return [f"the keys are {sorted(keys)}"]
    errors = _type_errors(step)
    if (operation == "install") != (number == 0):
        errors.append("the first step, and only it, is an install")
    run = step["run"]
    counts = {"exit", "files", "inserted_turns", "pending_files"}
    wanted = counts if run.get("exit") == 0 else counts | {"refusal", "file"}
    if run.get("exit") not in (0, 3) or set(run) != wanted:
        errors.append("run holds exit 0 with three counts, or exit 3 with the counts, refusal and file")
    else:
        # In a refusal, "file" is the ordinal of the refused file, a number.
        errors.extend(_type_errors({name: value for name, value in run.items() if name != "file" or run["exit"] == 0}))
        if run["exit"] == 3 and type(run["file"]) is not int:
            errors.append("file has the wrong type")
    for table, names in (("sessions", SESSION_KEYS), ("turns", TURN_KEYS)):
        for row in step[table]:
            if set(row) != names:
                errors.append(f"a row of {table} holds exactly {sorted(names)}")
                continue
            errors.extend(_type_errors(row))
            counts = row["counts"]
            if len(counts) != len(COUNT_COLUMNS) or not all(type(count) is int for count in counts):
                errors.append(f"counts in {table} are five integers")
    return errors


def leaves_rows(step):
    """Whether the step must leave both tables as they were: nothing changed on disk, or it is refused."""
    return step["operation"] == "none" or step["run"]["exit"] != 0


def fold(turns):
    """The session columns that one session's turn rows add up to, by the core's own fold."""
    summary = new_summary()
    for row in turns:
        call = Call(
            row["call_key"], row["source_turn_id"], row["timestamp"], row["model"], tuple(row["counts"]),
            row["session_key"], None,
        )
        summary = update_summary(summary, call)
        if isinstance(summary, Error):
            raise AssertionError(f"the core refuses the turn rows: {summary.code}")
    return {
        "model": stored_model(summary),
        "started_at": summary.started_at,
        "ended_at": summary.ended_at,
        "call_count": summary.call_count,
        "counts": list(summary.counts),
    }


def restrict(step, only):
    """The step as it reads when only the files in `only` (paths inside the root) were installed."""
    if only is None:
        return step
    sessions = [row for row in step["sessions"] if row["file"] in only]
    keys = {row["session_key"] for row in sessions}
    turns = [row for row in step["turns"] if row["session_key"] in keys]
    run = step["run"]
    if run["exit"] == 0:
        run = run | {"files": len(sessions), "inserted_turns": len(turns)}
    return step | {"run": run, "sessions": sessions, "turns": turns}


def expected_rows(source, step, facts, window, model=AS_WRITTEN):
    """Both tables as column dicts. `facts` maps each row's file to the columns read from disk, and
    `window` is the `Between` for ingested_at. `model` replaces every model when given.
    """
    sessions = []
    for row in step["sessions"]:
        sessions.append(
            {
                "source": source,
                "session_key": row["session_key"],
                "parent_session_key": row["parent_session_key"],
                "model": row["model"] if model is AS_WRITTEN else model,
                "started_at": row["started_at"],
                "ended_at": row["ended_at"],
                "call_count": row["call_count"],
                **dict(zip(COUNT_COLUMNS, row["counts"], strict=True)),
                "next_offset": row["next_offset"],
                "context_json": row["context"],
                "ingested_at": window,
                **facts[row["file"]],
            }
        )
    turns = []
    for row in step["turns"]:
        turns.append(
            {
                "source": source,
                "session_key": row["session_key"],
                "call_key": row["call_key"],
                "source_turn_id": row["source_turn_id"],
                "timestamp": row["timestamp"],
                "model": row["model"] if model is AS_WRITTEN else model,
                **dict(zip(COUNT_COLUMNS, row["counts"], strict=True)),
            }
        )
    return sessions, turns


def _matches(column, expected, actual):
    """Whether one stored value is what is expected. An expected context_json written as an object is
    compared parsed.
    """
    if isinstance(expected, Between):
        return (
            isinstance(actual, str)
            and STAMP.fullmatch(actual) is not None
            and expected.first <= actual <= expected.last
        )
    if column == "context_json" and isinstance(expected, dict):
        try:
            actual = json.loads(actual)
        except (TypeError, ValueError):
            return False
    return type(actual) is type(expected) and actual == expected


def mismatches(table, expected, actual, skip=()):
    """One line for each way the actual rows of `table` differ from the expected rows, both lists of
    column dicts in key order. Columns named in `skip` are not compared.
    """
    if len(expected) != len(actual):
        return [f"{table}: {len(actual)} rows, expected {len(expected)}"]
    found = []
    for number, (wanted, got) in enumerate(zip(expected, actual, strict=True)):
        for column in sorted((set(wanted) | set(got)) - set(skip)):
            if column not in wanted or column not in got:
                found.append(f"{table} row {number + 1}: column {column} is on one side only")
            elif not _matches(column, wanted[column], got[column]):
                found.append(f"{table} row {number + 1}: {column} is {got[column]!r}, expected {wanted[column]!r}")
    return found


def table_faults(expected, actual, skip=()):
    """The `mismatches` of both tables, each given as (sessions, turns). `skip` names session columns."""
    return mismatches("sessions", expected[0], actual[0], skip) + mismatches("turns", expected[1], actual[1])


def run_faults(run, returncode, stdout, stderr):
    """One line for each way the command's exit and output differ from the step's `run`."""
    found = []
    if returncode != run["exit"]:
        found.append(f"exit {returncode}, expected {run['exit']}")
    counts = {key: value for key, value in run.items() if key not in ("exit", "refusal", "file")}
    if run["exit"] != 0:
        counts["refused_files"] = {run["refusal"]: 1}  # one refusal line, and its word counted once
    try:
        printed = json.loads(stdout)
    except ValueError:
        printed = None
    # Compared as written: by == alone, true and 1.0 would pass for 1.
    if json.dumps(printed, sort_keys=True) != json.dumps(counts, sort_keys=True) or stdout.count("\n") != 1:
        found.append(f"standard output is {stdout!r}, expected one line of {json.dumps(counts)}")
    if run["exit"] == 0:
        if stderr:
            found.append(f"standard error is not empty: {stderr}")
    else:
        start = f"ingest refused: {run['refusal']} file={run['file']}: "
        if not stderr.startswith(start) or stderr.count("\n") != 1:
            found.append(f"standard error is {stderr!r}, expected one line starting {start!r}")
    return found


# Files and the database.


def load(example):
    """The parsed expected.json of an example."""
    path = DATA / example / "expected.json"
    return json.loads(path.read_text(encoding="utf-8"))


def snapshot_files(folder):
    """Each file of a snapshot folder with its path inside the folder; expected.json is not one."""
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path != folder / "expected.json":
            yield path, path.relative_to(folder).as_posix()


def install(folder, root, only=None):
    """Copy the snapshot's files under `root`, or only those named in `only`."""
    for path, name in snapshot_files(folder):
        if only is None or name in only:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, root / name)


def append(folder, root):
    """Add to each installed file the bytes past its present length. The same inode."""
    for path, name in snapshot_files(folder):
        present, whole = (root / name).read_bytes(), path.read_bytes()
        if not whole.startswith(present):
            raise AssertionError(f"{name}: the installed bytes are not a prefix of the next snapshot")
        with (root / name).open("ab") as handle:
            handle.write(whole[len(present) :])


def replace(folder, root):
    """A new inode with the old file's times. The old inode lives until the swap."""
    for path, name in snapshot_files(folder):
        beside = (root / name).with_name(Path(name).name + ".new")
        beside.write_bytes(path.read_bytes())
        shutil.copystat(root / name, beside)
        os.replace(beside, root / name)


def truncate(folder, root):
    """Cut each installed file to the snapshot's length. The same inode."""
    for path, name in snapshot_files(folder):
        os.truncate(root / name, path.stat().st_size)


def apply(example, step, root, only=None):
    """Do the step's file operation."""
    if step["operation"] == "none":
        return
    folder = DATA / example / step["from"]
    if step["operation"] == "install":
        install(folder, root, only)
    else:
        {"append": append, "replace": replace, "truncate": truncate}[step["operation"]](folder, root)


def file_facts(source, path, next_offset):
    """The session columns that come from the installed file itself."""
    status = path.stat()
    data = path.read_bytes()[:next_offset]
    return {
        "file_key": hashlib.sha256(source.encode() + b"\0" + os.fsencode(os.path.realpath(path))).hexdigest(),
        "device": status.st_dev,
        "inode": status.st_ino,
        "head_sha256": hashlib.sha256(data[:ANCHOR_BYTES]).hexdigest(),
        "tail_sha256": hashlib.sha256(data[-ANCHOR_BYTES:]).hexdigest(),
        "observed_size": status.st_size,
        "observed_mtime_ns": status.st_mtime_ns,
    }


def read_tables(db):
    """Every column of every row of both tables, as column dicts in key order."""
    connection = sqlite3.connect(db)
    connection.row_factory = sqlite3.Row
    try:
        return tuple(
            [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY {order}")]
            for table, order in (("sessions", "session_key"), ("turns", "session_key, call_key"))
        )
    finally:
        connection.close()


class Examples(baseline.Command):
    def check_example(self, example, **options):
        """Run every case of the example, each with its own root and database. Options: see `check_case`."""
        expected = load(example)
        for case in expected["cases"]:
            with self.subTest(example=example, case=case["label"]):
                self.check_case(example, expected["source"], case, **options)

    def check_case(self, example, source, case, only=None, steps=None, skip=(), model=AS_WRITTEN):
        """Run the case's steps in order, checking each run and then both tables.

        only: paths inside the root to install, for a case of one install step.
        steps: how many steps to run; all when None.
        skip: session columns not to compare.
        model: the model to expect on every row in place of the file's.
        Returns the root and database it used.
        """
        folder = Path(tempfile.mkdtemp(dir=self.work))
        root, db = folder / "root", folder / "tally.db"
        root.mkdir()
        for step in case["steps"][:steps]:
            apply(example, step, root, only)
            try:
                self.check_step(source, restrict(step, only), root, db, skip, model)
            except AssertionError as error:
                raise self.failureException(f"step {step['label']!r}: {error}") from error
        return root, db

    def check_step(self, source, step, root, db, skip=(), model=AS_WRITTEN):
        """Run the command once. The exit is checked before the database is opened.

        A refused run and a "none" step must leave every column as it was before the run.
        """
        run = step["run"]
        unchanged = leaves_rows(step)
        before = read_tables(db) if unchanged else None
        first = baseline.stamp()
        result = self.ingest(root=root, db=db, source=source)
        last = baseline.stamp()
        self.fail_on("the command did not run as expected", run_faults(run, result.returncode, result.stdout, result.stderr))
        if unchanged:
            self.fail_on("this run must leave every row as it was", table_faults(before, read_tables(db)))
        else:
            self.compare(source, step, root, db, Between(first, last), skip, model)

    def fail_on(self, heading, found):
        """Fail with every line of `found`, if it has any. Not assertEqual, which cuts a long difference."""
        if found:
            self.fail(heading + ":\n" + "\n".join(found))

    def compare(self, source, step, root, db, window, skip=(), model=AS_WRITTEN):
        """Fail unless both tables are the step's rows and the facts of the installed files."""
        facts = {row["file"]: file_facts(source, root / row["file"], row["next_offset"]) for row in step["sessions"]}
        expected = expected_rows(source, step, facts, window, model)
        self.fail_on("the stored rows are not the expected ones", table_faults(expected, read_tables(db), skip))
