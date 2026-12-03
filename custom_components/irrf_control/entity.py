"""Base entity for devices behind an infrared emitter."""

from __future__ import annotations

from typing import override

from homeassistant.components.infrared import InfraredEmitterConsumerEntity
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .device import IrrfDevice


class IrrfEntity(InfraredEmitterConsumerEntity):
    """An entity of one added device; unavailable while its emitter is."""

    _attr_has_entity_name = True
    _attr_assumed_state = True

    def __init__(self, device: IrrfDevice, key: str) -> None:
        """Name the entity after its device and key."""
        self.device = device
        self._infrared_emitter_entity_id = device.emitter_entity_id
        subentry_id = device.subentry.subentry_id
        self._attr_unique_id = f"{subentry_id}_{key}"
        model = device.model
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry_id)},
            name=device.subentry.title,
            manufacturer=model.brand,
            model=model.name,
            model_id=model.model,
        )
        if (via := _emitter_device_id(device)) is not None:
            self._attr_device_info["via_device_id"] = via

    @override
    @callback
    def _async_infrared_availability_changed(self, available: bool) -> None:
        """Follow the transmitter, and log the change once per device."""
        super()._async_infrared_availability_changed(available)
        self.device.note_emitter_available(available)


def _emitter_device_id(device: IrrfDevice) -> str | None:
    """Return the emitter's device id, to nest ours under it."""
    entity = er.async_get(device.hass).async_get(device.emitter_entity_id)
    return entity.device_id if entity is not None else None
