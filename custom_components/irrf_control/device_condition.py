"""Device conditions for what Home Assistant's own conditions don't cover.

Climate already has conditions for the HVAC mode, preset (heat level) and
target temperature, and the switch for oscillation. These add the AC's fan
mode and whether someone used the physical remote recently.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import probatio
from homeassistant.components.climate.const import ATTR_FAN_MODE
from homeassistant.const import (
    CONF_CONDITION,
    CONF_DEVICE_ID,
    CONF_DOMAIN,
    CONF_ENTITY_ID,
    CONF_TYPE,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import condition
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.config_validation import DEVICE_CONDITION_BASE_SCHEMA
from homeassistant.helpers.typing import ConfigType, TemplateVarsType
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .device import SteppedHeaterDevice, async_find_device
from .device_trigger import climate_entity

IS_FAN_MODE = "is_fan_mode"
REMOTE_USED = "remote_used"
CONF_WITHIN = "within"

FAN_MODE_CONDITION_SCHEMA = DEVICE_CONDITION_BASE_SCHEMA.extend(
    {
        probatio.Required(CONF_ENTITY_ID): cv.entity_id_or_uuid,
        probatio.Required(CONF_TYPE): IS_FAN_MODE,
        probatio.Required(ATTR_FAN_MODE): cv.string,
    }
)
REMOTE_USED_CONDITION_SCHEMA = DEVICE_CONDITION_BASE_SCHEMA.extend(
    {
        probatio.Required(CONF_TYPE): REMOTE_USED,
        probatio.Required(CONF_WITHIN): cv.positive_time_period_dict,
    }
)
CONDITION_SCHEMA = probatio.Any(FAN_MODE_CONDITION_SCHEMA, REMOTE_USED_CONDITION_SCHEMA)


async def async_get_conditions(
    hass: HomeAssistant, device_id: str
) -> list[dict[str, Any]]:
    """List the conditions of one added device."""
    if (device := async_find_device(hass, device_id)) is None:
        return []
    base = {CONF_CONDITION: "device", CONF_DOMAIN: DOMAIN, CONF_DEVICE_ID: device_id}
    conditions: list[dict[str, Any]] = []
    if not isinstance(device, SteppedHeaterDevice) and (
        climate := climate_entity(hass, device_id)
    ):
        conditions.append({**base, CONF_TYPE: IS_FAN_MODE, CONF_ENTITY_ID: climate.id})
    if device.receiver_entity_id is not None:
        conditions.append({**base, CONF_TYPE: REMOTE_USED})
    return conditions


@callback
def async_condition_from_config(
    hass: HomeAssistant, config: ConfigType
) -> condition.ConditionCheckerType:
    """Build the check."""
    if config[CONF_TYPE] == IS_FAN_MODE:
        entity_id = er.async_resolve_entity_id(
            er.async_get(hass), config[CONF_ENTITY_ID]
        )

        def fan_mode_is(hass: HomeAssistant, variables: TemplateVarsType) -> bool:
            state = hass.states.get(entity_id) if entity_id else None
            return (
                state is not None
                and state.attributes.get(ATTR_FAN_MODE) == config[ATTR_FAN_MODE]
            )

        return fan_mode_is

    device_id: str = config[CONF_DEVICE_ID]
    within: timedelta = config[CONF_WITHIN]

    def remote_used(hass: HomeAssistant, variables: TemplateVarsType) -> bool:
        device = async_find_device(hass, device_id)
        if device is None or device.last_received is None:
            return False
        return dt_util.utcnow() - device.last_received <= within

    return remote_used


async def async_get_condition_capabilities(
    hass: HomeAssistant, config: ConfigType
) -> dict[str, probatio.Schema]:
    """The fan mode to match, or how recent the remote use must be."""
    if config[CONF_TYPE] == REMOTE_USED:
        return {
            "extra_fields": probatio.Schema(
                {probatio.Required(CONF_WITHIN): cv.positive_time_period_dict}
            )
        }
    device = async_find_device(hass, config[CONF_DEVICE_ID])
    fan_modes = list(getattr(device.model.spec, "fan_modes", ())) if device else []
    return {
        "extra_fields": probatio.Schema(
            {probatio.Required(ATTR_FAN_MODE): probatio.In(fan_modes)}
        )
    }
