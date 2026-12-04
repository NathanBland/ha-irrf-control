"""Catalog tests: encoders against real learned codes, and the planner."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from custom_components.irrf_control import catalog
from custom_components.irrf_control.catalog.codecs import (
    broadlink_to_timings,
    pronto_to_timings,
    timings_to_broadlink,
)
from custom_components.irrf_control.catalog.encoders import (
    Tcl112State,
    fahrenheit_to_celsius,
    symphony_timings,
    tcl112_frame,
    tcl112_frame_timings,
    tcl112_parse,
)
from custom_components.irrf_control.catalog.planner import HeaterState, plan

FIXTURES = Path(__file__).parent.parent / "fixtures"


def _load(name: str) -> list[list[int]]:
    with (FIXTURES / name).open() as f:
        return [broadlink_to_timings(json.loads(line)["b64"]) for line in f]


def _tcl112_frames(timings: list[int]) -> list[bytes]:
    """Find TCL112 frames in a capture by header and pulse-width."""
    frames = []
    i = 0
    while i < len(timings) - 1:
        if 2500 < timings[i] < 4000 and 1300 < -timings[i + 1] < 2200:
            bits = []
            j = i + 2
            while j + 1 < len(timings) and timings[j] < 900 and -timings[j + 1] < 2500:
                bits.append(1 if -timings[j + 1] > 900 else 0)
                j += 2
            frames.append(
                bytes(
                    sum(b << k for k, b in enumerate(bits[n : n + 8]))
                    for n in range(0, len(bits) // 8 * 8, 8)
                )
            )
            i = j
        else:
            i += 1
    return frames


def _symphony_codes(timings: list[int]) -> list[int]:
    """Split a capture into 12-bit Symphony frames."""
    codes, bits = [], []
    for mark, space in zip(timings[::2], timings[1::2], strict=False):
        bits.append(1 if mark > 840 else 0)
        if -space > 4000:
            if len(bits) == 12:
                codes.append(int("".join(map(str, bits)), 2))
            bits = []
    if len(bits) == 12:
        codes.append(int("".join(map(str, bits)), 2))
    return codes


def test_catalog_queries() -> None:
    assert catalog.types() == [
        catalog.DeviceType.AIR_CONDITIONER,
        catalog.DeviceType.HEATER,
    ]
    assert catalog.brands("heater") == ["Dreo"]
    assert [m.id for m in catalog.models("air_conditioner", "Black+Decker")] == [
        "black_decker_bpact08wt"
    ]
    assert catalog.get_model("dreo_dr_hsh013").title == "DR-HSH013 — Space heater"
    with pytest.raises(KeyError):
        catalog.get_model("nope")


@pytest.mark.parametrize("model", catalog.devices.MODELS, ids=lambda m: m.id)
def test_every_model_is_verified(model: catalog.DeviceModel) -> None:
    assert model.verified


def test_learned_dreo_power_matches_encoder() -> None:
    spec = catalog.get_model("dreo_dr_hsh013").spec
    expected = 0b110_11_0000000 | spec.keys.keys["power"]
    for timings in _load("dreo_dr_hsh013_power_learned.jsonl"):
        codes = _symphony_codes(timings)
        assert len(codes) >= 8
        assert set(codes) == {expected}
    assert set(_symphony_codes(spec.keys.timings("power"))) == {expected}
    assert len(_symphony_codes(spec.keys.timings("power"))) == 9


def test_symphony_rejects_reserved_words() -> None:
    with pytest.raises(ValueError):
        symphony_timings(custom_code=3, control_word=0x00)


def test_learned_ac_frames_round_trip() -> None:
    good = 0
    for timings in _load("black_decker_bpact08wt_learned.jsonl"):
        for frame in _tcl112_frames(timings):
            try:
                state = tcl112_parse(frame)
            except (ValueError, KeyError):
                continue  # the partial and noisy captures
            if frame[12] & 0xC0 != 0xC0:
                continue  # remote was in °C mode
            assert tcl112_frame(state) == frame
            good += 1
    assert good >= 15


def test_confirmed_70f_cool_frame() -> None:
    frame = tcl112_frame(
        Tcl112State(power=True, mode="cool", temperature_f=70, fan="high")
    )
    assert frame.hex(" ") == "23 cb 26 01 00 24 03 0a 05 00 00 00 c6 11"


@pytest.mark.parametrize(
    ("temp_f", "temp_c"), [(64, 18), (70, 21), (72, 22), (73, 23), (88, 31)]
)
def test_fahrenheit_to_celsius(temp_f: int, temp_c: int) -> None:
    assert fahrenheit_to_celsius(temp_f) == temp_c


def test_tcl112_range() -> None:
    with pytest.raises(ValueError):
        tcl112_frame(Tcl112State(power=True, temperature_f=63))


def test_tcl112_timings_match_upstream_when_available() -> None:
    upstream = pytest.importorskip("infrared_protocols.commands._climate")
    tcl = pytest.importorskip("infrared_protocols.commands.tcl112")
    frame = tcl112_frame(
        Tcl112State(power=True, mode="cool", temperature_f=70, fan="high")
    )
    cmd = tcl.Tcl112Command.__new__(tcl.Tcl112Command)
    upstream.ClimatePacket.__init__(cmd, data=frame)
    assert cmd.get_raw_timings() == tcl112_frame_timings(frame)


def test_symphony_timings_match_upstream_when_available() -> None:
    sym = pytest.importorskip("infrared_protocols.commands.symphony")
    cmd = sym.SymphonyCommand(custom_code=3, control_word=0x10, repeat_count=8)
    assert cmd.get_raw_timings() == symphony_timings(custom_code=3, control_word=0x10)


def test_broadlink_codec_round_trip() -> None:
    timings = symphony_timings(custom_code=3, control_word=0x01)
    back = broadlink_to_timings(timings_to_broadlink(timings))
    assert len(back) == len(timings)
    assert all(abs(a - b) <= 33 for a, b in zip(back, timings, strict=True))
    assert (
        broadlink_to_timings(base64.b64encode(timings_to_broadlink(timings)).decode())
        == back
    )


def test_pronto() -> None:
    assert pronto_to_timings("0000 006D 0001 0000 0010 0020") == [421, -841]
    with pytest.raises(ValueError):
        pronto_to_timings("0100 006D 0001 0000 0010 0020")


@pytest.mark.parametrize(
    ("current", "target", "keys"),
    [
        (HeaterState(), HeaterState(), []),
        (HeaterState(power=True), HeaterState(), ["power"]),
        (HeaterState(), HeaterState(power=True), ["power"]),
        (
            HeaterState(power=True, mode="fan_only", level="h3"),
            HeaterState(power=True, mode="heat", level="h2"),
            ["mode", "temp_down"],
        ),
        (
            HeaterState(power=True, level="h3"),
            HeaterState(power=True, level="h1"),
            ["temp_up"],
        ),
        (
            HeaterState(power=True, mode="heat", level="h1"),
            HeaterState(power=True, mode="fan_only", level="h3", oscillate=True),
            ["mode", "oscillate"],
        ),
        (
            HeaterState(power=False, level="h1"),
            HeaterState(power=True, level="h2"),
            ["power", "temp_up"],
        ),
    ],
)
def test_planner(current: HeaterState, target: HeaterState, keys: list[str]) -> None:
    spec = catalog.get_model("dreo_dr_hsh013").spec
    assert plan(spec, current, target) == keys


def test_decoders_round_trip() -> None:
    """Decoding what the encoders send gives the same command back."""
    from custom_components.irrf_control.catalog import get_model
    from custom_components.irrf_control.catalog.decoders import (
        symphony_decode,
        tcl112_decode,
    )
    from custom_components.irrf_control.catalog.encoders import (
        Tcl112State,
        tcl112_frame,
        tcl112_frame_timings,
    )

    keys = get_model("dreo_dr_hsh013").spec.keys
    for key, word in keys.keys.items():
        assert symphony_decode(keys.timings(key), custom_code=keys.custom_code) == word
    assert symphony_decode(keys.timings("power"), custom_code=0) is None
    assert symphony_decode([], custom_code=3) is None

    state = Tcl112State(power=True, mode="dry", temperature_f=77, fan="high")
    timings = tcl112_frame_timings(tcl112_frame(state))
    assert tcl112_decode(timings) == state
    assert tcl112_decode([abs(t) for t in timings]) == state  # unsigned
    assert tcl112_decode(keys.timings("power")) is None
    bad = list(timings)
    bad[3] = -350  # flip a bit: checksum fails
    assert tcl112_decode(bad) is None
    assert tcl112_decode([500, -500, *timings]) == state  # junk before the header
