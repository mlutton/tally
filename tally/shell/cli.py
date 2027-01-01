"""`python3 -m tally.shell.cli ingest --source claude|codex --root <folder> --db <database>`
`python3 -m tally.shell.cli quota --now <epoch seconds>`, with the request on standard input

`ingest` success prints one JSON line with `files`, `inserted_turns` and `pending_files`. A refusal prints one
line on standard error, with no success line; files stored before it stay stored. See docs/spec.md, "Command".

`quota` success prints the reply as one JSON line. A refusal prints one line on standard error and nothing on
standard output. It reads no file and no clock of its own. See docs/spec.md, "Quota".

Exit codes:
  0  ingest: every file in a form tally reads was stored or left unchanged. Rollout files in a form it
     does not read do not change the exit code; they are counted on one `ingest note:` line on standard error
     quota: the request was answered, a vendor that could not be told included
     either: --help printed the help
  1  refused. ingest: the line on standard error gives the reason word and the file's number (0 before the
     first). quota: the line gives the refusal word
  2  usage: a flag missing, repeated, abbreviated or unknown, or a value that is not accepted (an unknown
     source, a --now that is not a finite number)
"""

import argparse
import json
import math
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from tally.core import quota_request
from tally.core.admission import admit_database, admit_schema, admit_source
from tally.core.records import Create, DatabaseFacts, Error, Reason, refusal_line
from tally.shell import ingest, store


def _arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python3 -m tally.shell.cli", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    ingest_command = commands.add_parser("ingest", allow_abbrev=False, help="store the calls found in source files")
    # "append" keeps every value, so a repeated flag can be refused instead of the last one winning.
    ingest_command.add_argument("--source", action="append", required=True, choices=("claude", "codex"))
    ingest_command.add_argument("--root", action="append", required=True)
    ingest_command.add_argument("--db", action="append", required=True)
    quota_command = commands.add_parser("quota", allow_abbrev=False, help="say how fast a usage quota is used up")
    quota_command.add_argument("--now", action="append", required=True, type=float)
    arguments = parser.parse_args(argv)
    command, names = (
        (ingest_command, ("source", "root", "db")) if arguments.command == "ingest" else (quota_command, ("now",))
    )
    for name in names:
        values = getattr(arguments, name)
        if len(values) != 1:
            command.error(f"--{name} may be given only once")
        setattr(arguments, name, values[0])
    if arguments.command == "quota" and not math.isfinite(arguments.now):
        command.error("--now must be a finite number")
    return arguments


def _refuse(code: Reason, ordinal: int) -> int:
    print(refusal_line(code, ordinal), file=sys.stderr)
    return 1


def _admit_opened(connection: sqlite3.Connection) -> Error | None:
    """Before any write, judge an existing database again as SQLite reads it, then its tables."""
    seen = admit_database(DatabaseFacts(True, False, False, store.header_as_opened(connection)))
    if isinstance(seen, Error):
        return seen
    return admit_schema(store.tables(connection))


def _ingest(source: str, root: str, db: str, now: str) -> int:
    """Admit the source, then the database, list the files, then store them one at a time."""
    ordinal = 0
    try:
        refused = admit_source(source, ingest.root_facts(root))
        if refused is not None:
            return _refuse(refused.code, ordinal)
        try:
            target = ingest.database_path(db)
            plan = admit_database(ingest.database_facts(target, root))
        except OSError:
            return _refuse("INVALID_DATABASE", ordinal)
        if isinstance(plan, Error):
            return _refuse(plan.code, ordinal)
        unread = []
        files = list(ingest.discover_files(Path(root), source, unread))
        connection = store.connect(target, create=isinstance(plan, Create))
        try:
            if isinstance(plan, Create):
                store.create_schema(connection)
            else:
                refused = _admit_opened(connection)
                if refused is not None:
                    return _refuse(refused.code, ordinal)
            store.admitted(connection)
            inserted = pending = 0
            scans = {}  # each parent file's invocations, for this run
            for ordinal, (path, layout) in enumerate(files, start=1):
                result = ingest.ingest_file(connection, source, path, layout, now, scans)
                if isinstance(result, Error):
                    return _refuse(result.code, ordinal)
                inserted += result.inserted_turns
                pending += result.pending
        finally:
            connection.close()
    except sqlite3.Error:
        return _refuse("INVALID_DATABASE", ordinal)
    except OSError:
        return _refuse("IO_ERROR", ordinal)
    print(json.dumps({"files": len(files), "inserted_turns": inserted, "pending_files": pending}))
    if unread:
        note = f"ingest note: unread_files={len(unread)}: rollout files in a form tally does not read were not counted."
        print(note, file=sys.stderr)
    return 0


def _read_stdin() -> bytes | None:
    """The standard input bytes, or None when `sys.stdin` is None, when the read raises `OSError`, or
    when the read returns None.
    """
    stream = sys.stdin
    if stream is None:
        return None
    try:
        return stream.buffer.read(quota_request.MAX_REQUEST_BYTES + 1)  # one more byte shows it is over
    except OSError:
        return None


def _quota(now: float) -> int:
    answer = quota_request.reply(_read_stdin(), now)
    if isinstance(answer, Error):
        print(quota_request.refusal_line(answer.code), file=sys.stderr)
        return 1
    print(json.dumps(answer))
    return 0


def main(argv: list[str]) -> int:
    arguments = _arguments(argv)
    if arguments.command == "quota":
        return _quota(arguments.now)
    now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")  # the one clock sample
    return _ingest(arguments.source, arguments.root, arguments.db, now)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
