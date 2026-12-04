"""Device triggers for what Home Assistant's own triggers don't cover.

Climate already has triggers for the HVAC mode and target temperature, the
switch for oscillation, and the event entity for any command. These add the
heat level and fan mode, and commands filtered by key and by where they came
from (Home Assistant or the physical remote, through an IR receiver).
"""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.components.climate.const import (
    ATTR_FAN_MODE,
    ATTR_PRESET_MODE,
)
from homeassistant.components.climate.const import DOMAIN as CLIMATE_DOMAIN
from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.components.homeassistant.triggers import (
    event as event_trigger,
)
from homeassistant.components.homeassistant.triggers import (
    state as state_trigger,
)
from homeassistant.const import (
    CONF_ATTRIBUTE,
    CONF_DEVICE_ID,
    CONF_DOMAIN,
    CONF_ENTITY_ID,
    CONF_EVENT_DATA,
    CONF_FOR,
    CONF_PLATFORM,
    CONF_TYPE,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.trigger import TriggerActionType, TriggerInfo
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_KEY,
    ATTR_SOURCE,
    DOMAIN,
    EVENT_COMMAND,
    SOURCE_HOME_ASSISTANT,
    SOURCE_REMOTE,
)
from .device import SteppedHeaterDevice, async_find_device

CONF_SUBTYPE = "subtype"
CONF_TO = state_trigger.CONF_TO

KEY_SENT = "key_sent"
KEY_RECEIVED = "key_received"
COMMAND_SENT = "command_sent"
COMMAND_RECEIVED = "command_received"
HEAT_LEVEL_CHANGED = "heat_level_changed"
FAN_MODE_CHANGED = "fan_mode_changed"

_SOURCES = {
    KEY_SENT: SOURCE_HOME_ASSISTANT,
    KEY_RECEIVED: SOURCE_REMOTE,
    COMMAND_SENT: SOURCE_HOME_ASSISTANT,
    COMMAND_RECEIVED: SOURCE_REMOTE,
}
_ATTRIBUTES = {HEAT_LEVEL_CHANGED: ATTR_PRESET_MODE, FAN_MODE_CHANGED: ATTR_FAN_MODE}

KEY_TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {
        probatio.Required(CONF_TYPE): probatio.In([KEY_SENT, KEY_RECEIVED]),
        probatio.Required(CONF_SUBTYPE): cv.string,
    }
)
COMMAND_TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {probatio.Required(CONF_TYPE): probatio.In([COMMAND_SENT, COMMAND_RECEIVED])}
)
STATE_TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {
        probatio.Required(CONF_ENTITY_ID): cv.entity_id_or_uuid,
        probatio.Required(CONF_TYPE): probatio.In(list(_ATTRIBUTES)),
        probatio.Optional(CONF_TO): cv.string,
        probatio.Optional(CONF_FOR): cv.positive_time_period_dict,
    }
)
TRIGGER_SCHEMA = probatio.Any(
    KEY_TRIGGER_SCHEMA, COMMAND_TRIGGER_SCHEMA, STATE_TRIGGER_SCHEMA
)


@callback
def climate_entity(hass: HomeAssistant, device_id: str) -> er.RegistryEntry | None:
    return next(
        (
            entry
            for entry in er.async_entries_for_device(er.async_get(hass), device_id)
            if entry.domain == CLIMATE_DOMAIN and entry.platform == DOMAIN
        ),
        None,
    )


async def async_get_triggers(
    hass: HomeAssistant, device_id: str
) -> list[dict[str, Any]]:
    """List the triggers of one added device."""
    if (device := async_find_device(hass, device_id)) is None:
        return []
    base = {CONF_PLATFORM: "device", CONF_DOMAIN: DOMAIN, CONF_DEVICE_ID: device_id}
    receiving = device.receiver_entity_id is not None
    triggers: list[dict[str, Any]] = []
    if isinstance(device, SteppedHeaterDevice):
        for key in device.spec.keys.keys:
            triggers.append({**base, CONF_TYPE: KEY_SENT, CONF_SUBTYPE: key})
            if receiving:
                triggers.append({**base, CONF_TYPE: KEY_RECEIVED, CONF_SUBTYPE: key})
        state_type = HEAT_LEVEL_CHANGED
    else:
        triggers.append({**base, CONF_TYPE: COMMAND_SENT})
        if receiving:
            triggers.append({**base, CONF_TYPE: COMMAND_RECEIVED})
        state_type = FAN_MODE_CHANGED
    if (climate := climate_entity(hass, device_id)) is not None:
        triggers.append({**base, CONF_TYPE: state_type, CONF_ENTITY_ID: climate.id})
    return triggers


async def async_get_trigger_capabilities(
    hass: HomeAssistant, config: ConfigType
) -> dict[str, probatio.Schema]:
    """The heat level or fan mode to wait for, and for how long."""
    if config[CONF_TYPE] not in _ATTRIBUTES:
        return {}
    options: list[str] = []
    if (device := async_find_device(hass, config[CONF_DEVICE_ID])) is not None:
        if isinstance(device, SteppedHeaterDevice):
            options = list(device.spec.levels)
        else:
            options = list(getattr(device.model.spec, "fan_modes", ()))
    return {
        "extra_fields": probatio.Schema(
            {
                probatio.Optional(CONF_TO): probatio.In(options),
                probatio.Optional(CONF_FOR): cv.positive_time_period_dict,
            }
        )
    }


async def async_attach_trigger(
    hass: HomeAssistant,
    config: ConfigType,
    action: TriggerActionType,
    trigger_info: TriggerInfo,
) -> CALLBACK_TYPE:
    """Listen for the command event, or the climate attribute."""
    trigger_type = config[CONF_TYPE]
    if (attribute := _ATTRIBUTES.get(trigger_type)) is not None:
        state_config: dict[str, Any] = {
            CONF_PLATFORM: "state",
            CONF_ENTITY_ID: config[CONF_ENTITY_ID],
            CONF_ATTRIBUTE: attribute,
        }
        if CONF_TO in config:
            state_config[CONF_TO] = config[CONF_TO]
        if CONF_FOR in config:
            state_config[CONF_FOR] = config[CONF_FOR]
        state_config = await state_trigger.async_validate_trigger_config(
            hass, state_config
        )
        return await state_trigger.async_attach_trigger(
            hass, state_config, action, trigger_info, platform_type="device"
        )

    event_data = {
        CONF_DEVICE_ID: config[CONF_DEVICE_ID],
        ATTR_SOURCE: _SOURCES[trigger_type],
    }
    if CONF_SUBTYPE in config:
        event_data[ATTR_KEY] = config[CONF_SUBTYPE]
    event_config = event_trigger.TRIGGER_SCHEMA(
        {
            CONF_PLATFORM: "event",
            event_trigger.CONF_EVENT_TYPE: EVENT_COMMAND,
            CONF_EVENT_DATA: event_data,
        }
    )
    return await event_trigger.async_attach_trigger(
        hass, event_config, action, trigger_info, platform_type="device"
    )
