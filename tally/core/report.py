"""The decisions of `report`: the range a report covers, the word a failed read earns, and the report
itself, built from the rows the shell hands over.

The module holds every rule and makes no change anywhere: no file is opened, no database is read, no
clock is consulted and nothing is printed. The shell hands over the rows it read and receives the JSON
object of the success line, or an `Error` whose code is one of this module's three refusal words.

A reverted thread's later file is stored as `thread:<thread>:<rollout>`. Before any grouping, every such
row is read as part of `thread:<thread>`: one thread, whether or not a `thread:<thread>` row is stored. Its
parent key is that of the `thread:<thread>` row, else that of the first part in session-key order that has one.

A session means a top session with its subagents. A Claude key of the form `agent:<parent>:<agent>`
counts under `session:<parent>`, whether that row is stored or not. A Codex key follows the stored
parent keys to the last key with a session row; a key with no row of its own stands alone, and a loop
ends at the smallest key in it. Only calls inside the range count toward any figure, but every stored
row is judged: a value of the wrong type or shape is a refusal, not a skip.

The two vendors' `input_tokens` are not the same measure: Codex's includes cache reads, and whether
Claude's native input excludes the cache counters was never measured. Reasoning tokens are part of
output, not a separate supply. For that reason no total here adds two token columns or two vendors
together. See docs/spec.md, "Report".
"""

from typing import NamedTuple

from tally.core.records import (
    Counts,
    Error,
    ID_CHARS,
    Json,
    JsonObject,
    Reason,
    Source,
    UTC,
    MAX_COUNT,
    normalize_timestamp,
    valid_text,
)

# The range a report may ask for, as epoch seconds: `from` inclusive, `to` exclusive.
MIN_EPOCH = 0
MAX_EPOCH = 253402300799

# The vendors a report names, and the order it names them in.
VENDORS = ("claude", "codex")

# The five counts of a call, in the one order they are kept in.
ZERO: Counts = (0, 0, 0, 0, 0)

# The one refusal-word table of this command. Each word maps to the sentence that follows it.
REFUSAL_SENTENCES = {
    "UNFINISHED_WRITE": "no report was made; a writer stopped in the middle of a write, and the next ingest on this database repairs it.",
    "BUSY": "no report was made; another process holds the database locked.",
    "INVALID_DATABASE": "no report was made; the database could not be read, or is not a tally database of this version.",
}

# The SQLite error names behind each word a failed read can earn.
_UNFINISHED_WRITE = ("SQLITE_READONLY_ROLLBACK",)
_BUSY = ("SQLITE_BUSY", "SQLITE_BUSY_RECOVERY", "SQLITE_BUSY_SNAPSHOT", "SQLITE_BUSY_TIMEOUT")

# The rows the shell hands over, in the column order the shell reads them.
SessionRow = tuple[str, str, str | None]
TurnRow = tuple[str, str, str, str | None, int, int, int, int, int]


class _Call(NamedTuple):
    """An in-range call, ready to be grouped: where it falls, and what it carries."""

    source: Source
    session_key: str
    stamp: UTC
    model: str | None
    counts: Counts


class _TopView(NamedTuple):
    """One top session's view: its key, the span of its calls inside the range, and its figures."""

    session_key: str
    first_call: UTC
    last_call: UTC
    models: list[str | None]
    calls: int
    total: Counts
    subagents: int


def admit_range(first: int, last: int) -> bool:
    """True when the two epoch seconds form a range this command accepts: `0 <= first < last <=
    MAX_EPOCH`, with `first` inclusive and `last` exclusive.
    """
    if not (isinstance(first, int) and isinstance(last, int)):
        return False
    return first < last and MIN_EPOCH <= first and last <= MAX_EPOCH


def refusal_line(code: Reason) -> str:
    """The one line this command prints, on standard error, when it refuses with `code`."""
    return f"report refused: {code}: {REFUSAL_SENTENCES[code]}"


def refusal_word(name: str | None) -> Reason:
    """The word a failed read earns, decided by the SQLite error name text: a rollback journal this
    command cannot recover means UNFINISHED_WRITE, a lock held past the wait means BUSY, and anything
    else, or no name at all, means INVALID_DATABASE.
    """
    if name in _UNFINISHED_WRITE:
        return "UNFINISHED_WRITE"
    if name in _BUSY:
        return "BUSY"
    return "INVALID_DATABASE"


