"""Receiver, event entity, device triggers and device conditions."""

from __future__ import annotations

from datetime import timedelta

import probatio
import pytest
from homeassistant.components.climate import HVACMode
from homeassistant.components.device_automation import (
    DeviceAutomationType,
    async_get_device_automations,
)
from homeassistant.components.infrared import DATA_COMPONENT
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.irrf_control import device_condition, device_trigger
from custom_components.irrf_control.catalog import get_model
from custom_components.irrf_control.catalog.encoders import (
    Tcl112State,
    tcl112_frame,
    tcl112_frame_timings,
)
from custom_components.irrf_control.const import CONF_EMITTER, CONF_RECEIVER, DOMAIN
from custom_components.irrf_control.device import async_find_device

from .conftest import EMITTER, RECEIVER, FakeEmitter, FakeReceiver, device_subentry

AC = "climate.office_ac"
HEATER = "climate.office_heater"
HEATER_EVENT = "event.office_heater_command"
AC_EVENT = "event.office_ac_command"
KEYS = get_model("dreo_dr_hsh013").spec.keys


def _device_id(hass: HomeAssistant, entity_id: str) -> str:
    entry = er.async_get(hass).async_get(entity_id)
    assert entry is not None and entry.device_id is not None
    return entry.device_id


def _ac_frame(**kwargs) -> list[int]:
    return tcl112_frame_timings(tcl112_frame(Tcl112State(**kwargs)))


@pytest.fixture
def calls(hass: HomeAssistant) -> list[ServiceCall]:
    """Calls made by the test automations."""
    return async_mock_service(hass, "test", "automation")


async def _automation(hass: HomeAssistant, trigger: dict, condition=None) -> None:
    config = {
        "triggers": [trigger],
        "actions": {
            "action": "test.automation",
            "data": {"what": "{{ trigger.platform }}"},
        },
    }
    if condition is not None:
        config["conditions"] = [condition]
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()


# --- config flow ------------------------------------------------------------


async def test_user_flow_with_receiver(
    hass: HomeAssistant, receiver: FakeReceiver
) -> None:
    """The receiver is offered and stored when one exists."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert CONF_RECEIVER in result["data_schema"].schema
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMITTER: EMITTER, CONF_RECEIVER: RECEIVER}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_EMITTER: EMITTER, CONF_RECEIVER: RECEIVER}


async def test_reconfigure_drops_receiver(
    hass: HomeAssistant, receiver_entry: MockConfigEntry
) -> None:
    """Leaving the receiver empty removes it."""
    result = await receiver_entry.start_reconfigure_flow(hass)
    assert CONF_RECEIVER in result["data_schema"].schema
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_EMITTER: EMITTER}
    )
    assert result["reason"] == "reconfigure_successful"
    assert receiver_entry.data == {CONF_EMITTER: EMITTER}


# --- receiving and the event entity -----------------------------------------


async def test_event_entity_on_send(
    hass: HomeAssistant, emitter: FakeEmitter, setup_entry
) -> None:
    """Every key Home Assistant sends fires a sent event."""
    await hass.services.async_call(
        "climate",
        "set_preset_mode",
        {ATTR_ENTITY_ID: HEATER, "preset_mode": "h2"},
        blocking=True,
    )
    state = hass.states.get(HEATER_EVENT)
    assert state.attributes["event_type"] == "sent"
    assert state.attributes["key"] == "temp_up"  # power, then temp_up

    await hass.services.async_call(
        "climate",
        "set_fan_mode",
        {ATTR_ENTITY_ID: AC, "fan_mode": "low"},
        blocking=True,
    )
    state = hass.states.get(AC_EVENT)
    assert state.attributes["event_type"] == "sent"
    assert state.attributes["fan_mode"] == "low"
    assert state.attributes["hvac_mode"] == "cool"


async def test_remote_key_updates_heater(
    hass: HomeAssistant, receiver: FakeReceiver, receiver_entry, emitter: FakeEmitter
) -> None:
    """A key from the heater's remote changes the assumed state."""
    receiver.receive(KEYS.timings("power"))
    await hass.async_block_till_done()
    assert hass.states.get(HEATER).state == HVACMode.HEAT
    event = hass.states.get(HEATER_EVENT)
    assert event.attributes["event_type"] == "received"
    assert event.attributes["key"] == "power"

    receiver.receive([-5000, *KEYS.timings("temp_up")])  # leading gap
    await hass.async_block_till_done()
    assert hass.states.get(HEATER).attributes["preset_mode"] == "h2"
    assert emitter.sent == []


