"""Reading sources: discovery, file facts, the line reader and one transaction per file.

Facts are gathered here and every decision on them is the core's. A refusal found while reading is raised
as `Refused`, which carries the core's reason word; `ingest_file` returns it as an `Error`. An `OSError`
or `sqlite3.Error` is left to the command. See docs/spec.md, "Shell interfaces".
"""

import errno
import hashlib
import io
import json
import os
import sqlite3
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO, NamedTuple

from tally.core.admission import HEADER_BYTES
from tally.core.counts import accept_call, backfill_summary, new_summary, stored_model, update_summary
from tally.core.identity import (
    accept_context,
    agree_parent,
    agree_session,
    claim_session,
    claude_parent,
    claude_parent_layout,
    join_model,
    session_folder_level,
    session_identity,
    wants_parent,
)
from tally.core.progress import (
    MAX_LINE_BYTES,
    MAX_UNPACKED_BYTES,
    context_limit,
    has_fragment,
    line_limit,
    line_progress,
    nothing_appended,
    plan_read,
    unpacked_limit,
)
from tally.core.records import (
    UTC,
    AgentInvocation,
    ArchiveFacts,
    Call,
    ChangedFile,
    ClaudeCall,
    CodexCall,
    CodexContext,
    Conflict,
    Continue,
    DatabaseFacts,
    Error,
    IdentityFacts,
    Ignore,
    Insert,
    JsonObject,
    Layout,
    ObservedFile,
    Reason,
    RootFacts,
    SavedProgress,
    Session,
    Source,
    StopBeforeLine,
    Summary,
    archived_only,
    archived_place,
    decode_line,
    other_form,
    plain_name,
    project_agent_invocations,
    project_record,
    read_context_map,
    read_day_folder,
    sidecar_parent_agent_id,
    sidecar_tool_use_id,
)
from tally.shell import store as sql

try:
    from compression import zstd  # Python 3.14 and later, built with zstd
except ImportError:
    zstd = None

ANCHOR_BYTES = 4096
# The `OSError` numbers of a sidecar or parent file that is not there to be read: missing, a path step
# that is not a folder, a link that loops, or a name too long to exist.
ABSENT_ERRORS = (errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.ENAMETOOLONG)


class FileResult(NamedTuple):
    inserted_turns: int
    pending: bool


class SourceFile(NamedTuple):
    path: Path
    layout: Layout
    key_path: Path | None  # the path the file is known by, when that is not where it is
    refusal: Error | None  # a file that is refused without being opened


class Refused(Exception):
    """A diagnosed refusal on its way out of a read."""

    def __init__(self, code: Reason):
        super().__init__(code)
        self.code = code


def _unwrap(result):
    """The result, unless the core returned an error or a conflict."""
    if isinstance(result, (Error, Conflict)):
        raise Refused(result.code)
    return result


def _open_for_reading(path: Path | str) -> BinaryIO:
    """Never follows a link at the last step, and never blocks on a pipe."""
    return os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")


def root_facts(root: str) -> RootFacts:
    """What is at the root path itself. A path that names nothing is not a folder."""
    if not root:
        return RootFacts(False, False)
    try:
        mode = os.lstat(Path(root)).st_mode  # Path drops a trailing slash, which would follow a link
    except (FileNotFoundError, NotADirectoryError):
        return RootFacts(False, False)
    return RootFacts(stat.S_ISLNK(mode), stat.S_ISDIR(mode))


def archive_facts(archive: str, database: str) -> ArchiveFacts:
    """What is at the archive path itself. `database` is from `database_path`. Only nothing at the path is
    missing; a step that is not a folder is something that is not a folder.
    """
    if not archive:
        return ArchiveFacts(True, False, False, False, False)
    try:
        mode = os.lstat(Path(archive)).st_mode  # Path drops a trailing slash, which would follow a link
    except FileNotFoundError:
        return ArchiveFacts(False, True, False, False, False)
    except OSError as error:
        if error.errno not in ABSENT_ERRORS:
            raise
        return ArchiveFacts(False, False, False, False, False)  # a step of the path is no folder
    holds_database = Path(database).is_relative_to(os.path.realpath(archive))
    return ArchiveFacts(False, False, stat.S_ISLNK(mode), stat.S_ISDIR(mode), holds_database)


