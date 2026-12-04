"""Per-device runtime: the assumed state and the key sender."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Unpack

from homeassistant.components.climate.const import (
    ATTR_FAN_MODE,
    ATTR_HVAC_MODE,
    HVACMode,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import ATTR_DEVICE_ID, ATTR_TEMPERATURE
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .catalog import DeviceModel, get_model
from .catalog.decoders import symphony_decode, tcl112_decode
from .catalog.encoders import Tcl112State, tcl112_frame, tcl112_frame_timings
from .catalog.model import SteppedHeater
from .catalog.planner import HeaterChanges, HeaterState, plan
from .const import (
    ATTR_KEY,
    ATTR_SOURCE,
    CONF_INITIAL_POWER,
    CONF_MODEL_ID,
    DOMAIN,
    EVENT_COMMAND,
    KEY_GAP_SECONDS,
    SOURCE_HOME_ASSISTANT,
    SOURCE_REMOTE,
)
from .transport import async_send_timings

# A receiver near the transmitter hears our own codes; ignore them this long.
ECHO_WINDOW = timedelta(seconds=2)

type CommandListener = Callable[[str, dict[str, Any]], None]
"""Called with the source and the command's data."""

_LOGGER = logging.getLogger(__name__)


class IrrfDevice:
    """One device added under an emitter."""

    def __init__(
        self, hass: HomeAssistant, emitter_entity_id: str, subentry: ConfigSubentry
    ) -> None:
        """Set up from the subentry."""
        self.hass = hass
        self.emitter_entity_id = emitter_entity_id
        self.subentry = subentry
        self.model: DeviceModel = get_model(subentry.data[CONF_MODEL_ID])
        self.initial_power: bool = subentry.data.get(CONF_INITIAL_POWER, False)
        self._lock = asyncio.Lock()
        self._emitter_available = True
        self._command_listeners: list[CommandListener] = []
        self.receiver_entity_id: str | None = None
        """The IR receiver that hears the physical remote, if one is set."""
        self.last_received: datetime | None = None
        """When the physical remote was last seen by the receiver."""
        self._last_sent: datetime | None = None

    @property
    def device_id(self) -> str | None:
        """The device registry id, once the entities have registered it."""
        entry = dr.async_get(self.hass).async_get_device(
            identifiers={(DOMAIN, self.subentry.subentry_id)}
        )
        return entry.id if entry is not None else None

    @callback
    def add_command_listener(self, listener: CommandListener) -> Callable[[], None]:
        """Call ``listener`` for every command sent or received."""
        self._command_listeners.append(listener)
        return lambda: self._command_listeners.remove(listener)

    @callback
    def _notify_command(
        self, source: str, data: dict[str, Any], context: Context | None = None
    ) -> None:
        """Tell listeners and device triggers about a command."""
        if source == SOURCE_REMOTE:
            self.last_received = dt_util.utcnow()
        for listener in list(self._command_listeners):
            listener(source, data)
        self.hass.bus.async_fire(
            EVENT_COMMAND,
            {ATTR_DEVICE_ID: self.device_id, ATTR_SOURCE: source, **data},
            context=context,
        )

    @callback
    def handle_signal(self, timings: Sequence[int]) -> bool:
        """Apply a code received from the physical remote; True if it was ours."""
        raise NotImplementedError  # pragma: no cover

    @callback
    def is_echo(self) -> bool:
        """True right after a send, when a receiver may hear our own code."""
        return (
            self._last_sent is not None
            and dt_util.utcnow() - self._last_sent < ECHO_WINDOW
        )

    @callback
    def note_emitter_available(self, available: bool) -> None:
        """Log once when the transmitter goes away and once when it is back."""
        if available == self._emitter_available:
            return
        self._emitter_available = available
        if available:
            _LOGGER.info("%s is available again", self.emitter_entity_id)
        else:
            _LOGGER.info(
                "%s is unavailable; %s can't be controlled",
                self.emitter_entity_id,
                self.subentry.title,
            )

    async def async_send(
        self, timings_list: list[list[int]], context: Context | None = None
    ) -> None:
        """Send transmissions in order, pausing between them."""
        async with self._lock:
            for n, timings in enumerate(timings_list):
                if n:
                    await asyncio.sleep(KEY_GAP_SECONDS)
                await async_send_timings(
                    self.hass, self.emitter_entity_id, timings, context
                )
                self._last_sent = dt_util.utcnow()


