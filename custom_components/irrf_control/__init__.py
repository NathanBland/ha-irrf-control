"""IR + RF Control: add IR devices by type, brand and model."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .catalog import Profile, get_model
from .const import CONF_EMITTER, CONF_MODEL_ID, PLATFORMS, SUBENTRY_DEVICE
from .device import IrrfDevice, SteppedHeaterDevice

_LOGGER = logging.getLogger(__name__)

type IrrfConfigEntry = ConfigEntry[dict[str, IrrfDevice]]


async def async_setup_entry(hass: HomeAssistant, entry: IrrfConfigEntry) -> bool:
    """Create a runtime device for each added device, then the entities."""
    emitter = entry.data[CONF_EMITTER]
    devices: dict[str, IrrfDevice] = {}
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_DEVICE:
            continue
        try:
            model = get_model(subentry.data[CONF_MODEL_ID])
        except KeyError:
            _LOGGER.warning(
                "Device %s uses unknown model %s; skipping it",
                subentry.title,
                subentry.data.get(CONF_MODEL_ID),
            )
            continue
        cls = (
            SteppedHeaterDevice
            if model.profile is Profile.STEPPED_HEATER
            else IrrfDevice
        )
        devices[subentry.subentry_id] = cls(hass, emitter, subentry)
    entry.runtime_data = devices
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: IrrfConfigEntry) -> None:
    """Reload when a device is added, changed or removed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: IrrfConfigEntry) -> bool:
    """Unload the platforms."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
