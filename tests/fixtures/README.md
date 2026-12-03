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
