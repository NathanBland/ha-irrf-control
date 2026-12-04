"""IR + RF Control: add IR devices by type, brand and model."""

from __future__ import annotations

import logging

import probatio
from homeassistant.components import infrared
from homeassistant.components.climate.const import (
    ATTR_FAN_MODE,
    ATTR_HVAC_MODE,
    ATTR_PRESET_MODE,
)
from homeassistant.components.climate.const import DOMAIN as CLIMATE_DOMAIN
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import service
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.typing import ConfigType

from .catalog import Profile, get_model
from .const import (
    ATTR_OSCILLATING,
    CONF_EMITTER,
    CONF_MODEL_ID,
    CONF_RECEIVER,
    DOMAIN,
    PLATFORMS,
    SERVICE_SET_ASSUMED_STATE,
    SUBENTRY_DEVICE,
)
from .device import FullStateDevice, IrrfDevice, SteppedHeaterDevice

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type IrrfConfigEntry = ConfigEntry[dict[str, IrrfDevice]]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions once, for every entry."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_ASSUMED_STATE,
        entity_domain=CLIMATE_DOMAIN,
        schema={
            probatio.Optional(ATTR_HVAC_MODE): cv.string,
            probatio.Optional(ATTR_PRESET_MODE): cv.string,
            probatio.Optional(ATTR_FAN_MODE): cv.string,
            probatio.Optional(ATTR_TEMPERATURE): probatio.Coerce(float),
            probatio.Optional(ATTR_OSCILLATING): cv.boolean,
        },
        func="async_set_assumed_state",
    )
    return True


def _emitter_issue_id(entry: ConfigEntry) -> str:
    return f"emitter_missing_{entry.entry_id}"


def _model_issue_id(subentry_id: str) -> str:
    return f"unknown_model_{subentry_id}"


async def async_setup_entry(hass: HomeAssistant, entry: IrrfConfigEntry) -> bool:
    """Create a runtime device for each added device, then the entities."""
    emitter = entry.data[CONF_EMITTER]
    if (
        er.async_get(hass).async_get(emitter) is None
        and hass.states.get(emitter) is None
    ):
        ir.async_create_issue(
            hass,
            DOMAIN,
            _emitter_issue_id(entry),
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="emitter_missing",
            translation_placeholders={"entity_id": emitter, "title": entry.title},
        )
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="emitter_missing",
            translation_placeholders={"entity_id": emitter},
        )
    ir.async_delete_issue(hass, DOMAIN, _emitter_issue_id(entry))

    devices: dict[str, IrrfDevice] = {}
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_DEVICE:
            continue
        model_id = subentry.data[CONF_MODEL_ID]
        try:
            model = get_model(model_id)
        except KeyError:
            _LOGGER.warning(
                "Device %s uses unknown model %s; skipping it",
                subentry.title,
                model_id,
            )
            ir.async_create_issue(
                hass,
                DOMAIN,
                _model_issue_id(subentry.subentry_id),
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="unknown_model",
                translation_placeholders={
                    "name": subentry.title,
                    "model_id": str(model_id),
                },
            )
            continue
        ir.async_delete_issue(hass, DOMAIN, _model_issue_id(subentry.subentry_id))
        cls: type[IrrfDevice] = (
            SteppedHeaterDevice
            if model.profile is Profile.STEPPED_HEATER
            else FullStateDevice
        )
        device = cls(hass, emitter, subentry)
        device.receiver_entity_id = entry.data.get(CONF_RECEIVER)
        devices[subentry.subentry_id] = device
    entry.runtime_data = devices
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if (receiver := entry.data.get(CONF_RECEIVER)) is not None:
        _async_listen_to_receiver(hass, entry, receiver)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


@callback
def _async_listen_to_receiver(
    hass: HomeAssistant, entry: IrrfConfigEntry, receiver: str
) -> None:
    """Pass codes from the physical remotes to the devices.

    The receiver may belong to an integration that loads later, so subscribe
    once its entity has a state.
    """

    @callback
    def handle(signal: infrared.InfraredReceivedSignal) -> None:
        for device in entry.runtime_data.values():
            if device.handle_signal(signal.timings):
                return

    @callback
    def try_subscribe() -> bool:
        try:
            entry.async_on_unload(
                infrared.async_subscribe_receiver(hass, receiver, handle)
            )
        except HomeAssistantError:
            return False
        return True

    if try_subscribe():
        return
    _LOGGER.info("Waiting for IR receiver %s", receiver)

    waiting: list[CALLBACK_TYPE] = []

    @callback
    def receiver_changed(event: Event[EventStateChangedData]) -> None:
        if event.data["new_state"] is not None and try_subscribe():
            stop_waiting()

    @callback
    def stop_waiting() -> None:
        while waiting:
            waiting.pop()()

    waiting.append(async_track_state_change_event(hass, receiver, receiver_changed))
    entry.async_on_unload(stop_waiting)


async def _async_reload(hass: HomeAssistant, entry: IrrfConfigEntry) -> None:
    """Reload when a device is added, changed or removed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: IrrfConfigEntry) -> bool:
    """Unload the platforms."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: IrrfConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow removing a device that no longer belongs to a working subentry."""
    return not any(
        identifier[0] == DOMAIN and identifier[1] in entry.runtime_data
        for identifier in device.identifiers
    )


async def async_remove_entry(hass: HomeAssistant, entry: IrrfConfigEntry) -> None:
    """Drop this entry's repair issues."""
    ir.async_delete_issue(hass, DOMAIN, _emitter_issue_id(entry))
    for subentry_id in entry.subentries:
        ir.async_delete_issue(hass, DOMAIN, _model_issue_id(subentry_id))