@callback
def async_find_device(hass: HomeAssistant, device_id: str) -> IrrfDevice | None:
    """The runtime device behind a device registry id, if its entry is loaded."""
    entry = dr.async_get(hass).async_get(device_id)
    if entry is None:
        return None
    for domain, subentry_id in entry.identifiers:
        if domain != DOMAIN:
            continue
        for config_entry_id in entry.config_entries:
            config_entry = hass.config_entries.async_get_entry(config_entry_id)
            if config_entry is None or config_entry.domain != DOMAIN:
                continue
            devices: dict[str, IrrfDevice] = getattr(config_entry, "runtime_data", {})
            if subentry_id in devices:
                return devices[subentry_id]
    return None


def tcl112_command_data(state: Tcl112State) -> dict[str, Any]:
    """Event data for a full AC state."""
    return {
        ATTR_HVAC_MODE: state.mode if state.power else HVACMode.OFF.value,
        ATTR_FAN_MODE: state.fan,
        ATTR_TEMPERATURE: state.temperature_f,
    }


class FullStateDevice(IrrfDevice):
    """An AC whose remote sends its whole state in every frame."""

    async def async_send_state(
        self, state: Tcl112State, context: Context | None = None
    ) -> None:
        """Send one frame carrying the whole state."""
        await self.async_send([tcl112_frame_timings(tcl112_frame(state))], context)
        self._notify_command(SOURCE_HOME_ASSISTANT, tcl112_command_data(state), context)

    @callback
    def handle_signal(self, timings: Sequence[int]) -> bool:
        """Apply a frame from the AC's own remote."""
        if (state := tcl112_decode(timings)) is None:
            return False
        if self.is_echo():
            return True
        self._notify_command(SOURCE_REMOTE, tcl112_command_data(state))
        return True


class SteppedHeaterDevice(IrrfDevice):
    """A heater whose keys toggle or step; the state is shared by its entities."""

    def __init__(
        self, hass: HomeAssistant, emitter_entity_id: str, subentry: ConfigSubentry
    ) -> None:
        """Start from the power state seen in the add flow."""
        super().__init__(hass, emitter_entity_id, subentry)
        assert isinstance(self.model.spec, SteppedHeater)
        self.spec: SteppedHeater = self.model.spec
        self.state = HeaterState(
            power=self.initial_power,
            mode=self.spec.modes[0],
            level=self.spec.levels[0],
        )
        self._listeners: list[Callable[[], None]] = []

    @callback
    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call ``listener`` when the assumed state changes."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def set_assumed(self, **changes: Unpack[HeaterChanges]) -> None:
        """Change the assumed state without sending anything."""
        self.state = replace(self.state, **changes)
        for listener in list(self._listeners):
            listener()

    async def async_go_to(
        self, context: Context | None = None, **changes: Unpack[HeaterChanges]
    ) -> None:
        """Press the keys that move the heater to the new state."""
        target = replace(self.state, **changes)
        keys = plan(self.spec, self.state, target)
        await self.async_send([self.spec.keys.timings(k) for k in keys], context)
        self.set_assumed(**changes)
        for key in keys:
            self._notify_command(SOURCE_HOME_ASSISTANT, {ATTR_KEY: key}, context)

    async def async_press(self, key: str, context: Context | None = None) -> None:
        """Press one key and apply its effect to the assumed state."""
        await self.async_send([self.spec.keys.timings(key)], context)
        self._apply_key(key)
        self._notify_command(SOURCE_HOME_ASSISTANT, {ATTR_KEY: key}, context)

    @callback
    def handle_signal(self, timings: Sequence[int]) -> bool:
        """Apply a key pressed on the heater's own remote."""
        keys = self.spec.keys
        word = symphony_decode(timings, custom_code=keys.custom_code)
        key = next((k for k, w in keys.keys.items() if w == word), None)
        if key is None:
            return False
        if self.is_echo():
            return True
        self._apply_key(key)
        self._notify_command(SOURCE_REMOTE, {ATTR_KEY: key})
        return True

    @callback
    def _apply_key(self, key: str) -> None:
        """Change the assumed state the way one key press does."""
        state = self.state
        spec = self.spec
        if key == "power":
            self.set_assumed(power=not state.power)
        elif not state.power:
            return
        elif key == "mode":
            i = spec.modes.index(state.mode)
            self.set_assumed(mode=spec.modes[(i + 1) % len(spec.modes)])
        elif key in ("temp_up", "temp_down") and state.mode in spec.level_modes:
            step = 1 if key == "temp_up" else -1
            i = spec.levels.index(state.level)
            self.set_assumed(level=spec.levels[(i + step) % len(spec.levels)])
        elif key == "oscillate":
            self.set_assumed(oscillate=not state.oscillate)