def database_path(db: str) -> str:
    """The one name of the database file, for every check on it and for the open.

    The folder must exist as the system walks it, so `missing/..` and `file/..` fail here. Its links are
    then resolved and the last part is left as written. A path that names no file raises `OSError`.
    """
    folder, name = os.path.split(db)
    if name in ("", ".", ".."):
        raise FileNotFoundError("the database path names no file")
    folder = folder or "."
    os.stat(folder)
    return os.path.join(os.path.realpath(folder, strict=True), name)


def database_facts(target: str, root: str) -> DatabaseFacts:
    """What is at `target`, from `database_path`. The header is read as bytes, from a regular file only."""
    return _file_facts(target, Path(target).is_relative_to(os.path.realpath(root)))


def report_facts(target: str) -> DatabaseFacts:
    """What is at `target`, from `database_path`, for `report`: no root, so never under one, and the
    header read as bytes from a regular file only.
    """
    return _file_facts(target, False)


def _file_facts(target: str, under_root: bool) -> DatabaseFacts:
    """What is at `target`, read without following a link at the last step."""
    try:
        mode = os.lstat(target).st_mode
    except FileNotFoundError:
        return DatabaseFacts(False, False, under_root, b"")
    header = b""
    if stat.S_ISREG(mode):
        with _open_for_reading(target) as handle:
            header = handle.read(HEADER_BYTES)
    return DatabaseFacts(True, stat.S_ISLNK(mode), under_root, header)


def discover_files(
    root: Path, source: Source, unread: list[Path] | None = None
) -> Iterator[tuple[Path, Layout]]:
    """The eligible source files, in the byte order of their relative paths.

    Claude: `<root>/<project>/*.jsonl`, and `agent-*.jsonl` at any depth below
    `<root>/<project>/<session>/subagents/`. Codex: `<root>/YYYY/MM/DD/rollout-*.jsonl`, plain or
    `.zst`, one result for each session file in the form to read. Links and anything that is not a regular
    file are skipped. Every folder the walk enters is listed before the first result, so a folder that
    cannot be listed stops the command before any file is read. Each Codex rollout file in a form that is
    not read is appended to `unread`.
    """
    if source == "codex":
        yield from _codex_rollouts(root, unread)
        return
    found = []
    with os.scandir(root) as projects:
        for project in projects:
            if not project.is_dir(follow_symlinks=False):
                continue
            with os.scandir(project.path) as entries:
                for entry in entries:
                    if entry.name.endswith(".jsonl") and entry.is_file(follow_symlinks=False):
                        layout = Layout("claude_main", entry.name.removesuffix(".jsonl"), None, None)
                        found.append((Path(entry.path), layout))
                    elif entry.is_dir(follow_symlinks=False):
                        for path in _child_files(entry.path):
                            stem = path.name.removesuffix(".jsonl")
                            found.append((path, Layout("claude_child", stem, entry.name, stem.removeprefix("agent-"))))
    yield from sorted(found, key=lambda item: os.fsencode(item[0].relative_to(root)))


def _child_files(session: str) -> Iterator[Path]:
    """The regular `agent-*.jsonl` files at any depth below the folder `subagents` of a session folder."""
    with os.scandir(session) as entries:
        folders = [entry.path for entry in entries if entry.name == "subagents" and entry.is_dir(follow_symlinks=False)]
    while folders:
        with os.scandir(folders.pop()) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    folders.append(entry.path)
                elif (
                    entry.name.startswith("agent-")
                    and entry.name.endswith(".jsonl")
                    and entry.is_file(follow_symlinks=False)
                ):
                    yield Path(entry.path)


