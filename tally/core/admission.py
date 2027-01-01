"""What a command may read and which database it may write. The shell gathers the facts."""

from tally.core.records import (
    Absent,
    ArchiveFacts,
    Create,
    DatabaseFacts,
    Error,
    Open,
    Read,
    RootFacts,
    Source,
)

HEADER_BYTES = 100
SQLITE_MAGIC = b"SQLite format 3\x00"
APPLICATION_ID = 0x54414C59  # bytes 68 to 71 of the header, big-endian
USER_VERSION = 1  # bytes 60 to 63 of the header, big-endian

Column = tuple[str, str, int, int]
Tables = tuple[tuple[str, tuple[Column, ...]], ...]

# (name, declared type, not null, position in the primary key), as PRAGMA table_info reports them.
SESSIONS_COLUMNS = (
    ("source", "TEXT", 1, 1),
    ("session_key", "TEXT", 1, 2),
    ("parent_session_key", "TEXT", 0, 0),
    ("model", "TEXT", 0, 0),
    ("started_at", "TEXT", 0, 0),
    ("ended_at", "TEXT", 0, 0),
    ("call_count", "INTEGER", 1, 0),
    ("input_tokens", "INTEGER", 1, 0),
    ("cache_read_tokens", "INTEGER", 1, 0),
    ("cache_write_tokens", "INTEGER", 1, 0),
    ("output_tokens", "INTEGER", 1, 0),
    ("reasoning_tokens", "INTEGER", 1, 0),
    ("file_key", "TEXT", 1, 0),
    ("device", "INTEGER", 1, 0),
    ("inode", "INTEGER", 1, 0),
    ("next_offset", "INTEGER", 1, 0),
    ("head_sha256", "TEXT", 1, 0),
    ("tail_sha256", "TEXT", 1, 0),
    ("observed_size", "INTEGER", 1, 0),
    ("observed_mtime_ns", "INTEGER", 1, 0),
    ("context_json", "TEXT", 1, 0),
    ("ingested_at", "TEXT", 1, 0),
)
TURNS_COLUMNS = (
    ("source", "TEXT", 1, 1),
    ("session_key", "TEXT", 1, 2),
    ("call_key", "TEXT", 1, 3),
    ("source_turn_id", "TEXT", 0, 0),
    ("timestamp", "TEXT", 1, 0),
    ("model", "TEXT", 0, 0),
    ("input_tokens", "INTEGER", 1, 0),
    ("cache_read_tokens", "INTEGER", 1, 0),
    ("cache_write_tokens", "INTEGER", 1, 0),
    ("output_tokens", "INTEGER", 1, 0),
    ("reasoning_tokens", "INTEGER", 1, 0),
)


def admit_source(source: Source, root: RootFacts) -> Error | None:
    """The two sources this version reads, Claude and Codex, are admitted from a real folder only."""
    if source not in ("claude", "codex") or root.is_symlink or not root.is_dir:
        return Error("INVALID_SOURCE")
    return None


def admit_archive(archive: ArchiveFacts) -> Read | Absent | Error:
    """The folder of archived session files: read when it is a real folder, no archived files when nothing
    is at the path, and refused otherwise, or when the database is under it.
    """
    if archive.empty:
        return Error("INVALID_SOURCE")
    if archive.missing:
        return Absent()
    if archive.is_symlink or not archive.is_dir:
        return Error("INVALID_SOURCE")
    if archive.holds_database:
        return Error("INVALID_DATABASE")
    return Read()


def admit_database(db: DatabaseFacts) -> Create | Open | Error:
    """Make a new database, or open one whose header says it is a tally database of this version."""
    if db.is_symlink or db.under_root:
        return Error("INVALID_DATABASE")
    if not db.exists:
        return Create()
    header = db.header
    if (
        len(header) < HEADER_BYTES
        or header[:16] != SQLITE_MAGIC
        or header[60:64] != USER_VERSION.to_bytes(4, "big")
        or header[68:72] != APPLICATION_ID.to_bytes(4, "big")
    ):
        return Error("INVALID_DATABASE")
    return Open()


def admit_schema(tables: Tables) -> Error | None:
    """Exactly the two tables with their columns. Indexes and foreign keys are not compared."""
    found = sorted((name, tuple(tuple(column) for column in columns)) for name, columns in tables)
    if found != [("sessions", SESSIONS_COLUMNS), ("turns", TURNS_COLUMNS)]:
        return Error("INVALID_DATABASE")
    return None
