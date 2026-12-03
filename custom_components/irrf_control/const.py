"""Constants for IR + RF Control."""

from homeassistant.const import Platform

DOMAIN = "irrf_control"

CONF_EMITTER = "infrared_entity_id"
CONF_MODEL_ID = "model_id"
CONF_INITIAL_POWER = "initial_power"

SUBENTRY_DEVICE = "device"

PLATFORMS = [Platform.BUTTON, Platform.CLIMATE, Platform.SWITCH]

# Pause between key presses so the device registers each one.
KEY_GAP_SECONDS = 0.4

SERVICE_SET_ASSUMED_STATE = "set_assumed_state"
ATTR_OSCILLATING = "oscillating"
