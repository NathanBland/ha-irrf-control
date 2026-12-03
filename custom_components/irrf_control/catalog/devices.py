"""The device catalog. Add new models here, with fixtures in tests/fixtures."""

from __future__ import annotations

from .model import (
    DeviceModel,
    DeviceType,
    FullStateClimate,
    Profile,
    SteppedHeater,
    SymphonyKeys,
)

MODELS: tuple[DeviceModel, ...] = (
    DeviceModel(
        id="black_decker_bpact08wt",
        type=DeviceType.AIR_CONDITIONER,
        brand="Black+Decker",
        model="BPACT08WT",
        name="Portable AC 9,000 BTU",
        profile=Profile.CLIMATE_FULL_STATE,
        spec=FullStateClimate(
            protocol="tcl112_f",
            hvac_modes=("cool", "dry", "fan_only"),
            fan_modes=("auto", "low", "high"),
            min_temp_f=64,
            max_temp_f=88,
        ),
        verified="2026-12-03",
    ),
    DeviceModel(
        id="dreo_dr_hsh013",
        type=DeviceType.HEATER,
        brand="Dreo",
        model="DR-HSH013",
        name="Space heater",
        profile=Profile.STEPPED_HEATER,
        spec=SteppedHeater(
            keys=SymphonyKeys(
                custom_code=0b11,
                keys={
                    "power": 0x01,
                    "temp_up": 0x02,
                    "mode": 0x04,
                    "timer": 0x08,
                    "oscillate": 0x10,
                    "temp_down": 0x12,
                    "mute": 0x20,
                },
            ),
            modes=("heat", "fan_only"),
            levels=("h1", "h2", "h3"),
            button_keys=("timer", "mute"),
        ),
        verified="2026-12-03",
    ),
)