def _is_date_part(name: str, digits: int) -> bool:
    """A date folder name: the right count of ASCII digits, like the `2040`, `01` and `01` of `YYYY/MM/DD`."""
    return len(name) == digits and all("0" <= char <= "9" for char in name)


def _rollout_files(path: Path, dates: int, unread: list[Path] | None) -> Iterator[tuple[Path, Path]]:
    """The session files under `path`, `dates` date folders deep: a four-digit year, then two-digit month
    and day. Each is its plain path and the path of the form to read. A folder that is not a real folder, or
    whose name is not the date part its level wants, ends its level.
    """
    if dates == 0:
        with os.scandir(path) as entries:
            names = [entry.name for entry in entries if entry.is_file(follow_symlinks=False)]
        day = read_day_folder(names)
        if unread is not None:
            unread.extend(path / name for name in day.unread)
        for plain, name in day.sessions:
            yield path / plain, path / name
        return
    with os.scandir(path) as folders:
        for folder in folders:
            if folder.is_dir(follow_symlinks=False) and _is_date_part(folder.name, 4 if dates == 3 else 2):
                yield from _rollout_files(Path(folder.path), dates - 1, unread)


def _codex_rollouts(root: Path, unread: list[Path] | None) -> Iterator[tuple[Path, Layout]]:
    """The Codex files, in the byte order of their plain relative paths."""
    found = list(_rollout_files(root, 3, unread))
    found.sort(key=lambda item: os.fsencode(item[0].relative_to(root)))
    for plain, path in found:
        yield path, Layout("codex_rollout", plain.name.removesuffix(".jsonl"), None, None)


def list_sources(root: Path, source: Source, unread: list[Path], archive: Path | None = None) -> list[SourceFile]:
    """The files of one run in order: those `discover_files` finds and, with an archive folder (Codex), its
    rollout files that no file under the root has the name of. An archived file is listed and keyed as the
    path it would have under the root; one whose name gives no date sorts by its name and is refused.
    """
    found = [SourceFile(path, layout, None, None) for path, layout in discover_files(root, source, unread)]
    if archive is None:
        return found
    with os.scandir(archive) as entries:
        day = read_day_folder([entry.name for entry in entries if entry.is_file(follow_symlinks=False)])
    unread.extend(archive / name for name in day.unread)
    ordered = [((item.path.parent / plain_name(item.path.name)).relative_to(root), item) for item in found]
    under_root = tuple(relative.name for relative, _ in ordered)
    for plain, name in archived_only(under_root, day.sessions):
        layout = Layout("codex_rollout", plain.removesuffix(".jsonl"), None, None)
        place = archived_place(plain)
        if isinstance(place, Error):
            ordered.append((Path(plain), SourceFile(archive / name, layout, None, place)))
        else:
            ordered.append((Path(place), SourceFile(archive / name, layout, root / place, None)))
    ordered.sort(key=lambda entry: os.fsencode(entry[0]))
    return [item for _, item in ordered]


def _open_if_regular(path: Path) -> BinaryIO | None:
    """The open file at `path`, or None when no regular file is there or the name is one the filesystem
    encoding cannot hold, which names no file. Any other `OSError` is raised.
    """
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        return _open_for_reading(path)
    except OSError as error:
        if error.errno in ABSENT_ERRORS:
            return None
        raise
    except UnicodeEncodeError:
        return None  # a name the filesystem encoding cannot hold names no file


def _read_sidecar(source_file: Path) -> JsonObject | None:
    """The decoded sidecar of the child, or None when no readable sidecar file is there."""
    handle = _open_if_regular(source_file.with_name(source_file.name.removesuffix(".jsonl") + ".meta.json"))
    if handle is None:
        return None
    with handle:
        data = handle.read(MAX_LINE_BYTES + 1)
    if line_limit(len(data)) is not None:
        return None
    sidecar = decode_line(data)
    if isinstance(sidecar, Error):
        return None
    return sidecar


