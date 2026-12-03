"""Plan key presses that move a stepped device from one assumed state to another."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TypedDict

from .model import SteppedHeater


@dataclass(frozen=True, kw_only=True)
class HeaterState:
    """Assumed state of a stepped heater."""

    power: bool = False
    mode: str = "heat"
    level: str = "h1"
    oscillate: bool = False


class HeaterChanges(TypedDict, total=False):
    """Fields of ``HeaterState`` to change."""

    power: bool
    mode: str
    level: str
    oscillate: bool


def plan(spec: SteppedHeater, current: HeaterState, target: HeaterState) -> list[str]:
    """Return the keys to press, in order, to reach ``target``.

    Power off is a single power press. Turning on assumes the heater resumes
    the mode and level it had, which is how the DR-HSH013 behaves. Mode keys
    cycle forward only; level keys take the shorter way around the wrap.
    """
    if not target.power:
        return ["power"] if current.power else []

    keys: list[str] = []
    state = current
    if not state.power:
        keys.append("power")
        state = replace(state, power=True)

    modes = spec.modes
    steps = (modes.index(target.mode) - modes.index(state.mode)) % len(modes)
    keys += ["mode"] * steps

    if target.mode in spec.level_modes:
        levels = spec.levels
        up = (levels.index(target.level) - levels.index(state.level)) % len(levels)
        down = (len(levels) - up) % len(levels)
        keys += ["temp_up"] * up if up <= down else ["temp_down"] * down

    if target.oscillate != state.oscillate:
        keys.append("oscillate")
    return keys
