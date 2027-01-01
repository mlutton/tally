"""`python3 -m tally.shell.cli ingest --source claude|codex --root <folder> --db <database>`, with
`--source codex` also `[--archive <folder>]`, the folder of archived sessions
`python3 -m tally.shell.cli quota --now <epoch seconds>`, with the request on standard input
`python3 -m tally.shell.cli report --db <database> --from <epoch seconds> --to <epoch seconds>`

`ingest` that reaches the end of its files prints one JSON line with `files`, `inserted_turns` and `pending_files`,
and `refused_files` when a file was refused. Each refusal prints one line on standard error. A file's own refusal
leaves that file unstored and the run goes on; any other stops the run with no success line. Files stored before a
refusal stay stored. See docs/spec.md, "Command".

`quota` success prints the reply as one JSON line. A refusal prints one line on standard error and nothing on
standard output. It reads no file and no clock of its own. See docs/spec.md, "Quota".

`report` success prints the report as one JSON line. A refusal prints one line on standard error and nothing on
standard output. It opens the database read only, reads it in one read transaction, and reads no clock of its
own. See docs/spec.md, "Report".

Exit codes:
  0  ingest: every file in a form tally reads was stored or left unchanged. Rollout files in a form it
     does not read do not change the exit code; they are counted on one `ingest note:` line on standard error
     quota: the request was answered, a vendor that could not be told included
     report: the report was printed for the range asked
     either: --help printed the help
  1  refused. ingest: the run stopped; the last line on standard error gives the reason word and the file's
     number (0 before the first). quota: the line gives the refusal word. report: the line gives the refusal word
  2  usage: a flag missing, repeated, abbreviated or unknown, or a value that is not accepted (an unknown
     source, --archive with claude, a --now that is not a finite number, a --from or --to that is not an integer
     second in range)
  3  ingest: the run reached the end and at least one file was refused
"""

import argparse
import json
import math
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from tally.core import quota_request, report
from tally.core.admission import admit_archive, admit_database, admit_schema, admit_source
from tally.core.records import (
    Create,
    DatabaseFacts,
    Error,
    Open,
    Read,
    Reason,
    exit_code,
    files_own_refusal,
    refusal_line,
    success_line,
)
from tally.shell import ingest, store


def _arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python3 -m tally.shell.cli", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    ingest_command = commands.add_parser("ingest", allow_abbrev=False, help="store the calls found in source files")
    # "append" keeps every value, so a repeated flag can be refused instead of the last one winning.
    ingest_command.add_argument("--source", action="append", required=True, choices=("claude", "codex"))
    ingest_command.add_argument("--root", action="append", required=True)
    ingest_command.add_argument("--db", action="append", required=True)
    ingest_command.add_argument("--archive", action="append")
    quota_command = commands.add_parser("quota", allow_abbrev=False, help="say how fast a usage quota is used up")
    quota_command.add_argument("--now", action="append", required=True, type=float)
    report_command = commands.add_parser("report", allow_abbrev=False, help="summarise the calls stored in a range")
    report_command.add_argument("--db", action="append", required=True)
    report_command.add_argument("--from", action="append", required=True, type=int)
    report_command.add_argument("--to", action="append", required=True, type=int)
    arguments = parser.parse_args(argv)
    if arguments.command == "ingest":
        command, names = ingest_command, ("source", "root", "db")
    elif arguments.command == "quota":
        command, names = quota_command, ("now",)
    else:
        command, names = report_command, ("db", "from", "to")
    for name in names:
        values = getattr(arguments, name)
        if len(values) != 1:
            command.error(f"--{name} may be given only once")
        setattr(arguments, name, values[0])
    if arguments.command == "ingest" and arguments.archive is not None:
        if len(arguments.archive) != 1:
            command.error("--archive may be given only once")
        if arguments.source != "codex":
            command.error("--archive is for --source codex")
        arguments.archive = arguments.archive[0]
    if arguments.command == "quota" and not math.isfinite(arguments.now):
        command.error("--now must be a finite number")
    if arguments.command == "report" and not report.admit_range(getattr(arguments, "from"), arguments.to):
        command.error(f"--from and --to must be epoch seconds with 0 <= --from < --to <= {report.MAX_EPOCH}")
    return arguments


