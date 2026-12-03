"""Setup errors, repairs, reconfigure, unload, diagnostics and key presses."""

from __future__ import annotations

import logging
from unittest.mock import patch

import pytest
from homeassistant.components.climate.const import (
    ATTR_HVAC_MODE,
    ATTR_PRESET_MODE,
    HVACMode,
)
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.irrf_control import catalog
from custom_components.irrf_control.catalog.codecs import (
    broadlink_to_timings,
    timings_to_broadlink,
)
from custom_components.irrf_control.catalog.encoders import (
    Tcl112State,
    symphony_timings,
    tcl112_frame,
    tcl112_parse,
)
from custom_components.irrf_control.const import CONF_EMITTER, DOMAIN
from custom_components.irrf_control.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import EMITTER, FakeEmitter, device_subentry

AC = "climate.office_ac"
HEATER = "climate.office_heater"
KEYS = catalog.get_model("dreo_dr_hsh013").spec.keys


async def test_missing_emitter_raises_repair(hass: HomeAssistant) -> None:
    """A transmitter that doesn't exist retries setup and raises a repair."""
    assert await async_setup_component(hass, "infrared", {})
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_EMITTER: "infrared.gone"})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    issue_id = f"emitter_missing_{entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None

    await hass.config_entries.async_remove(entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_unknown_model_skipped_with_repair(
    hass: HomeAssistant, emitter: FakeEmitter
) -> None:
    """A subentry whose model left the catalog is skipped, with a repair."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_EMITTER: EMITTER},
        subentries_data=[device_subentry("no_such_model", "Old thing")],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data == {}
    (subentry_id,) = entry.subentries
    issue_id = f"unknown_model_{subentry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is not None
    await hass.config_entries.async_remove(entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


async def test_unload_and_reload(hass: HomeAssistant, setup_entry) -> None:
    """The entry unloads cleanly."""
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert setup_entry.state is ConfigEntryState.NOT_LOADED
    assert await hass.config_entries.async_setup(setup_entry.entry_id)
    assert hass.states.get(AC) is not None


async def test_remove_stale_device(hass: HomeAssistant, setup_entry) -> None:
    """Only devices without a working subentry can be removed by hand."""
    assert await async_setup_component(hass, "config", {})
    reg = dr.async_get(hass)
    live = next(iter(dr.async_entries_for_config_entry(reg, setup_entry.entry_id)))
    stale = reg.async_get_or_create(
        config_entry_id=setup_entry.entry_id, identifiers={(DOMAIN, "gone")}
    )
    from custom_components.irrf_control import async_remove_config_entry_device

    assert not await async_remove_config_entry_device(hass, setup_entry, live)
    assert await async_remove_config_entry_device(hass, setup_entry, stale)


async def test_reconfigure(hass: HomeAssistant, emitter: FakeEmitter) -> None:
    """Pick the transmitter again."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_EMITTER: EMITTER})
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMITTER: EMITTER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.title == "Test IR emitter"


async def test_reconfigure_without_emitters(hass: HomeAssistant) -> None:
    """Reconfigure stops when there is nothing to pick."""
    assert await async_setup_component(hass, "infrared", {})
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_EMITTER: EMITTER})
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_infrared_emitters"


async def test_emitter_name_fallbacks(
    hass: HomeAssistant, emitter: FakeEmitter
) -> None:
    """The title falls back to the state name, then the entity id."""
    from custom_components.irrf_control.config_flow import IrrfConfigFlow

    flow = IrrfConfigFlow()
    flow.hass = hass
    er.async_get(hass).async_remove(EMITTER)
    hass.states.async_set(EMITTER, "unknown", {"friendly_name": "Test IR emitter"})
    assert flow._emitter_name(EMITTER) == "Test IR emitter"
    assert flow._emitter_name("infrared.nothing") == "infrared.nothing"


