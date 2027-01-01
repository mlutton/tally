# Tally first subset

## Functional core first

The standard-library core receives plain values and returns facts, decisions or reason codes. Register each new module under `core_modules` when its file exists. Review each permit against the purity question in the docstring of `tests/by_value/test_the_core_has_no_effects.py` ("Add a name to `allowed_names` only after asking"). The copied check stays at its source. The data file also lists environment.py, collections.abc.Mapping, dict and str.

| Core-check data key | Complete additions for this design |
|---|---|
| core_modules | records.py, counts.py, progress.py, identity.py, admission.py, quota.py, quota_request.py, report.py |
| allowed_names | json: loads, JSONDecodeError. math: isfinite. typing: NamedTuple. The shell serializes context JSON. |
| builtins_allowed | abs, all, any, bool, bytes, enumerate, float, int, isinstance, len, list, max, min, range, set, sorted, tuple, type. Use type only as a one-argument call. Do not use zip, sum, ord or frozenset; none is listed. |
| Exception built-ins, in builtins_allowed | UnicodeDecodeError, ValueError, RecursionError, OverflowError. json.JSONDecodeError is permitted through allowed_names. |
| dunder_exceptions, private_exceptions | No additions. |

**Types.** Capitalized records below are `typing.NamedTuple` classes with fields in the stated order. All value types are defined in `tally/core/records.py` and imported from their defining module by the other core modules. Zero-field variants are empty named tuples. Use ordinary type aliases, no handwritten dunders. `Source` is str (claude or codex), `Json` is recursively null, bool, int, float, str, list[Json] or dict[str, Json], `JsonObject` is dict[str, Json], and `Counts` is tuple[int, int, int, int, int] in table-column order. UTC is str in the canonical format specified below. Reason is str from the command's closed list.

| Value | Field list |
|---|---|
| Error | code: Reason |
| Ignore, Insert, Skip, Start, ChangedFile, StopBeforeLine | No fields |
| Conflict | code: Reason |
| Continue, Advance | offset: int |
| Session | native_id: str, parent_thread_id: str or None |
| Call | key: str, source_turn_id: str or None, timestamp: UTC, model: str or None, counts: Counts, session_native_id: str, thread_id: str or None. Claude session_native_id is the record's sessionId; Codex uses payload.session_id and validates thread_id separately. |
| ClaudeCall | call: Call, agent_id: str or None, is_sidechain: bool |
| CodexCall | call: Call |
| CodexContext | source_turn_id: str, model: str |
| AgentInvocation | tool_use_id: str, message_id: str |
| ArchiveFacts | empty: bool, missing: bool, is_symlink: bool, is_dir: bool, holds_database: bool. [built] `missing` is true only when nothing is at the path. Read and Absent are empty named tuples. |
| Layout | kind: str (claude_main, claude_child or codex_rollout), file_stem: str, parent_folder_id: str or None, agent_stem_id: str or None |
| IdentityFacts | native_id: str, parent_thread_id: str or None, agent_id: str or None, is_sidechain: bool, thread_id: str or None |
| SessionIdentity | key: str, parent_key: str or None |
| DayFolder | sessions: tuple of (plain name, name of the form to read), by plain name; unread: tuple[str, ...] |
| Summary | call_count: int, counts: Counts, started_at: UTC or None, ended_at: UTC or None, known_model: str or None, has_distinct_models: bool, unresolved_count: int. Derive the stored model using the ordering below. |
| SavedProgress | file_key: str, device: int, inode: int, next_offset: int, head_sha256: str, tail_sha256: str, observed_size: int, observed_mtime_ns: int |
| ObservedFile | file_key: str, device: int, inode: int, size: int, mtime_ns: int, head_sha256: str, tail_sha256: str. Anchors cover the saved committed extent. |
| RootFacts | is_symlink: bool, is_dir: bool |
| DatabaseFacts | exists: bool, is_symlink: bool, under_root: bool, header: bytes (the first 100 bytes of an existing file) |
| Create, Open | No fields |

**Pure signatures.** Optional fields use `T | None`. Errors are returned values, except the private JSON hooks signal invalid data to decode_line with ValueError.

| Module | Signatures and decisions |
|---|---|
| tally/core/records.py | `decode_line(data: bytes) -> JsonObject \| Error`. Use `json_object(pairs: list[tuple[str, Json]]) -> JsonObject` to reject duplicate keys and `reject_constant(text: str) -> None` to raise ValueError for nonstandard JSON constants. `normalize_timestamp(value: Json) -> UTC \| Error` accepts only the canonical UTC millisecond form, checking ASCII digits, separators, month/day (including leap years), and hour/minute/second ranges with integer arithmetic. No clock or datetime import. `valid_text(value: Json) -> bool` says whether a value may be a native id or a model name: a `str` that encodes as UTF-8, is not blank, holds no control character and is at most 256 bytes. `read_context_map(stored: Json) -> tuple[CodexContext, ...] \| Error` is the one reader of the stored turn map: it accepts text that `decode_line` reads as a JSON object whose every key passes `valid_text` and whose every value passes `valid_text` and is not `<mixed>`, and gives one `CodexContext` per entry in the text's order; anything else, a value that is not a `str` included, is `INVALID_DATABASE`. `is_synthetic(model: Json) -> bool` recognizes the exact sentinel. `is_claude_rollup(record: JsonObject) -> bool` recognizes attachment, cost-state and user result roll-ups. `is_claude_lineage(record: JsonObject) -> bool` recognizes derived-from, compact_boundary and compact-summary markers. `project_record(source: Source, record: JsonObject) -> Ignore \| Session \| ClaudeCall \| CodexContext \| CodexCall \| Error`. `sidecar_tool_use_id(sidecar: JsonObject) -> str \| None` gives a sidecar's `toolUseId` text. `sidecar_parent_agent_id(sidecar: JsonObject) -> Json` gives a sidecar's `parentAgentId` as written, None when it is absent or null. `project_agent_invocations(record: JsonObject) -> tuple[AgentInvocation, ...] \| Error` is the separate structural projection so an assistant record can yield both usage and link candidates. `refusal_line(code: Reason, ordinal: int) -> str` builds the refusal line with its sentence; `IO_ERROR` has one sentence for file number 0 and one for every other number. [built] `files_own_refusal(code: Reason) -> bool` says whether a word met while one file is stored refuses that file only, `exit_code(stopped: bool, refused: int) -> int` gives `ingest`'s exit code, and `success_line(files: int, inserted_turns: int, pending_files: int, refused: tuple[Reason, ...]) -> JsonObject` gives the values of the success line. [built] `reverted_ids(file_stem: str) -> tuple[str, str] \| None` gives the two ids of a name that ends `<id>_<id>` (36 characters each, unlike each other), and `admit_file_name(source: Source, file_stem: str, stored: bool) -> Error \| None` refuses with INVALID_IDENTITY a Codex file with such a name that is not already stored; `ingest` does not call it. [built] `archived_place(plain: str) -> str \| Error` gives `YYYY/MM/DD/<plain name>`, the date read from a name that starts `rollout-YYYY-MM-DDT`, and INVALID_IDENTITY for any other name. [built] `archived_only(under_root: tuple[str, ...], archived: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]` gives the archived session files whose plain name no file under the root has. [built] `read_day_folder(names: list[str]) -> DayFolder` is the one reader of which file names are rollout files: from the regular files of one day folder, or of the archive folder, each session file with the form to read, and the rollout files of a form that is not read. From a name it gives, `reverted_ids` reads the two ids and `archived_place` the date. `plain_name(name: str) -> str` and `other_form(name: str) -> str` give a session file's plain name and its other form. |
| tally/core/counts.py | `accept_call(call: Call, existing: Call \| None) -> Insert \| Skip \| Conflict`. Compare keys, native identity, counts and known Claude model. Codex uses its turn id and counts; leave model join independent. `add_counts(left: Counts, right: Counts) -> Counts \| Error`. `new_summary() -> Summary` returns zero calls, zero counts, absent timestamps and known model, False for has_distinct_models and zero unresolved calls. `update_summary(summary: Summary, accepted_call: Call) -> Summary \| Error` increments unresolved_count only for a null-model call. `stored_model(summary: Summary) -> str \| None` returns <mixed> when has_distinct_models, else None for positive unresolved_count, else known_model. `backfill_summary(summary: Summary, model: str, resolved: int) -> Summary \| Error` subtracts the affected null-model row count and folds the newly known model if resolved is positive. Reject a resolved count outside zero through unresolved_count. Preserve call count, tokens and times. |
| tally/core/progress.py | `plan_read(saved: SavedProgress \| None, observed: ObservedFile, rewritable: bool = False) -> Start \| Continue \| ChangedFile` ([built] `rewritable` is true for Codex). [built] `unpacked_limit(byte_length: int) -> Error \| None` refuses a compressed file over 268435456 bytes unpacked with LIMIT. `line_progress(offset: int, byte_length: int, terminated: bool, snapshot_end: int) -> Advance \| StopBeforeLine`. `line_limit(byte_length: int) -> Error \| None` refuses a line over the line limit with LIMIT. `context_limit(byte_length: int) -> Error \| None` refuses a turn map over 4194304 bytes of UTF-8 with LIMIT. `nothing_appended(saved: SavedProgress, observed: ObservedFile) -> bool` says whether the observed size is the size stored. `has_fragment(next_offset: int, snapshot_end: int) -> bool` says whether a read that got to `next_offset` left bytes of the snapshot unread. |
| tally/core/identity.py | `session_identity(source: Source, layout: Layout, facts: IdentityFacts, stored_key: str \| None = None) -> SessionIdentity \| Error`; `stored_key` is the key the file is already stored under. `claude_parent(folder_candidate: str \| None, sidecar_tool_use_id: str \| None, parent_matches: tuple[AgentInvocation, ...]) -> str \| None`. Select only a unique matching invocation after deduplicating matching pairs. `session_folder_level(folder_names: tuple[str, ...], session: str) -> int \| None` picks, from a child file's folder names nearest first, the topmost folder named `session` that holds `subagents`. `wants_parent(layout: Layout, parent_key: str \| None) -> bool` is true only for a `claude_child` with no parent key. `claude_parent_layout(layout: Layout, parent_agent_id: Json) -> Layout \| None` names the one file that may hold a Claude child's parent call: with no parentAgentId (absent or null) the session's main file; with one that is a valid value, holds no "/" and is not the child's own agent id, the file of that agent in the child's own folder; otherwise None, so no file is read. A session folder name that is not a valid value gives no candidate. `agree_session(established: str \| None, identity: SessionIdentity) -> Error \| None` refuses a record whose session key disagrees with the key the file already established. `agree_parent(established: str \| None, incoming: str \| None) -> str \| None \| Error` keeps the one known parent key and refuses two different known keys. `accept_context(context: CodexContext, known: CodexContext \| None) -> Insert \| Skip \| Conflict` inserts the first context of a turn, skips a repeat with the same model and refuses another model. `join_model(context: CodexContext \| None) -> str \| None` returns the context model or None. No hint is used. `claim_session(stored_file_key: str \| None, file_key: str) -> Error \| None` refuses with INVALID_IDENTITY a session key that another file already holds. |
| tally/core/admission.py | `admit_source(source: Source, root: RootFacts) -> Error \| None` refuses with INVALID_SOURCE any source other than claude and codex, a symlink root and a root that is not a folder. `admit_archive(archive: ArchiveFacts) -> Read \| Absent \| Error` reads a real folder and gives Absent when nothing is at the path; an empty value, a symlink or anything that is not a folder is INVALID_SOURCE, and a database under the folder is INVALID_DATABASE. `admit_database(db: DatabaseFacts) -> Create \| Open \| Error` refuses with INVALID_DATABASE a symlink or a path under the root; a path that does not exist is Create; an existing file is Open only when its first 100 bytes start `SQLite format 3\x00`, hold `0x54414C59` at bytes 68 to 71 and 1 at bytes 60 to 63, both big-endian; anything else, an empty file included, is INVALID_DATABASE. `admit_schema(tables: Tables) -> Error \| None` takes a tuple of (name, columns), each column (name, type, notnull, pk) from `PRAGMA table_info` (`Column` is tuple[str, str, int, int] and `Tables` is a tuple of (str, tuple of Column)), and passes exactly `sessions` and `turns` with the columns below; indexes and foreign keys are not compared. |
| tally/core/report.py | [built] `admit_range(first: int, last: int) -> bool` accepts `0 <= first < last <= 253402300799`. `refusal_line(code: Reason) -> str` builds the refusal line with its sentence, held in the module's own table. `refusal_word(name: str \| None) -> Reason` gives the word a failed read earns from the `sqlite3` error name text: `SQLITE_READONLY_ROLLBACK` is UNFINISHED_WRITE, `SQLITE_BUSY`, `SQLITE_BUSY_RECOVERY`, `SQLITE_BUSY_SNAPSHOT` and `SQLITE_BUSY_TIMEOUT` are BUSY, anything else, no name included, is INVALID_DATABASE. `build(first: UTC, last: UTC, sessions: tuple[SessionRow, ...], turns: tuple[TurnRow, ...]) -> JsonObject \| Error` groups and ranks every stored row into the reply, judging each row: a value of the wrong type or shape is an Error carrying INVALID_DATABASE, not a skip. `SessionRow` is (source, session key, parent key or None); `TurnRow` is (source, session key, time, model or None, the five counts). A Codex `thread:<id>:<rollout>` key is first read as `thread:<id>`. A Claude `agent:<parent>:<agent>` key counts under `session:<parent>`, whether that row is stored or not; a Codex key follows the stored parent keys to the last key with a session row, a key with no row stands alone, and a loop ends at the smallest key in it. Only calls inside the range count toward any figure; the stored span of each vendor covers the whole database. |

