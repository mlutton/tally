"""Reading source files: the line reader.

A refusal found while reading is raised as `Refused`, which carries the core's reason word.
"""

from collections.abc import Iterator
from typing import BinaryIO

from tally.core.progress import MAX_LINE_BYTES, line_limit, line_progress
from tally.core.records import Reason, StopBeforeLine


class Refused(Exception):
    """A diagnosed refusal on its way out of a read."""

    def __init__(self, code: Reason):
        super().__init__(code)
        self.code = code


def iter_complete_lines(handle: BinaryIO, offset: int, snapshot_end: int) -> Iterator[tuple[bytes, int]]:
    """Each complete line from `offset`, with the offset after it. The handle is already at `offset`.

    No read passes the snapshot or takes more than one byte over the line limit. A final fragment is
    refused.
    """
    position = offset
    while position < snapshot_end:
        line = handle.readline(min(snapshot_end - position, MAX_LINE_BYTES + 1))
        too_long = line_limit(len(line))  # before the fragment test: an over-long line has no newline either
        if too_long is not None:
            raise Refused(too_long.code)
        step = line_progress(position, len(line), line.endswith(b"\n"), snapshot_end)
        if isinstance(step, StopBeforeLine):
            raise Refused("INVALID_LINE")  # waiting for the rest of a line is not handled yet
        yield line, step.offset
        position = step.offset
