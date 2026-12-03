# BroadLink app code library: research findings

Source: BroadLink "Universal TV Remote" Android app 1.8.41 (APKPure build), static analysis only.
Tags: **[J]** = seen in decompiled Java; **[L]** = seen in live capture (app on a phone over ADB, paired to an RM4 Pro, 2026-12-03).

## Summary

- The app does **not** ship an IR code database. Codes come from a BroadLink **cloud API** that requires a BroadLink account session and an app license id. [J]
- Downloaded code "scripts" are **AES-encrypted**, then xz/gzip compressed. The key is derived from a constant in the app plus a per-request `mkey`. [J]
- **Air conditioners** are not stored as a list of codes. The app passes the decrypted script and the wanted state (power, mode, temperature, fan speed, swing, timer) to a **proprietary native library** (`libBLIrdaConLib.so`, `irda_low_data_output`), which generates the IR frame at 38 kHz. [J]
- Other device types (TV, set-top box, fan, lamp, projector, audio, amplifier, DVD, smart TV box) are stored locally as rows of `deviceId, function, code` (`IRCodeFunctionInfo`). [J]
- `IRElectricTypes` hard-codes only some type ids: TV=1, STB=2, AC=3, lamp=6, fan=9, smart box=10, projector=11, audio=12, amplifier=14, DVD=15, plus Roku 1001/1002. [J] The full list the app shows comes from the cloud (`requestIRCodeDeviceTypes`), and it does include a **heater** type (confirmed in the app by the user).

**Conclusion:** the app's database cannot be used directly. Using it would mean:
- calling a private, authenticated API with the app's license;
- getting around its encryption;
- running a closed-source native generator for ACs.

For these reasons, this integration builds its own catalog. Its sources are:
- the open protocol encoders in `infrared-protocols`. These include many AC protocols (Gree, Midea, Coolix, Daikin and others).
- codes learned from or captured on the user's own devices, stored as Broadlink base64, Pronto hex or raw timings.

## Cloud API [J]

| Purpose | Call |
|---|---|
| Device types | `BLIRCode.requestIRCodeDeviceTypes` |
| Brands per type | `requestIRCodeDeviceBrands(type)` |
| Script URL | POST `<base>/publicircode/v3/app/geturlbybrandversion`, body `{devtypeid, brandid}`, headers `UserId`, `LoginSession`, `licenseid`, `lid` |
| Download | relative URL + `&mtag=gz&mkey=...&language&licenseid&lid&timestamp&userid&loginsession&sign` |
| AC match | `recognizeACIRCode`, `getMatchTree`, `queryACIRCodeInfomation` |

- The request `sign` is `SHA1(url_without_query + timestamp + "broadlinkappmanage@" + licenseid)`.
- The base host is set at runtime (`BLApiUrls.setUrlBase`). It is not a constant.
- Key material was deliberately not extracted.

## How the app keeps state [J]

- **ACs:** `IRAcCodeFileManager.setAcCacheStatus(deviceId, info)` writes `<app files>/<AC_STATE_PATH>/<deviceId>.json` containing `{status, mode, tem, windSpeed}`. Because IR is one-way, this is optimistic state: the last values the app sent. Each button press sends a **complete state frame** produced from the cached state plus the change.
- **Other devices:** these are stateless. Each function maps to a fixed code.

This matches the planned design: a `RestoreEntity` with optimistic state. Climate entities send a full-state frame on each change. Fans and heaters with toggle-style codes keep an assumed state.

## Live capture findings [L]

Both devices were added under the paired RM4 Pro in the app, with screenshots at each step and logcat running.

- **Type list:** it comes from the cloud. It includes TV, AC Full Display, STB, Smart TV Box, Fan, Bulb, LED strip, DVD, Audio, Amplifier, Projector, Switch, Curtain, Roller shutter, Door, **Heater**, Humidifier, AC Simple Type, Air purifier, Sweeping robot, Clothes hanger, Camera and UserDefine.
  - "AC Full Display" remotes send the whole state on every press.
  - "AC Simple Type" remotes send one key at a time.
- **Brand tabs:** Official, Unofficial (codes uploaded by users) and My.
- **Sub-device parameters are stored on the RM4**, and the app prints them to logcat as `script print`. For the Black+Decker AC these were:
  - `brand_id` 6088
  - `irserve_version` 230111001
  - a `panel_url` on `app-service-usa-…ibroadlink.com/publicircode/v3/app/getfuncfile?mtag=xz&ircodeid=…`
  - the code file is fetched from the cloud per code id. Nothing was downloaded outside the app.
- **°F is display-only.** The app's AC panel shows 64.4–87.8 °F, which is exactly 18–31 °C. The code set it picked for the Black+Decker sends °C only, so the AC showed 26 °C, not the °F the remote uses.
- **Dreo:** the app had no matching Dreo heater code set. The heater would have needed learning.

### What the real devices use

Both codes were learned directly with the `broadlink` Python library. HA's `remote.learn_command` stores codes where they can't be read back.

| Device | Protocol | Notes |
|---|---|---|
| Black+Decker BPACT08WT portable AC | TCL112 (14-byte full state, LSB-first, sum checksum) | The remote sends °F in byte 12 as `0xC0 \| (°F − 64)`, alongside °C in byte 7. `infrared_protocols.Tcl112Command` treats byte 12 as a half-degree flag, so it can't send °F. A built 70 °F cool frame worked on the AC. |
| Dreo DR-HSH013 heater | Symphony, 12-bit, custom code `0b11` | Seven keys: power `0x01`, temp+ `0x02`, mode `0x04`, timer `0x08`, oscillate `0x10`, temp− `0x12`, mute `0x20`. All of them toggle or step. `SymphonyCommand(start_frames=False)` with 9 frames works. |

Both protocols already have encoders in `infrared-protocols`, so neither device needs the BroadLink cloud. See [`tests/fixtures/README.md`](../tests/fixtures/README.md) for the byte and button tables.

### Lessons from the capture

- Hold the remote 2–4 inches from the RM4 when learning. Further away, the RM4 learned noise.
- Run only one learner at a time. Two concurrent learners split the captures between them, which shifted the button labels.
- An exact replay of a bad learn fails. Decoding the frames and building the code with the protocol encoder is more reliable than storing the learned packet.