async def test_subentry_send_failed(hass: HomeAssistant, emitter: FakeEmitter) -> None:
    """The add flow stops when the test code can't be sent."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_EMITTER: EMITTER})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    flow = hass.config_entries.subentries
    result = await flow.async_init(
        (entry.entry_id, "device"), context={"source": SOURCE_USER}
    )
    result = await flow.async_configure(result["flow_id"], {"type": "heater"})
    result = await flow.async_configure(result["flow_id"], {"brand": "Dreo"})
    with patch.object(
        FakeEmitter, "async_send_command", side_effect=HomeAssistantError("down")
    ):
        result = await flow.async_configure(
            result["flow_id"], {"model_id": "dreo_dr_hsh013"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "send_failed"


async def test_subentry_responded_off(
    hass: HomeAssistant, emitter: FakeEmitter
) -> None:
    """A heater that turned off is added as off."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_EMITTER: EMITTER})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    flow = hass.config_entries.subentries
    result = await flow.async_init(
        (entry.entry_id, "device"), context={"source": SOURCE_USER}
    )
    result = await flow.async_configure(result["flow_id"], {"type": "heater"})
    result = await flow.async_configure(result["flow_id"], {"brand": "Dreo"})
    result = await flow.async_configure(
        result["flow_id"], {"model_id": "dreo_dr_hsh013"}
    )
    result = await flow.async_configure(
        result["flow_id"], {"next_step_id": "responded_off"}
    )
    result = await flow.async_configure(result["flow_id"], {"name": "Office heater"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert hass.states.get(HEATER).state == HVACMode.OFF


async def test_diagnostics(hass: HomeAssistant, setup_entry) -> None:
    """Diagnostics list the models and the assumed state."""
    data = await async_get_config_entry_diagnostics(hass, setup_entry)
    assert data["entry"]["data"] == {CONF_EMITTER: EMITTER}
    assert data["emitter_state"] is not None
    models = {d["model"]: d for d in data["devices"].values()}
    assert models["black_decker_bpact08wt"]["assumed_state"] is None
    assert models["dreo_dr_hsh013"]["assumed_state"]["power"] is False


async def test_availability_logged_once(
    hass: HomeAssistant,
    emitter: FakeEmitter,
    setup_entry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Each device logs the loss and the return of its transmitter once."""
    caplog.set_level(logging.INFO, "custom_components.irrf_control")
    for available in (False, False, True):
        emitter._attr_available = available
        emitter.async_write_ha_state()
        await hass.async_block_till_done()
    lost = [r for r in caplog.records if "can't be controlled" in r.message]
    back = [r for r in caplog.records if "available again" in r.message]
    assert len(lost) == 2  # one per device
    assert len(back) == 2


async def test_device_nested_under_emitter(hass: HomeAssistant) -> None:
    """Devices link to the transmitter's device when it has one."""
    assert await async_setup_component(hass, "infrared", {})
    host = MockConfigEntry(domain="test")
    host.add_to_hass(hass)
    emitter_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=host.entry_id, identifiers={("test", "rm4")}
    )
    er.async_get(hass).async_get_or_create(
        "infrared",
        "test",
        "test_ir_emitter",
        suggested_object_id="test_ir_emitter",
        device_id=emitter_device.id,
    )
    from homeassistant.components.infrared import DATA_COMPONENT

    await hass.data[DATA_COMPONENT].async_add_entities([FakeEmitter()])
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_EMITTER: EMITTER},
        subentries_data=[device_subentry("dreo_dr_hsh013", "Office heater")],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.via_device_id == emitter_device.id


async def test_heater_key_buttons(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """Raw key buttons move the assumed state the way the heater does."""
    reg = er.async_get(hass)
    for key in ("power_key", "mode_key", "temp_up_key", "oscillate_key"):
        reg.async_update_entity(f"button.office_heater_{key}", disabled_by=None)
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()

    async def press(key: str) -> None:
        await hass.services.async_call(
            "button",
            "press",
            {ATTR_ENTITY_ID: f"button.office_heater_{key}"},
            blocking=True,
        )

    await press("mode_key")  # off: no state change
    assert hass.states.get(HEATER).state == HVACMode.OFF
    await press("power_key")
    assert hass.states.get(HEATER).state == HVACMode.HEAT
    await press("temp_up_key")
    assert hass.states.get(HEATER).attributes[ATTR_PRESET_MODE] == "h2"
    await press("oscillate_key")
    assert hass.states.get(HEATER).attributes["oscillating"] is True
    await press("mode_key")
    assert hass.states.get(HEATER).state == HVACMode.FAN_ONLY
    await press("temp_up_key")  # ignored in fan mode
    assert hass.states.get(HEATER).attributes[ATTR_PRESET_MODE] == "h2"
    await press("timer")
    assert len(emitter.sent) == 7


async def test_heater_turn_on_and_heat(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """turn_on presses power; heat from off presses power only."""
    await hass.services.async_call(
        "climate", "turn_on", {ATTR_ENTITY_ID: HEATER}, blocking=True
    )
    assert emitter.sent == [KEYS.timings("power")]
    await hass.services.async_call(
        "climate", "turn_off", {ATTR_ENTITY_ID: HEATER}, blocking=True
    )
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {ATTR_ENTITY_ID: HEATER, ATTR_HVAC_MODE: "heat"},
        blocking=True,
    )
    assert emitter.sent[-1] == KEYS.timings("power")
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {ATTR_ENTITY_ID: HEATER, ATTR_HVAC_MODE: "off"},
        blocking=True,
    )
    assert hass.states.get(HEATER).state == HVACMode.OFF


async def test_ac_set_temperature_with_mode(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """set_temperature can carry a mode, including off."""
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {ATTR_ENTITY_ID: AC, ATTR_TEMPERATURE: 74, ATTR_HVAC_MODE: "fan_only"},
        blocking=True,
    )
    assert hass.states.get(AC).state == HVACMode.FAN_ONLY
    sent = len(emitter.sent)
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {ATTR_ENTITY_ID: AC, ATTR_TEMPERATURE: 76, ATTR_HVAC_MODE: "off"},
        blocking=True,
    )
    assert hass.states.get(AC).state == HVACMode.OFF
    assert len(emitter.sent) >= sent
    await hass.services.async_call(
        "climate",
        "set_fan_mode",
        {ATTR_ENTITY_ID: AC, "fan_mode": "low"},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN,
        "set_assumed_state",
        {ATTR_ENTITY_ID: AC, "fan_mode": "high", ATTR_HVAC_MODE: "nonsense"},
        blocking=True,
    )
    state = hass.states.get(AC)
    assert state.attributes["fan_mode"] == "high"
    assert state.state == HVACMode.OFF