def build(
    first: UTC, last: UTC, sessions: tuple[SessionRow, ...], turns: tuple[TurnRow, ...]
) -> JsonObject | Error:
    """The report object for the range `first` (inclusive) to `last` (exclusive), both canonical UTC
    times, built from every stored session row and every stored turn row the shell hands over. Every
    row is judged: a value of the wrong type or shape is an `Error` carrying INVALID_DATABASE. Only
    calls inside the range count toward any figure; the stored span of each vendor covers the whole
    database.
    """
    for row in sessions:
        checked = _check_session(row)
        if isinstance(checked, Error):
            return checked
    parents = _thread_parents(sessions)
    stamps: dict[str, list[UTC]] = {vendor: [] for vendor in VENDORS}
    calls: list[_Call] = []
    for row in turns:
        checked = _check_turn(row)
        if isinstance(checked, Error):
            return checked
        stamps[checked.source].append(checked.stamp)
        if first <= checked.stamp < last:  # canonical times sort as text
            thread = _thread_key(checked.source, checked.session_key)
            calls.append(_Call(checked.source, thread, checked.stamp, checked.model, checked.counts))
    return {
        "version": 1,
        "from": first,
        "to": last,
        "vendors": {vendor: _vendor_view(vendor, calls, stamps[vendor], parents) for vendor in VENDORS},
    }


def _check_session(row: SessionRow) -> SessionRow | Error:
    """One stored session row, judged against the key forms this command knows."""
    source, key, parent = row
    if _key_parts(source, key) is None:
        return Error("INVALID_DATABASE")
    # A parent is a thread, never one file of it.
    if parent is not None and (_key_parts(source, parent) is None or _thread_key(source, parent) != parent):
        return Error("INVALID_DATABASE")
    return row


def _check_turn(row: TurnRow) -> _Call | Error:
    """One stored turn row, judged."""
    source, key, stamp, model, input_tokens, cache_read, cache_write, output, reasoning = row
    if _key_parts(source, key) is None:
        return Error("INVALID_DATABASE")
    checked = normalize_timestamp(stamp)
    if isinstance(checked, Error):
        return Error("INVALID_DATABASE")
    if model is not None and not valid_text(model):
        return Error("INVALID_DATABASE")
    counts: Counts = (input_tokens, cache_read, cache_write, output, reasoning)
    for count in counts:
        if not _count(count):
            return Error("INVALID_DATABASE")
    return _Call(source, key, checked, model, counts)


def _key_parts(source: Source, key: str) -> tuple[str, ...] | None:
    """The one reader of stored session keys: the kind and the escaped ids of a key of `source`, or
    None for a source or a form this command does not know. Claude has `session:<id>` and
    `agent:<parent>:<agent>`, Codex has `thread:<id>` and `thread:<id>:<rollout>`, each id non-empty and
    escaped as `tally.core.identity` writes it; the two ids of the last form are 36 characters and unlike.
    """
    if not isinstance(key, str):
        return None
    parts = key.split(":")
    ids = len(parts) - 1
    known = (
        (source == "claude" and ((parts[0] == "session" and ids == 1) or (parts[0] == "agent" and ids == 2)))
        or (source == "codex" and parts[0] == "thread" and ids in (1, 2))
    )
    if not known or not all(_escaped(component) for component in parts[1:]):
        return None
    if source == "codex" and ids == 2 and not _reverted_pair(parts[1], parts[2]):
        return None
    return tuple(parts)


def _reverted_pair(thread: str, rollout: str) -> bool:
    """True when the two escaped ids could come from a name `reverted_ids` reads: 36 characters each, unlike."""
    first, second = _unescaped(thread), _unescaped(rollout)
    return len(first) == ID_CHARS and len(second) == ID_CHARS and first != second


def _thread_key(source: Source, key: str) -> str:
    """The key a checked session key is read as: one file of a reverted Codex thread, `thread:<id>:<rollout>`,
    is the thread, `thread:<id>`. Every other key is itself.
    """
    parts = _key_parts(source, key)
    return f"thread:{parts[1]}" if source == "codex" and len(parts) == 3 else key


def _thread_parents(sessions: tuple[SessionRow, ...]) -> dict[tuple[str, str], str | None]:
    """The parent of each session of checked rows, the files of a reverted thread read as one: that of the
    thread's own row, else that of the first part in session-key order that has one.
    """
    parents: dict[tuple[str, str], str | None] = {}
    # The thread's own row sorts before its parts, so the first parent met is the one to keep.
    for source, key, parent in sorted(sessions, key=_session_order):
        thread = (source, _thread_key(source, key))
        if parents.get(thread) is None:
            parents[thread] = parent
    return parents


def _session_order(row: SessionRow) -> tuple[str, str]:
    return (row[0], row[1])


def _escaped(component: str) -> bool:
    """True when `component` could have been written by the escaping that builds session keys:
    non-empty, and every percent sign begins `%25` or `%3A`.
    """
    if not component:
        return False
    index = 0
    while index < len(component):
        if component[index] == "%":
            if component[index + 1 : index + 3] not in ("25", "3A"):
                return False
            index += 3
        else:
            index += 1
    return True


def _count(value: Json) -> bool:
    """True when `value` is a count: an integer, not a bool, within the range a database holds."""
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_COUNT


def _top_key(source: str, key: str, parents: dict[tuple[str, str], str | None]) -> str:
    """The session a key counts under. A Claude `agent:` key counts under its parent's `session:` key,
    whether that row is stored or not. A Codex key follows the stored parent keys to the last key with
    a session row; a key with no row of its own stands alone, and a loop ends at the smallest key in it.
    """
    if source == "claude":
        parts = _key_parts(source, key)
        return f"session:{parts[1]}" if parts[0] == "agent" else key
    walked = [key]
    top = key
    while (source, top) in parents:
        parent = parents[(source, top)]
        if parent is None or (source, parent) not in parents:
            break
        if parent in walked:
            return min(walked[walked.index(parent) :])
        walked.append(parent)
        top = parent
    return top