def _agent_invocations(parent_file: Path) -> tuple[AgentInvocation, ...]:
    """The distinct invocations in the complete lines of a parent file; none when no regular file is there."""
    handle = _open_if_regular(parent_file)
    if handle is None:
        return ()
    found = set()
    with handle:
        for line, _ in iter_complete_lines(handle, 0, os.fstat(handle.fileno()).st_size):
            record = decode_line(line)
            if not isinstance(record, Error):
                found.update(_unwrap(project_agent_invocations(record)))
    return tuple(found)


def read_claude_parent(
    source_file: Path, layout: Layout, scans: dict[Path, tuple[AgentInvocation, ...]]
) -> str | None:
    """The key of the parent of a Claude child, or None when no link is known.

    The candidate is the core's: the session's main file, or the file the sidecar's `parentAgentId` names
    in the child's own folder. `scans` keeps each parent file's invocations, so one dict reads a parent
    file at most once. A parent file that is refused gives no link; an `OSError` on it is raised.
    """
    sidecar = _read_sidecar(source_file)
    if sidecar is None:
        return None
    tool_use_id = sidecar_tool_use_id(sidecar)
    if tool_use_id is None:
        return None
    candidate = claude_parent_layout(layout, sidecar_parent_agent_id(sidecar))
    if candidate is None:
        return None
    level = session_folder_level(tuple(folder.name for folder in source_file.parents), layout.parent_folder_id)
    if level is None:
        return None
    session_folder = source_file.parents[level]
    if candidate.kind == "claude_main":
        parent_file = session_folder.with_name(candidate.file_stem + ".jsonl")
    else:
        parent_file = source_file.with_name(candidate.file_stem + ".jsonl")
    if parent_file not in scans:
        try:
            scans[parent_file] = _agent_invocations(parent_file)
        except Refused:
            scans[parent_file] = ()  # the parent's own refusal is not the child's
    facts = IdentityFacts(layout.parent_folder_id, None, None, False, None)
    key = _unwrap(session_identity("claude", candidate, facts)).key
    return claude_parent(key, tool_use_id, scans[parent_file])


def iter_complete_lines(handle: BinaryIO, offset: int, snapshot_end: int) -> Iterator[tuple[bytes, int]]:
    """Each complete line from `offset`, with the offset after it. The handle is already at `offset`.

    No read passes the snapshot or takes more than one byte over the line limit. A final fragment is
    not yielded: reading stops before it, so it is left for a later run.
    A final fragment over the line limit is refused.
    """
    position = offset
    while position < snapshot_end:
        line = handle.readline(min(snapshot_end - position, MAX_LINE_BYTES + 1))
        too_long = line_limit(len(line))  # before the fragment test: an over-long line has no newline either
        if too_long is not None:
            raise Refused(too_long.code)
        step = line_progress(position, len(line), line.endswith(b"\n"), snapshot_end)
        if isinstance(step, StopBeforeLine):
            return
        yield line, step.offset
        position = step.offset


def _anchors(handle: BinaryIO, extent: int) -> tuple[str, str]:
    """Digests of the first and last bytes of the file's first `extent` bytes."""
    size = min(ANCHOR_BYTES, extent)
    handle.seek(0)
    head = hashlib.sha256(handle.read(size)).hexdigest()
    handle.seek(extent - size)
    return head, hashlib.sha256(handle.read(size)).hexdigest()


def _file_key(source: Source, path: Path) -> str:
    """The key of a Codex file is that of its plain path, in either form, with no link at the name followed."""
    if source == "codex":
        name = os.path.join(os.path.realpath(path.parent), plain_name(path.name))
    else:
        name = os.path.realpath(path)
    return hashlib.sha256(source.encode() + b"\0" + os.fsencode(name)).hexdigest()


def _open_source(source: Source, path: Path) -> tuple[BinaryIO, bool]:
    """The open source file, and whether it is compressed. A Codex file that is gone is looked for, once,
    in its other form.
    """
    if source != "codex":
        return _open_for_reading(path), False
    try:
        handle = _open_for_reading(path)
    except FileNotFoundError:
        path = path.with_name(other_form(path.name))
        handle = _open_for_reading(path)
    return handle, plain_name(path.name) != path.name


