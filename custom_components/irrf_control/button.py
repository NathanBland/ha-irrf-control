"""Button entities: one per remote key."""

from __future__ import annotations

from typing import override

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import IrrfConfigEntry
from .device import SteppedHeaterDevice
from .entity import IrrfEntity

# Sends are serialized per device by IrrfDevice.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IrrfConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a button for every key of a key-driven device.

    Keys without tracked state (timer, mute) are enabled; the rest are there
    for direct remote-style control and start disabled.
    """
    for subentry_id, device in entry.runtime_data.items():
        if not isinstance(device, SteppedHeaterDevice):
            continue
        async_add_entities(
            [
                KeyButton(device, key, key in device.spec.button_keys)
                for key in device.spec.keys.keys
            ],
            config_subentry_id=subentry_id,
        )


class KeyButton(IrrfEntity, ButtonEntity):
    """Press one remote key; the assumed state follows the key's effect."""

    def __init__(self, device: SteppedHeaterDevice, key: str, enabled: bool) -> None:
        """Name the button after the key."""
        super().__init__(device, f"key_{key}")
        self.device: SteppedHeaterDevice = device
        self._key = key
        self._attr_translation_key = f"key_{key}"
        self._attr_entity_registry_enabled_default = enabled

    @override
    async def async_press(self) -> None:
        """Send the key."""
        await self.device.async_press(self._key, self._context)
