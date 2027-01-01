"""Where a read starts, how far it may advance, and the size limits."""

from tally.core.records import (
    Advance,
    ChangedFile,
    Continue,
    Error,
    ObservedFile,
    SavedProgress,
    Start,
    StopBeforeLine,
)

MAX_LINE_BYTES = 8388608  # newline included
MAX_CONTEXT_BYTES = 4194304  # the stored turn map, as UTF-8
MAX_UNPACKED_BYTES = 268435456  # one compressed file, unpacked


def plan_read(
    saved: SavedProgress | None, observed: ObservedFile, rewritable: bool = False
) -> Start | Continue | ChangedFile:
    """A new file starts; a registered one continues when its path key and both digests are the stored ones
    and its size fits.

    A file that is only appended to must also have the stored device and inode, and have grown or kept its
    size and time. A `rewritable` one may be written again as a new file, so it only must not be smaller.
    """
    if saved is None:
        return Start()
    same_bytes = (
        observed.file_key == saved.file_key
        and observed.head_sha256 == saved.head_sha256
        and observed.tail_sha256 == saved.tail_sha256
    )
    if rewritable:
        fits = observed.size >= saved.observed_size
    else:
        grew = observed.size > saved.observed_size
        untouched = observed.size == saved.observed_size and observed.mtime_ns == saved.observed_mtime_ns
        fits = observed.device == saved.device and observed.inode == saved.inode and (grew or untouched)
    if same_bytes and fits:
        return Continue(saved.next_offset)
    return ChangedFile()


def line_progress(offset: int, byte_length: int, terminated: bool, snapshot_end: int) -> Advance | StopBeforeLine:
    if terminated and offset + byte_length <= snapshot_end:
        return Advance(offset + byte_length)
    return StopBeforeLine()


def nothing_appended(saved: SavedProgress, observed: ObservedFile) -> bool:
    return observed.size == saved.observed_size


def has_fragment(next_offset: int, snapshot_end: int) -> bool:
    """Whether a read that got to `next_offset` left bytes of the snapshot unread."""
    return next_offset < snapshot_end


def line_limit(byte_length: int) -> Error | None:
    if byte_length > MAX_LINE_BYTES:
        return Error("LIMIT")
    return None


def unpacked_limit(byte_length: int) -> Error | None:
    if byte_length > MAX_UNPACKED_BYTES:
        return Error("LIMIT")
    return None


def context_limit(byte_length: int) -> Error | None:
    if byte_length > MAX_CONTEXT_BYTES:
        return Error("LIMIT")
    return None
