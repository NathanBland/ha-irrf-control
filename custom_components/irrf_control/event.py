"""Event entities: one per device, for every command sent or received."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import IrrfConfigEntry
from .const import SOURCE_HOME_ASSISTANT, SOURCE_REMOTE
from .device import IrrfDevice
from .entity import IrrfEntity

PARALLEL_UPDATES = 0

EVENT_SENT = "sent"
EVENT_RECEIVED = "received"
_EVENT_TYPES = {SOURCE_HOME_ASSISTANT: EVENT_SENT, SOURCE_REMOTE: EVENT_RECEIVED}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IrrfConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a command event entity per device."""
    for subentry_id, device in entry.runtime_data.items():
        async_add_entities([CommandEventEntity(device)], config_subentry_id=subentry_id)


class CommandEventEntity(IrrfEntity, EventEntity):
    """Fires ``sent`` when Home Assistant sends and ``received`` for the remote."""

    _attr_translation_key = "command"

    def __init__(self, device: IrrfDevice) -> None:
        """Attach to the device's command stream."""
        super().__init__(device, "command")
        self._attr_event_types = [EVENT_SENT, EVENT_RECEIVED]

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the device's commands."""
        await super().async_added_to_hass()
        self.async_on_remove(self.device.add_command_listener(self._on_command))

    @callback
    def _on_command(self, source: str, data: dict[str, Any]) -> None:
        self._trigger_event(_EVENT_TYPES[source], data)
        self.async_write_ha_state()
