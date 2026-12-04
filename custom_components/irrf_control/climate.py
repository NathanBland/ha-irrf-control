"""Climate entities: full-state ACs and stepped heaters."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import (
    ATTR_FAN_MODE,
    ATTR_HVAC_MODE,
    ATTR_PRESET_MODE,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import IrrfConfigEntry
from .catalog import Profile
from .catalog.encoders import Tcl112State
from .catalog.model import FullStateClimate
from .catalog.planner import HeaterChanges
from .const import ATTR_OSCILLATING, SOURCE_REMOTE
from .device import FullStateDevice, SteppedHeaterDevice
from .entity import IrrfEntity

ATTR_LAST_ON_MODE = "last_on_mode"

# Sends are serialized per device by IrrfDevice.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IrrfConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one climate entity per AC or heater."""
    for subentry_id, device in entry.runtime_data.items():
        if device.model.profile is Profile.CLIMATE_FULL_STATE:
            assert isinstance(device, FullStateDevice)
            entity: ClimateEntity = FullStateClimateEntity(device)
        else:
            assert isinstance(device, SteppedHeaterDevice)
            entity = SteppedHeaterClimateEntity(device)
        async_add_entities([entity], config_subentry_id=subentry_id)


class FullStateClimateEntity(IrrfEntity, ClimateEntity, RestoreEntity):
    """An AC whose remote sends the whole state; every change sends one frame."""

    _attr_name = None
    _attr_temperature_unit = UnitOfTemperature.FAHRENHEIT
    _attr_target_temperature_step = 1
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, device: FullStateDevice) -> None:
        """Start in the state the add flow's test frame set."""
        super().__init__(device, "climate")
        self.device: FullStateDevice = device
        spec = device.model.spec
        assert isinstance(spec, FullStateClimate)
        self._spec = spec
        self._attr_hvac_modes = [HVACMode.OFF, *map(HVACMode, spec.hvac_modes)]
        self._attr_fan_modes = list(spec.fan_modes)
        self._attr_min_temp = spec.min_temp_f
        self._attr_max_temp = spec.max_temp_f
        self._attr_supported_features = (
            ClimateEntityFeature.TARGET_TEMPERATURE
            | ClimateEntityFeature.FAN_MODE
            | ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
        )
        self._last_on_mode = HVACMode(spec.hvac_modes[0])
        self._attr_hvac_mode = (
            self._last_on_mode if device.initial_power else HVACMode.OFF
        )
        self._attr_target_temperature = 72
        self._attr_fan_mode = spec.fan_modes[0]

    @override
    async def async_added_to_hass(self) -> None:
        """Restore the last state sent, and follow the physical remote."""
        await super().async_added_to_hass()
        self.async_on_remove(self.device.add_command_listener(self._on_command))
        if (last := await self.async_get_last_state()) is None:
            return
        if last.state in self._attr_hvac_modes:
            self._attr_hvac_mode = HVACMode(last.state)
        attrs = last.attributes
        if (temp := attrs.get(ATTR_TEMPERATURE)) is not None:
            self._attr_target_temperature = int(temp)
        if attrs.get(ATTR_FAN_MODE) in self._spec.fan_modes:
            self._attr_fan_mode = attrs[ATTR_FAN_MODE]
        if attrs.get(ATTR_LAST_ON_MODE) in self._spec.hvac_modes:
            self._last_on_mode = HVACMode(attrs[ATTR_LAST_ON_MODE])

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Remember which mode turn_on goes back to."""
        return {ATTR_LAST_ON_MODE: self._last_on_mode}

    async def _async_send_state(self) -> None:
        on = self._attr_hvac_mode != HVACMode.OFF
        state = Tcl112State(
            power=on,
            mode=str(self._attr_hvac_mode if on else self._last_on_mode),
            temperature_f=int(self._attr_target_temperature or 72),
            fan=self._attr_fan_mode or "auto",
        )
        await self.device.async_send_state(state, self._context)
        self.async_write_ha_state()

    @callback
    def _on_command(self, source: str, data: dict[str, Any]) -> None:
        """Take the state the physical remote just sent."""
        if source != SOURCE_REMOTE:
            return
        self._apply_assumed_state(**data)

    @override
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Change mode, or power off."""
        if hvac_mode != HVACMode.OFF:
            self._last_on_mode = hvac_mode
        self._attr_hvac_mode = hvac_mode
        await self._async_send_state()

    @override
    async def async_turn_on(self) -> None:
        """Power on in the last mode used."""
        await self.async_set_hvac_mode(self._last_on_mode)

    @override
    async def async_turn_off(self) -> None:
        """Power off."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    @override
    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the target °F; sent at once when the AC is on."""
        if (mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            self._attr_hvac_mode = mode
            if mode != HVACMode.OFF:
                self._last_on_mode = mode
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            self._attr_target_temperature = round(temp)
        if self._attr_hvac_mode == HVACMode.OFF:
            self.async_write_ha_state()
            return
        await self._async_send_state()

    @override
    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set the fan speed."""
        self._attr_fan_mode = fan_mode
        if self._attr_hvac_mode == HVACMode.OFF:
            self.async_write_ha_state()
            return
        await self._async_send_state()

    async def async_set_assumed_state(self, **kwargs: Any) -> None:
        """Correct the remembered state without sending anything."""
        self._apply_assumed_state(**kwargs)

    @callback
    def _apply_assumed_state(self, **kwargs: Any) -> None:
        """Set the remembered state and write it."""
        if (mode := kwargs.get(ATTR_HVAC_MODE)) in self._attr_hvac_modes:
            self._attr_hvac_mode = HVACMode(mode)
            if mode != HVACMode.OFF:
                self._last_on_mode = HVACMode(mode)
        if (temp := kwargs.get(ATTR_TEMPERATURE)) is not None:
            self._attr_target_temperature = min(
                max(round(temp), self._spec.min_temp_f), self._spec.max_temp_f
            )
        if kwargs.get(ATTR_FAN_MODE) in self._spec.fan_modes:
            self._attr_fan_mode = kwargs[ATTR_FAN_MODE]
        self.async_write_ha_state()


class SteppedHeaterClimateEntity(IrrfEntity, ClimateEntity, RestoreEntity):
    """A heater driven by toggle/step keys; levels are presets."""

    _attr_name = None
    _attr_temperature_unit = UnitOfTemperature.FAHRENHEIT
    _attr_supported_features = (
        ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_translation_key = "stepped_heater"
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, device: SteppedHeaterDevice) -> None:
        """Track the shared assumed state."""
        super().__init__(device, "climate")
        self.device: SteppedHeaterDevice = device
        spec = device.spec
        self._attr_hvac_modes = [HVACMode.OFF, *map(HVACMode, spec.modes)]
        self._attr_preset_modes = list(spec.levels)

    @property
    @override
    def hvac_mode(self) -> HVACMode:
        """Off, or the assumed mode."""
        state = self.device.state
        return HVACMode(state.mode) if state.power else HVACMode.OFF

    @property
    @override
    def preset_mode(self) -> str:
        """The assumed heat level."""
        return self.device.state.level

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Keep the mode and oscillation across restarts, even while off."""
        state = self.device.state
        return {"assumed_mode": state.mode, ATTR_OSCILLATING: state.oscillate}

    @override
    async def async_added_to_hass(self) -> None:
        """Restore the assumed state and follow changes from other entities."""
        await super().async_added_to_hass()
        self.async_on_remove(self.device.add_listener(self.async_write_ha_state))
        if (last := await self.async_get_last_state()) is None:
            return
        spec = self.device.spec
        attrs = last.attributes
        changes: HeaterChanges = {
            "power": last.state not in ("off", "unavailable", "unknown")
        }
        if attrs.get("assumed_mode") in spec.modes:
            changes["mode"] = attrs["assumed_mode"]
        if attrs.get(ATTR_PRESET_MODE) in spec.levels:
            changes["level"] = attrs[ATTR_PRESET_MODE]
        if isinstance(attrs.get(ATTR_OSCILLATING), bool):
            changes["oscillate"] = attrs[ATTR_OSCILLATING]
        self.device.set_assumed(**changes)

    @override
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Press power/mode keys to reach the mode."""
        if hvac_mode == HVACMode.OFF:
            await self.device.async_go_to(self._context, power=False)
        else:
            await self.device.async_go_to(
                self._context, power=True, mode=str(hvac_mode)
            )

    @override
    async def async_turn_on(self) -> None:
        """Power on (resumes the heater's own mode and level)."""
        await self.device.async_go_to(self._context, power=True)

    @override
    async def async_turn_off(self) -> None:
        """Power off."""
        await self.device.async_go_to(self._context, power=False)

    @override
    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Step to a heat level; this switches to heat mode and powers on."""
        await self.device.async_go_to(
            self._context,
            power=True,
            mode=self.device.spec.level_modes[0],
            level=preset_mode,
        )

    async def async_set_assumed_state(self, **kwargs: Any) -> None:
        """Correct the assumed state without sending anything."""
        spec = self.device.spec
        changes: HeaterChanges = {}
        if (mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            changes["power"] = mode != HVACMode.OFF
            if mode in spec.modes:
                changes["mode"] = mode
        if kwargs.get(ATTR_PRESET_MODE) in spec.levels:
            changes["level"] = kwargs[ATTR_PRESET_MODE]
        if (osc := kwargs.get(ATTR_OSCILLATING)) is not None:
            changes["oscillate"] = osc
        self.device.set_assumed(**changes)
