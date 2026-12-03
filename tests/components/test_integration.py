"""Integration tests: config flow, subentry flow and entities."""

from __future__ import annotations

import pytest
from homeassistant.components.climate import (
    ATTR_FAN_MODE,
    ATTR_HVAC_MODE,
    ATTR_PRESET_MODE,
    HVACMode,
)
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import ATTR_ENTITY_ID, ATTR_TEMPERATURE, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    mock_restore_cache,
)

from custom_components.irrf_control import catalog
from custom_components.irrf_control.catalog.encoders import (
    Tcl112State,
    tcl112_frame,
    tcl112_frame_timings,
)
from custom_components.irrf_control.const import CONF_EMITTER, DOMAIN

from .conftest import EMITTER, FakeEmitter

AC = "climate.office_ac"
HEATER = "climate.office_heater"
OSC = "switch.office_heater_oscillate"
HEATER_KEYS = catalog.get_model("dreo_dr_hsh013").spec.keys


def _ac(temp_f: int, mode: str = "cool", fan: str = "auto", power: bool = True):
    return tcl112_frame_timings(
        tcl112_frame(Tcl112State(power=power, mode=mode, temperature_f=temp_f, fan=fan))
    )


async def test_no_emitters(hass: HomeAssistant) -> None:
    """The flow stops when there is nothing to send through."""
    assert await async_setup_component(hass, "infrared", {})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_infrared_emitters"