def _refuse(code: Reason, ordinal: int) -> int:
    """Print the line of a refusal that stops the run."""
    print(refusal_line(code, ordinal), file=sys.stderr)
    return exit_code(True, 0)


def _admit_opened(connection: sqlite3.Connection) -> Error | None:
    """Before any write, judge an existing database again as SQLite reads it, then its tables."""
    seen = admit_database(DatabaseFacts(True, False, False, store.header_as_opened(connection)))
    if isinstance(seen, Error):
        return seen
    return admit_schema(store.tables(connection))


def _ingest(source: str, root: str, db: str, now: str, archive: str | None) -> int:
    """Admit the source, then the database and the archive, list the files, then store them one at a time."""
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
        folder = None
        if archive is not None:
            verdict = admit_archive(ingest.archive_facts(archive, target))
            if isinstance(verdict, Error):
                return _refuse(verdict.code, ordinal)
            if isinstance(verdict, Read):
                folder = Path(archive)
        unread = []
        files = ingest.list_sources(Path(root), source, unread, folder)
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
            refused_words = []
            scans = {}  # each parent file's invocations, for this run
            for ordinal, (path, layout, key_path, refusal) in enumerate(files, start=1):
                try:
                    result = refusal or ingest.ingest_file(connection, source, path, layout, now, scans, key_path)
                except OSError:
                    result = Error("IO_ERROR")  # the file's transaction is already rolled back
                if isinstance(result, Error):
                    if not files_own_refusal(result.code):
                        return _refuse(result.code, ordinal)
                    print(refusal_line(result.code, ordinal), file=sys.stderr)
                    refused_words.append(result.code)
                    continue
                inserted += result.inserted_turns
                pending += result.pending
        finally:
            connection.close()
    except sqlite3.Error:
        return _refuse("INVALID_DATABASE", ordinal)
    except OSError:
        return _refuse("IO_ERROR", ordinal)
    print(json.dumps(success_line(len(files), inserted, pending, tuple(refused_words))))
    if unread:
        note = f"ingest note: unread_files={len(unread)}: rollout files in a form tally does not read were not counted."
        print(note, file=sys.stderr)
    return exit_code(False, len(refused_words))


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


def _time_text(seconds: int) -> str:
    """Epoch seconds as the canonical UTC text the database holds. It reads no clock."""
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _report_refuse(code: str) -> int:
    """Print the line of a report refusal: one line on standard error, and nothing on standard output."""
    print(report.refusal_line(code), file=sys.stderr)
    return 1


def _report(db: str, first: int, last: int) -> int:
    """Admit the database, read every row of it in one read transaction, then build the report. The
    database is opened read only (`mode=ro`), which never creates a file.
    """
    try:
        target = ingest.database_path(db)
        plan = admit_database(ingest.report_facts(target))
    except OSError:
        return _report_refuse(report.refusal_word(None))
    if not isinstance(plan, Open):
        return _report_refuse(report.refusal_word(None))
    try:
        connection = store.connect_report(target)
        try:
            refused = admit_schema(store.tables(connection))
            if refused is not None:
                return _report_refuse(refused.code)
            sessions, turns = store.report_rows(connection)
        finally:
            connection.close()
    except sqlite3.Error as error:
        return _report_refuse(report.refusal_word(getattr(error, "sqlite_errorname", None)))
    answer = report.build(_time_text(first), _time_text(last), sessions, turns)
    if isinstance(answer, Error):
        return _report_refuse(answer.code)
    print(json.dumps(answer))
    return 0


def main(argv: list[str]) -> int:
    arguments = _arguments(argv)
    if arguments.command == "quota":
        return _quota(arguments.now)
    if arguments.command == "report":
        return _report(arguments.db, getattr(arguments, "from"), arguments.to)
    now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")  # the one clock sample
    return _ingest(arguments.source, arguments.root, arguments.db, now, arguments.archive)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
