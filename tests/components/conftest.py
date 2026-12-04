"""Fixtures for the Home Assistant tests."""

from __future__ import annotations

from typing import override
from unittest.mock import patch

import pytest
from homeassistant.components.infrared import (
    DATA_COMPONENT,
    InfraredEmitterEntity,
    InfraredReceivedSignal,
    InfraredReceiverEntity,
)
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from infrared_protocols.commands import Command
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.irrf_control.const import (
    CONF_EMITTER,
    CONF_INITIAL_POWER,
    CONF_MODEL_ID,
    CONF_RECEIVER,
    DOMAIN,
    SUBENTRY_DEVICE,
)

EMITTER = "infrared.test_ir_emitter"
RECEIVER = "infrared.test_ir_receiver"


class FakeEmitter(InfraredEmitterEntity):
    """Records every command sent through it."""

    _attr_unique_id = "test_ir_emitter"
    _attr_name = "Test IR emitter"

    def __init__(self) -> None:
        """Start with nothing sent."""
        self.sent: list[list[int]] = []

    @override
    async def async_send_command(self, command: Command) -> None:
        """Record the timings."""
        self.sent.append(command.get_raw_timings())


class FakeReceiver(InfraredReceiverEntity):
    """Passes timings to subscribers as if they were received."""

    _attr_unique_id = "test_ir_receiver"
    _attr_name = "Test IR receiver"

    def receive(self, timings: list[int]) -> None:
        """Hand a received code to the subscribers."""
        self._handle_received_signal(InfraredReceivedSignal(timings=timings))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/irrf_control."""


@pytest.fixture(autouse=True)
def us_units(hass: HomeAssistant) -> None:
    """Show °F, like the user's instance."""
    hass.config.units = US_CUSTOMARY_SYSTEM


@pytest.fixture(autouse=True)
def no_key_gap():
    """Don't wait between key presses."""
    with patch("custom_components.irrf_control.device.KEY_GAP_SECONDS", 0):
        yield


@pytest.fixture
async def emitter(hass: HomeAssistant) -> FakeEmitter:
    """An infrared emitter entity."""
    assert await async_setup_component(hass, "infrared", {})
    entity = FakeEmitter()
    await hass.data[DATA_COMPONENT].async_add_entities([entity])
    assert entity.entity_id == EMITTER
    return entity


def device_subentry(
    model_id: str, title: str, power: bool = False
) -> ConfigSubentryData:
    """Subentry data for one added device."""
    return ConfigSubentryData(
        data={CONF_MODEL_ID: model_id, CONF_INITIAL_POWER: power},
        subentry_type=SUBENTRY_DEVICE,
        title=title,
        unique_id=None,
    )


@pytest.fixture
async def setup_entry(hass: HomeAssistant, emitter: FakeEmitter) -> MockConfigEntry:
    """An emitter entry with the AC (on) and the heater (off) added."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test IR emitter",
        data={CONF_EMITTER: EMITTER},
        subentries_data=[
            device_subentry("black_decker_bpact08wt", "Office AC", power=True),
            device_subentry("dreo_dr_hsh013", "Office heater"),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
async def receiver(hass: HomeAssistant, emitter: FakeEmitter) -> FakeReceiver:
    """An infrared receiver entity."""
    entity = FakeReceiver()
    await hass.data[DATA_COMPONENT].async_add_entities([entity])
    assert entity.entity_id == RECEIVER
    return entity


@pytest.fixture
async def receiver_entry(
    hass: HomeAssistant, emitter: FakeEmitter, receiver: FakeReceiver
) -> MockConfigEntry:
    """Like setup_entry, with the receiver set."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test IR emitter",
        data={CONF_EMITTER: EMITTER, CONF_RECEIVER: RECEIVER},
        subentries_data=[
            device_subentry("black_decker_bpact08wt", "Office AC", power=True),
            device_subentry("dreo_dr_hsh013", "Office heater"),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
