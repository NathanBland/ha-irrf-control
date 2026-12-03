"""IR frame encoders that produce signed raw timings in microseconds.

Positive values are marks (carrier on) and negative values are spaces. The
encoders are self-contained so the catalog works with any version of
``infrared-protocols`` that Home Assistant ships; the timings match that
library's Symphony and TCL112 encoders (see the tests).
"""

from __future__ import annotations

from dataclasses import dataclass

# --- Symphony (SM5021 / XIN HUI), 12 bits, MSB first, no leader -------------

SYMPHONY_SHORT_US = 420
SYMPHONY_LONG_US = 1265
SYMPHONY_FOOTER_US = 4 * (SYMPHONY_SHORT_US + SYMPHONY_LONG_US)
SYMPHONY_RESERVED = (0x00, 0x7F)


def _symphony_frame(code: int) -> list[int]:
    frame: list[int] = []
    for i in range(11, -1, -1):
        if (code >> i) & 1:
            frame += [SYMPHONY_LONG_US, -SYMPHONY_SHORT_US]
        else:
            frame += [SYMPHONY_SHORT_US, -SYMPHONY_LONG_US]
    frame[-1] -= SYMPHONY_FOOTER_US
    return frame


def symphony_timings(
    *,
    custom_code: int,
    control_word: int,
    repeat_count: int = 8,
    frame_head: int = 0b110,
    start_frames: bool = False,
) -> list[int]:
    """Encode one Symphony key press: ``repeat_count + 1`` frames."""
    if not 0 <= frame_head <= 7 or not 0 <= custom_code <= 3:
        raise ValueError("frame_head is 3 bits and custom_code is 2 bits")
    if not 0 <= control_word <= 0x7F or control_word in SYMPHONY_RESERVED:
        raise ValueError(f"invalid Symphony control word {control_word:#x}")
    prefix = frame_head << 9 | custom_code << 7
    timings: list[int] = []
    if start_frames:
        for word in SYMPHONY_RESERVED:
            timings += _symphony_frame(prefix | word)
    timings += _symphony_frame(prefix | control_word) * (repeat_count + 1)
    return timings


# --- TCL112, 14 bytes, LSB first, additive checksum -------------------------

TCL112_HEADER = (3100, -1650)
TCL112_MARK = 500
TCL112_ZERO_SPACE = 350
TCL112_ONE_SPACE = 1100

TCL112_MODES = {"heat": 0x01, "dry": 0x02, "cool": 0x03, "fan_only": 0x07, "auto": 0x08}
TCL112_FANS = {"auto": 0x00, "low": 0x02, "medium": 0x03, "high": 0x05}

TCL112_MIN_F = 64
TCL112_MAX_F = 88


def fahrenheit_to_celsius(temp_f: float) -> int:
    """Round °F to the whole °C the AC's own remote sends."""
    return round((temp_f - 32) / 1.8)


@dataclass(frozen=True, kw_only=True)
class Tcl112State:
    """A full TCL112 state; every frame carries all of it."""

    power: bool
    mode: str = "cool"
    temperature_f: int = 72
    fan: str = "auto"


def tcl112_frame(state: Tcl112State) -> bytes:
    """Build the 14-byte frame, with the °F byte the Black+Decker remote sends.

    Byte 7 holds 31 - °C. Byte 12 holds ``0xC0 | (°F - 64)`` so the AC shows
    and keeps the exact °F setting; upstream ``Tcl112Command`` uses that byte
    only as a half-degree flag and cannot express °F.
    """
    temp_f = int(state.temperature_f)
    if not TCL112_MIN_F <= temp_f <= TCL112_MAX_F:
        raise ValueError(f"temperature must be {TCL112_MIN_F}-{TCL112_MAX_F} °F")
    data = bytes(
        [
            0x23,
            0xCB,
            0x26,
            0x01,
            0x00,
            0x24 if state.power else 0x20,
            TCL112_MODES[state.mode],
            31 - fahrenheit_to_celsius(temp_f),
            TCL112_FANS[state.fan],
            0x00,
            0x00,
            0x00,
            0xC0 | (temp_f - 64),
        ]
    )
    return data + bytes([sum(data) & 0xFF])


def tcl112_frame_timings(frame: bytes) -> list[int]:
    """Encode a TCL112 frame as raw timings."""
    timings = list(TCL112_HEADER)
    for byte in frame:
        for bit in range(8):
            timings += [
                TCL112_MARK,
                -(TCL112_ONE_SPACE if (byte >> bit) & 1 else TCL112_ZERO_SPACE),
            ]
    timings += [TCL112_MARK, TCL112_HEADER[1]]
    return timings


def tcl112_parse(frame: bytes) -> Tcl112State:
    """Read a TCL112 frame back into a state (used by the tests)."""
    if len(frame) != 14 or sum(frame[:13]) & 0xFF != frame[13]:
        raise ValueError("bad TCL112 length or checksum")
    if frame[:5] != bytes([0x23, 0xCB, 0x26, 0x01, 0x00]):
        raise ValueError("bad TCL112 signature")
    modes = {v: k for k, v in TCL112_MODES.items()}
    fans = {v: k for k, v in TCL112_FANS.items()}
    if frame[12] & 0xC0 == 0xC0:
        temp_f = 64 + (frame[12] & 0x3F)
    else:
        temp_f = round((31 - (frame[7] & 0x0F)) * 1.8 + 32)
    return Tcl112State(
        power=bool(frame[5] & 0x04),
        mode=modes[frame[6] & 0x0F],
        temperature_f=temp_f,
        fan=fans[frame[8] & 0x07],
    )
