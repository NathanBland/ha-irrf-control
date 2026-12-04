"""Config flow: pick an emitter, then add devices under it by type/brand/model."""

from __future__ import annotations

from typing import Any, override

import probatio
from homeassistant.components import infrared
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from . import catalog
from .catalog import DeviceModel, Profile
from .catalog.encoders import Tcl112State, tcl112_frame, tcl112_frame_timings
from .catalog.model import SteppedHeater
from .const import (
    CONF_EMITTER,
    CONF_INITIAL_POWER,
    CONF_MODEL_ID,
    CONF_RECEIVER,
    DOMAIN,
    SUBENTRY_DEVICE,
)
from .transport import async_send_timings

CONF_TYPE = "type"
CONF_BRAND = "brand"


class IrrfConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry per infrared emitter."""

    VERSION = 1

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Devices are added as subentries of the emitter."""
        return {SUBENTRY_DEVICE: DeviceSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the infrared emitter."""
        emitters = infrared.async_get_emitters(self.hass)
        if not emitters:
            return self.async_abort(reason="no_infrared_emitters")
        if user_input is not None:
            emitter = user_input[CONF_EMITTER]
            self._async_abort_entries_match({CONF_EMITTER: emitter})
            return self.async_create_entry(
                title=self._emitter_name(emitter), data=user_input
            )
        return self.async_show_form(step_id="user", data_schema=self._schema(emitters))

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Move the devices to another emitter."""
        entry = self._get_reconfigure_entry()
        emitters = infrared.async_get_emitters(self.hass)
        if not emitters:
            return self.async_abort(reason="no_infrared_emitters")
        if user_input is not None:
            return self.async_update_reload_and_abort(
                entry,
                title=self._emitter_name(user_input[CONF_EMITTER]),
                data=user_input,
            )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                self._schema(emitters), entry.data
            ),
        )

    @callback
    def _schema(self, emitters: list[str]) -> probatio.Schema:
        """The transmitter, and a receiver when there is one to pick."""
        fields: dict[probatio.Marker, Any] = {
            probatio.Required(CONF_EMITTER): EntitySelector(
                EntitySelectorConfig(domain=infrared.DOMAIN, include_entities=emitters)
            )
        }
        if receivers := infrared.async_get_receivers(self.hass):
            fields[probatio.Optional(CONF_RECEIVER)] = EntitySelector(
                EntitySelectorConfig(domain=infrared.DOMAIN, include_entities=receivers)
            )
        return probatio.Schema(fields)

    @callback
    def _emitter_name(self, entity_id: str) -> str:
        if (reg := er.async_get(self.hass).async_get(entity_id)) is not None:
            return er.async_get_full_entity_name(self.hass, reg) or entity_id
        if (state := self.hass.states.get(entity_id)) is not None:
            return state.name
        return entity_id


def _select(
    options: list[SelectOptionDict], translation_key: str | None = None
) -> SelectSelector:
    config = SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
    if translation_key is not None:
        config["translation_key"] = translation_key
    return SelectSelector(config)


class DeviceSubentryFlow(ConfigSubentryFlow):
    """Add a device: type, brand, model, test, name."""

    def __init__(self) -> None:
        """Start empty."""
        self._type: str | None = None
        self._brand: str | None = None
        self._model: DeviceModel | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Pick the device type."""
        if user_input is not None:
            self._type = user_input[CONF_TYPE]
            return await self.async_step_brand()
        types = [SelectOptionDict(value=t, label=t) for t in catalog.types()]
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_TYPE): _select(types, "device_type")}
            ),
        )

    async def async_step_brand(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Pick the brand."""
        assert self._type is not None
        if user_input is not None:
            self._brand = user_input[CONF_BRAND]
            return await self.async_step_model()
        brands = [
            SelectOptionDict(value=b, label=b) for b in catalog.brands(self._type)
        ]
        return self.async_show_form(
            step_id="brand",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_BRAND): _select(brands)}
            ),
        )

    async def async_step_model(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Pick the model."""
        assert self._type is not None and self._brand is not None
        if user_input is not None:
            self._model = catalog.get_model(user_input[CONF_MODEL_ID])
            return await self.async_step_test()
        models = [
            SelectOptionDict(value=m.id, label=m.title)
            for m in catalog.models(self._type, self._brand)
        ]
        return self.async_show_form(
            step_id="model",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_MODEL_ID): _select(models)}
            ),
        )

    async def async_step_test(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Send a test code and ask whether the device responded."""
        model = self._model
        assert model is not None
        emitter = self._get_entry().data[CONF_EMITTER]
        try:
            await async_send_timings(self.hass, emitter, _test_timings(model))
        except HomeAssistantError:
            return self.async_abort(reason="send_failed")
        if model.profile is Profile.STEPPED_HEATER:
            options = ["responded_on", "responded_off", "test"]
        else:
            options = ["responded_on", "test"]
        return self.async_show_menu(
            step_id="test",
            menu_options=options,
            description_placeholders={"model": model.title},
        )

    async def async_step_responded_on(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The device turned on."""
        return await self.async_step_name(initial_power=True)

    async def async_step_responded_off(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """The device turned off."""
        return await self.async_step_name(initial_power=False)

    async def async_step_name(
        self,
        user_input: dict[str, Any] | None = None,
        initial_power: bool | None = None,
    ) -> SubentryFlowResult:
        """Name the device."""
        model = self._model
        assert model is not None
        if initial_power is not None:
            self._initial_power = initial_power
        if user_input is not None:
            return self.async_create_entry(
                title=user_input[CONF_NAME],
                data={
                    CONF_MODEL_ID: model.id,
                    CONF_INITIAL_POWER: self._initial_power,
                },
            )
        return self.async_show_form(
            step_id="name",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_NAME, default=f"{model.brand} {model.name}"
                    ): str
                }
            ),
        )


def _test_timings(model: DeviceModel) -> list[int]:
    """A safe, visible test: power key, or the AC on at 72 °F."""
    spec = model.spec
    if isinstance(spec, SteppedHeater):
        return spec.keys.timings("power")
    state = Tcl112State(
        power=True, mode=spec.hvac_modes[0], temperature_f=72, fan=spec.fan_modes[0]
    )
    return tcl112_frame_timings(tcl112_frame(state))
