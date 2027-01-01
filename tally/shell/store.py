"""The tally database: every SQL statement. The core decides; this reads and writes.

The caller owns each file's transaction: `begin`, then `commit` or `rollback`. Values are always bound.
See docs/spec.md, "Two SQLite tables".
"""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

from tally.core.admission import APPLICATION_ID, HEADER_BYTES, SQLITE_MAGIC, USER_VERSION, Tables
from tally.core.records import UTC, Call, SavedProgress, Source, Summary

_SCHEMA = (
    """
    CREATE TABLE sessions (
        source TEXT NOT NULL,
        session_key TEXT NOT NULL,
        parent_session_key TEXT,
        model TEXT,
        started_at TEXT,
        ended_at TEXT,
        call_count INTEGER NOT NULL,
        input_tokens INTEGER NOT NULL,
        cache_read_tokens INTEGER NOT NULL,
        cache_write_tokens INTEGER NOT NULL,
        output_tokens INTEGER NOT NULL,
        reasoning_tokens INTEGER NOT NULL,
        file_key TEXT NOT NULL UNIQUE,
        device INTEGER NOT NULL,
        inode INTEGER NOT NULL,
        next_offset INTEGER NOT NULL,
        head_sha256 TEXT NOT NULL,
        tail_sha256 TEXT NOT NULL,
        observed_size INTEGER NOT NULL,
        observed_mtime_ns INTEGER NOT NULL,
        context_json TEXT NOT NULL,
        ingested_at TEXT NOT NULL,
        PRIMARY KEY (source, session_key)
    )
    """,
    """
    CREATE TABLE turns (
        source TEXT NOT NULL,
        session_key TEXT NOT NULL,
        call_key TEXT NOT NULL,
        source_turn_id TEXT,
        timestamp TEXT NOT NULL,
        model TEXT,
        input_tokens INTEGER NOT NULL,
        cache_read_tokens INTEGER NOT NULL,
        cache_write_tokens INTEGER NOT NULL,
        output_tokens INTEGER NOT NULL,
        reasoning_tokens INTEGER NOT NULL,
        PRIMARY KEY (source, session_key, call_key),
        FOREIGN KEY (source, session_key) REFERENCES sessions (source, session_key) DEFERRABLE INITIALLY DEFERRED
    )
    """,
    "CREATE INDEX turns_by_source_turn ON turns (source, session_key, source_turn_id)",
)

_TURN_COLUMNS = (
    "call_key, source_turn_id, timestamp, model, "
    "input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, reasoning_tokens"
)


def connect(target: str, create: bool) -> sqlite3.Connection:
    """A connection to the absolute path `target`, with no transaction of its own. Only `create` may make
    the file. Closing it moves nothing from a write-ahead log into the file until `admitted` is called,
    so a database that is refused is left as it was.
    """
    mode = "rwc" if create else "rw"
    connection = sqlite3.connect(f"{Path(target).as_uri()}?mode={mode}", uri=True, isolation_level=None)
    connection.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def admitted(connection: sqlite3.Connection) -> None:
    """The database is ours to write: closing may tidy its log as usual."""
    connection.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, False)


def header_as_opened(connection: sqlite3.Connection) -> bytes:
    """The header values as SQLite reads them, laid out as `admission.admit_database` takes them.

    The file's own bytes can be behind what a log or journal beside it holds.
    """
    header = bytearray(HEADER_BYTES)
    header[:16] = SQLITE_MAGIC
    for offset, pragma in ((60, "user_version"), (68, "application_id")):
        (value,) = connection.execute(f"PRAGMA {pragma}").fetchone()
        header[offset : offset + 4] = value.to_bytes(4, "big", signed=True)
    return bytes(header)


def create_schema(connection: sqlite3.Connection) -> None:
    """The header values and the tables of a new database, in one transaction."""
    begin(connection)
    connection.execute(f"PRAGMA application_id = {APPLICATION_ID:d}")
    connection.execute(f"PRAGMA user_version = {USER_VERSION:d}")
    for statement in _SCHEMA:
        connection.execute(statement)
    commit(connection)


def tables(connection: sqlite3.Connection) -> Tables:
    """Every table with its columns, as `admission.admit_schema` takes them."""
    names = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return tuple(
        (name, tuple(connection.execute('SELECT name, type, "notnull", pk FROM pragma_table_info(?)', (name,))))
        for name in names
    )


def begin(connection: sqlite3.Connection) -> None:
    connection.execute("BEGIN IMMEDIATE")


def commit(connection: sqlite3.Connection) -> None:
    connection.execute("COMMIT")


def rollback(connection: sqlite3.Connection) -> None:
    if connection.in_transaction:
        connection.execute("ROLLBACK")


def saved_progress(connection: sqlite3.Connection, source: Source, file_key: str) -> tuple[str, SavedProgress] | None:
    """The session key and progress stored for a file, or None for a file never stored."""
    row = connection.execute(
        "SELECT session_key, file_key, device, inode, next_offset, head_sha256, tail_sha256, "
        "observed_size, observed_mtime_ns FROM sessions WHERE source = ? AND file_key = ?",
        (source, file_key),
    ).fetchone()
    if row is None:
        return None
    return row[0], SavedProgress(*row[1:])


def session_file_key(connection: sqlite3.Connection, source: Source, session_key: str) -> str | None:
    """The key of the file that holds a session, or None for a session not stored."""
    row = connection.execute(
        "SELECT file_key FROM sessions WHERE source = ? AND session_key = ?", (source, session_key)
    ).fetchone()
    return None if row is None else row[0]


