"""The arithmetic of a usage quota: the part used against the part of its window gone.

Every function is pure: its arguments are its only inputs and its return value is its only effect. Times are
epoch seconds passed in.

The pace is the share used divided by the share of the window gone, so 1.0 is an even burn. The projection is a
straight line from the window's start: the share used at the reset if the average rate since the start holds.
"""
import math

MAX_WINDOW_MINUTES = 366 * 24 * 60  # a window longer than a year is not a quota window
MIN_ELAPSED_PERCENT = 1.0  # less of the window gone than this and the pace says nothing
ON_PACE_FLOOR = 0.9  # a pace from here to 1.0 is "on pace"; below it, "under pace"
RECENT_HOURS = 24

RUNS_OUT = "runs out before reset"
ON_PACE = "on pace"
UNDER_PACE = "under pace"
VERDICTS = (RUNS_OUT, ON_PACE, UNDER_PACE)

COMPUTED_KEYS = ("elapsed_percent", "pace", "projected_percent", "runs_out_at", "verdict")


def number(held):
    """held when it is a finite int or float, not a bool, else None."""
    if isinstance(held, bool) or not isinstance(held, (int, float)) or not math.isfinite(held):
        return None
    return held


def percent_of(held):
    """held when it is a number from 0 to 100, else None."""
    value = number(held)
    return value if value is not None and 0 <= value <= 100 else None


def cannot_tell(reason):
    """The result of a reading that cannot be told: a reason, and every computed key None."""
    result = {key: None for key in COMPUTED_KEYS}
    result["cannot_tell"] = reason
    return result


def burn(used_percent, window_minutes, resets_at, now):
    """The pace of a window at `now` (epoch seconds), as a dict with `cannot_tell` None, or `cannot_tell` set to a
    reason and every other key None. It does not check that the arithmetic can hold a number: one too large for a
    float, such as 10**400, raises OverflowError.

    elapsed_percent: the share of the window gone; pace: used / elapsed; projected_percent: pace * 100, not capped;
    runs_out_at: epoch seconds when 100% is reached at the average rate, only when projected_percent is above 100;
    verdict: one of VERDICTS."""
    used = percent_of(used_percent)
    if used is None:
        return cannot_tell("the used percent is missing or outside 0 to 100")
    window = number(window_minutes)
    if window is None or not 1 <= window <= MAX_WINDOW_MINUTES:
        return cannot_tell("the window length is missing or outside 1 minute to a year")
    reset, present = number(resets_at), number(now)
    if reset is None:
        return cannot_tell("the reset time is missing")
    if present is None:
        return cannot_tell("the present time is missing")
    if present >= reset:
        return cannot_tell("the reading's window has already reset")
    start = reset - window * 60
    if present < start:
        return cannot_tell("now is before the window's start")
    gone = (present - start) / (window * 60) * 100
    if gone < MIN_ELAPSED_PERCENT:
        return cannot_tell("less than 1% of the window has gone")
    pace = used / gone
    projected = pace * 100
    runs_out = start + (present - start) * 100 / used if projected > 100 else None
    if projected > 100:
        verdict = RUNS_OUT
    elif pace >= ON_PACE_FLOOR:
        verdict = ON_PACE
    else:
        verdict = UNDER_PACE
    return {"elapsed_percent": gone, "pace": pace, "projected_percent": projected, "runs_out_at": runs_out,
            "verdict": verdict, "cannot_tell": None}


def recent(readings, resets_at, now, hours=RECENT_HOURS, *, reset_seconds):
    """The recent rate from readings `(time, used_percent, resets_at)`: those in the last `hours` hours up to `now`
    whose reset time is within `reset_seconds` of `resets_at`, and so of the same window. A drop in the
    percentage is not taken as a sign of a new window. A dict `{points, span_hours, projected_percent,
    cannot_tell: None}`: the points used between the first and last kept reading, their distance in hours, and the
    share used at the reset at that rate from the newest reading (not capped). Or `{cannot_tell: <reason>}` for
    fewer than two kept readings, two at one time, or a negative difference. Numbers too large for float
    arithmetic, such as 10**400, raise OverflowError."""
    reset, present = number(resets_at), number(now)
    if reset is None or present is None:
        return {"cannot_tell": "the reset time or the present time is missing"}
    kept = []
    for reading in readings:
        when, used, resets = reading
        if (number(when) is not None and present - hours * 3600 <= when <= present and percent_of(used) is not None
                and number(resets) is not None and abs(resets - reset) <= reset_seconds):
            kept.append(reading)
    kept.sort(key=lambda reading: reading[0])
    if len(kept) < 2:
        return {"cannot_tell": "fewer than two readings in the last %d hours" % hours}
    first, last = kept[0], kept[-1]
    if last[0] <= first[0]:
        return {"cannot_tell": "the kept readings are at one time"}
    points = last[1] - first[1]
    if points < 0:
        return {"cannot_tell": "the percentage fell inside the window"}
    seconds = last[0] - first[0]
    projected = last[1] + points / seconds * max(0, reset - last[0])
    return {"points": points, "span_hours": seconds / 3600, "projected_percent": projected, "cannot_tell": None}