def _unpack(handle: BinaryIO) -> bytes:
    """The unpacked bytes of a compressed file, in memory, read no further than one byte over the limit."""
    if zstd is None:
        raise Refused("NEEDS_ZSTD")
    try:
        with zstd.ZstdFile(handle) as unpacked:
            data = unpacked.read(MAX_UNPACKED_BYTES + 1)
    except (zstd.ZstdError, EOFError):
        raise Refused("INVALID_COMPRESSION") from None
    too_long = unpacked_limit(len(data))
    if too_long is not None:
        raise Refused(too_long.code)
    return data


class _Session(NamedTuple):
    key: str
    parent_key: str | None
    summary: Summary


def _load_summary(store: sqlite3.Connection, source: Source, session_key: str) -> Summary:
    """The summary of the calls already stored, folded one row at a time."""
    summary = new_summary()
    for call in sql.session_calls(store, source, session_key):
        summary = _unwrap(update_summary(summary, call))
    return summary


def _context_text(contexts: dict[str, CodexContext]) -> str:
    """The stored form of a turn map: canonical JSON from turn id to model."""
    models = {turn: context.model for turn, context in contexts.items()}
    return json.dumps(models, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class _Contexts:
    """One file's turn map and the UTF-8 length of its stored text, bounded as it grows."""

    def __init__(self):
        self.known: dict[str, CodexContext] = {}
        self.length = 1  # an entry adds its one-entry text less 1, so one entry gives that text's own length

    def add(self, context: CodexContext) -> bool:
        """Whether the context is new to the map; a repeat is not."""
        turn = context.source_turn_id
        action = _unwrap(accept_context(context, self.known.get(turn)))
        if isinstance(action, Insert):
            self.known[turn] = context
            self.length += len(_context_text({turn: context}).encode("utf-8")) - 1
            _unwrap(context_limit(self.length))
            return True
        return False


def _identity_facts(projected: Session | ClaudeCall | CodexCall) -> IdentityFacts:
    if isinstance(projected, Session):
        return IdentityFacts(projected.native_id, projected.parent_thread_id, None, False, None)
    if isinstance(projected, CodexCall):
        codex_call: Call = projected.call
        return IdentityFacts(codex_call.session_native_id, None, None, False, codex_call.thread_id)
    call: Call = projected.call
    return IdentityFacts(call.session_native_id, None, projected.agent_id, projected.is_sidechain, call.thread_id)


def _read_file(
    store: sqlite3.Connection,
    source: Source,
    path: Path,
    layout: Layout,
    handle: BinaryIO,
    compressed: bool,
    now: UTC,
    scans: dict[Path, tuple[AgentInvocation, ...]],
    key_path: Path,
) -> FileResult:
    """One file's reads and writes, inside the caller's transaction.

    A compressed file is read as its unpacked bytes: sizes and offsets are of those, while the device,
    inode and time are the compressed file's.
    """
    facts = os.fstat(handle.fileno())
    if not stat.S_ISREG(facts.st_mode):
        raise OSError("not a regular file")
    size = facts.st_size
    if compressed:
        data = _unpack(handle)
        handle, size = io.BytesIO(data), len(data)
    file_key = _file_key(source, key_path)
    saved = sql.saved_progress(store, source, file_key)
    saved_key, progress = (None, None) if saved is None else saved
    observed = ObservedFile(
        file_key,
        facts.st_dev,
        facts.st_ino,
        size,
        facts.st_mtime_ns,
        *_anchors(handle, 0 if progress is None else progress.next_offset),
    )
    plan = plan_read(progress, observed, rewritable=source == "codex")
    if isinstance(plan, ChangedFile):
        raise Refused("CHANGED_FILE")
    offset = plan.offset if isinstance(plan, Continue) else 0
    if isinstance(plan, Continue) and nothing_appended(progress, observed):
        # Nothing new to count. A parent found only now is the one thing written.
        parent_key, _ = sql.stored_session(store, source, saved_key)
        if wants_parent(layout, parent_key):
            parent_key = read_claude_parent(path, layout, scans)
            if parent_key is not None:
                sql.link_parent(store, source, saved_key, parent_key)
        return FileResult(0, has_fragment(offset, observed.size))

    session = None
    contexts = _Contexts()
    if saved_key is not None:
        parent_key, context_json = sql.stored_session(store, source, saved_key)
        session = _Session(saved_key, parent_key, _load_summary(store, source, saved_key))
        for context in _unwrap(read_context_map(context_json)):
            contexts.add(context)  # no backfill: the stored rows stay as they were read
    inserted = 0
    next_offset = offset
    handle.seek(offset)
    for line, next_offset in iter_complete_lines(handle, offset, observed.size):
        projected = _unwrap(project_record(source, _unwrap(decode_line(line))))
        if isinstance(projected, Ignore):
            continue
        if isinstance(projected, CodexContext):
            added = contexts.add(projected)  # before or after the header: a map alone writes no session
            if added and session is not None:  # calls stored before their context take its model now
                turn, model = projected.source_turn_id, projected.model
                resolved = sql.backfill_model(store, session.key, turn, model)
                session = session._replace(summary=_unwrap(backfill_summary(session.summary, model, resolved)))
            continue
        if isinstance(projected, CodexCall) and session is None:
            # A usage record before the session header, or a file that ends with none, has no header to key by.
            raise Refused("INVALID_IDENTITY")
        if not isinstance(projected, (Session, ClaudeCall, CodexCall)):
            raise Refused("INVALID_LINE")  # no other kind of record is handled yet
        identity = _unwrap(session_identity(source, layout, _identity_facts(projected), saved_key))
        _unwrap(agree_session(None if session is None else session.key, identity))
        if session is None:
            _unwrap(claim_session(sql.session_file_key(store, source, identity.key), file_key))
            session = _Session(identity.key, identity.parent_key, _load_summary(store, source, identity.key))
        else:
            session = session._replace(parent_key=_unwrap(agree_parent(session.parent_key, identity.parent_key)))
        if isinstance(projected, (ClaudeCall, CodexCall)):
            call = projected.call
            action = _unwrap(accept_call(call, sql.find_call(store, source, session.key, call)))
            if isinstance(action, Insert):
                if isinstance(projected, CodexCall):
                    call = call._replace(model=join_model(contexts.known.get(call.source_turn_id)))
                session = session._replace(summary=_unwrap(update_summary(session.summary, call)))
                sql.insert_call(store, source, session.key, call)
                inserted += 1

    if session is not None:
        parent_key = session.parent_key
        if wants_parent(layout, parent_key):
            parent_key = read_claude_parent(path, layout, scans)
        sql.write_session(
            store,
            source,
            session.key,
            parent_key,
            session.summary,
            stored_model(session.summary),
            _context_text(contexts.known),
            SavedProgress(
                file_key,
                observed.device,
                observed.inode,
                next_offset,
                *_anchors(handle, next_offset),
                observed.size,
                observed.mtime_ns,
            ),
            now,
        )
    return FileResult(inserted, has_fragment(next_offset, observed.size))


def ingest_file(
    store: sqlite3.Connection,
    source: Source,
    path: Path,
    layout: Layout,
    now: UTC,
    scans: dict[Path, tuple[AgentInvocation, ...]],
    key_path: Path | None = None,
) -> FileResult | Error:
    """Store one file in one transaction: all of it, or nothing when it is refused. `key_path` is the path
    the file is known by, when it is read from somewhere else (an archived Codex file).
    """
    sql.begin(store)
    try:
        handle, compressed = _open_source(source, path)
        with handle:
            result = _read_file(store, source, path, layout, handle, compressed, now, scans, key_path or path)
        sql.commit(store)
    except Refused as refused:
        return Error(refused.code)
    finally:
        sql.rollback(store)  # does nothing after a commit
    return result
