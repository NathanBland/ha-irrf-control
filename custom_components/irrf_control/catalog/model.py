"""Catalog data model. Pure Python: no Home Assistant imports."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from .encoders import symphony_timings


class DeviceType(StrEnum):
    """Device types offered in the add-device flow."""

    AIR_CONDITIONER = "air_conditioner"
    HEATER = "heater"


class Profile(StrEnum):
    """How a model maps to entities and state."""

    CLIMATE_FULL_STATE = "climate_full_state"
    STEPPED_HEATER = "stepped_heater"


@dataclass(frozen=True, kw_only=True)
class SymphonyKeys:
    """A remote whose keys are Symphony control words."""

    custom_code: int
    keys: dict[str, int]
    repeat_count: int = 8
    start_frames: bool = False

    def timings(self, key: str) -> list[int]:
        """Raw timings for one press of ``key``."""
        return symphony_timings(
            custom_code=self.custom_code,
            control_word=self.keys[key],
            repeat_count=self.repeat_count,
            start_frames=self.start_frames,
        )


@dataclass(frozen=True, kw_only=True)
class FullStateClimate:
    """An AC whose remote sends its whole state in every frame."""

    protocol: str
    hvac_modes: tuple[str, ...]
    fan_modes: tuple[str, ...]
    min_temp_f: int
    max_temp_f: int


@dataclass(frozen=True, kw_only=True)
class SteppedHeater:
    """A heater driven by toggle and step keys; its state is assumed."""

    keys: SymphonyKeys
    modes: tuple[str, ...]
    """Modes in the order the mode key cycles through them."""
    levels: tuple[str, ...]
    """Heat levels in the order the temp-up key steps through them (wraps)."""
    level_modes: tuple[str, ...] = ("heat",)
    """Modes in which the temp keys change the level."""
    button_keys: tuple[str, ...] = ()
    """Keys exposed as plain buttons (no tracked state)."""


@dataclass(frozen=True, kw_only=True)
class DeviceModel:
    """One catalog entry."""

    id: str
    type: DeviceType
    brand: str
    model: str
    name: str
    profile: Profile
    spec: FullStateClimate | SteppedHeater
    verified: str
    """Date every key was confirmed on a real device."""
    aliases: tuple[str, ...] = field(default=())

    @property
    def title(self) -> str:
        """Label for the model picker."""
        return f"{self.model} — {self.name}"
