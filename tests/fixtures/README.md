# Test fixtures

Raw IR codes learned from real remotes with a Broadlink RM4 Pro (`check_data()` packets, base64).
Each line is `{"n", "t", "b64"}`.

## black_decker_bpact08wt_learned.jsonl

The Black+Decker BPACT08WT portable AC remote (remote set to °F), learned 2026-12-03.

The protocol is TCL112: 14 bytes, LSB-first, with an additive checksum in the last byte.

| Byte | Meaning |
|---|---|
| 0–4 | `23 cb 26 01 00` signature |
| 5 | `0x24` power on, `0x20` power off |
| 6 | mode: `03` cool, `02` dry, `07` fan |
| 7 | 31 − °C, where °C = round((°F − 32) / 1.8) |
| 8 | fan speed |
| 12 | °F mode: `0xC0 \| (°F − 64)`; `0x00` in °C mode |
| 13 | sum(bytes 0–12) & 0xFF |

The AC confirmed this on 2026-12-03: a built frame with byte 12 `c6` and byte 7 `0a` showed **70 °F, cool**.

Frames #8–10, #16, #21 and #23 are partial or noisy captures. Keep them, so the decoder's handling of bad input gets tested.

## dreo_dr_hsh013_power_learned.jsonl

Six presses of the **power** button on the Dreo DR-HSH013 heater's remote (a "dumb" IR remote with no screen), learned 2026-12-03 with the remote 2–4 inches from the RM4 Pro. Each press holds 8–10 copies of the same frame.

The protocol is Symphony (SM5021 / XIN HUI family), as encoded by `infrared_protocols.SymphonyCommand`:

- 12 bits, MSB-first, no leader.
- Bit 1 = ~1265 µs mark / ~420 µs space; bit 0 = ~420 / ~1265.
- Frame = start `110`, custom code `11`, then a 7-bit control word.
- The frame is repeated; the heater needs no start frames (`start_frames=False`, 9 frames works).

Each control word was sent from the RM4 Pro, and its effect on the heater was confirmed on 2026-12-03:

| Button | Control word | Effect seen |
|---|---|---|
| Power | `0x01` | toggles on/off |
| Temp + | `0x02` | heat level up, H3 wraps to H1 (ignored in fan mode) |
| Mode | `0x04` | cycles heat / fan only |
| Timer | `0x08` | steps the timer (first press: 1 hour) |
| Oscillate | `0x10` | toggles oscillation |
| Temp − | `0x12` | heat level down, H1 wraps to H3 |
| Mute | `0x20` | toggles the beep |

Every button is a toggle or a step, so the heater's state can only be assumed, never read back.
