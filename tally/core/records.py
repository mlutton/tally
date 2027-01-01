"""Value types, line decoding and record projection: values in, values or reason words out.

Every value type of the core is defined here. See docs/spec.md, "Functional core first",
"Reason words" and "Frame behaviour".
"""

import json
from typing import NamedTuple

Source = str
Reason = str
UTC = str
Json = None | bool | int | float | str | list["Json"] | dict[str, "Json"]
JsonObject = dict[str, Json]
Counts = tuple[int, int, int, int, int]  # input, cache read, cache write, output, reasoning

MAX_COUNT = 9223372036854775807
MAX_TEXT_BYTES = 256
MIXED_MODEL = "<mixed>"
SYNTHETIC_MODEL = "<synthetic>"

# One fixed sentence per reason word (IO_ERROR has a second one, for file number 0): what was not done,
# and what would fix it where a fix is known to work, else the reason. None tells the caller to drop input.
REFUSAL_FIXES = {
    "INVALID_SOURCE": "nothing was ingested; the root, or the archive folder, is not a real folder.",
    "INVALID_DATABASE": "nothing more was stored; the database could not be opened, read or written, "
    "or is not a tally database outside the source folders.",
    "IO_ERROR": "the file was not stored; it, or a file read with it, could not be read.",
    "CHANGED_FILE": "the file was not stored; it is not as it was when last stored, "
    "and the database may hold sessions whose files are gone.",
    "INVALID_LINE": "the file was not stored; it holds a line this version cannot count.",
    "INVALID_IDENTITY": "the file was not stored; its session could not be established from it and its name, "
    "or another file holds that session.",
    "INVALID_USAGE": "the file was not stored; it holds token counts that are not valid.",
    "CONFLICT": "the file was not stored; it repeats a message or turn id with other facts.",
    "LIMIT": "the file was not stored; a line is over 8388608 bytes, a turn map over 4194304 bytes, "
    "or a compressed file over 268435456 bytes unpacked.",
    "NEEDS_ZSTD": "the compressed file was not stored; run tally with Python 3.14 or later built with zstd.",
    "INVALID_COMPRESSION": "the compressed file was not stored; it cannot be unpacked to its end: "
    "it is damaged, cut short, empty or not zstd data.",
}
IO_ERROR_BEFORE_THE_FIRST_FILE = "nothing was stored; a source folder could not be listed or read."
# The words that refuse one file and let the run go on. Any other word stops the run.
FILE_REFUSALS = (
    "CHANGED_FILE",
    "INVALID_LINE",
    "INVALID_IDENTITY",
    "INVALID_USAGE",
    "CONFLICT",
    "LIMIT",
    "NEEDS_ZSTD",
    "INVALID_COMPRESSION",
    "IO_ERROR",
)
ID_CHARS = 36  # the length of each id in a rollout name that holds two


class Error(NamedTuple):
    code: Reason


class Ignore(NamedTuple):
    pass


class Insert(NamedTuple):
    pass


class Skip(NamedTuple):
    pass


class Start(NamedTuple):
    pass


class ChangedFile(NamedTuple):
    pass


class StopBeforeLine(NamedTuple):
    pass


class Create(NamedTuple):
    pass


class Open(NamedTuple):
    pass


class Conflict(NamedTuple):
    code: Reason


class Continue(NamedTuple):
    offset: int


class Advance(NamedTuple):
    offset: int


class Session(NamedTuple):
    native_id: str
    parent_thread_id: str | None


class Call(NamedTuple):
    key: str
    source_turn_id: str | None
    timestamp: UTC
    model: str | None
    counts: Counts
    session_native_id: str
    thread_id: str | None


class ClaudeCall(NamedTuple):
    call: Call
    agent_id: str | None
    is_sidechain: bool


class CodexCall(NamedTuple):
    call: Call


class CodexContext(NamedTuple):
    source_turn_id: str
    model: str


class AgentInvocation(NamedTuple):
    tool_use_id: str
    message_id: str


class DayFolder(NamedTuple):
    sessions: tuple[tuple[str, str], ...]  # (plain name, name of the form to read), by plain name
    unread: tuple[str, ...]