`tally/shell/cli.py` handles arguments and hands a UTC clock sample to ingestion as a string. `tally/shell/ingest.py` discovers sources, gathers file facts, reads records and coordinates transactions. `tally/shell/store.py` owns SQL, uniqueness lookup, summary updates and progress writes. Raw JSON may exist briefly in memory during projection. The fold and database receive projected fields only. The shell passes bytes and facts to the core, never a file, cursor, iterator that reads input, or clock callable. Tests invoke this CLI with source and database paths they created in their own temporary folder. See `CODING_STANDARDS_SHARED.md`, rules "Functional core" and "Humble object", and `CODING_STANDARDS.md`, rules "Layout" and "Handed-in objects".

[built] A compressed Codex file is unpacked into memory, never to disk, reading at most 268435457 bytes; anchors, offsets, lines and limits are of the unpacked bytes, so its buffer is as large as the unpacked file, up to that limit; the line-buffer bound that follows is for a plain file. Open one source file at a time in binary mode; while a child file is open, its sidecar and its parent file may be opened too. Snapshot its size on the open descriptor and consume at most that many bytes, with bounded reads for a single line. A large file needs a line buffer and its decoded object, not a file-sized buffer. Set a proposed 8 MiB maximum line size, including the newline. An oversized complete or incomplete line fails the file transaction. Bound each read by both the remaining snapshot bytes and the line cap plus one byte so the shell can distinguish a cap violation. Persist dedup state as indexed turn rows and use point lookups. Keep only the active file's bounded Codex model map in memory. Do not concatenate the source into a JSON array, prefilter by substring, accumulate raw records, or put raw input into SQLite even temporarily.

## Shell interfaces

The frame defines these entry points before the local tickets extend them. Path and I/O types stay in the shell. `FileResult` is a shell-only named tuple with inserted_turns: int and pending: bool. The store argument is the open Tally SQLite connection. Return Error for a diagnosed refusal. I/O exceptions are handled at the shell command boundary.

| File | Signature and frame behavior |
|---|---|
| tally/shell/ingest.py | `discover_files(root: Path, source: Source, unread: list[Path] \| None = None) -> Iterator[tuple[Path, Layout]]` yields candidate paths and layout values: main Claude files, Claude subagent files and Codex rollout files. [built] For Codex it yields one path for each session file, the form to read, with the layout of the plain name, and appends to `unread` each rollout file of a form that is not read. |
| tally/shell/ingest.py | `read_claude_parent(source_file: Path, layout: Layout, scans: dict) -> str \| None` returns the matched parent key or None, reading the child's sidecar and the parent file. `scans` keeps each parent file's invocations, so one run reads a parent file for them at most once. A parent file that is refused (a line over the limit, for one) gives None; an `OSError` on a parent file or sidecar is raised. |
| tally/shell/ingest.py | `ingest_file(store: sqlite3.Connection, source: Source, path: Path, layout: Layout, now: UTC, scans: dict, key_path: Path \| None = None) -> FileResult \| Error` owns the transaction and delegates projected counts and decisions to the core. [built] `key_path` is the path the file is known by, when it is read from somewhere else. |
| tally/shell/ingest.py | [built] `list_sources(root: Path, source: Source, unread: list[Path], archive: Path \| None = None) -> list[SourceFile]` gives the files of one run in order: those of `discover_files` and the archived files no file under the root has the name of. `SourceFile` is a shell-only named tuple of path, layout, key_path and refusal. `archive_facts(archive: str, database: str) -> ArchiveFacts` gathers what is at the `--archive` path. |
| tally/shell/ingest.py | `iter_complete_lines(handle: BinaryIO, offset: int, snapshot_end: int) -> Iterator[tuple[bytes, int]]` yields complete bytes and their next offset, with shell-owned error reporting. It stops before a final fragment, which is left for a later run. A final fragment over the line limit is refused. |
| tally/shell/store.py | `backfill_model(connection: sqlite3.Connection, session_key: str, turn_id: str, model: str) -> int` affects only null-model Codex rows in the given session and turn, and returns the affected count. |

For an existing session, the code folds the summary's unresolved_count and known-model facts from its turn rows one row at a time (`_load_summary`), with the core deciding each step. In the same transaction, apply backfill_model, feed its count to backfill_summary, and persist stored_model. The sessions table stores the derived model, while the transient Summary tracks unresolved calls.

