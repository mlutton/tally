"""Call acceptance and the session summary fold. See docs/spec.md, "Functional core first"."""

from tally.core.records import (
    MAX_COUNT,
    MIXED_MODEL,
    Call,
    Conflict,
    Counts,
    Error,
    Insert,
    Skip,
    Source,
    Summary,
)


def accept_call(call: Call, existing: Call | None, source: Source = "claude") -> Insert | Skip | Conflict:
    """A new key is inserted. For Codex, a seen key is a skip when its identity facts, model and counts
    agree with the stored call, and a conflict otherwise; the timestamp is not an identity fact, so an
    equal repeat with a later time still skips. Every other source keeps the older rule: a seen key is
    a conflict, equal or not, until its own repeat task handles it.
    """
    if existing is None:
        return Insert()
    if source == "codex" and (
        call.source_turn_id == existing.source_turn_id
        and call.session_native_id == existing.session_native_id
        and call.thread_id == existing.thread_id
        and call.model == existing.model
        and call.counts == existing.counts
    ):
        return Skip()
    return Conflict("CONFLICT")


def add_counts(left: Counts, right: Counts) -> Counts | Error:
    total = (
        left[0] + right[0],
        left[1] + right[1],
        left[2] + right[2],
        left[3] + right[3],
        left[4] + right[4],
    )
    if any(value > MAX_COUNT for value in total):
        return Error("INVALID_USAGE")
    return total


def new_summary() -> Summary:
    return Summary(0, (0, 0, 0, 0, 0), None, None, None, False, 0)


def update_summary(summary: Summary, accepted_call: Call) -> Summary | Error:
    counts = add_counts(summary.counts, accepted_call.counts)
    if isinstance(counts, Error):
        return counts
    at = accepted_call.timestamp  # canonical times sort as text
    started = at if summary.started_at is None else min(summary.started_at, at)
    ended = at if summary.ended_at is None else max(summary.ended_at, at)
    known = summary.known_model
    distinct = summary.has_distinct_models
    unresolved = summary.unresolved_count
    model = accepted_call.model
    if model is None:
        unresolved += 1
    elif known is None:
        known = model
    elif known != model:
        distinct = True
    return Summary(summary.call_count + 1, counts, started, ended, known, distinct, unresolved)


def stored_model(summary: Summary) -> str | None:
    """Mixed wins over unresolved."""
    if summary.has_distinct_models:
        return MIXED_MODEL
    if summary.unresolved_count > 0:
        return None
    return summary.known_model


def backfill_summary(summary: Summary, model: str, resolved: int) -> Summary | Error:
    """Not yet implemented: no frame path calls it."""
    return Error("INVALID_LINE")