async def test_remote_frame_updates_ac(
    hass: HomeAssistant, receiver: FakeReceiver, receiver_entry
) -> None:
    """A frame from the AC's remote replaces the assumed state."""
    receiver.receive(_ac_frame(power=True, mode="dry", temperature_f=77, fan="high"))
    await hass.async_block_till_done()
    state = hass.states.get(AC)
    assert state.state == "dry"
    assert state.attributes["temperature"] == 77
    assert state.attributes["fan_mode"] == "high"
    assert state.attributes["last_on_mode"] == "dry"

    receiver.receive(_ac_frame(power=False, mode="dry", temperature_f=77, fan="high"))
    await hass.async_block_till_done()
    assert hass.states.get(AC).state == HVACMode.OFF
    assert hass.states.get(AC_EVENT).attributes["event_type"] == "received"


async def test_unknown_code_ignored(
    hass: HomeAssistant, receiver: FakeReceiver, receiver_entry
) -> None:
    """Codes from other remotes change nothing."""
    receiver.receive([9000, -4500, 560, -560] * 10)
    await hass.async_block_till_done()
    assert hass.states.get(HEATER).state == HVACMode.OFF
    assert hass.states.get(HEATER_EVENT).state == "unknown"


async def test_receiver_appears_later(
    hass: HomeAssistant, emitter: FakeEmitter
) -> None:
    """Setup waits for a receiver that loads after the entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_EMITTER: EMITTER, CONF_RECEIVER: RECEIVER},
        subentries_data=[device_subentry("dreo_dr_hsh013", "Office heater")],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    hass.states.async_set(RECEIVER, "unknown")  # not the entity yet
    await hass.async_block_till_done()
    hass.states.async_remove(RECEIVER)
    await hass.async_block_till_done()

    receiver = FakeReceiver()
    await hass.data[DATA_COMPONENT].async_add_entities([receiver])
    await hass.async_block_till_done()
    receiver.receive(KEYS.timings("power"))
    await hass.async_block_till_done()
    assert hass.states.get(HEATER).state == HVACMode.HEAT

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_unload_while_waiting(hass: HomeAssistant, emitter: FakeEmitter) -> None:
    """Unloading stops waiting for the receiver."""
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_EMITTER: EMITTER, CONF_RECEIVER: RECEIVER}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)


# --- device triggers --------------------------------------------------------


async def test_trigger_list(hass: HomeAssistant, receiver_entry) -> None:
    """Key triggers per key, remote ones with a receiver, and state changes."""
    heater = _device_id(hass, HEATER)
    triggers = await async_get_device_automations(
        hass, DeviceAutomationType.TRIGGER, [heater]
    )
    ours = {
        (t["type"], t.get("subtype")) for t in triggers[heater] if t["domain"] == DOMAIN
    }
    assert ("key_sent", "mute") in ours
    assert ("key_received", "power") in ours
    assert ("heat_level_changed", None) in ours

    ac = _device_id(hass, AC)
    triggers = await async_get_device_automations(
        hass, DeviceAutomationType.TRIGGER, [ac]
    )
    ours = {t["type"] for t in triggers[ac] if t["domain"] == DOMAIN}
    assert ours == {"command_sent", "command_received", "fan_mode_changed"}


async def test_trigger_list_without_receiver(hass: HomeAssistant, setup_entry) -> None:
    """Without a receiver, remote triggers and conditions aren't offered."""
    heater = _device_id(hass, HEATER)
    triggers = await device_trigger.async_get_triggers(hass, heater)
    assert all(t["type"] != "key_received" for t in triggers)
    assert await device_condition.async_get_conditions(hass, heater) == []
    assert await device_trigger.async_get_triggers(hass, "nope") == []
    assert await device_condition.async_get_conditions(hass, "nope") == []