def _vendor_view(
    vendor: str, calls: list[_Call], stamps: list[UTC], parents: dict[tuple[str, str], str | None]
) -> JsonObject:
    """One vendor's view of the range: the span the database stores, the totals, the models and the
    top sessions, each over the calls inside the range only.
    """
    mine = [call for call in calls if call.source == vendor]
    groups: dict[str, list[_Call]] = {}
    for call in mine:
        groups.setdefault(_top_key(vendor, call.session_key, parents), []).append(call)
    views = sorted((_top_view(key, groups[key]) for key in groups), key=_rank)
    total = ZERO
    model_calls: dict[str | None, int] = {}
    model_totals: dict[str | None, Counts] = {}
    model_tops: dict[str | None, set[str]] = {}
    for key in groups:
        for call in groups[key]:
            model_calls[call.model] = model_calls.get(call.model, 0) + 1
            model_totals[call.model] = _sum(model_totals.get(call.model, ZERO), call.counts)
            model_tops.setdefault(call.model, set()).add(key)
    for view in views:
        total = _sum(total, view.total)
    models = []
    for model in sorted(model_calls, key=_model_rank):
        models.append(_model_row(model, len(model_tops[model]), model_calls[model], model_totals[model]))
    return {
        "first_stored_call": min(stamps) if stamps else None,
        "last_stored_call": max(stamps) if stamps else None,
        "totals": _figures(len(views), len(mine), total),
        "models": models,
        "top_sessions": [_top_entry(vendor, view) for view in views[:5]],
    }


def _top_view(key: str, group: list[_Call]) -> _TopView:
    """One top session's view, over its own calls and its subagents' calls together."""
    total = ZERO
    models: set[str | None] = set()
    for call in group:
        total = _sum(total, call.counts)
        models.add(call.model)
    return _TopView(
        session_key=key,
        first_call=min(call.stamp for call in group),
        last_call=max(call.stamp for call in group),
        models=sorted(models, key=_model_rank),
        calls=len(group),
        total=total,
        subagents=len({call.session_key for call in group} - {key}),
    )


def _rank(view: _TopView) -> tuple[int, int, str]:
    """Rank order of the top sessions: output tokens most first, then calls most first, then the
    session key in ascending order.
    """
    return (-view.total[3], -view.calls, view.session_key)


def _model_rank(model: str | None) -> tuple[int, str]:
    """Sort order of the model names: by name, with the absent model last."""
    if model is None:
        return (1, "")
    return (0, model)


def _sum(left: Counts, right: Counts) -> Counts:
    """The five counts added, column by column; never across columns."""
    return (left[0] + right[0], left[1] + right[1], left[2] + right[2], left[3] + right[3], left[4] + right[4])


def _figures(sessions: int, calls: int, total: Counts) -> JsonObject:
    """The seven figures every total and every model row carries: the sessions and calls counted, and
    the five counts added column by column.
    """
    return {
        "sessions": sessions,
        "calls": calls,
        "input_tokens": total[0],
        "cache_read_tokens": total[1],
        "cache_write_tokens": total[2],
        "output_tokens": total[3],
        "reasoning_tokens": total[4],
    }


def _model_row(model: str | None, sessions: int, calls: int, total: Counts) -> JsonObject:
    """One model's row: the model name, last when it is absent, and the seven figures over the calls
    that carry it.
    """
    row: JsonObject = {"model": model}
    row.update(_figures(sessions, calls, total))
    return row


def _top_entry(source: Source, view: _TopView) -> JsonObject:
    """One top session as the report names it: its key, its native id with the escaping undone, the
    span of its calls inside the range, its models sorted with the absent one last, its figures over
    itself and its subagents, and the number of subagent sessions under it.
    """
    return {
        "session_key": view.session_key,
        "id": _id_of(source, view.session_key),
        "first_call": view.first_call,
        "last_call": view.last_call,
        "models": list(view.models),
        "calls": view.calls,
        "input_tokens": view.total[0],
        "cache_read_tokens": view.total[1],
        "cache_write_tokens": view.total[2],
        "output_tokens": view.total[3],
        "reasoning_tokens": view.total[4],
        "subagent_sessions": view.subagents,
    }


def _id_of(source: Source, key: str) -> str:
    """The native id of a session key, with the escaping undone. Every key a top session carries is
    `session:<id>` or `thread:<id>`.
    """
    return _unescaped(_key_parts(source, key)[1])


def _unescaped(component: str) -> str:
    """One escaped component of a session key, with the escaping undone: `%3A` back to a colon, then
    `%25` back to a percent. The order matters: undoing `%25` first would read an escaped colon of an
    id that holds one.
    """
    return component.replace("%3A", ":").replace("%25", "%")