class Layout(NamedTuple):
    kind: str
    file_stem: str
    parent_folder_id: str | None
    agent_stem_id: str | None


class IdentityFacts(NamedTuple):
    native_id: str
    parent_thread_id: str | None
    agent_id: str | None
    is_sidechain: bool
    thread_id: str | None


class SessionIdentity(NamedTuple):
    key: str
    parent_key: str | None


class Summary(NamedTuple):
    call_count: int
    counts: Counts
    started_at: UTC | None
    ended_at: UTC | None
    known_model: str | None
    has_distinct_models: bool
    unresolved_count: int


class SavedProgress(NamedTuple):
    file_key: str
    device: int
    inode: int
    next_offset: int
    head_sha256: str
    tail_sha256: str
    observed_size: int
    observed_mtime_ns: int


class ObservedFile(NamedTuple):
    file_key: str
    device: int
    inode: int
    size: int
    mtime_ns: int
    head_sha256: str
    tail_sha256: str


class RootFacts(NamedTuple):
    is_symlink: bool
    is_dir: bool


class DatabaseFacts(NamedTuple):
    exists: bool
    is_symlink: bool
    under_root: bool
    header: bytes


class ArchiveFacts(NamedTuple):
    empty: bool  # the value of --archive is empty
    missing: bool  # nothing is at the path; a step of it that is not a folder does not count
    is_symlink: bool
    is_dir: bool
    holds_database: bool


class Read(NamedTuple):
    pass


class Absent(NamedTuple):
    pass


def refusal_line(code: Reason, ordinal: int) -> str:
    """The one line a refused command prints. It holds no path, record or raw value."""
    sentence = IO_ERROR_BEFORE_THE_FIRST_FILE if code == "IO_ERROR" and ordinal == 0 else REFUSAL_FIXES[code]
    return f"ingest refused: {code} file={ordinal}: {sentence}"


def files_own_refusal(code: Reason) -> bool:
    """Whether the word, met while one file is stored, refuses that file only."""
    return code in FILE_REFUSALS


def exit_code(stopped: bool, refused: int) -> int:
    """`ingest`'s exit code: 1 the run stopped, 3 it reached the end with files refused, else 0."""
    if stopped:
        return 1
    return 3 if refused else 0


def success_line(files: int, inserted_turns: int, pending_files: int, refused: tuple[Reason, ...]) -> JsonObject:
    """The values of the success line. `refused` is the word of each refused file; with none, no key for it."""
    line = {"files": files, "inserted_turns": inserted_turns, "pending_files": pending_files}
    counts = {}
    for code in refused:
        counts[code] = counts.get(code, 0) + 1
    if counts:
        line["refused_files"] = counts
    return line


def plain_name(name: str) -> str:
    """The name a Codex session file is known by, whichever form it is in."""
    return name.removesuffix(".zst") if name.endswith(".jsonl.zst") else name


def other_form(name: str) -> str:
    """The name of the same session file in its other form."""
    return name.removesuffix(".zst") if name.endswith(".jsonl.zst") else name + ".zst"


def read_day_folder(names: list[str]) -> DayFolder:
    """The session files among the regular files of one day folder, or of the archive folder, and the
    rollout files of a form that is not read. The one reader of which names are rollout files; `reverted_ids`
    and `archived_place` read the ids and the date of a name it gives. Where both forms are there, the plain
    one is read.
    """
    forms = {}
    unread = []
    for name in names:
        if not name.startswith("rollout-"):
            continue
        if name.endswith(".jsonl"):
            forms[name] = name
        elif name.endswith(".jsonl.zst"):
            forms.setdefault(plain_name(name), name)
        elif ".jsonl." in name:
            unread.append(name)
    return DayFolder(tuple(sorted(forms.items())), tuple(sorted(unread)))


def archived_place(plain: str) -> str | Error:
    """The path below the root that an archived rollout file would have, `YYYY/MM/DD/<plain name>`, the date
    taken from a name that starts `rollout-YYYY-MM-DDT`. A name with no such date is refused.
    """
    shape = "rollout-dddd-dd-ddT"
    if len(plain) < len(shape):
        return Error("INVALID_IDENTITY")
    for index, expected in enumerate(shape):
        if (plain[index] not in "0123456789") if expected == "d" else plain[index] != expected:
            return Error("INVALID_IDENTITY")
    return "/".join((plain[8:12], plain[13:15], plain[16:18], plain))


