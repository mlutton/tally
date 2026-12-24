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
    Summary,
)


def accept_call(call: Call, existing: Call | None) -> Insert | Skip | Conflict:
    """Apply the same rule to both sources.

    Insert a new call. Skip a repeat when identity facts, model and counts agree, regardless of
    timestamp. An incoming call with no model agrees with any stored model: a Codex call is judged
    before it is joined to its turn context. A stored call with no model disagrees with an incoming
    model. Otherwise, return a conflict.
    """
    if existing is None:
        return Insert()
    if (
        call.source_turn_id == existing.source_turn_id
        and call.session_native_id == existing.session_native_id
        and call.thread_id == existing.thread_id
        and (call.model is None or call.model == existing.model)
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


def _fold_model(known: str | None, distinct: bool, model: str) -> tuple[str, bool]:
    """The first known model and whether another has been seen, after `model`."""
    if known is None:
        return model, distinct
    return known, distinct or known != model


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
    else:
        known, distinct = _fold_model(known, distinct, model)
    return Summary(summary.call_count + 1, counts, started, ended, known, distinct, unresolved)


def stored_model(summary: Summary) -> str | None:
    """Mixed wins over unresolved."""
    if summary.has_distinct_models:
        return MIXED_MODEL
    if summary.unresolved_count > 0:
        return None
    return summary.known_model


def backfill_summary(summary: Summary, model: str, resolved: int) -> Summary | Error:
    """The summary after `resolved` of its calls that had no model are given `model`.

    A count below 0, or above the number of calls with no model, is refused.
    """
    if not 0 <= resolved <= summary.unresolved_count:
        return Error("INVALID_LINE")
    if resolved == 0:
        return summary
    known, distinct = _fold_model(summary.known_model, summary.has_distinct_models, model)
    return Summary(
        summary.call_count,
        summary.counts,
        summary.started_at,
        summary.ended_at,
        known,
        distinct,
        summary.unresolved_count - resolved,
    )
