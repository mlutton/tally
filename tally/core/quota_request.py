"""The quota request, version 1: its bytes and the present time in, the reply or a refusal word out.

Pure: the request's bytes and `now` are the only inputs. The shape of the request and the reply, and the
refusals, are stated in docs/spec.md, "Quota".
"""

import math

from tally.core import quota
from tally.core.records import Error, Json, JsonObject, decode_line

MAX_REQUEST_BYTES = 33554432
REQUEST_KEYS = {"version", "reset_seconds", "vendors"}
VENDOR_NAMES = {"claude", "codex"}
VENDOR_KEYS = {"used_percent", "window_minutes", "resets_at", "history"}
NUMBER_KEYS = ("used_percent", "window_minutes", "resets_at")

# One fixed sentence per refusal word. A request can be of the version 1 shape and still not be answerable,
# so INVALID_REQUEST states the reason and names no fix.
REFUSAL_SENTENCES = {
    "IO_ERROR": "no quota was answered; the request could not be read from standard input.",
    "INVALID_REQUEST": "no quota was answered; the request is not of the version 1 shape, "
    "or a number computed from it is not finite.",
    "UNKNOWN_VERSION": "no quota was answered; send a version 1 request, with version the integer 1.",
    "LIMIT": "no quota was answered; send a request of at most 33554432 bytes.",
}


def refusal_line(code: str) -> str:
    return f"quota refused: {code}: {REFUSAL_SENTENCES[code]}"


def _is_finite_number(value: Json) -> bool:
    """A JSON number, not a bool, that a float can hold and that is not infinite."""
    try:
        return quota.number(value) is not None
    except OverflowError:
        return False


def _is_number_or_null(value: Json) -> bool:
    return value is None or _is_finite_number(value)


def _is_history(history: Json) -> bool:
    if history is None:
        return True
    return isinstance(history, list) and all(
        isinstance(row, list) and len(row) == 3 and all(_is_number_or_null(value) for value in row)
        for row in history
    )


def _is_vendor(vendor: Json) -> bool:
    return (
        isinstance(vendor, dict)
        and set(vendor) == VENDOR_KEYS
        and all(_is_number_or_null(vendor[key]) for key in NUMBER_KEYS)
        and _is_history(vendor["history"])
    )


def _answer(vendor: JsonObject, reset_seconds: float, now: float) -> JsonObject:
    result = quota.burn(vendor["used_percent"], vendor["window_minutes"], vendor["resets_at"], now)
    history = vendor["history"]
    result["recent"] = None
    if history is not None and result["cannot_tell"] is None:
        result["recent"] = quota.recent(history, vendor["resets_at"], now, reset_seconds=reset_seconds)
    return result


def _is_all_finite(value: Json) -> bool:
    if isinstance(value, dict):
        return all(_is_all_finite(held) for held in value.values())
    return not isinstance(value, float) or math.isfinite(value)


def reply(data: bytes | None, now: float) -> JsonObject | Error:
    """The reply to one request at `now` (epoch seconds), or the refusal word. The checks run in the order
    IO_ERROR when the request could not be read, LIMIT, not a JSON object with the request's three keys,
    UNKNOWN_VERSION, anything else."""
    if data is None:
        return Error("IO_ERROR")
    if len(data) > MAX_REQUEST_BYTES:
        return Error("LIMIT")
    request = decode_line(data)
    if isinstance(request, Error) or set(request) != REQUEST_KEYS:
        return Error("INVALID_REQUEST")
    version = request["version"]
    if type(version) is not int or version != 1:
        return Error("UNKNOWN_VERSION")
    reset_seconds, vendors = request["reset_seconds"], request["vendors"]
    if not (
        _is_finite_number(reset_seconds)
        and isinstance(vendors, dict)
        and set(vendors) <= VENDOR_NAMES
        and all(_is_vendor(vendor) for vendor in vendors.values())
    ):
        return Error("INVALID_REQUEST")
    try:
        answers = {name: _answer(vendor, reset_seconds, now) for name, vendor in vendors.items()}
    except OverflowError:
        return Error("INVALID_REQUEST")
    if not _is_all_finite(answers):
        return Error("INVALID_REQUEST")
    return {"version": 1, "vendors": answers}
