"""Decode received raw timings back into catalog commands.

The inverse of ``encoders``, tolerant of receiver jitter: only mark (or space)
lengths are compared against a midpoint threshold. Receivers may report
timings signed or unsigned; both are accepted.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from .encoders import (
    SYMPHONY_LONG_US,
    SYMPHONY_SHORT_US,
    TCL112_HEADER,
    TCL112_ONE_SPACE,
    TCL112_ZERO_SPACE,
    Tcl112State,
    tcl112_parse,
)

_SYMPHONY_THRESHOLD_US = (SYMPHONY_SHORT_US + SYMPHONY_LONG_US) // 2
_TCL112_THRESHOLD_US = (TCL112_ZERO_SPACE + TCL112_ONE_SPACE) // 2
_TCL112_BITS = 14 * 8


def _durations(timings: Sequence[int]) -> list[int]:
    """Unsigned durations starting with a mark."""
    values = list(timings)
    while values and values[0] < 0:
        values.pop(0)
    return [abs(v) for v in values]


def symphony_decode(
    timings: Sequence[int], *, custom_code: int, frame_head: int = 0b110
) -> int | None:
    """Return the control word repeated in a Symphony press, or None.

    Symphony has no leader: every 12 marks are one frame, a long mark is a 1.
    """
    marks = _durations(timings)[0::2]
    words: Counter[int] = Counter()
    for start in range(0, len(marks) - 11, 12):
        code = 0
        for mark in marks[start : start + 12]:
            code = code << 1 | (mark > _SYMPHONY_THRESHOLD_US)
        if code >> 9 == frame_head and (code >> 7) & 0b11 == custom_code:
            words[code & 0x7F] += 1
    if not words:
        return None
    return words.most_common(1)[0][0]


def _near(value: int, target: int) -> bool:
    return abs(value - abs(target)) <= abs(target) // 4


def tcl112_decode(timings: Sequence[int]) -> Tcl112State | None:
    """Return the state in the first valid TCL112 frame, or None."""
    values = _durations(timings)
    for i in range(0, len(values) - 2 * _TCL112_BITS - 1, 2):
        if not (
            _near(values[i], TCL112_HEADER[0])
            and _near(values[i + 1], TCL112_HEADER[1])
        ):
            continue
        spaces = values[i + 3 : i + 3 + 2 * _TCL112_BITS : 2]
        frame = bytes(
            sum(
                (spaces[byte * 8 + bit] > _TCL112_THRESHOLD_US) << bit
                for bit in range(8)
            )
            for byte in range(14)
        )
        try:
            return tcl112_parse(frame)
        except (KeyError, ValueError):
            continue
    return None