## Reason words

The word for each refusal. Each refusal prints one of them. A word met while one file is stored refuses that file only, and the run goes on: `CHANGED_FILE`, `INVALID_LINE`, `INVALID_IDENTITY`, `INVALID_USAGE`, `CONFLICT`, `LIMIT`, `NEEDS_ZSTD`, `INVALID_COMPRESSION`, and `IO_ERROR` from an `OSError` on that file. Every other word stops the run: `INVALID_DATABASE`, `INVALID_SOURCE`, `IO_ERROR` while the files are listed, and any word not named here.

| Condition | Word |
|---|---|
| not UTF-8; not JSON; duplicate key; nonstandard constant; top level not an object; nesting too deep; a number Python refuses to read | `INVALID_LINE` |
| on a call: `message.id`, `message.model` or `timestamp` missing or invalid | `INVALID_LINE` |
| `sessionId` invalid, missing on a call, or unlike the file stem; invalid `agentId` or `isSidechain`; `agentId` or `isSidechain` true on a call in a main file; a second file claiming a stored session key; [built] a Codex file whose name holds two ids (`<id>_<id>`) and whose header or usage record names another thread than the first; [built] an archived Codex file whose name gives no date | `INVALID_IDENTITY` |
| `usage` not an object; input or output count missing; a count negative, not an integer, a boolean or above 9223372036854775807; `output_tokens_details` not an object; reasoning above output (but see "Counting rules" for a Claude call with no tokens); a session sum above that integer | `INVALID_USAGE` |
| a call key already stored with other identity facts, model or counts (an equal repeat is skipped); two models for one Codex turn | `CONFLICT` |
| a line over 8388608 bytes, newline included, complete or not; a turn map over 4194304 bytes; [built] a compressed file over 268435456 bytes unpacked | `LIMIT` |
| [built] a compressed file is met and `compression.zstd` is not there (Python before 3.14, or built without zstd) | `NEEDS_ZSTD` |
| [built] a compressed file cannot be unpacked to its end: damaged, cut short, empty or not zstd data | `INVALID_COMPRESSION` |
| a registered Claude file that was replaced, got shorter, has other bytes at the saved anchors, or kept its size with another modification time; [built] a registered Codex file that got shorter or has other bytes at the saved anchors | `CHANGED_FILE` |
| root missing, not a folder, or a symlink; [built] an `--archive` value that is empty, or a path that holds something that is not a folder (a symlink, a file), or runs through a file or a looping link | `INVALID_SOURCE` |
| database a symlink, under the source root (resolved paths), not a tally database, wrong `user_version` or schema, any `OSError` on the database path, any `sqlite3.Error`, a stored turn map that cannot be read (met when a stored file has grown) | `INVALID_DATABASE` |
| any other `OSError` on a source folder or file | `IO_ERROR` |

## Frame behaviour

What each core function does now; the heading keeps the name of the first stage, the frame. A function that no path calls is a stub. The command reads main Claude files, Claude subagent files and Codex rollout files, links a Claude child to its parent, accepts roll-up and lineage records as adding no call and no tokens, and reads what was appended to a file that grew.

| Function | Now |
|---|---|
| `decode_line`, `json_object`, `reject_constant`, `normalize_timestamp` | complete |
| `project_record` | the order below |
| `is_claude_rollup` | complete: `type` is `attachment` or `cost-state`; or `user` with the key `toolUseResult` |
| `is_claude_lineage` | complete: `type` is `derived-from`; or `system` with `subtype` `compact_boundary`; or `user` with `isCompactSummary` true |
| `is_synthetic` | complete: True only when the value equals `<synthetic>` exactly; False for every other value, a non-string included. `project_record` returns `Ignore` for an assistant record whose `message.model` it matches |
| `project_agent_invocations` | complete: for an `assistant` record whose `message` has a valid `id` and a list `content`, one invocation for each `tool_use` block named `Agent` with a valid `id`, in order; anything else gives none |
| `accept_call` | complete: `existing` None: `Insert`; a repeat whose identity facts, model and counts agree: `Skip`; otherwise `Conflict("CONFLICT")` |
| `add_counts`, `new_summary`, `update_summary`, `stored_model` | complete, mixed and unresolved included |
| `backfill_summary` | complete |
| `plan_read` | `saved` None: `Start`. Without `rewritable` (Claude): same file key, device, inode and both digests, and either `size > observed_size`, or `size == observed_size` with the same `mtime_ns`: `Continue(next_offset)`. [built] With `rewritable` (Codex): same file key and both digests and `size >= observed_size`, whatever the device, inode and time: `Continue(next_offset)`. Anything else: `ChangedFile` |
| `line_progress` | complete: terminated and `offset + byte_length <= snapshot_end`: `Advance`; otherwise `StopBeforeLine` |
| `session_identity` | `claude_main`: key `session:<id>` (`%` written `%25`, then `:` written `%3A`), `parent_key` None; `native_id` must equal `file_stem`, `agent_id` None and `is_sidechain` False, else `INVALID_IDENTITY`. `codex_rollout`: key `thread:<id>` from `thread_id`, or `native_id` when there is none, `parent_key` from `parent_thread_id`. [built] Where `file_stem` ends `<thread>_<rollout>` (`reverted_ids`) and `stored_key` is None or `thread:<thread>:<rollout>`, the key is `thread:<thread>:<rollout>`; that id must be `<thread>` and `<rollout>` must pass `valid_text`, else `INVALID_IDENTITY`. `claude_child`: key `agent:<parent id>:<agent id>`, each id escaped as in a `session:` key, `parent_key` None; `native_id` must equal `parent_folder_id`, `agent_id` be None or equal `agent_stem_id`, and `agent_stem_id` be a valid value, else `INVALID_IDENTITY`. Any other layout or source: `INVALID_IDENTITY` |
| `join_model` | complete |
| `sidecar_tool_use_id` | complete: the `toolUseId` value when it is text; otherwise None |
| `session_folder_level` | complete: the topmost folder named for the session that holds `subagents`, or None |
| `sidecar_parent_agent_id` | complete: the `parentAgentId` value as written, or None when it is absent or null |
| `claude_parent_layout` | complete: the session's main file when the sidecar gives no `parentAgentId` (absent or null); the file of that agent in the child's own folder when it gives one that is a valid value, holds no `/` and is not the child's own agent id; None otherwise, so no file is read, and None when the session folder name is not a valid value |
| `claude_parent` | complete: the candidate when the matches with the sidecar's tool use id, equal pairs counted once, are exactly one; otherwise None |
| `wants_parent` | complete: True only for `layout.kind` `claude_child` with `parent_key` None |

`project_record`, first match wins:

1. source `codex`: the Codex records below; any other source that is not `claude`: `INVALID_SOURCE`;
2. lineage record: identify;
3. roll-up record, or `type` not `assistant`: identify;
4. `message` not an object: `INVALID_LINE`;
5. `message.model` is `<synthetic>`: `Ignore`, with or without usage, before its `usage`, `sessionId`, `agentId` or `isSidechain` is read;
6. no `usage` key: identify;
7. a call, checked in this order: `sessionId`, `agentId`, `isSidechain` (`INVALID_IDENTITY`); `message.id`, `message.model`, `timestamp` (`INVALID_LINE`); `usage` (`INVALID_USAGE`).

A Codex record projects by its `type`: `session_meta` gives `Session(payload.id, payload.parent_thread_id)`, `token_usage_record` gives a `CodexCall`, `turn_context` gives a `CodexContext`, and any other type gives `Ignore`.

Identify: `sessionId` absent or null: `Ignore`; present and invalid: `INVALID_IDENTITY`; valid: `Session(sessionId, None)`, unless `agentId` or `isSidechain` is invalid, which is `INVALID_IDENTITY` as on a call. So a Claude file with no calls still gets its session row, unless it holds only synthetic records: a synthetic record (step 5) is ignored before its `sessionId` or any agent fact is read, so it identifies no session, and a file whose only records are synthetic gets no session row. A null `agentId` counts as absent; a non-boolean `isSidechain` is invalid; an absent one is False.

Values: a native id or model is a string that encodes as UTF-8 (a lone surrogate does not), is not blank, has no character below U+0020 or from U+007F to U+009F, and is at most 256 UTF-8 bytes. A model of `<mixed>` is refused. An absent cache or reasoning count is 0; an absent `output_tokens_details` is allowed.

## Command

```text
python3 -m tally.shell.cli ingest --source claude|codex --root <source-directory> --db <tally-database> [--archive <folder>]
```

Each behaviour below is marked `[built]` or `[not built]`.

Run from the repository or an environment with its package importable. The dotted shell entry keeps the package-root restriction in `CODING_STANDARDS.md`, rule "Layout".

