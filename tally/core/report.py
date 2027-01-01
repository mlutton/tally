"""The decisions of `report`: the range a report covers, the word a failed read earns, and the report
itself, built from the rows the shell hands over.

The module holds every rule and makes no change anywhere: no file is opened, no database is read, no
clock is consulted and nothing is printed. The shell hands over the rows it read and receives the JSON
object of the success line, or an `Error` whose code is one of this module's three refusal words.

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
    "INVALID_DATABASE": "no report was made; the file is not a tally database of this version, or a stored value is of the wrong type or shape.",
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
    epoch: int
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
    first: int, last: int, sessions: tuple[SessionRow, ...], turns: tuple[TurnRow, ...]
) -> JsonObject | Error:
    """The report object for the range `first` (inclusive) to `last` (exclusive), built from every
    stored session row and every stored turn row the shell hands over, in the order the shell reads
    them. The range is one `admit_range` accepted. Every row is judged: a value of the wrong type or
    shape is an `Error` carrying INVALID_DATABASE. Only calls inside the range count toward any figure;
    the stored span of each vendor covers the whole database.
    """
    parents: dict[tuple[str, str], str | None] = {}
    for row in sessions:
        checked = _check_session(row)
        if isinstance(checked, Error):
            return checked
        source, key, parent = checked
        parents[(source, key)] = parent
    stamps: dict[str, list[UTC]] = {vendor: [] for vendor in VENDORS}
    calls: list[_Call] = []
    for row in turns:
        checked = _check_turn(row)
        if isinstance(checked, Error):
            return checked
        stamps[checked.source].append(checked.stamp)
        if first <= checked.epoch < last:
            calls.append(checked)
    return {
        "version": 1,
        "from": _format(first),
        "to": _format(last),
        "vendors": {vendor: _vendor_view(vendor, calls, stamps[vendor], parents) for vendor in VENDORS},
    }


def _check_session(row: SessionRow) -> SessionRow | Error:
    """One stored session row, judged against the key forms this command knows."""
    source, key, parent = row
    if source not in VENDORS:
        return Error("INVALID_DATABASE")
    if not _known_key(source, key):
        return Error("INVALID_DATABASE")
    if parent is not None and not _known_key(source, parent):
        return Error("INVALID_DATABASE")
    return row


def _check_turn(row: TurnRow) -> _Call | Error:
    """One stored turn row, judged and given the epoch seconds its time falls at."""
    source, key, stamp, model, input_tokens, cache_read, cache_write, output, reasoning = row
    if source not in VENDORS:
        return Error("INVALID_DATABASE")
    if not _known_key(source, key):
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
    return _Call(source, key, checked, _epoch(checked), model, counts)


def _known_key(source: str, key: str) -> bool:
    """True when `key` is a session key of `source` in a form this command knows: for Claude
    `session:<id>` or `agent:<parent>:<agent>`, for Codex `thread:<id>`, with every component
    non-empty and escaped.
    """
    if not isinstance(key, str):
        return False
    parts = key.split(":")
    if source == "claude":
        if parts[0] == "session" and len(parts) == 2:
            return _escaped(parts[1])
        return parts[0] == "agent" and len(parts) == 3 and _escaped(parts[1]) and _escaped(parts[2])
    return parts[0] == "thread" and len(parts) == 2 and _escaped(parts[1])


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


def _epoch(stamp: UTC) -> int:
    """The epoch seconds a canonical UTC time falls at, milliseconds dropped. A canonical time is
    judged before this runs, so every part is a number of the shape the format promises.
    """
    year, month, day = int(stamp[0:4]), int(stamp[5:7]), int(stamp[8:10])
    hour, minute, second = int(stamp[11:13]), int(stamp[14:16]), int(stamp[17:19])
    return _days_from_civil(year, month, day) * 86400 + hour * 3600 + minute * 60 + second


def _format(seconds: int) -> UTC:
    """The canonical UTC time `seconds` since the epoch falls at, milliseconds zero."""
    days, rest = seconds // 86400, seconds % 86400
    year, month, day = _civil_from_days(days)
    hour, minute, second = rest // 3600, rest % 3600 // 60, rest % 60
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}.000Z"


def _days_from_civil(year: int, month: int, day: int) -> int:
    """The whole days from 1970-01-01 to the date, by integer arithmetic alone."""
    year -= 1 if month <= 2 else 0
    era = (year if year >= 0 else year - 399) // 400
    year_of_era = year - era * 400
    day_of_year = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    day_of_era = year_of_era * 365 + year_of_era // 4 - year_of_era // 100 + day_of_year
    return era * 146097 + day_of_era - 719468


def _civil_from_days(days: int) -> tuple[int, int, int]:
    """The date `days` whole days from 1970-01-01, by integer arithmetic alone."""
    shifted = days + 719468
    era = (shifted if shifted >= 0 else shifted - 399) // 146097
    day_of_era = shifted - era * 146097
    year_of_era = (day_of_era - day_of_era // 1460 + day_of_era // 36524 - day_of_era // 146096) // 365
    day_of_year = day_of_era - (365 * year_of_era + year_of_era // 4 - year_of_era // 100)
    month_part = (5 * day_of_year + 2) // 153
    day = day_of_year - (153 * month_part + 2) // 5 + 1
    month = month_part + (3 if month_part < 10 else -9)
    return (year_of_era + era * 400 + (1 if month <= 2 else 0), month, day)


def _top_key(source: str, key: str, parents: dict[tuple[str, str], str | None]) -> str:
    """The session a key counts under. A Claude `agent:` key counts under its parent's `session:` key,
    whether that row is stored or not. A Codex key follows the stored parent keys to the last key with
    a session row; a key with no row of its own stands alone, and a loop ends at the smallest key in it.
    """
    if source == "claude":
        parts = key.split(":")
        return f"session:{parts[1]}" if parts[0] == "agent" else key
    walked = [key]
    with_row = key if (source, key) in parents else None
    while with_row is not None:
        parent = parents[(source, with_row)]
        if parent is None:
            break
        if parent in walked:
            return min(walked[walked.index(parent) :])
        walked.append(parent)
        with_row = parent if (source, parent) in parents else None
    return with_row if with_row is not None else key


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
        "top_sessions": [_top_entry(view) for view in views[:5]],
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


def _top_entry(view: _TopView) -> JsonObject:
    """One top session as the report names it: its key, its native id with the escaping undone, the
    span of its calls inside the range, its models sorted with the absent one last, its figures over
    itself and its subagents, and the number of subagent sessions under it.
    """
    return {
        "session_key": view.session_key,
        "id": _id_of(view.session_key),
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


def _id_of(key: str) -> str:
    """The native id of a session key, with the escaping undone. Every key a top session carries is
    `session:<id>` or `thread:<id>`.
    """
    return _unescaped(key.split(":", 1)[1])


def _unescaped(component: str) -> str:
    """One escaped component of a session key, with the escaping undone: `%3A` back to a colon, then
    `%25` back to a percent. The order matters: undoing `%25` first would read an escaped colon of an
    id that holds one.
    """
    return component.replace("%3A", ":").replace("%25", "%")