"""Switch entities: heater oscillation."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import IrrfConfigEntry
from .const import DOMAIN
from .device import SteppedHeaterDevice
from .entity import IrrfEntity

# Sends are serialized per device by IrrfDevice.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IrrfConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add an oscillation switch to heaters that have the key."""
    for subentry_id, device in entry.runtime_data.items():
        if (
            isinstance(device, SteppedHeaterDevice)
            and "oscillate" in device.spec.keys.keys
        ):
            async_add_entities(
                [OscillateSwitch(device)], config_subentry_id=subentry_id
            )


class OscillateSwitch(IrrfEntity, SwitchEntity):
    """Oscillation, tracked as part of the heater's assumed state."""

    _attr_translation_key = "oscillate"

    def __init__(self, device: SteppedHeaterDevice) -> None:
        """Share the heater's state (the climate entity restores it)."""
        super().__init__(device, "oscillate")
        self.device: SteppedHeaterDevice = device

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the shared state."""
        await super().async_added_to_hass()
        self.async_on_remove(self.device.add_listener(self.async_write_ha_state))

    @property
    @override
    def is_on(self) -> bool:
        """Assumed oscillation."""
        return self.device.state.oscillate

    async def _async_set(self, on: bool) -> None:
        if not self.device.state.power:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="heater_off"
            )
        await self.device.async_go_to(self._context, oscillate=on)

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start oscillating."""
        await self._async_set(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop oscillating."""
        await self._async_set(False)
