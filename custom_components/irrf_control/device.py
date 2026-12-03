"""Per-device runtime: the assumed state and the key sender."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from typing import Unpack

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import Context, HomeAssistant, callback

from .catalog import DeviceModel, get_model
from .catalog.model import SteppedHeater
from .catalog.planner import HeaterChanges, HeaterState, plan
from .const import CONF_INITIAL_POWER, CONF_MODEL_ID, KEY_GAP_SECONDS
from .transport import async_send_timings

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

    async def async_press(self, key: str, context: Context | None = None) -> None:
        """Press one key and apply its effect to the assumed state."""
        await self.async_send([self.spec.keys.timings(key)], context)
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
