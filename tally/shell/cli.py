"""`python3 -m tally.shell.cli ingest --source claude|codex --root <folder> --db <database>`

Success prints one JSON line with `files`, `inserted_turns` and `pending_files`. A refusal prints one line
on standard error, with no success line; files stored before it stay stored. See docs/spec.md, "Command".

Exit codes:
  0  every file found was considered and stored or left unchanged (or --help printed the help)
  1  refused; the line on standard error gives the reason word and the file's number (0 before the first)
  2  usage: a flag missing, repeated, abbreviated or unknown, or an unknown source
"""

import argparse
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from tally.core.admission import admit_database, admit_schema, admit_source
from tally.core.records import Create, DatabaseFacts, Error, Reason, refusal_line
from tally.shell import ingest, store


def _arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python3 -m tally.shell.cli", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("ingest", allow_abbrev=False, help="store the calls found in source files")
    # "append" keeps every value, so a repeated flag can be refused instead of the last one winning.
    command.add_argument("--source", action="append", required=True, choices=("claude", "codex"))
    command.add_argument("--root", action="append", required=True)
    command.add_argument("--db", action="append", required=True)
    arguments = parser.parse_args(argv)
    for name in ("source", "root", "db"):
        values = getattr(arguments, name)
        if len(values) != 1:
            command.error(f"--{name} may be given only once")
        setattr(arguments, name, values[0])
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
        files = list(ingest.discover_files(Path(root), source))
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
    return 0


def main(argv: list[str]) -> int:
    arguments = _arguments(argv)
    now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")  # the one clock sample
    return _ingest(arguments.source, arguments.root, arguments.db, now)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
