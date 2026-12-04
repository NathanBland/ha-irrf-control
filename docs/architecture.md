# Architecture (draft)

Status: for review, 2026-12-03. v0.1 is built to this design and tested in CI; on-device tests on the RM4 Pro are next. Decisions you made: the heater is a `climate` entity, state is shown as assumed, and the TCL112 °F fix stays in this integration (no upstream PR).

## Goal

Control IR and RF devices from Home Assistant the way the BroadLink app does:

1. pick an emitter,
2. add a device by **type → brand → model**,
3. get entities that send the right codes and remember the last state sent.

Codes are sent through Home Assistant's own `infrared` and `radio_frequency` entities. So any emitter that provides one works, not just Broadlink: a Broadlink RM4 Pro, an ESPHome IR blaster, and so on.

## What this integration is not

- **It does not use the BroadLink cloud.** That library is private, authenticated and encrypted (see [broadlink-app-research.md](broadlink-app-research.md)).
- **It is not a code dump.** The catalog describes devices in terms of protocol encoders wherever possible, and uses learned code sets only where no encoder exists.

## Layout

```
custom_components/irrf_control/
  __init__.py          async_setup (registers actions), entry setup with typed runtime_data,
                       repair issues, stale-device removal
  manifest.json        dependencies: infrared; after_dependencies: radio_frequency
  quality_scale.yaml   every quality-scale rule: done / todo / exempt (with reason)
  config_flow.py       transmitter entry + reconfigure + "Add device" subentry flow
  device.py            per-device runtime: assumed state, serialized sends, availability log
                       (the coordinator's role; nothing is polled, so no DataUpdateCoordinator)
  entity.py            base entity: InfraredEmitterConsumerEntity, device info, availability
  climate.py switch.py button.py
  event.py             "Command" event entity per device: sent (by HA) / received (from the remote)
  device_trigger.py    key sent/received, command sent/received, heat level / fan mode changed
  device_condition.py  AC fan mode is; remote used within a time
  diagnostics.py       entry, models and assumed state (nothing secret is stored)
  icons.json strings.json translations/en.json
  transport.py         TimingsCommand + async send through an infrared entity
  catalog/             pure Python, no homeassistant imports, mypy --strict
    __init__.py        query: types, brands, models, get_model
    model.py           dataclasses: DeviceModel, SymphonyKeys, FullStateClimate, SteppedHeater
    devices.py         the catalog entries
    encoders.py        Symphony and TCL112-with-°F encoders (+ TCL112 parser)
    decoders.py        received timings -> Symphony control word / TCL112 state
    codecs.py          Broadlink base64 / Pronto / raw timings <-> timings
    planner.py         key-press planner for stepped devices
tests/
  catalog/             pure-Python tests (no HA)
  components/          pytest-homeassistant-custom-component tests
  fixtures/            learned codes from real remotes
script/check_coverage.py   per-module coverage gate for CI
```

### The catalog as a library

