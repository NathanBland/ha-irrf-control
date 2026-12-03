"""Diagnostics: the emitter, each device's model and its assumed state."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from . import IrrfConfigEntry
from .device import SteppedHeaterDevice


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: IrrfConfigEntry
) -> dict[str, Any]:
    """Nothing here is secret: no credentials, hosts or codes are stored."""
    emitter = entry.data
    state = hass.states.get(emitter.get("infrared_entity_id", ""))
    return {
        "entry": {"title": entry.title, "data": dict(emitter)},
        "emitter_state": state.state if state is not None else None,
        "subentries": [
            {"title": sub.title, "type": sub.subentry_type, "data": dict(sub.data)}
            for sub in entry.subentries.values()
        ],
        "devices": {
            subentry_id: {
                "model": device.model.id,
                "verified": device.model.verified,
                "assumed_state": (
                    asdict(device.state)
                    if isinstance(device, SteppedHeaterDevice)
                    else None
                ),
            }
            for subentry_id, device in entry.runtime_data.items()
        },
    }