async def test_trigger_capabilities(hass: HomeAssistant, setup_entry) -> None:
    """The to field lists the levels or fan modes."""
    heater = _device_id(hass, HEATER)
    ac = _device_id(hass, AC)
    base = {"platform": "device", "domain": DOMAIN}
    caps = await device_trigger.async_get_trigger_capabilities(
        hass, {**base, "device_id": heater, "type": "heat_level_changed"}
    )
    assert caps["extra_fields"]({"to": "h3"}) == {"to": "h3"}
    caps = await device_trigger.async_get_trigger_capabilities(
        hass, {**base, "device_id": ac, "type": "fan_mode_changed"}
    )
    assert caps["extra_fields"]({"to": "high"}) == {"to": "high"}
    caps = await device_trigger.async_get_trigger_capabilities(
        hass, {**base, "device_id": "nope", "type": "fan_mode_changed"}
    )
    assert caps["extra_fields"]({}) == {}
    assert (
        await device_trigger.async_get_trigger_capabilities(
            hass, {**base, "device_id": ac, "type": "command_sent"}
        )
        == {}
    )


async def test_key_sent_trigger(
    hass: HomeAssistant, setup_entry, calls: list[ServiceCall]
) -> None:
    """Fires for that key, sent by Home Assistant."""
    heater = _device_id(hass, HEATER)
    await _automation(
        hass,
        {
            "trigger": "device",
            "domain": DOMAIN,
            "device_id": heater,
            "type": "key_sent",
            "subtype": "timer",
        },
    )
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: "button.office_heater_mute"}, blocking=True
    )
    await hass.async_block_till_done()
    assert calls == []
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: "button.office_heater_timer"}, blocking=True
    )
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert calls[0].data["what"] == "device"


async def test_command_received_trigger(
    hass: HomeAssistant,
    receiver: FakeReceiver,
    receiver_entry,
    calls: list[ServiceCall],
    freezer,
) -> None:
    """Fires when the AC's own remote is used, not when HA sends."""
    await _automation(
        hass,
        {
            "trigger": "device",
            "domain": DOMAIN,
            "device_id": _device_id(hass, AC),
            "type": "command_received",
        },
    )
    await hass.services.async_call(
        "climate", "turn_off", {ATTR_ENTITY_ID: AC}, blocking=True
    )
    await hass.async_block_till_done()
    assert calls == []
    receiver.receive(_ac_frame(power=False))  # our own frame, heard back
    await hass.async_block_till_done()
    assert calls == []
    freezer.tick(timedelta(seconds=3))
    receiver.receive(_ac_frame(power=True))
    await hass.async_block_till_done()
    assert len(calls) == 1


async def test_heat_level_changed_trigger(
    hass: HomeAssistant, setup_entry, calls: list[ServiceCall]
) -> None:
    """Fires when the heat level reaches the chosen one."""
    await _automation(
        hass,
        {
            "trigger": "device",
            "domain": DOMAIN,
            "device_id": _device_id(hass, HEATER),
            "entity_id": HEATER,
            "type": "heat_level_changed",
            "to": "h3",
            "for": {"seconds": 0},
        },
    )
    for level in ("h2", "h3"):
        await hass.services.async_call(
            "climate",
            "set_preset_mode",
            {ATTR_ENTITY_ID: HEATER, "preset_mode": level},
            blocking=True,
        )
        await hass.async_block_till_done()
    assert len(calls) == 1


# --- device conditions ------------------------------------------------------