def stored_session(connection: sqlite3.Connection, source: Source, session_key: str) -> tuple[str | None, str]:
    """The parent key and turn map text of a stored session."""
    return connection.execute(
        "SELECT parent_session_key, context_json FROM sessions WHERE source = ? AND session_key = ?",
        (source, session_key),
    ).fetchone()


def _call(row: tuple, session_native_id: str, thread_id: str | None) -> Call:
    key, source_turn_id, timestamp, model, *counts = row
    return Call(key, source_turn_id, timestamp, model, tuple(counts), session_native_id, thread_id)


def session_calls(connection: sqlite3.Connection, source: Source, session_key: str) -> Iterator[Call]:
    """The session's stored calls, one row at a time. The table holds no native session or thread id."""
    rows = connection.execute(
        f"SELECT {_TURN_COLUMNS} FROM turns WHERE source = ? AND session_key = ?", (source, session_key)
    )
    for row in rows:
        yield _call(row, "", None)


def find_call(connection: sqlite3.Connection, source: Source, session_key: str, incoming: Call) -> Call | None:
    """The stored call with the incoming call's key; its native ids are the incoming call's."""
    row = connection.execute(
        f"SELECT {_TURN_COLUMNS} FROM turns WHERE source = ? AND session_key = ? AND call_key = ?",
        (source, session_key, incoming.key),
    ).fetchone()
    return None if row is None else _call(row, incoming.session_native_id, incoming.thread_id)


def insert_call(connection: sqlite3.Connection, source: Source, session_key: str, call: Call) -> None:
    connection.execute(
        f"INSERT INTO turns (source, session_key, {_TURN_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (source, session_key, call.key, call.source_turn_id, call.timestamp, call.model, *call.counts),
    )


def write_session(
    connection: sqlite3.Connection,
    source: Source,
    session_key: str,
    parent_key: str | None,
    summary: Summary,
    model: str | None,
    context_json: str,
    progress: SavedProgress,
    now: UTC,
) -> None:
    """Insert the session row or bring it up to date. A parent key already stored is never cleared."""
    connection.execute(
        """
        INSERT INTO sessions (
            source, session_key, parent_session_key, model, started_at, ended_at, call_count,
            input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, reasoning_tokens,
            file_key, device, inode, next_offset, head_sha256, tail_sha256, observed_size, observed_mtime_ns,
            context_json, ingested_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (source, session_key) DO UPDATE SET
            parent_session_key = COALESCE(excluded.parent_session_key, parent_session_key),
            model = excluded.model, started_at = excluded.started_at, ended_at = excluded.ended_at,
            call_count = excluded.call_count, input_tokens = excluded.input_tokens,
            cache_read_tokens = excluded.cache_read_tokens, cache_write_tokens = excluded.cache_write_tokens,
            output_tokens = excluded.output_tokens, reasoning_tokens = excluded.reasoning_tokens,
            file_key = excluded.file_key, device = excluded.device, inode = excluded.inode,
            next_offset = excluded.next_offset, head_sha256 = excluded.head_sha256,
            tail_sha256 = excluded.tail_sha256, observed_size = excluded.observed_size,
            observed_mtime_ns = excluded.observed_mtime_ns, context_json = excluded.context_json,
            ingested_at = excluded.ingested_at
        """,
        (
            source,
            session_key,
            parent_key,
            model,
            summary.started_at,
            summary.ended_at,
            summary.call_count,
            *summary.counts,
            *progress,
            context_json,
            now,
        ),
    )


def link_parent(connection: sqlite3.Connection, source: Source, session_key: str, parent_key: str) -> None:
    """Set the parent key of a stored session and no other column."""
    connection.execute(
        "UPDATE sessions SET parent_session_key = ? WHERE source = ? AND session_key = ?",
        (parent_key, source, session_key),
    )


def backfill_model(connection: sqlite3.Connection, session_key: str, turn_id: str, model: str) -> int:
    """Give `model` to the session's Codex calls of this turn that have none; returns how many there were."""
    return connection.execute(
        "UPDATE turns SET model = ? WHERE source = ? AND session_key = ? AND source_turn_id = ? AND model IS NULL",
        (model, "codex", session_key, turn_id),
    ).rowcount


# How long a `report` read waits for a lock before it refuses.
LOCK_WAIT_SECONDS = 30

_REPORT_SESSION_COLUMNS = "source, session_key, parent_session_key"
_REPORT_TURN_COLUMNS = (
    "source, session_key, timestamp, model, "
    "input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, reasoning_tokens"
)


def connect_report(target: str, wait_seconds: int = LOCK_WAIT_SECONDS) -> sqlite3.Connection:
    """A connection to the absolute path `target`, read only: the file is never made or changed. Every
    statement waits at most `wait_seconds` for a lock. The caller closes the connection.
    """
    connection = sqlite3.connect(f"{Path(target).as_uri()}?mode=ro", uri=True, isolation_level=None)
    connection.execute(f"PRAGMA busy_timeout = {wait_seconds * 1000:d}")
    return connection


def report_rows(connection: sqlite3.Connection) -> tuple[tuple[tuple, ...], tuple[tuple, ...]]:
    """Every stored session row and every stored turn row, read in one read transaction that ends when
    the rows are in hand. The rows go to `tally.core.report.build` in the order it takes them.
    """
    connection.execute("BEGIN")
    try:
        sessions = connection.execute(f"SELECT {_REPORT_SESSION_COLUMNS} FROM sessions").fetchall()
        turns = connection.execute(f"SELECT {_REPORT_TURN_COLUMNS} FROM turns").fetchall()
    finally:
        rollback(connection)
    return tuple(sessions), tuple(turns)