async def test_heater_set_assumed_partial(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """Off, unknown levels and oscillation are handled."""
    await hass.services.async_call(
        DOMAIN,
        "set_assumed_state",
        {ATTR_ENTITY_ID: HEATER, ATTR_HVAC_MODE: "off", "oscillating": True},
        blocking=True,
    )
    await hass.services.async_call(
        DOMAIN,
        "set_assumed_state",
        {ATTR_ENTITY_ID: HEATER, ATTR_PRESET_MODE: "H9"},
        blocking=True,
    )
    state = hass.states.get(HEATER)
    assert state.state == HVACMode.OFF
    assert state.attributes["oscillating"] is True
    assert state.attributes[ATTR_PRESET_MODE] == "h1"


def test_codec_and_encoder_errors() -> None:
    """Bad input is rejected."""
    with pytest.raises(ValueError):
        broadlink_to_timings(b"\x00\x00")
    with pytest.raises(ValueError):
        symphony_timings(custom_code=4, control_word=1)
    with pytest.raises(ValueError):
        symphony_timings(custom_code=3, control_word=0x80)
    frame = bytearray(tcl112_frame(Tcl112State(power=True)))
    frame[0] = 0
    frame[13] = sum(frame[:13]) & 0xFF
    with pytest.raises(ValueError):
        tcl112_parse(bytes(frame))
    with pytest.raises(ValueError):
        tcl112_parse(b"\x00")
    long = timings_to_broadlink([600, -10000])
    assert broadlink_to_timings(long)[1] < -9000
    assert len(symphony_timings(custom_code=3, control_word=1, start_frames=True))
