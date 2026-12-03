# IR + RF Control for Home Assistant

A Home Assistant custom integration that adds IR and RF devices by **type, brand and model**, the way the BroadLink app does. Each device comes with its commands and keeps its last-known state.

It sends through Home Assistant's `infrared` and `radio_frequency` transmitter entities, so any supported IR/RF transmitter can be used (developed on a Broadlink RM4 Pro).

> **Status:** early development. There are no releases yet.
>
> **Quality scale:** designed to meet the **Platinum** rules (self-assessed) once the brand images are added; until then it meets Bronze through Gold minus `brands`. See [quality_scale.yaml](custom_components/irrf_control/quality_scale.yaml). Home Assistant doesn't grade custom integrations, so this is our own assessment, checked in CI where it can be.

## What you can do with it

- Turn a window or portable AC on and off, set its mode, fan speed and target temperature in °F from dashboards, voice assistants or automations.
- Run a space heater from a schedule or a presence automation: pick a heat level, oscillate, or start the 1-hour timer.
- Control devices that only have an IR remote, without learning or storing codes yourself.

## Supported devices

| Type | Brand | Model | Protocol | Verified on hardware |
|---|---|---|---|---|
| Air conditioner | Black+Decker | BPACT08WT | TCL112 with a °F byte | frames match the remote; on-device test pending |
| Heater | Dreo | DR-HSH013 | Symphony | every key, 2026-12-03 |

Any device whose remote uses the same codes may work; pick the model and use the test step. Devices that aren't listed can't be added yet. RF (433/315 MHz) devices aren't supported yet.

**Transmitters:** any integration that provides an `infrared` entity, for example Broadlink (RM4 Pro, RM4 mini) or ESPHome IR blasters. Home Assistant 2026.10 or newer.

## Installation

Prerequisites: Home Assistant 2026.10 or newer, [HACS](https://hacs.xyz), and an IR transmitter already set up in Home Assistant (for example the Broadlink integration).

1. In HACS, open the menu → **Custom repositories**, add `https://github.com/NathanBland/ha-irrf-control` as an **Integration**.
2. Install **IR + RF Control** and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → IR + RF Control**.
4. Pick the IR transmitter.
5. On the new entry, choose **Add device**, then follow the steps below.

### Setup fields

| Step | Field | Meaning |
|---|---|---|
| Transmitter | IR transmitter | The `infrared` entity codes are sent through. One entry per transmitter. |
| Add device | Device type | Air conditioner or Heater. |
| Add device | Brand, Model | The model number is on a label on the device. |
| Add device | Test | A test code is sent: the power key for heaters, or cool at 72 °F for ACs. Answer whether the device turned on or off, or send it again. This also sets the starting state. |
| Add device | Name | The device name in Home Assistant. |

To move all devices to another transmitter, open the entry's menu and choose **Reconfigure**. There are no other options.

## Entities

**Air conditioner** (`climate`): off, cool, dry and fan only; fan auto, low and high; target 64–88 °F in 1 °F steps. Every change sends the whole state in one frame. Changes made while the AC is off are remembered and sent when it's turned on.

**Heater** (`climate`): off, heat and fan only, with presets H1–H3 for the heat level. Choosing a preset turns the heater on in heat mode. Also:
- `switch` Oscillate
- `button` Timer (the first press sets 1 hour on the DR-HSH013) and Mute
- `button` Power, Mode, Temp up, Temp down and Oscillate keys, disabled by default, for sending a single raw key.

## Actions

### `irrf_control.set_assumed_state`

Tells Home Assistant what state a device is really in, **without sending anything**. Use it after someone used the physical remote.

| Field | Applies to | Example |
|---|---|---|
| `hvac_mode` | both | `heat`, `off` |
| `preset_mode` | heater | `h2` (shown as H2) |
| `fan_mode` | AC | `low` |
| `temperature` | AC | `72` |
| `oscillating` | heater | `true` |

## How state is updated

IR is one-way: the devices can't report anything back, and nothing is polled. Each entity shows the **assumed** state: the last state Home Assistant sent, restored after a restart. For the heater, Home Assistant works out which keys to press (for example mode once, then temp down once) from the assumed state. Entities are unavailable only while the transmitter entity is unavailable.

## Examples

Heat the office at H2 on weekday mornings:

```yaml
automation:
  - alias: Office heater on
    triggers:
      - trigger: time
        at: "07:30:00"
    conditions:
      - condition: time
        weekday: [mon, tue, wed, thu, fri]
    actions:
      - action: climate.set_preset_mode
        target:
          entity_id: climate.office_heater
        data:
          preset_mode: h2
```

Cool to 74 °F when it's hot inside:

```yaml
automation:
  - alias: Office AC on
    triggers:
      - trigger: numeric_state
        entity_id: sensor.office_temperature
        above: 78
    actions:
      - action: climate.set_temperature
        target:
          entity_id: climate.office_ac
        data:
          hvac_mode: cool
          temperature: 74
```

## Known limitations

- **State can drift.** If someone uses the physical remote, Home Assistant doesn't know. Fix it with `irrf_control.set_assumed_state`.
- The heater's power key is a toggle, so a wrong assumed state turns it off instead of on. Check it once after adding.
- The transmitter must have line of sight to the device (about 1 ft worked best in testing for the heater).
- No learning of new codes and no RF devices yet.
- No triggers or conditions are provided.

## Troubleshooting

| Problem | Fix |
|---|---|
| "No IR transmitters found" when adding | Set up the transmitter's integration first and check it has an `infrared` entity. |
| The device doesn't respond to the test | Point the transmitter at the device, move it closer, and send the test again. Check the model number. |
| The heater turns off when you turn it on | The assumed state was wrong. Use `set_assumed_state` to correct it. |
| A repair says the transmitter is missing | The transmitter entity was removed or renamed. Choose **Reconfigure** on the entry. |
| A repair says a model is unknown | Update the integration, or delete that device and add it again. |
| Entities are unavailable | The transmitter entity is unavailable; check its integration. |

Download diagnostics from the entry's menu when reporting a problem.

## Removal

1. To remove one device: open the entry, find the device under it and delete it.
2. To remove everything: **Settings → Devices & services → IR + RF Control → ⋮ → Delete**.
3. Optionally uninstall it in HACS and restart Home Assistant.

## Development

```bash
uv venv && uv pip install -r requirements_test.txt
.venv/bin/python -m pytest --cov
.venv/bin/mypy custom_components/irrf_control
```

CI runs hassfest, the HACS check, ruff, mypy `--strict`, pytest, and a per-module coverage gate (95%, config flow 100%).