async def test_user_flow(hass: HomeAssistant, emitter: FakeEmitter) -> None:
    """Pick the emitter; a second entry for it is refused."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMITTER: EMITTER}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_EMITTER: EMITTER}

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMITTER: EMITTER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_add_heater_subentry(hass: HomeAssistant, emitter: FakeEmitter) -> None:
    """Type, brand, model, test (sends power), name; then entities appear."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_EMITTER: EMITTER})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    flow = hass.config_entries.subentries
    result = await flow.async_init(
        (entry.entry_id, "device"), context={"source": SOURCE_USER}
    )
    assert result["step_id"] == "user"
    result = await flow.async_configure(result["flow_id"], {"type": "heater"})
    assert result["step_id"] == "brand"
    result = await flow.async_configure(result["flow_id"], {"brand": "Dreo"})
    assert result["step_id"] == "model"
    result = await flow.async_configure(
        result["flow_id"], {"model_id": "dreo_dr_hsh013"}
    )
    assert result["type"] is FlowResultType.MENU
    assert emitter.sent == [HEATER_KEYS.timings("power")]

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "test"})
    assert result["type"] is FlowResultType.MENU
    assert len(emitter.sent) == 2

    result = await flow.async_configure(
        result["flow_id"], {"next_step_id": "responded_on"}
    )
    assert result["step_id"] == "name"
    result = await flow.async_configure(result["flow_id"], {"name": "Office heater"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    state = hass.states.get(HEATER)
    assert state is not None
    assert state.state == HVACMode.HEAT
    assert state.attributes["assumed_state"] is True


async def test_add_ac_subentry_sends_72f(
    hass: HomeAssistant, emitter: FakeEmitter
) -> None:
    """The AC test code is cool at 72 °F."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_EMITTER: EMITTER})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    flow = hass.config_entries.subentries
    result = await flow.async_init(
        (entry.entry_id, "device"), context={"source": SOURCE_USER}
    )
    result = await flow.async_configure(result["flow_id"], {"type": "air_conditioner"})
    result = await flow.async_configure(result["flow_id"], {"brand": "Black+Decker"})
    result = await flow.async_configure(
        result["flow_id"], {"model_id": "black_decker_bpact08wt"}
    )
    assert result["menu_options"] == ["responded_on", "test"]
    assert emitter.sent == [_ac(72)]


async def test_ac_climate(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """Every change sends the full state in °F."""
    state = hass.states.get(AC)
    assert state.state == HVACMode.COOL
    assert state.attributes[ATTR_TEMPERATURE] == 72
    assert state.attributes["min_temp"] == 64
    assert state.attributes["max_temp"] == 88

    await hass.services.async_call(
        "climate",
        "set_temperature",
        {ATTR_ENTITY_ID: AC, ATTR_TEMPERATURE: 70},
        blocking=True,
    )
    assert emitter.sent[-1] == _ac(70)

    await hass.services.async_call(
        "climate",
        "set_fan_mode",
        {ATTR_ENTITY_ID: AC, ATTR_FAN_MODE: "high"},
        blocking=True,
    )
    assert emitter.sent[-1] == _ac(70, fan="high")

    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {ATTR_ENTITY_ID: AC, ATTR_HVAC_MODE: "dry"},
        blocking=True,
    )
    assert emitter.sent[-1] == _ac(70, mode="dry", fan="high")

    await hass.services.async_call(
        "climate", "turn_off", {ATTR_ENTITY_ID: AC}, blocking=True
    )
    assert emitter.sent[-1] == _ac(70, mode="dry", fan="high", power=False)
    assert hass.states.get(AC).state == HVACMode.OFF

    sent = len(emitter.sent)
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {ATTR_ENTITY_ID: AC, ATTR_TEMPERATURE: 75},
        blocking=True,
    )
    assert len(emitter.sent) == sent  # off: remembered, not sent

    await hass.services.async_call(
        "climate", "turn_on", {ATTR_ENTITY_ID: AC}, blocking=True
    )
    assert emitter.sent[-1] == _ac(75, mode="dry", fan="high")


async def test_heater_climate(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """Key presses are planned from the assumed state."""
    assert hass.states.get(HEATER).state == HVACMode.OFF

    await hass.services.async_call(
        "climate",
        "set_preset_mode",
        {ATTR_ENTITY_ID: HEATER, ATTR_PRESET_MODE: "H3"},
        blocking=True,
    )
    t = HEATER_KEYS.timings
    assert emitter.sent == [t("power"), t("temp_down")]
    state = hass.states.get(HEATER)
    assert state.state == HVACMode.HEAT
    assert state.attributes[ATTR_PRESET_MODE] == "H3"

    emitter.sent.clear()
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {ATTR_ENTITY_ID: HEATER, ATTR_HVAC_MODE: "fan_only"},
        blocking=True,
    )
    assert emitter.sent == [t("mode")]

    emitter.sent.clear()
    await hass.services.async_call(
        "switch", "turn_on", {ATTR_ENTITY_ID: OSC}, blocking=True
    )
    assert emitter.sent == [t("oscillate")]
    assert hass.states.get(OSC).state == "on"
    assert hass.states.get(HEATER).attributes["oscillating"] is True

    emitter.sent.clear()
    await hass.services.async_call(
        "climate", "turn_off", {ATTR_ENTITY_ID: HEATER}, blocking=True
    )
    assert emitter.sent == [t("power")]

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "switch", "turn_off", {ATTR_ENTITY_ID: OSC}, blocking=True
        )


async def test_heater_buttons(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """Timer and mute are enabled buttons; pressing power updates the state."""
    assert hass.states.get("button.office_heater_timer") is not None
    assert hass.states.get("button.office_heater_mute") is not None
    assert hass.states.get("button.office_heater_power_key") is None  # disabled

    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: "button.office_heater_timer"}, blocking=True
    )
    assert emitter.sent == [HEATER_KEYS.timings("timer")]


async def test_set_assumed_state(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """Correcting the state sends nothing."""
    await hass.services.async_call(
        DOMAIN,
        "set_assumed_state",
        {ATTR_ENTITY_ID: HEATER, ATTR_HVAC_MODE: "heat", ATTR_PRESET_MODE: "H2"},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN,
        "set_assumed_state",
        {ATTR_ENTITY_ID: AC, ATTR_HVAC_MODE: "off", ATTR_TEMPERATURE: 68},
        blocking=True,
    )
    assert emitter.sent == []
    assert hass.states.get(HEATER).attributes[ATTR_PRESET_MODE] == "H2"
    assert hass.states.get(HEATER).state == HVACMode.HEAT
    assert hass.states.get(AC).state == HVACMode.OFF
    assert hass.states.get(AC).attributes[ATTR_TEMPERATURE] == 68


async def test_restore(hass: HomeAssistant, emitter: FakeEmitter) -> None:
    """Assumed state survives a restart."""
    mock_restore_cache(
        hass,
        [
            State(
                AC,
                "fan_only",
                {
                    ATTR_TEMPERATURE: 66,
                    ATTR_FAN_MODE: "low",
                    "last_on_mode": "fan_only",
                },
            ),
            State(
                HEATER,
                "heat",
                {ATTR_PRESET_MODE: "H2", "assumed_mode": "heat", "oscillating": True},
            ),
        ],
    )
    from .conftest import device_subentry

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_EMITTER: EMITTER},
        subentries_data=[
            device_subentry("black_decker_bpact08wt", "Office AC"),
            device_subentry("dreo_dr_hsh013", "Office heater"),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    ac = hass.states.get(AC)
    assert ac.state == "fan_only"
    assert ac.attributes[ATTR_TEMPERATURE] == 66
    assert ac.attributes[ATTR_FAN_MODE] == "low"
    heater = hass.states.get(HEATER)
    assert heater.state == "heat"
    assert heater.attributes[ATTR_PRESET_MODE] == "H2"
    assert hass.states.get(OSC).state == "on"


async def test_unavailable_with_emitter(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """Entities follow the emitter's availability."""
    emitter._attr_available = False
    emitter.async_write_ha_state()
    await hass.async_block_till_done()
    assert hass.states.get(AC).state == STATE_UNAVAILABLE