def archived_only(under_root: tuple[str, ...], archived: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    """The archived session files to read: those whose plain name no file under the root has. One name in
    both places is one file, and the one under the root is read. `archived` is as `DayFolder.sessions`.
    """
    listed = set(under_root)
    return tuple((plain, name) for plain, name in archived if plain not in listed)


def reverted_ids(file_stem: str) -> tuple[str, str] | None:
    """The two ids of a name that ends `<id>_<id>`, each 36 characters and unlike the other, such as the
    second file of a reverted thread; None for any other name. `file_stem` is the name before `.jsonl`.
    """
    tail = file_stem[-(2 * ID_CHARS + 1) :]
    if len(tail) != 2 * ID_CHARS + 1 or tail[ID_CHARS] != "_":
        return None
    first, second = tail[:ID_CHARS], tail[ID_CHARS + 1 :]
    return None if first == second else (first, second)


def admit_file_name(source: Source, file_stem: str, stored: bool) -> Error | None:
    """Refuses a Codex file not already stored whose name holds two ids. `ingest` does not call it: it
    stores such a file as its own session (`session_identity`).
    """
    if source == "codex" and not stored and reverted_ids(file_stem) is not None:
        return Error("INVALID_IDENTITY")
    return None


def json_object(pairs: list[tuple[str, Json]]) -> JsonObject:
    """The object a list of pairs makes; ValueError when a key repeats."""
    made = {}
    for key, value in pairs:
        if key in made:
            raise ValueError("duplicate key")
        made[key] = value
    return made


def reject_constant(text: str) -> None:
    """ValueError for NaN, Infinity and -Infinity, which JSON does not have."""
    raise ValueError("nonstandard constant")


def decode_line(data: bytes) -> JsonObject | Error:
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=json_object, parse_constant=reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        return Error("INVALID_LINE")
    if not isinstance(value, dict):
        return Error("INVALID_LINE")
    return value


def normalize_timestamp(value: Json) -> UTC | Error:
    """The value when it is a real time written `YYYY-MM-DDTHH:MM:SS.sssZ`."""
    shape = "dddd-dd-ddTdd:dd:dd.dddZ"
    if not isinstance(value, str) or len(value) != len(shape):
        return Error("INVALID_LINE")
    for index, expected in enumerate(shape):
        if expected == "d":
            if value[index] not in "0123456789":
                return Error("INVALID_LINE")
        elif value[index] != expected:
            return Error("INVALID_LINE")
    year, month, day = int(value[0:4]), int(value[5:7]), int(value[8:10])
    hour, minute, second = int(value[11:13]), int(value[14:16]), int(value[17:19])
    if not 1 <= month <= 12 or hour > 23 or minute > 59 or second > 59:
        return Error("INVALID_LINE")
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    days = (31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    if not 1 <= day <= days[month - 1]:
        return Error("INVALID_LINE")
    return value


def is_synthetic(model: Json) -> bool:
    """Whether the value is exactly the synthetic sentinel; False for every other value."""
    return model == SYNTHETIC_MODEL


def is_claude_rollup(record: JsonObject) -> bool:
    kind = record.get("type")
    if kind in ("attachment", "cost-state"):
        return True
    return kind == "user" and "toolUseResult" in record


def is_claude_lineage(record: JsonObject) -> bool:
    kind = record.get("type")
    if kind == "derived-from":
        return True
    if kind == "system":
        return record.get("subtype") == "compact_boundary"
    return kind == "user" and record.get("isCompactSummary") is True


def valid_text(value: Json) -> bool:
    """Whether the value may be a native id or a model name."""
    if not isinstance(value, str) or not value.strip():
        return False
    if any(char < " " or "\x7f" <= char <= "\x9f" for char in value):
        return False
    try:
        encoded = value.encode("utf-8")
    except ValueError:  # a lone surrogate does not encode
        return False
    return len(encoded) <= MAX_TEXT_BYTES


def _valid_count(value: Json) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_COUNT


def _claude_counts(usage: Json) -> Counts | Error:
    if not isinstance(usage, dict) or "input_tokens" not in usage or "output_tokens" not in usage:
        return Error("INVALID_USAGE")
    details = usage.get("output_tokens_details", {})
    if not isinstance(details, dict):
        return Error("INVALID_USAGE")
    counts = (
        usage["input_tokens"],
        usage.get("cache_read_input_tokens", 0),
        usage.get("cache_creation_input_tokens", 0),
        usage["output_tokens"],
        details.get("thinking_tokens", 0),
    )
    if not all(_valid_count(count) for count in counts):
        return Error("INVALID_USAGE")
    if not any(counts[:4]):
        return (0, 0, 0, 0, 0)  # a Claude call with no tokens stores reasoning 0, whatever valid count the file gives
    if counts[4] > counts[3]:
        return Error("INVALID_USAGE")
    return counts


def _valid_agent_facts(record: JsonObject) -> bool:
    """A null or absent agentId is none; isSidechain, when present, is a boolean."""
    agent_id = record.get("agentId")
    if agent_id is not None and not valid_text(agent_id):
        return False
    return isinstance(record.get("isSidechain", False), bool)


def _identify(record: JsonObject) -> Ignore | Session | Error:
    """What a record that is not a call says about the file's session."""
    session_id = record.get("sessionId")
    if session_id is None:
        return Ignore()
    if not valid_text(session_id) or not _valid_agent_facts(record):
        return Error("INVALID_IDENTITY")
    return Session(session_id, None)


def _claude_call(record: JsonObject, message: JsonObject) -> ClaudeCall | Error:
    session_id = record.get("sessionId")
    if not valid_text(session_id) or not _valid_agent_facts(record):
        return Error("INVALID_IDENTITY")
    key = message.get("id")
    model = message.get("model")
    timestamp = normalize_timestamp(record.get("timestamp"))
    if not valid_text(key) or not valid_text(model) or model == MIXED_MODEL or isinstance(timestamp, Error):
        return Error("INVALID_LINE")
    counts = _claude_counts(message["usage"])
    if isinstance(counts, Error):
        return counts
    call = Call(key, None, timestamp, model, counts, session_id, None)
    return ClaudeCall(call, record.get("agentId"), record.get("isSidechain", False))


def _codex_counts(usage: Json) -> Counts | Error:
    if not isinstance(usage, dict) or "input_tokens" not in usage or "output_tokens" not in usage:
        return Error("INVALID_USAGE")
    counts = (
        usage["input_tokens"],
        usage.get("cached_input_tokens", 0),
        usage.get("cache_write_input_tokens", 0),
        usage["output_tokens"],
        usage.get("reasoning_output_tokens", 0),
    )
    if not all(_valid_count(count) for count in counts):
        return Error("INVALID_USAGE")
    if counts[1] > counts[0] or counts[4] > counts[3]:
        return Error("INVALID_USAGE")
    total = usage.get("total_tokens")
    if total is not None and (not _valid_count(total) or total != counts[0] + counts[3]):
        return Error("INVALID_USAGE")
    return counts


def _codex_session(record: JsonObject) -> Session | Error:
    """The session header of a Codex file: its thread key and, when present, its parent."""
    payload = record.get("payload")
    if not isinstance(payload, dict):
        return Error("INVALID_LINE")
    thread = payload.get("id")
    parent = payload.get("parent_thread_id")
    if not valid_text(thread) or (parent is not None and not valid_text(parent)):
        return Error("INVALID_IDENTITY")
    return Session(thread, parent)


def _codex_call(record: JsonObject) -> CodexCall | Error:
    payload = record.get("payload")
    if not isinstance(payload, dict):
        return Error("INVALID_LINE")
    thread = payload.get("thread_id")
    session_id = payload.get("session_id")
    if not valid_text(thread) or not valid_text(session_id):
        return Error("INVALID_IDENTITY")
    key = payload.get("response_id")
    turn = payload.get("turn_id")
    timestamp = normalize_timestamp(record.get("timestamp"))
    if not valid_text(key) or (turn is not None and not valid_text(turn)) or isinstance(timestamp, Error):
        return Error("INVALID_LINE")
    counts = _codex_counts(payload.get("usage"))
    if isinstance(counts, Error):
        return counts
    return CodexCall(Call(key, turn, timestamp, None, counts, session_id, thread))


def _codex_context(record: JsonObject) -> CodexContext | Error:
    """The turn and the model that a `turn_context` record names."""
    payload = record.get("payload")
    if not isinstance(payload, dict):
        return Error("INVALID_LINE")
    turn = payload.get("turn_id")
    model = payload.get("model")
    if not valid_text(turn) or not valid_text(model) or model == MIXED_MODEL:
        return Error("INVALID_LINE")
    return CodexContext(turn, model)


def read_context_map(stored: Json) -> tuple[CodexContext, ...] | Error:
    """The one reader of the stored turn map. It accepts text that `decode_line` reads as a JSON object
    whose every key passes `valid_text` and whose every value passes `valid_text` and is not `<mixed>`, and
    gives one `CodexContext` per entry in the text's order. Anything else, a value that is not a `str`
    included, is `Error("INVALID_DATABASE")`. It never raises.
    """
    if not isinstance(stored, str):
        return Error("INVALID_DATABASE")
    try:
        encoded = stored.encode("utf-8")
    except ValueError:  # a lone surrogate does not encode
        return Error("INVALID_DATABASE")
    decoded = decode_line(encoded)
    if isinstance(decoded, Error):
        return Error("INVALID_DATABASE")
    found = []
    for turn, model in decoded.items():
        if not valid_text(turn) or not valid_text(model) or model == MIXED_MODEL:
            return Error("INVALID_DATABASE")
        found.append(CodexContext(turn, model))
    return tuple(found)


def _project_codex(record: JsonObject) -> Ignore | Session | CodexContext | CodexCall | Error:
    """Codex records: the session header, turn contexts, one usage record per response, and records that add nothing."""
    kind = record.get("type")
    if kind == "session_meta":
        return _codex_session(record)
    if kind == "token_usage_record":
        return _codex_call(record)
    if kind == "turn_context":
        return _codex_context(record)
    return Ignore()  # token_count events and unknown types add nothing


def project_record(
    source: Source, record: JsonObject
) -> Ignore | Session | ClaudeCall | CodexContext | CodexCall | Error:
    """What one decoded record says. The first matching rule wins (docs/spec.md, "Frame behaviour")."""
    if source == "codex":
        return _project_codex(record)
    if source != "claude":
        return Error("INVALID_SOURCE")
    if is_claude_lineage(record):
        return _identify(record)
    if is_claude_rollup(record):
        return _identify(record)  # repeats usage counted elsewhere: no call and no tokens
    if record.get("type") != "assistant":
        return _identify(record)
    message = record.get("message")
    if not isinstance(message, dict):
        return Error("INVALID_LINE")
    if is_synthetic(message.get("model")):
        return Ignore()  # synthetic records are skipped before their usage is read
    if "usage" not in message:
        return _identify(record)
    return _claude_call(record, message)


def sidecar_tool_use_id(sidecar: JsonObject) -> str | None:
    """The `toolUseId` text of a child's sidecar, or None when it gives none."""
    tool_use_id = sidecar.get("toolUseId")
    return tool_use_id if isinstance(tool_use_id, str) else None


def sidecar_parent_agent_id(sidecar: JsonObject) -> Json:
    """The `parentAgentId` of a child's sidecar, as written; None when it is absent or null."""
    return sidecar.get("parentAgentId")


def project_agent_invocations(record: JsonObject) -> tuple[AgentInvocation, ...] | Error:
    """The `Agent` tool uses of an assistant record that names its message id, in order. Other records and
    blocks add nothing.
    """
    if record.get("type") != "assistant":
        return ()
    message = record.get("message")
    if not isinstance(message, dict) or not valid_text(message.get("id")):
        return ()
    content = message.get("content")
    if not isinstance(content, list):
        return ()
    return tuple(
        AgentInvocation(block["id"], message["id"])
        for block in content
        if isinstance(block, dict)
        and block.get("type") == "tool_use"
        and block.get("name") == "Agent"
        and valid_text(block.get("id"))
    )