- [built] Run once per source, against the same new Tally database if desired.
- [built] `--source`, `--root` and `--db` are required exactly once. Explicit roots only.
- [built] `--archive` is optional, once, with `--source codex` only; with `claude` it is a usage error.
- [built] For Claude, select .jsonl files immediately under each project directory.
- [built] For Claude, select agent-*.jsonl below a session’s subagents directory, including workflows.
- [built] For Codex, select rollout-*.jsonl and rollout-*.jsonl.zst under YYYY/MM/DD. The two forms of one name are one session file, known by its plain name: where both are there, the plain one is read and the `.zst` is not opened. The order, the file number in a refusal and `files` go by plain name. Where a listed file is gone when it is opened, the other form is opened instead, once; where neither is there, `IO_ERROR`.
- [built] With `--archive`, also select the regular rollout files directly in that folder, where Codex keeps archived sessions under the names they had. An archived file is known by the path it would have under `--root`, `<root>/YYYY/MM/DD/<plain name>`, the date taken from its name: that path gives its file key and its place in the order, so a file stored before it was archived, or after it was moved back, is the same file. One plain name in both places is one file, and the one under `--root` is read. An archived name with no date sorts by the name alone and is refused, that file only. Nothing at the path means no archived files; anything there that is not a real folder is `INVALID_SOURCE`; a folder that cannot be listed is `IO_ERROR` with file number 0. A file that moves between the listing and the open is `IO_ERROR` for that run and is counted on the next.
- [built] A regular file in a day folder whose name starts `rollout-`, contains `.jsonl.` and does not end `.jsonl.zst` is not read. On a run that exits 0 or 3 with such files, one line goes to stderr: `ingest note: unread_files=<n>: rollout files in a form tally does not read were not counted.` Stdout is unchanged and no path is printed. With none, and on exit 1, nothing is added.
- [built] File ids are checked against native identity where the layout uses a session stem, rather than enforcing UUID spelling on synthetic inputs.
- [built] Ignore other files. Use deterministic relative-path order.
- [built] Skip symlinks at and below the root, and refuse a symlink root, a database under the source root or the archive folder, a symlink database path, or an existing database with unknown ownership/schema.
- [built] Read source files only.
- [built] Read sidecar files.
- [built] Set a Tally application id (`0x54414C59`) and user_version (1) in the database header on creation. Read both from the file header of an existing database, by a plain read-only file read and not through SQLite, before opening it for writes. Verify the two-table schema before any write.
- [built] Reject a second path claiming the same session key, or a previously known path claiming a different key. The plain and compressed forms of a Codex file are one path: the file key is that of the plain path, the real path of its folder joined with the plain name, with no link at the name followed. [built] For an archived file the folder is the one it would have under `--root`.
- [built] One writer at a time using SQLite transactions. Readers may see the last committed state.
- [built] On success print one JSON line with `files`, `inserted_turns` and `pending_files`, all integers for that invocation. `files` counts every listed file, unchanged and refused ones included. `pending_files` counts files with a withheld final fragment. [built] When at least one file was refused the line has one more key, `refused_files`, an object of reason word to the number of files refused with it.
- [built] Exit 0 means every file in a form tally reads was stored or left unchanged. Rollout files in a form it does not read do not change the exit code and are counted on one `ingest note:` line on stderr.
- [built] Exit 0 includes pending fragments. 1: the run stopped (a refusal that is not one file's own); there is no success line, the lines of files refused earlier come first and the stopping line last. 2: usage. 3: the run reached the end and at least one file was refused.
- [built] For each refusal print `ingest refused: <reason> file=<ordinal>: <fix>` on one line of stderr (ordinal 0 before source iteration), where `<fix>` is a fixed sentence for the reason word (`IO_ERROR` has two, chosen by the file number), held in the core, naming what was not done and, where a fix is known to work, what would fix it, else the reason, with no raw path, record, message, SQL exception or raw value.
- [built] Use the closed reason words INVALID_SOURCE, INVALID_DATABASE, IO_ERROR, CHANGED_FILE, INVALID_LINE, INVALID_IDENTITY, INVALID_USAGE, CONFLICT, LIMIT, NEEDS_ZSTD and INVALID_COMPRESSION.
- [built] No success JSON on exit 1. Previously committed files remain committed. Roll back the complete transaction for each refused file. [built] The database keeps no record of refused files: a caller learns that a run left files out from the exit code and `refused_files`.
- [built] A file without established identity and without a complete relevant record writes nothing and is counted as considered. A complete call without established identity is a data refusal.

## Two SQLite tables

All times below are TEXT in normalized UTC `YYYY-MM-DDTHH:MM:SS.sssZ`. Native ids and models are nonblank strings, bounded to 256 UTF-8 bytes with no controls. Exclude unknown fields. Bind SQL values. Token values and aggregate counters are nonnegative signed SQLite integers. Refuse invalid counts, booleans, overflow and contradictions rather than repairing them, except the reasoning count of a Claude call with no tokens ("Counting rules").

| sessions column | SQLite type and meaning |
|---|---|
| source, session_key | TEXT NOT NULL, composite primary key. Source is claude or codex. Session key is native identity below. |
| parent_session_key | TEXT NULL, same-source parent key when known. May refer to a session not ingested. |
| model | TEXT NULL. Null for zero calls or unresolved model, single name when all calls share it, `<mixed>` when two known models differ. Mixed takes precedence over unresolved. Reserve the sentinel. |
| started_at, ended_at | TEXT NULL. Earliest and latest counted call times. Null for zero counted calls. Ended is a last observed time, independent of process liveness. |
| call_count | INTEGER NOT NULL. Number of turn rows. |
| input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, reasoning_tokens | INTEGER NOT NULL each. Sum of the same field in turns, with zero for empty sessions. |
| file_key | TEXT NOT NULL UNIQUE. SHA-256 of the source label plus NUL plus canonical absolute path encoded as filesystem bytes. [built] For Codex the path is the plain one, whichever form is read, and for an archived file the plain path it would have under the root. Stores no path text. |
| device, inode | INTEGER NOT NULL. The identity of the open source file. |
| next_offset | INTEGER NOT NULL. Byte offset directly after the last committed newline. |
| head_sha256, tail_sha256 | TEXT NOT NULL. SHA-256 of first and last min(4096, next_offset) bytes of the committed prefix. |
| observed_size, observed_mtime_ns | INTEGER NOT NULL. Snapshot size and observed modification time used to detect same-size edits. [built] For a compressed file the size is of the unpacked bytes and the time is the `.zst` file's; for Codex the time is not compared. |
| context_json | TEXT NOT NULL. Canonical JSON object mapping Codex turn ids to model names. Empty object for Claude. UTF-8 limit 4 MiB, checked before storing. No other context values. |
| ingested_at | TEXT NOT NULL. UTC shell clock sample supplied per command, written with file progress. No-op reads with unchanged stored facts leave the row untouched. |

| turns column | SQLite type and meaning |
|---|---|
| source, session_key, call_key | TEXT NOT NULL, composite primary key. Session pair references sessions with foreign keys enabled. call_key is Claude message.id or Codex response_id. A row means one model call. |
| source_turn_id | TEXT NULL. Codex turn_id for the model join, null for Claude. |
| timestamp | TEXT NOT NULL. Timestamp of the first counted Claude record or the Codex delta record. |
| model | TEXT NULL. Claude message.model; Codex model after joining context. |
| input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, reasoning_tokens | INTEGER NOT NULL each. Per-call native input and output counters and cache/derived counts, defined below. |

A later schema takes a new `user_version`; this version refuses it; keep the old database, since a new one holds only the source files still there.

Use a unique lookup by file_key and index Codex pending model by the session pair and source_turn_id. Keep exactly these two persistent tables. For model summary recomputation after backfill, query projected indexed rows one at a time or use SQL aggregates, with the shared core deciding the chosen summary value.

## Counting rules

Two equal keys in separate native sessions remain separate calls. The five-tuple in this document is **(input, cache read, cache write, output, reasoning)**. Claude input is its native input metric alongside separately reported cache counts. Whether the native input excludes cache counters was not measured (NOT CONFIRMED). Codex input includes cache reads. Reasoning is part of output on both sources. Cross-source sums of native input are not a normalized billable token metric. Never add the five columns into a grand token total. Require input/output on a recognized call with usage. Default missing cache/reasoning counters to zero for this subset (unknown contribution). Claude maps message.usage input_tokens, cache_read_input_tokens, cache_creation_input_tokens, output_tokens and output_tokens_details.thinking_tokens. Codex maps payload.usage input_tokens, cached_input_tokens, cache_write_input_tokens, output_tokens and reasoning_output_tokens. When supplied, validate Codex total_tokens equals input plus output, cached input does not exceed input and reasoning does not exceed output. Validate Claude reasoning does not exceed output, with one exception: on a Claude call whose input, cache read, cache write and output counts are all 0, the reasoning count is checked like any count and then stored as 0, so the stored reasoning is not the file's number, and a repeat is compared on what is stored. A partial assistant record with valid usage and id counts even with null stop_reason. An assistant record without usage is not counted; its `sessionId` still identifies the session.

| Rule | Required behavior | Careless wrong count | Worked example |
|---|---|---|---|
| 1 | Claude assistant message.usage counts once per message.id within its session. Later identical counters for the same id skip; conflicting model/counters refuse. Different block timestamps do not conflict. Require the message id when usage exists. | Add every content block. | `claude-blocks` |
| 2 | Skip Claude message.model equal to `<synthetic>` before inspecting its usage. | Store a phantom zero-token call. | `claude-synthetic` |
| 3 | Exclude parent Agent toolUseResult usage and totalTokens. Count the child's own assistant calls in the child session. Agent roll-ups are taken to be duplicate usage (NOT CONFIRMED). Behavior outside the versions named below is NOT CONFIRMED. | Count the same child usage twice. | `claude-child` |
| 4 | Exclude attachment totals, cost snapshots, nested cache buckets, and iterations. None is treated as an additional call. What attachment totalTokens sums is NOT CONFIRMED. Whether cost-state carries it under other keys is NOT CONFIRMED. | Add a background total or cumulative snapshot to an observed call. | `claude-attachment` |
| 5 | Link a Claude child by its sidecar toolUseId to a unique Agent invocation in the candidate parent file. The candidate is the session's main file or, when the sidecar gives a parentAgentId, the file `agent-<parentAgentId>.jsonl` in the child's own folder, and no other. Unknown or ambiguous links leave parent null; the child's counts stand. | Count the child beneath the parent just because they share a sessionId, hang a nested child on the main session, or attach an unmatched child on folder evidence alone. | `claude-child`, `claude-nested` |
| 6 | Count Codex payload.usage on token_usage_record once per response_id within the child or main thread. Ignore running sums and token_count events. Multiple responses in one turn are distinct. Ignore duplicate responses only if the same identity facts and counts agree. | Double with token_count, sum cumulative totals, or collapse a turn to one response. | `codex-deltas` |
| 7 | Join Codex model from turn_context.payload.model on payload.turn_id in the same file/thread. Backfill earlier unresolved calls when the context arrives. Use null until then; conflict on two different context models for one turn. | Leave model null or use an unverified hint, placing all tokens in the wrong model bucket. | `codex-context` |
| 8 | Claude resume and compact lineage/boundaries do not reset identity, replay calls or contribute counts. A clear or subprocess with a different native id remains a separate file/session. In real files, no call id has been seen again within a file across a resume or compaction record; NOT CONFIRMED for every resume mode. The repeated call in the synthetic fixture is a defensive case. | Count initial calls again in a new segment. | `claude-resume` |
| 9 | Consume lines one at a time and advance only past complete newline-terminated lines. Leave the last fragment for the next pass, even if it parses. | Count an uncommitted line. | `partial-line` |
| 10 | Re-ingest starts at the committed byte offset for an append. Dedup against persisted call keys, including duplicates arriving across invocations. | Start from zero and add old calls; alternatively, count a replayed call in the new suffix. | `grew-file` |

Claude top-level file stem agrees with record sessionId; derive key `session:<id>`. A child file has parent sessionId and agentId. Validate both against the layout when present; key `agent:<parent id>:<agent id>`. Encode components independently so separators in a supplied id cannot create a collision (use percent escaping of % and : by direct string replacement). A sidecar link is structural only: scan the candidate parent file for assistant content with a tool_use block named Agent and matching id; use project_agent_invocations to extract candidate ids and claude_parent to match them. claude_parent_layout chooses the candidate: with no parentAgentId (absent or null) the main file; with one that is a valid value, holds no "/" and is not the child's own agent id, the file of that agent in the child's own folder; otherwise none, so no file is read. There is no fall back to the main file, and a parentAgentId alone links nothing: the call must be found. A child whose session folder name is not a valid value has no candidate, and a sidecar or parent file whose name the filesystem encoding cannot hold is a file that is not there. Two children that name each other are both linked; tally does not check for cycles. The shell walks and reads the files only. Persist no tool row. Deduplicate appearances of the same invocation by assistant message id and tool id. A link is nullable and can be filled on a later ingestion when evidence appears. Codex session_meta.payload.id is the thread key. Use `thread:<id>`; ensure payload.thread_id on usage agrees. [built] Reverting a thread starts a second file for it, `rollout-<time>-<thread id>_<rollout id>.jsonl`, whose header names the thread and which repeats no earlier record (read from the Codex source, not seen in a real file). It is stored as its own session `thread:<thread id>:<rollout id>`; the header id and each usage record's thread_id must be the thread id. A file already stored keeps its stored key. For a child, explicit parent_thread_id gives the optional parent key. The session_id field on child usage may name the parent and does not group calls. Do not infer a Codex parent by layout or model. Missing required identity or conflicting known identity is a file refusal.

The observed file facts for plan_read are path digest, device/inode, snapshot size and mtime, and the head/tail digests at the saved offset. Continue when identity and anchors match and size did not shrink. Refuse replacement, truncation, changed anchors and same-size changed mtime, for a Claude file. [built] A Codex file may be written again as a new file (compressed after some days, unpacked on resume), so for it device, inode and mtime are not compared: refuse truncation and changed anchors only. For a compressed file the size and offsets are of the unpacked bytes. The old snapshot may include an uncommitted fragment. Reread that fragment from the committed offset after growth. Validate descriptor/path identity and anchors at commit; if the file grew, defer new bytes beyond the snapshot. Refuse a detected rewrite. Bounded anchors do not prove identical middle bytes on every rewrite; the supported writer contract is append-only, [built] which for a Codex file also allows compressing it and unpacking it into a new file with the same bytes. Keep the old database after such a refusal, since a new one holds only the files still there. There is no automatic delete/replay. Header identity needed for an offset-zero file is decoded before accepting calls; bounded source rescans for late Claude parent evidence are metadata-only and never recount usage.

**Coverage of the format notes.** Claude versions were 2.1.325 through 2.1.337. Codex versions were 0.169 through 0.172. How Codex compresses a session file and unpacks it on resume was read from its source and not confirmed against an installed release. Confidence in the counting rules is limited to those formats. **Other points not confirmed.** The behavior of every resume/continue form and of older clients is unknown. The meaning of attachment totalTokens is not confirmed. Whether cost-state carries totals under other keys is not confirmed; it is described as cumulative (NOT CONFIRMED). Whether null-stop Claude calls later appear with a different id, whether cache-creation buckets always add to the reported total, advisor usage and some entrypoints are not confirmed. Codex resume/fork and pre-token_usage_record coverage were not confirmed, nor was the reason for files with no deltas or whether cache-write is ever nonzero. Unknown older formats do not get a fallback counter.

## Worked examples

JSONL blocks show all bytes except that the final line is newline-terminated unless explicitly labelled otherwise. All text, ids and model names are fabricated. A turn row summary below gives key, model, time and tuple. Session rows list call_count and the summed tuple. Unless noted, session times are the first and last turn times shown, parent is null and model is the displayed one. A test checks `ingested_at` against two clock samples it takes around the command, and derives file identity and progress from the installed fixture.

### baseline-single

`project/base.jsonl`

```jsonl
{"type":"assistant","sessionId":"base","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"m1","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}}}
```

Claude turn `m1`, demo-c, 2040-01-01T00:00:01.000Z, `(4, 2, 1, 3, 1)`. `session:base` has 1 call and totals `(4, 2, 1, 3, 1)`. Wrong: no turns and zeros if an ingester ignores assistant usage.

### claude-blocks

`project/blocks.jsonl`

```jsonl
{"type":"assistant","sessionId":"blocks","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"m2","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}},"apiBlockIndex":0}
{"type":"assistant","sessionId":"blocks","timestamp":"2040-01-01T00:00:02.000Z","message":{"id":"m2","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}},"apiBlockIndex":1}
{"type":"assistant","sessionId":"blocks","timestamp":"2040-01-01T00:00:03.000Z","message":{"id":"m2","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}},"apiBlockIndex":2}
```

Claude turn `m2`, demo-c, 2040-01-01T00:00:01.000Z, `(4, 2, 1, 3, 1)`. `session:blocks` has 1 call and totals `(4, 2, 1, 3, 1)`. Wrong: 3 calls and `(12, 6, 3, 9, 3)`.

### claude-synthetic — wrong call count only

`project/synth.jsonl`

```jsonl
{"type":"assistant","sessionId":"synth","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"m0","model":"<synthetic>","usage":{"input_tokens":0,"cache_read_input_tokens":0,"cache_creation_input_tokens":0,"output_tokens":0,"output_tokens_details":{"thinking_tokens":0}}}}
{"type":"assistant","sessionId":"synth","timestamp":"2040-01-01T00:00:02.000Z","message":{"id":"m3","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}}}
```

Claude turn `m3`, demo-c, 2040-01-01T00:00:02.000Z, `(4, 2, 1, 3, 1)`. `session:synth` has 1 call and totals `(4, 2, 1, 3, 1)`. Wrong: 2 calls, same token totals.

### claude-zero-call — a call with no tokens

`project/zero.jsonl`

```jsonl
{"type":"assistant","sessionId":"zero","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"m0","model":"demo-c","usage":{"input_tokens":0,"cache_read_input_tokens":0,"cache_creation_input_tokens":0,"output_tokens":0,"output_tokens_details":{"thinking_tokens":19}}}}
```

Claude turn `m0`, demo-c, 2040-01-01T00:00:01.000Z, `(0, 0, 0, 0, 0)`. `session:zero` has 1 call and totals `(0, 0, 0, 0, 0)`. Wrong: refuse the file `INVALID_USAGE`, or store reasoning 19.

### claude-child — roll-up totals and parent attribution

`project/parent.jsonl`

```jsonl
{"type":"assistant","sessionId":"parent","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"m4","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}},"content":[{"type":"tool_use","name":"Agent","id":"tool-demo","input":{}}]}}
{"type":"user","sessionId":"parent","timestamp":"2040-01-01T00:00:02.000Z","toolUseResult":{"agentId":"tiny","totalTokens":16,"usage":{"input_tokens":7,"cache_read_input_tokens":3,"cache_creation_input_tokens":2,"output_tokens":4,"output_tokens_details":{"thinking_tokens":1}}}}
```

`project/parent/subagents/agent-tiny.jsonl`

```jsonl
{"type":"assistant","sessionId":"parent","timestamp":"2040-01-01T00:00:03.000Z","message":{"id":"m5","model":"demo-c","usage":{"input_tokens":7,"cache_read_input_tokens":3,"cache_creation_input_tokens":2,"output_tokens":4,"output_tokens_details":{"thinking_tokens":1}}},"isSidechain":true,"agentId":"tiny"}
```

`project/parent/subagents/agent-tiny.meta.json`

```json
{"toolUseId":"tool-demo"}
```

`project/parent/subagents/agent-loose.jsonl`

```jsonl
{"type":"assistant","sessionId":"parent","timestamp":"2040-01-01T00:00:04.000Z","message":{"id":"m6","model":"demo-c","usage":{"input_tokens":2,"cache_read_input_tokens":0,"cache_creation_input_tokens":0,"output_tokens":1,"output_tokens_details":{"thinking_tokens":0}}},"isSidechain":true,"agentId":"loose"}
```

`project/parent/subagents/agent-loose.meta.json`

```json
{"toolUseId":"tool-other"}
```

Turns `m4`, `m5`, `m6` have model demo-c and times 2040-01-01T00:00:01.000Z, 2040-01-01T00:00:03.000Z, 2040-01-01T00:00:04.000Z respectively. Their tuples are `(4, 2, 1, 3, 1)`, `(7, 3, 2, 4, 1)` and `(2, 0, 0, 1, 0)`. Each has one call in its own session row, `session:parent`, `agent:parent:tiny` and `agent:parent:loose`, respectively. Only tiny has parent_session_key `session:parent`. The sum across the three is `(13, 5, 3, 8, 2)`. Wrong: `(20, 8, 5, 12, 3)` if the roll-up is added. Folder-only linking instead sets `agent:parent:loose.parent_session_key` to `session:parent` rather than null. That linking error changes no count or token column.

### claude-nested — a child started by a child

`project/nest.jsonl`

```jsonl
{"type":"assistant","sessionId":"nest","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"n1","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}},"content":[{"type":"tool_use","name":"Agent","id":"tool-outer","input":{}}]}}
```

`project/nest/subagents/agent-outer.jsonl`

```jsonl
{"type":"assistant","sessionId":"nest","timestamp":"2040-01-01T00:00:02.000Z","message":{"id":"n2","model":"demo-c","usage":{"input_tokens":3,"cache_read_input_tokens":1,"cache_creation_input_tokens":0,"output_tokens":2,"output_tokens_details":{"thinking_tokens":1}},"content":[{"type":"tool_use","name":"Agent","id":"tool-inner","input":{}}]},"isSidechain":true,"agentId":"outer"}
```

`project/nest/subagents/agent-outer.meta.json`

```json
{"toolUseId":"tool-outer"}
```

`project/nest/subagents/agent-inner.jsonl`

```jsonl
{"type":"assistant","sessionId":"nest","timestamp":"2040-01-01T00:00:03.000Z","message":{"id":"n3","model":"demo-c","usage":{"input_tokens":2,"cache_read_input_tokens":0,"cache_creation_input_tokens":0,"output_tokens":1,"output_tokens_details":{"thinking_tokens":0}}},"isSidechain":true,"agentId":"inner"}
```

`project/nest/subagents/agent-inner.meta.json`

```json
{"toolUseId":"tool-inner","parentAgentId":"outer"}
```

Turns `n1`, `n2`, `n3` are each one call in its own session row, `session:nest`, `agent:nest:outer` and `agent:nest:inner`, with tuples `(4, 2, 1, 3, 1)`, `(3, 1, 0, 2, 1)` and `(2, 0, 0, 1, 0)`. The parent of outer is `session:nest`; the parent of inner is `agent:nest:outer`. Wrong: inner's parent null, or `session:nest`.

### claude-attachment — wrong output count

`project/attach.jsonl`

```jsonl
{"type":"assistant","sessionId":"attach","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"m7","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1},"iterations":[{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}],"cache_creation":{"ephemeral_5m_input_tokens":1,"ephemeral_1h_input_tokens":0}}}}
{"type":"attachment","sessionId":"attach","timestamp":"2040-01-01T00:00:02.000Z","attachment":{"type":"queued_command","usage":{"durationMs":115,"toolUses":2,"totalTokens":19}}}
{"type":"cost-state","sessionId":"attach","timestamp":"2040-01-01T00:00:03.000Z","modelUsage":{"demo-c":{"inputTokens":4,"outputTokens":3}}}
```

Claude turn `m7`, demo-c, 2040-01-01T00:00:01.000Z, `(4, 2, 1, 3, 1)`. `session:attach` has 1 call and totals `(4, 2, 1, 3, 1)`. Wrong: one call with tuple (4, 2, 1, 22, 1) if the 19 attachment tokens are assigned to output. Counting mirrored iterations instead yields (8, 4, 2, 6, 2). NOT CONFIRMED: where the usage key sits is not measured precisely; this fixture places it under attachment.

### claude-resume

`project/resume.jsonl`

```jsonl
{"type":"assistant","sessionId":"resume","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"m8","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}}}
{"type":"derived-from","sessionId":"resume","timestamp":"2040-01-01T00:00:02.000Z","sessions":[{"id":"resume","via":"resume","type":"claude_code_session"}]}
{"type":"system","sessionId":"resume","timestamp":"2040-01-01T00:00:03.000Z","subtype":"compact_boundary","logicalParentUuid":"demo-before","compactMetadata":{"trigger":"manual","preTokens":21,"postTokens":8}}
{"type":"user","sessionId":"resume","timestamp":"2040-01-01T00:00:04.000Z","isCompactSummary":true}
{"type":"assistant","sessionId":"resume","timestamp":"2040-01-01T00:00:04.000Z","message":{"id":"m8","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}},"apiBlockIndex":1}
{"type":"assistant","sessionId":"resume","timestamp":"2040-01-01T00:00:05.000Z","message":{"id":"m9","model":"demo-c","usage":{"input_tokens":3,"cache_read_input_tokens":1,"cache_creation_input_tokens":0,"output_tokens":2,"output_tokens_details":{"thinking_tokens":1}}}}
```

Turns `m8` and `m9`, demo-c, 2040-01-01T00:00:01.000Z and 2040-01-01T00:00:05.000Z, `(4, 2, 1, 3, 1)` and `(3, 1, 0, 2, 1)`. `session:resume` has 2 calls and totals `(7, 3, 1, 5, 2)`. Wrong: 3 calls and `(11, 5, 2, 8, 3)` if the reader resets seen ids and counts the repeated m8 after the boundary. In real files, no call id has been seen again within a file across a resume or compaction record.

### partial-line

`project/partial.jsonl` (no LF after the last displayed bytes)

```jsonl
{"type":"assistant","sessionId":"partial","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"ma","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}}}
{"type":"assistant","sessionId":"partial","timestamp":"2040-01-01T00:00:02.000Z","message":{"id":"mb","model":"demo-c","usage":{"input_tokens":3,"cache_read_input_tokens":1,"cache_creation_input_tokens":0,"output_tokens":2,"output_tokens_details":{"thinking_tokens":1}}}}
```

Turn `ma`, demo-c, 2040-01-01T00:00:01.000Z, `(4, 2, 1, 3, 1)`. `session:partial` has 1 call and totals `(4, 2, 1, 3, 1)`. next_offset = 272; pending_files = 1. Wrong: count the final valid JSON without LF and get 2 calls and `(7, 3, 1, 5, 2)`.

A second snapshot variant ends after a genuinely truncated object. The entire file is below. Again the final displayed bytes have **no LF**.

```jsonl
{"type":"assistant","sessionId":"partial","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"ma","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}}}
{"type":"ass
```

Expected rows, totals and committed offset are the same as above. Wrong: fail the transaction and leave zero calls by parsing the fragment as a complete line.

### grew-file

`snapshot-a/project/grow.jsonl`

```jsonl
{"type":"assistant","sessionId":"grow","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"mc","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}}}
```

`snapshot-b/project/grow.jsonl`

```jsonl
{"type":"assistant","sessionId":"grow","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"mc","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}}}
{"type":"assistant","sessionId":"grow","timestamp":"2040-01-01T00:00:02.000Z","message":{"id":"mc","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}},"apiBlockIndex":1}
{"type":"assistant","sessionId":"grow","timestamp":"2040-01-01T00:00:03.000Z","message":{"id":"md","model":"demo-c","usage":{"input_tokens":3,"cache_read_input_tokens":1,"cache_creation_input_tokens":0,"output_tokens":2,"output_tokens_details":{"thinking_tokens":1}}}}
```

These blocks show two snapshots of the same path and inode. Append the suffix from snapshot B. Initial turn `mc`, demo-c, 2040-01-01T00:00:01.000Z, `(4, 2, 1, 3, 1)`; second pass adds only `md`, demo-c, 2040-01-01T00:00:03.000Z, `(3, 1, 0, 2, 1)`. `session:grow` has 2 calls and totals `(7, 3, 1, 5, 2)`. The second pass inserts one turn, a third unchanged pass inserts zero. Move next_offset from 269 to 825. Wrong: 3 calls and `(11, 5, 2, 8, 3)` if the new duplicate counts.

### codex-deltas

`2040/01/01/rollout-demo-delta.jsonl`

```jsonl
{"type":"session_meta","ordinal":1,"timestamp":"2040-01-01T00:00:01.000Z","payload":{"id":"delta","session_id":"delta"}}
{"type":"turn_context","ordinal":2,"timestamp":"2040-01-01T00:00:02.000Z","payload":{"turn_id":"t1","model":"demo-x"}}
{"type":"token_usage_record","ordinal":3,"timestamp":"2040-01-01T00:00:03.000Z","payload":{"thread_id":"delta","session_id":"delta","turn_id":"t1","root_turn_id":"t1","response_id":"r1","usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14},"turn_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14},"thread_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14}}}
{"type":"event_msg","ordinal":4,"timestamp":"2040-01-01T00:00:04.000Z","payload":{"type":"token_count","info":{"last_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14},"total_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14}}}}
{"type":"token_usage_record","ordinal":5,"timestamp":"2040-01-01T00:00:05.000Z","payload":{"thread_id":"delta","session_id":"delta","turn_id":"t1","root_turn_id":"t1","response_id":"r2","usage":{"input_tokens":6,"cached_input_tokens":1,"cache_write_input_tokens":1,"output_tokens":3,"reasoning_output_tokens":1,"total_tokens":9},"turn_token_usage":{"input_tokens":16,"cached_input_tokens":4,"cache_write_input_tokens":1,"output_tokens":7,"reasoning_output_tokens":3,"total_tokens":23},"thread_token_usage":{"input_tokens":16,"cached_input_tokens":4,"cache_write_input_tokens":1,"output_tokens":7,"reasoning_output_tokens":3,"total_tokens":23}}}
{"type":"event_msg","ordinal":6,"timestamp":"2040-01-01T00:00:06.000Z","payload":{"type":"token_count","info":{"last_token_usage":{"input_tokens":6,"cached_input_tokens":1,"cache_write_input_tokens":1,"output_tokens":3,"reasoning_output_tokens":1,"total_tokens":9},"total_token_usage":{"input_tokens":16,"cached_input_tokens":4,"cache_write_input_tokens":1,"output_tokens":7,"reasoning_output_tokens":3,"total_tokens":23}}}}
```

Turns `r1` and `r2`, demo-x, 2040-01-01T00:00:03.000Z and 2040-01-01T00:00:05.000Z, `(10, 3, 0, 4, 2)` and `(6, 1, 1, 3, 1)`. `thread:delta` has 2 calls and totals `(16, 4, 1, 7, 3)`. Wrong: 4 calls and `(32, 8, 2, 14, 6)` if both streams count; `(26, 7, 1, 11, 5)` if thread totals replace both deltas before summing.

### codex-context — wrong model attribution only

`2040/01/01/rollout-demo-join.jsonl`

```jsonl
{"type":"session_meta","ordinal":1,"timestamp":"2040-01-01T00:00:01.000Z","payload":{"id":"join","session_id":"parent-thread","parent_thread_id":"parent-thread"}}
{"type":"token_usage_record","ordinal":2,"timestamp":"2040-01-01T00:00:02.000Z","payload":{"thread_id":"join","session_id":"parent-thread","turn_id":"t9","root_turn_id":"t9","response_id":"r9","usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14},"turn_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14},"thread_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14}}}
{"type":"turn_context","ordinal":3,"timestamp":"2040-01-01T00:00:03.000Z","payload":{"turn_id":"t9","model":"demo-joined"}}
```

Turn `r9`, demo-joined, 2040-01-01T00:00:02.000Z, `(10, 3, 0, 4, 2)`. `thread:join` has 1 call and totals `(10, 3, 0, 4, 2)`. Its parent is `thread:parent-thread`. The usage record also names that parent in session_id; the child still owns the row. Ingesting the first two complete lines first yields model null until the context line is appended (record ordering is not measured). Wrong: `(10, 3, 0, 4, 2)` in the unknown model bucket and zero in demo-joined. Global totals alone miss this error.

### replaced-file

`snapshot-a/project/grow.jsonl` and `snapshot-b/project/grow.jsonl` contain identical bytes. The fixture installs snapshot B at the same path using a different inode while keeping the old inode alive until the substitution is complete.

```jsonl
{"type":"assistant","sessionId":"grow","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"mc","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}}}
```

Right: snapshot A gives one mc turn and session totals (4, 2, 1, 3, 1). Snapshot B exits 3 with CHANGED_FILE and both rows and the saved offset stay intact. Wrong: exit 0 after accepting or replaying the replacement. A blind additive replay yields (8, 4, 2, 6, 2).

### truncated-file

`snapshot-a/project/grow.jsonl` has the single complete line below.

```jsonl
{"type":"assistant","sessionId":"grow","timestamp":"2040-01-01T00:00:01.000Z","message":{"id":"mc","model":"demo-c","usage":{"input_tokens":4,"cache_read_input_tokens":2,"cache_creation_input_tokens":1,"output_tokens":3,"output_tokens_details":{"thinking_tokens":1}}}}
```

`snapshot-b/project/grow.jsonl` is the same inode after truncation to zero bytes. The entire second file is empty.

```jsonl
```

Right: exit 3 with CHANGED_FILE on B, with snapshot A's one mc turn, (4, 2, 1, 3, 1), and offset preserved. Wrong: a reset/replay loses the row and falls to (0, 0, 0, 0, 0).

### codex-grew-file — model backfill on append — the first wrong case changes only the model column

`snapshot-a/2040/01/01/rollout-demo-join.jsonl`

```jsonl
{"type":"session_meta","ordinal":1,"timestamp":"2040-01-01T00:00:01.000Z","payload":{"id":"join","session_id":"parent-thread","parent_thread_id":"parent-thread"}}
{"type":"token_usage_record","ordinal":2,"timestamp":"2040-01-01T00:00:02.000Z","payload":{"thread_id":"join","session_id":"parent-thread","turn_id":"t9","root_turn_id":"t9","response_id":"r9","usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14},"turn_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14},"thread_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14}}}
```

Append the suffix on the same inode. The complete second snapshot is `snapshot-b/2040/01/01/rollout-demo-join.jsonl`.

```jsonl
{"type":"session_meta","ordinal":1,"timestamp":"2040-01-01T00:00:01.000Z","payload":{"id":"join","session_id":"parent-thread","parent_thread_id":"parent-thread"}}
{"type":"token_usage_record","ordinal":2,"timestamp":"2040-01-01T00:00:02.000Z","payload":{"thread_id":"join","session_id":"parent-thread","turn_id":"t9","root_turn_id":"t9","response_id":"r9","usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14},"turn_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14},"thread_token_usage":{"input_tokens":10,"cached_input_tokens":3,"cache_write_input_tokens":0,"output_tokens":4,"reasoning_output_tokens":2,"total_tokens":14}}}
{"type":"turn_context","ordinal":3,"timestamp":"2040-01-01T00:00:03.000Z","payload":{"turn_id":"t9","model":"demo-joined"}}
```

Right: A writes one r9 call and the thread session with (10, 3, 0, 4, 2), model null. B inserts zero calls and backfills both model columns to demo-joined, preserving count and time. Wrong: (10, 3, 0, 4, 2) remains in the unknown-model bucket, or recounting doubles the numbers.

## Quota

```text
python3 -m tally.shell.cli quota --now <epoch seconds>
```

The command says how fast a usage quota is being used up. The request is read from standard input, at most 33554432 bytes, and the reply is printed as one JSON line. `--now` is required, finite and given once; otherwise it is a usage error. The command reads no file and no clock, and `ingest` uses none of it. `tally/core/quota.py` holds the arithmetic and `tally/core/quota_request.py` reads the request and builds the reply.

### Request, version 1

Exactly these keys:

```text
{"version": 1, "reset_seconds": <number>,
 "vendors": {"claude"|"codex": {"used_percent": <number|null>, "window_minutes": <number|null>,
             "resets_at": <number|null>,
             "history": null | [[<number|null>, <number|null>, <number|null>], ...]}}}
```

`vendors` may be empty. A history row is exactly three values: a time, the used percent and the reset time of that reading. Times are epoch seconds. A bool is not a number. Every number must be finite and convertible to a float: `1e999` and `10**400` written out are refused.

### Reply, version 1

`{"version": 1, "vendors": {...}}`, holding the vendors asked. Each vendor holds `elapsed_percent`, `pace`, `projected_percent`, `runs_out_at`, `verdict`, `cannot_tell` and `recent`, unrounded. When the vendor cannot be told, `cannot_tell` is the reason and the other six are null; otherwise `cannot_tell` is null. `recent` is also null when `history` is null.

### Arithmetic

The window starts at `resets_at` minus `window_minutes` minutes. `elapsed_percent` is the share of the window gone at `--now`, `pace` is `used_percent` divided by it, so 1.0 is an even burn, and `projected_percent` is `pace` times 100, not capped. `runs_out_at` is the time 100% is reached at the average rate since the start, and null unless `projected_percent` is above 100. `verdict` is `runs out before reset` when `projected_percent` is above 100, else `on pace` when `pace` is at least 0.9, else `under pace`.

Constants: `MAX_WINDOW_MINUTES` 527040 (366 days), `MIN_ELAPSED_PERCENT` 1.0, `ON_PACE_FLOOR` 0.9, `RECENT_HOURS` 24.

`cannot_tell`, in the order checked:

| Reason | When |
|---|---|
| the used percent is missing or outside 0 to 100 | `used_percent` is null or outside 0 to 100 |
| the window length is missing or outside 1 minute to a year | `window_minutes` is null, below 1 or above `MAX_WINDOW_MINUTES` |
| the reset time is missing | `resets_at` is null |
| the reading's window has already reset | `--now` is at or after `resets_at` |
| now is before the window's start | `--now` is before the start |
| less than 1% of the window has gone | below `MIN_ELAPSED_PERCENT` |

`recent` is the rate from the history rows whose time is within the last `RECENT_HOURS` hours up to `--now`, whose used percent is 0 to 100 and whose reset time is within `reset_seconds` of `resets_at`. It is `{"points", "span_hours", "projected_percent", "cannot_tell": null}`: the points used between the earliest and newest of those rows, their distance in hours, and the used percent at the reset at that rate from the newest row, not capped. Otherwise it is `{"cannot_tell": <reason>}`: `fewer than two readings in the last 24 hours`, `the kept readings are at one time` or `the percentage fell inside the window`.

### Refusals and exit codes

A refusal exits 1, prints nothing on standard output and one line on standard error, `quota refused: <WORD>: <sentence>`, a fixed sentence per word, which names a fix only where a fixed one is known to work. The checks run in this order:

| Word | When |
|---|---|
| `IO_ERROR` | standard input is closed or cannot be read |
| `LIMIT` | the request is over 33554432 bytes |
| `INVALID_REQUEST` | not JSON, a duplicate key, a NaN or Infinity literal, not an object, or other top-level keys than the three |
| `UNKNOWN_VERSION` | `version` is not the integer 1 |
| `INVALID_REQUEST` | anything else: a missing or extra key, a wrong type, a history row that is not three values, another vendor name, a number that is not finite or is too large for a float, or a computed result that holds a number that is not finite |

Exit 0: answered, a vendor with `cannot_tell` included. Exit 2: usage.

## Report

```text
python3 -m tally.shell.cli report --db <tally-database> --from <epoch seconds> --to <epoch seconds>
```

The command prints one JSON line of what the database holds in a time range. `--from` and `--to` are whole epoch seconds, each given exactly once, with `0 <= from < to <= 253402300799`; `from` is inclusive and `to` is exclusive. Anything else is a usage error. The command reads no clock: every time it prints comes from its arguments or the stored rows. The shell turns the two arguments into canonical UTC text, and the core compares stored times with that text. It opens the database read-only (`mode=ro`) and never creates it, admits the file the way `ingest` admits it (header, application id, user_version, two-table schema), reads every session and turn row in one read transaction, closes the connection, then computes. A locked database is waited on for 30 seconds, a default that is a parameter of the shell function. The decisions are in `tally/core/report.py`; the SQL stays in `tally/shell/store.py`. There is no schema change: the report reads the two tables of version 1 and adds no column and no vendor.

The reply holds `version` 1, `from` and `to` written as `YYYY-MM-DDTHH:MM:SS.sssZ`, and `vendors` with both `claude` and `codex`, each with zero figures and empty lists when nothing falls in its range. Each vendor holds `first_stored_call` and `last_stored_call`, the first and last stored call time over the whole database, null when the vendor has no stored call: they say what span is stored, whether or not it falls in the range. Then come `totals`, `models` and `top_sessions`. Only calls with a stored time inside the range count toward any figure; the five token columns and the two vendors are never added together. Note the two vendors' `input_tokens` are not the same measure: Codex's includes cache reads, and whether Claude's native input excludes the cache counters was not measured ("Counting rules"). Reasoning is part of output on both sources, not a separate supply.

`totals` holds `sessions`, the top sessions with at least one call in the range, `calls`, and the five token figures, over every in-range call of the vendor. `models` holds one row per model in the range, sorted by name with the absent model last, each with `model`, `sessions` (the top sessions holding a call of that model), `calls` and the five figures. `top_sessions` holds at most 5 sessions, ranked by output tokens most first, then calls most first, then the session key in ascending order.

A session is a top session plus its subagents, and a top session's figures cover its own calls plus its subagents'. Each top session entry holds `session_key`, `id` (the native id, unescaped: `%3A` back to `:`, then `%25` back to `%`), `first_call` and `last_call` in the range, `models` sorted with the absent model last, `calls`, the five figures, and `subagent_sessions`, the number of child sessions under it that have a call in the range; the top itself is not counted. A Claude `agent:<parent>:<agent>` key counts under `session:<parent>` whether that parent row is stored or not. A Codex key follows the stored parent keys to the last key that has a session row; a key with no row of its own stands alone; a loop ends at the smallest key in it.

[built] Before any grouping, every `thread:<id>:<rollout>` row is read as part of `thread:<id>`, whether or not a `thread:<id>` row is stored: one thread, with one `session_key` and `id`, and its parts are not subagent sessions. Its parent is that of the `thread:<id>` row, else that of the first part in session-key order that has one.

A refusal exits 1, prints nothing on standard output and one line on standard error, `report refused: <WORD>: <sentence>`, a fixed sentence per word, held in the core in the module's own table, not in `REFUSAL_FIXES`, which belongs to `ingest`:

| Word | Sentence |
|---|---|
| `UNFINISHED_WRITE` | no report was made; a writer stopped in the middle of a write, and the next ingest on this database repairs it. |
| `BUSY` | no report was made; another process holds the database locked. |
| `INVALID_DATABASE` | no report was made; the database could not be read, or is not a tally database of this version. |

The next `ingest` on the database repairs an unfinished write only if it gets as far as opening the database for writing: one refused for its root, or run on a write-protected file, does not.

Which word a failed read gets is decided by a pure function in `tally/core/report.py` from the `sqlite3` error name text, `sqlite_errorname`: `SQLITE_READONLY_ROLLBACK` is UNFINISHED_WRITE, the four `SQLITE_BUSY` names are BUSY, and anything else, no name included, is INVALID_DATABASE. A refused read leaves the database and any journal untouched. Exit 0: answered, an empty vendor included. Exit 2: usage. As with `ingest`, a refused file leaves no record in the database: a caller learns that a run left files out from the exit code and `refused_files`, and the report counts only stored rows.

## Out of scope

Message text, content snippets, attachments as stored data, tool-call or tool-result rows, cwd/project/branch, lane/role, cost estimates, dashboards, key management, live source mutation, existing database migration, retroactive old-log format support, model/harness setup, scheduling, using Shuttle as a builder harness, and any publishing or production rollout.

## Repository and review

Tests and the shell identify result variants with `isinstance`. Named tuples with equal fields compare equal, so equality is only for fields after the variant is identified.

The README describes local `pi` building and stronger-agent frame and review. Follow the change boundaries in `AGENTS.md`, section "Everyone". Put visible tests in `tests/by_value/`; process tests build env with `tally.core.environment.git_environment(os.environ, os.devnull)` (`CODING_STANDARDS.md`, rule "The caller's environment"). The check command and its limits are in `checks/all.sh`. A separate reviewer repeats the check against the patch on the Linux build host using synthetic fixtures, including red-first evidence on the base. This gives equivalent evidence for the read/SQLite behavior without exposing live transcripts. Held-back cases remain outside the checkout and outside the builder's readable roots.
