"""Constants for IR + RF Control."""

from homeassistant.const import Platform

DOMAIN = "irrf_control"

CONF_EMITTER = "infrared_entity_id"
CONF_RECEIVER = "receiver_entity_id"
CONF_MODEL_ID = "model_id"
CONF_INITIAL_POWER = "initial_power"

SUBENTRY_DEVICE = "device"

PLATFORMS = [Platform.BUTTON, Platform.CLIMATE, Platform.EVENT, Platform.SWITCH]

# Pause between key presses so the device registers each one.
KEY_GAP_SECONDS = 0.4

SERVICE_SET_ASSUMED_STATE = "set_assumed_state"
ATTR_OSCILLATING = "oscillating"

# Fired on the bus for every command sent or received; device triggers use it.
EVENT_COMMAND = f"{DOMAIN}_command"
ATTR_SOURCE = "source"
ATTR_KEY = "key"
SOURCE_HOME_ASSISTANT = "home_assistant"
SOURCE_REMOTE = "remote"
