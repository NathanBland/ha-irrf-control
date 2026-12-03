# BroadLink app code library: research findings

Source: BroadLink "Universal TV Remote" Android app 1.8.41 (APKPure build), static analysis only.
Tags: **[J]** = seen in decompiled Java; **[?]** = inferred, not yet confirmed by live capture.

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

## Open questions for live capture

- What does the app offer when adding a Dreo heater (heater type: brand list or learn-only?) and a Black+Decker AC (which AC script or protocol)?
- What is the `code` string format for non-AC functions (hex Broadlink packet vs. wave code)?