`catalog/` is the protocol layer: typed, no Home Assistant imports, and no I/O (encoding is pure computation; every send goes through HA's async `infrared` API). It stays vendored inside the integration for now, because HACS installs only `custom_components/irrf_control/`. Once the catalog is stable it can be published as its own PyPI package (`irrf-catalog`, with `py.typed`) and listed in `requirements`. Publishing would need your approval at the time.

We write our own encoders rather than importing them from `infrared-protocols`. HA 2026.10 ships infrared-protocols 10.1.0, which lacks Symphony and TCL112, and upstream TCL112 can't build the °F byte anyway. The output matches infrared-protocols 10.8.0 for every Dreo key and for TCL112 at 64–88 °F (tested).

## Config model

The user asked to add devices *under* the paired remote. Config subentries are the HA-native way to model that.

| HA concept | Means | Holds |
|---|---|---|
| Config entry | one emitter | the selected `infrared` entity, plus an optional `radio_frequency` entity |
| Config subentry | one device behind that emitter | type, brand, model id, name, °F/°C preference, and the device's area |

- **Entry flow:** our own `ConfigFlow`, because `InfraredConsumerConfigFlow` exists only in 2026.11+. It lists only emitters, and aborts if there are none or the emitter is already used.
- **"Add device" subentry flow:**
  1. Pick the **type**: Air conditioner, Heater, Fan, TV, and so on. Only types with catalog entries are shown.
  2. Pick the **brand**.
  3. Pick the **model**. The list shows model numbers and names, for example `BPACT08WT — Portable AC 9,000 BTU`.
  4. **Test step** (the BroadLink app has the same "does it respond?" step). It sends a harmless key: power for buttons-only devices, or a full state for ACs. Then it asks **Did the device respond?** with the answers *Yes* or *Try next code set*. A model with several possible code sets steps through them.
  5. **Name**, then create the subentry. The answer to the test (on or off) sets the starting assumed state.
- **Reconfigure** changes the emitter. There is no options flow in v0.1: units follow the model (°F for the B+D), and the **Set assumed state** action fixes drift.

## Device profiles

Each catalog model names a **profile**. Each profile maps to entities:

| Profile | Used for | Entities | State |
|---|---|---|---|
| `climate_full_state` | ACs whose remote sends the whole state (TCL112, Coolix, Gree, Midea, …) | `climate` (hvac modes, target temp, fan modes, swing) | optimistic, restored; every change sends one full frame |
| `stepped_heater` | toggle/step-key heaters like the Dreo | `climate` (off / heat / fan_only, presets H1–H3), `switch` oscillate, `button` timer, `button` mute | **assumed**; changes are reached by sending N key presses from the assumed state |
| `keys` | anything else (TV, fan, light) | one `button` per key, plus `fan`/`media_player` later | none |

Every profile also gets a **button per raw key**, so the user can always press the remote's keys directly. They also get a **Resync** action: "the device is now in this state", which fixes the assumed state without sending anything.

### climate_full_state, with the Black+Decker as the example

- State: `power, mode, target °F, fan, swing`, saved with `RestoreEntity` and set as `assumed_state = True`.
- Temperature unit:
  - The entity reports °F when the model supports °F frames (B+D does), so the US default follows the user's system.
  - The step is 1 °F. The range is 64–88 °F: the °F byte can't go below 64, and 88 °F is 31 °C. Confirm the AC's real limits on the hardware.
  - °C conversion happens only when building a frame: `°C = round((°F − 32) / 1.8)`.
- Encoder: `protocols/tcl112_f.py` builds the 14-byte frame with byte 12 = `0xC0 | (°F − 64)` and byte 7 = `31 − °C`. It reuses `ClimatePacket` for timings and the checksum. It covers what upstream `Tcl112Command` can't: upstream treats byte 12 as a half-degree flag. We could offer an upstream PR to `infrared-protocols` later, but only if you approve it.

### stepped_heater, with the Dreo as the example

- Keys: Symphony `custom_code=0b11`. Power `0x01`, temp+ `0x02`, mode `0x04`, timer `0x08`, oscillate `0x10`, temp− `0x12`, mute `0x20`. Each is sent as `SymphonyCommand(start_frames=False, repeat_count=8)`.
- Model data describes the cycles, so the entity can plan key presses:
  - modes `[heat, fan_only]`, cycled by mode;
  - levels `[H1, H2, H3]`, which wrap;
  - oscillate and power are toggles.
- Asking for `heat` + `H2` from an assumed `fan_only` + `H3` sends: mode ×1, then temp− ×1, with a short gap (~300 ms) between frames.
- Known limit: if someone uses the physical remote, HA's state drifts. The Resync action and an optional IR receiver (below) are the fixes.

## Codecs and transport

- Catalog entries are either:
  - **encoder references**, e.g. `{protocol: symphony, custom_code: 3, control_word: 0x01}`, or
  - **learned codes** in Broadlink base64, Pronto hex or raw µs timings.
- `codecs.py` turns every form into `list[int]` timings. A small `TimingsCommand(Command)` wraps those, so learned codes go through the same `infrared.async_send_command` path as encoder output.
- IR is sent via `InfraredEmitterConsumerEntity._send_command`, so availability follows the emitter entity automatically.
- RF devices (433/315 MHz) go through `radio_frequency.async_send_command` with `rf_protocols` commands. They are **out of scope for v0.1**: neither first device is RF. The transport layer is still shaped so RF slots in without changing the profiles.

## Catalog format

v0.1 keeps the catalog as typed Python dataclasses in `catalog/devices.py`, not YAML. That way mypy checks it and no schema loader is needed. YAML per brand can come later if the catalog grows enough that non-developers contribute to it.

```python
DeviceModel(
    id="dreo_dr_hsh013", type=DeviceType.HEATER, brand="Dreo",
    model="DR-HSH013", name="Space heater", profile=Profile.STEPPED_HEATER,
    spec=SteppedHeater(
        keys=SymphonyKeys(custom_code=0b11, keys={"power": 0x01, ...}),
        modes=("heat", "fan_only"), levels=("h1", "h2", "h3"),
        button_keys=("timer", "mute"),
    ),
    verified="2026-12-03",
)
```

- Every entry carries `verified`, the date it was confirmed on a real device.
- Aliases (for example, the remote's model number) are supported in the model data.

## Learning codes (later, not v0.1)

- HA's `infrared` domain has **receiver** entities, so where an emitter also exposes a receiver, a "Learn a device" subentry flow can capture keys and decode them. The decode would use `infrared_protocols` decoders first and fall back to raw.
- Broadlink's HA integration doesn't expose a receiver today. Until it does, learned codes are added to the catalog by PR, with fixtures.

## Testing

- **Catalog tests (no HA):**
  - The encoder output must decode back to the learned fixtures. TCL112 frames are compared byte for byte; Symphony frames are compared by bit string.
- **HA tests** (`pytest-homeassistant-custom-component`):
  - the config flow and subentry flow;
  - state restore;
  - the key plan for the stepped heater;
  - that sends reach a fake `InfraredEmitterEntity`.
- **Hardware checks** on your RM4 Pro, with you confirming each effect, as we did today.

## Quality scale

The goal is **Platinum**, as far as an IR/RF integration allows. `custom_components/irrf_control/quality_scale.yaml` lists all 54 rules. CI enforces what it can: pytest, a per-module coverage gate (95% per module and 100% for `config_flow.py`), mypy `--strict`, hassfest and the HACS check. HA grades only core integrations, so the README states our tier as self-assessed. `quality_scale` stays out of `manifest.json`.

How the rules map onto this design:

| Area | How it's met |
|---|---|
| runtime-data, common-modules | Typed `ConfigEntry[dict[str, IrrfDevice]]`. The base entity is in `entity.py`. `device.py` does the coordinator's job (nothing is polled). |
| entity-unavailable, log-when-unavailable | Entities follow the **transmitter** entity's availability. The IR device itself can't be queried, so its assumed state stays. Each device logs once when the transmitter is lost and once when it's back. |
| test-before-setup, repair-issues | A missing transmitter entity raises `ConfigEntryNotReady` and a repair. A subentry whose model left the catalog is skipped and gets a repair. |
| reconfiguration-flow, dynamic-devices, stale-devices | Reconfigure switches the transmitter. Adding or removing a subentry reloads the entry. `async_remove_config_entry_device` allows deleting leftover devices. |
| action-setup, action-exceptions | `set_assumed_state` is registered in `async_setup` and raises translated errors. |
| diagnostics, entity/exception/icon translations | `diagnostics.py`, `strings.json` / `translations/en.json`, `icons.json`. |
| docs-triggers, docs-conditions | Device triggers and conditions cover what HA's own don't (see below); the README documents both, and points to the built-in ones. |
| strict-typing, async-dependency | mypy `--strict`. The catalog does no I/O, and sends go through HA's async API. |

Exempt, with reasons (each based on that rule's Exceptions section):
- **appropriate-polling:** nothing polls.
- **reauthentication-flow:** there are no credentials.
- **inject-websession:** there is no HTTP.
- **discovery, discovery-update-info:** IR devices can't announce themselves, and HA has no discovery source for `infrared` entities. The transmitter's own integration (e.g. Broadlink via DHCP) does its discovery. I checked the `infrared` component in HA core: it has only user and reconfigure steps.
- **docs-configuration-parameters:** there is no options flow.

Still to do: **brands** (an icon and logo in `custom_components/irrf_control/brand/`). Until they're added, the HACS action skips its brands check.

## Automation triggers and conditions

Built-in triggers and conditions already cover climate HVAC mode, preset (heat level, condition only) and target temperature, the oscillate switch, button presses and the event entity's `received` trigger. We add only the gaps, as **device triggers and conditions** (`device_trigger.py`, `device_condition.py`). The newer per-integration `triggers.yaml`/`conditions.yaml` are target-based and still settling for custom integrations, so device automations are the stable route.

- Every command sent or received is fired on the bus as `irrf_control_command` (`device_id`, `source`: `home_assistant` or `remote`, plus `key` or the AC's `hvac_mode`/`fan_mode`/`temperature`). Key and command triggers are event triggers on it; heat level and fan mode triggers are state triggers on the climate attribute.
- **Optional IR receiver:** the entry can name an `infrared` receiver entity (ESPHome, MQTT, ZHA and others provide them; Broadlink doesn't). Received timings go to each device's decoder; a match updates the assumed state and fires `received`. Setup subscribes once the receiver entity exists, so load order doesn't matter. Codes heard within 2 s of a send (`ECHO_WINDOW`) are taken as our own transmitter's echo and ignored, so a toggle key isn't applied twice. Remote triggers and the "remote used" condition are offered only when a receiver is set.
- "Remote used" keeps the last-received time in memory; after a restart it's false until the remote is used again.

## Release and marketplace notes

- `manifest.json`:
  - `dependencies: ["infrared"]`
  - `after_dependencies: ["radio_frequency"]`
  - no extra requirements;
  - `iot_class: assumed_state`
  - `integration_type: hub`
- CI (`.github/workflows/ci.yml`): hassfest, HACS action, ruff, mypy `--strict`, pytest with the coverage gate.
- Minimum HA version: 2026.10 (`hacs.json`), which is what the tests run on. Your instance runs 2026.11.3.
- US English and °F in the docs, defaults and examples.
- No HACS default-repository submission until the integration is stable.
