# Architecture (draft)

Status: draft for review, 2026-12-03. Nothing in here is built yet.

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
  __init__.py          entry setup, forwards platforms
  manifest.json        dependencies: infrared; after_dependencies: radio_frequency
  config_flow.py       emitter entry + "Add device" subentry flow
  climate.py fan.py switch.py button.py select.py
  entity.py            base: InfraredEmitterConsumerEntity + RestoreEntity
  catalog/             pure Python, no homeassistant imports
    __init__.py        load + query (types, brands, models)
    model.py           dataclasses: DeviceModel, KeySet, ClimateProfile
    codecs.py          Broadlink base64 / Pronto / raw timings <-> timings
    protocols/         small encoders that infrared-protocols lacks or gets wrong
      tcl112_f.py      TCL112 with the °F byte
    devices/           one data file per brand
      black_decker.yaml
      dreo.yaml
tests/
  catalog/             pure-Python tests (no HA)
  components/          pytest-homeassistant-custom-component tests
  fixtures/            learned codes from real remotes
```

The `catalog/` package has no Home Assistant imports. That way it can be tested, and later split into its own PyPI package if it grows. The HA marketplace prefers protocol code in a library, so that split is the long-term direction.

## Config model

The user asked to add devices *under* the paired remote. Config subentries are the HA-native way to model that.

| HA concept | Means | Holds |
|---|---|---|
| Config entry | one emitter | the selected `infrared` entity, plus an optional `radio_frequency` entity |
| Config subentry | one device behind that emitter | type, brand, model id, name, °F/°C preference, and the device's area |

- **Entry flow:** built on `InfraredConsumerConfigFlow`. It lists only emitters, and aborts if there are none or the emitter is already used.
- **"Add device" subentry flow:**
  1. Pick the **type**: Air conditioner, Heater, Fan, TV, and so on. Only types with catalog entries are shown.
  2. Pick the **brand**.
  3. Pick the **model**. The list shows model numbers and names, for example `BPACT08WT — Portable AC 9,000 BTU`.
  4. **Test step** (the BroadLink app has the same "does it respond?" step). It sends a harmless key: power for buttons-only devices, or a full state for ACs. Then it asks **Did the device respond?** with the answers *Yes* or *Try next code set*. A model with several possible code sets steps through them.
  5. **Name and area**, then create the subentry.
- **Reconfigure** changes the emitter. A subentry **options** step changes the units and the assumed-state reset behavior.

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

## Catalog format (per brand YAML)

```yaml
brand: Dreo
models:
  - id: dreo_dr_hsh013
    type: heater
    model: DR-HSH013
    name: Space heater
    profile: stepped_heater
    protocol: {name: symphony, custom_code: 3, repeat_count: 8, start_frames: false}
    keys: {power: 0x01, temp_up: 0x02, mode: 0x04, timer: 0x08, oscillate: 0x10, temp_down: 0x12, mute: 0x20}
    cycles: {mode: [heat, fan_only], level: [H1, H2, H3]}
    verified: 2026-12-03   # every key confirmed on hardware
```

- Every catalog entry must carry `verified` (the date it was confirmed on a real device) or `source` (where the code came from).
- Model lookups are case-insensitive, and include aliases (for example, the remote's model number).

## Learning codes (later, not v0.1)

- HA's `infrared` domain has **receiver** entities, so where an emitter also exposes a receiver, a "Learn a device" subentry flow can capture keys and decode them. The decode would use `infrared_protocols` decoders first and fall back to raw.
- Broadlink's HA integration doesn't expose a receiver today. Until it does, learned codes are added to the catalog by PR, with fixtures.

## Testing

- **Catalog tests (no HA):**
  - The encoder output must decode back to the learned fixtures. TCL112 frames are compared byte for byte; Symphony frames are compared by bit string.
  - Each YAML entry must pass schema validation.
- **HA tests** (`pytest-homeassistant-custom-component`):
  - the config flow and subentry flow;
  - state restore;
  - the key plan for the stepped heater;
  - that sends reach a fake `InfraredEmitterEntity`.
- **Hardware checks** on your RM4 Pro, with you confirming each effect, as we did today.

## Release and marketplace notes

- `manifest.json`:
  - `dependencies: ["infrared"]`
  - `after_dependencies: ["radio_frequency"]`
  - no extra requirements, because `infrared-protocols` comes with core;
  - `iot_class: assumed_state`
  - `integration_type: hub`
- CI: hassfest, HACS action, pytest and ruff.
- Minimum HA version: the one that ships the `infrared` consumer helpers (verify before release; tested on 2026.11.3).
- US English and °F in the docs, defaults and examples.

## Questions for you

1. **Heater as `climate`?** Do you want the Dreo heater as a `climate` entity with presets H1–H3, or would you rather have a `select` for the level and a `switch` for power?
2. **Assumed state:** should it be shown as assumed (HA then shows separate on/off buttons instead of a toggle), or should it behave like a normal toggle?
3. **Upstream fix:** should I plan a PR to `infrared-protocols` for the TCL112 °F byte? Opening it would need your approval at the time.
