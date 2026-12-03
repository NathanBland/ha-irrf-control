"""Convert stored IR codes to and from signed raw timings."""

from __future__ import annotations

import base64

# The tick python-broadlink (and so Home Assistant's Broadlink integration)
# uses for both learning and sending, so codes round-trip unchanged.
_BROADLINK_TICK_US = 32.84


def broadlink_to_timings(code: bytes | str) -> list[int]:
    """Decode a Broadlink IR packet (raw bytes or base64) into signed timings."""
    data = base64.b64decode(code) if isinstance(code, str) else code
    if len(data) < 4 or data[0] != 0x26:
        raise ValueError("not a Broadlink IR packet")
    length = int.from_bytes(data[2:4], "little")
    body = data[4 : 4 + length]
    pulses: list[int] = []
    i = 0
    while i < len(body):
        value = body[i]
        i += 1
        if value == 0:
            value = int.from_bytes(body[i : i + 2], "big")
            i += 2
        pulses.append(int(value * _BROADLINK_TICK_US))
    return [p if n % 2 == 0 else -p for n, p in enumerate(pulses)]


def timings_to_broadlink(timings: list[int]) -> bytes:
    """Encode signed timings as a Broadlink IR packet."""
    body = bytearray()
    for t in timings:
        ticks = int(abs(t) // _BROADLINK_TICK_US)
        if ticks < 256:
            body.append(ticks)
        else:
            body += b"\x00" + ticks.to_bytes(2, "big")
    return bytes([0x26, 0x00]) + len(body).to_bytes(2, "little") + bytes(body)


def pronto_to_timings(pronto: str) -> list[int]:
    """Decode a learned Pronto hex code (0000 format) into signed timings."""
    words = [int(w, 16) for w in pronto.split()]
    if len(words) < 4 or words[0] != 0:
        raise ValueError("only learned (0000) Pronto codes are supported")
    unit_us = words[1] * 0.241246
    pairs = words[2] + words[3]
    values = words[4 : 4 + 2 * pairs]
    return [
        round(v * unit_us) * (1 if n % 2 == 0 else -1) for n, v in enumerate(values)
    ]