async def test_conditions(
    hass: HomeAssistant, receiver: FakeReceiver, receiver_entry, freezer
) -> None:
    """Fan mode is, and remote used recently."""
    ac = _device_id(hass, AC)
    conditions = await async_get_device_automations(
        hass, DeviceAutomationType.CONDITION, [ac]
    )
    ours = {c["type"] for c in conditions[ac] if c["domain"] == DOMAIN}
    assert ours == {"is_fan_mode", "remote_used"}

    base = {"condition": "device", "domain": DOMAIN, "device_id": ac}
    fan = device_condition.async_condition_from_config(
        hass,
        device_condition.CONDITION_SCHEMA(
            {**base, "type": "is_fan_mode", "entity_id": AC, "fan_mode": "auto"}
        ),
    )
    used = device_condition.async_condition_from_config(
        hass,
        device_condition.CONDITION_SCHEMA(
            {**base, "type": "remote_used", "within": {"minutes": 5}}
        ),
    )
    assert fan(hass, {})
    assert not used(hass, {})

    receiver.receive(_ac_frame(power=True, fan="high"))
    await hass.async_block_till_done()
    assert not fan(hass, {})
    assert used(hass, {})

    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass, dt_util.utcnow())
    assert not used(hass, {})

    hass.states.async_remove(AC)
    assert not fan(hass, {})


async def test_condition_capabilities(hass: HomeAssistant, receiver_entry) -> None:
    """Fan modes from the model; a duration for remote use."""
    ac = _device_id(hass, AC)
    base = {"condition": "device", "domain": DOMAIN, "device_id": ac}
    caps = await device_condition.async_get_condition_capabilities(
        hass, {**base, "type": "is_fan_mode"}
    )
    assert caps["extra_fields"]({"fan_mode": "low"}) == {"fan_mode": "low"}
    caps = await device_condition.async_get_condition_capabilities(
        hass, {**base, "type": "remote_used"}
    )
    assert caps["extra_fields"]({"within": {"minutes": 1}})["within"] == timedelta(
        minutes=1
    )
    caps = await device_condition.async_get_condition_capabilities(
        hass, {**base, "device_id": "nope", "type": "is_fan_mode"}
    )
    with pytest.raises(probatio.Invalid):
        caps["extra_fields"]({"fan_mode": "low"})


async def test_find_device_edge_cases(hass: HomeAssistant, setup_entry) -> None:
    """Devices of other integrations, or of unloaded entries, aren't ours."""
    other = MockConfigEntry(domain="other")
    other.add_to_hass(hass)
    reg = dr.async_get(hass)
    foreign = reg.async_get_or_create(
        config_entry_id=other.entry_id, identifiers={("other", "x")}
    )
    assert async_find_device(hass, foreign.id) is None
    borrowed = reg.async_get_or_create(
        config_entry_id=other.entry_id, identifiers={(DOMAIN, "x")}
    )
    assert async_find_device(hass, borrowed.id) is None

    heater = _device_id(hass, HEATER)
    assert async_find_device(hass, heater) is not None
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert async_find_device(hass, heater) is None


async def test_fan_mode_changed_trigger(
    hass: HomeAssistant, setup_entry, calls: list[ServiceCall]
) -> None:
    """Without a target, any fan mode change fires; no receiver, no remote trigger."""
    ac = _device_id(hass, AC)
    types = {t["type"] for t in await device_trigger.async_get_triggers(hass, ac)}
    assert types == {"command_sent", "fan_mode_changed"}
    await _automation(
        hass,
        {
            "trigger": "device",
            "domain": DOMAIN,
            "device_id": ac,
            "entity_id": AC,
            "type": "fan_mode_changed",
        },
    )
    await hass.services.async_call(
        "climate",
        "set_fan_mode",
        {ATTR_ENTITY_ID: AC, "fan_mode": "low"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert len(calls) == 1

    er.async_get(hass).async_remove(AC)
    types = {t["type"] for t in await device_trigger.async_get_triggers(hass, ac)}
    assert types == {"command_sent"}


async def test_heater_echo_ignored(
    hass: HomeAssistant, receiver: FakeReceiver, receiver_entry, freezer
) -> None:
    """The receiver hearing our own power key doesn't toggle the heater back."""
    await hass.services.async_call(
        "climate", "turn_on", {ATTR_ENTITY_ID: HEATER}, blocking=True
    )
    receiver.receive(KEYS.timings("power"))
    await hass.async_block_till_done()
    assert hass.states.get(HEATER).state == HVACMode.HEAT
    freezer.tick(timedelta(seconds=3))
    receiver.receive(KEYS.timings("power"))
    await hass.async_block_till_done()
    assert hass.states.get(HEATER).state == HVACMode.OFF
