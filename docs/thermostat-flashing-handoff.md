# Flash the Pressman thermostats to ESPHome — agent handoff

This document hands off a finished investigation. The goal is to replace the
cloud firmware on the Pressman thermostats with ESPHome, for fully local
control. No work has touched a thermostat yet. Read `docs/devices.md` (the
"Thermostats" section) for the shorter summary.

## Ownership and legal basis

The owner owns these thermostats. They run on the owner's own local network.
The owner invokes their right to repair and modify their own equipment under
EU law. Treat this as authorized work on the owner's property.

## Goal

1. Flash one test thermostat to ESPHome over WiFi.
2. Map its Tuya datapoints to a Home Assistant `climate` entity.
3. Roll the same firmware out to the remaining identical units.
4. Keep everything local and in this repo, like the `studio` device.

## What the device is (confirmed)

- Pressman thermostat, ref. **0180085003**, "Termostato digital programable
  con WiFi". [Manual](https://sistemasdetuberiapressman.com/wp-content/uploads/2024/10/0180085003-Manual-on-line-TERMOSTATO-DIGITAL-PROGRAMABLE-CWIFI-PRESSMAN.pdf).
- Mains 230 V, 3 A max load. NTC 3950 10 kΩ sensor. Humidity sensor.
- Terminal 3 ("Load") switches 230 V phase. It is a live output, not a dry
  contact. It drives hydronic underfloor heating or zone actuators.
- Several identical units are installed.

## Hardware (confirmed from photos)

The thermostat has two boards. They connect through an 8-pin header (JP1).

**Front unit** (board `2698 E66D-01S-V1.1`):

- WiFi module: **Tuya T1-3S** (blue module, printed antenna). The T1-3S uses
  a **Beken BK7238** chip. This is the only part to reflash.
- Main chip: U9, marked `0C019L2 535FZ01`, a ~64-pin QFP. This is the
  thermostat MCU (the "TuyaMCU"). It runs the setpoint, the relay and the
  schedule. The flash does not touch it.
- An empty 16-pad module footprint sits next to the T1-3S, marked `ANT`/`RF1`.
  An ESP-12F fits it. This is the desolder fallback (see Rollback).
- A coin cell (BAT1) backs up the clock.

**Base unit** (board `2581(P588) OB-Y-10A-V1.0`):

- A rectifier (DB1) and a small mains converter feed the front unit. A
  transistor (Q2) with a flyback diode (D4) drives the relay.
- There is no isolation transformer. The low-voltage side is **not isolated
  from mains**. See Safety.

**Firmware (from the Smart Life app, Device Information / Device Update):**

- Main module: **v1.0.0 (3.0.22)**.
- MCU module: v1.0.1.
- The MAC OUI is a Tuya range, so the T1-3S is the device on WiFi.
- "Auto Upgrade" is OFF. Keep it off on every unit. A firmware update could
  move a unit past the compatible range before it is flashed.

## Software support (confirmed)

- **LibreTiny** supports the BK7238 since v1.13.0 (June 2026, PR #360). Board
  id `t1-3s`, family `FAMILY_BK7238`.
- **ESPHome 2026.11.2** (the image this repo pins) knows `board: t1-3s`. A
  test config with `bk72xx` + `tuya:` compiled cleanly here: RAM 19.3 %,
  Flash 64.6 %. So the toolchain works end to end.
- **UnTuyaOS3** (github.com/tuya-cloudcutter/UnTuyaOS3, Oct 2026) flashes the
  BK7238 **over WiFi, with no soldering**. It writes an ESPHome-kickstart
  image, then the owner OTAs their own config.
  - Per its compatibility wiki, every T1 (BK7238) device runs TuyaOS 3,
    SDK 3.8+. Devices work up to SDK 3.11.24.
  - The working table lists firmware **3.0.22, SDK 3.11.11, device type
    `t1_common_user_config_ty` (TuyaMCU devices)**. This matches the target
    exactly. 3.0.22 is well below the 3.11.24 gate.

## Chosen approach: UnTuyaOS3 over WiFi

Flash the T1-3S to ESPHome-kickstart with UnTuyaOS3, then adopt it like any
ESPHome device. The owner prefers not to solder, and this route needs no
soldering and no opening of the case.

Properties of this route:

- The flash runs over WiFi while the thermostat is powered normally. There is
  no live-mains handling, because nobody opens the unit.
- If it fails, the device stays unchanged. The owner can retry or
  stop.
- The tool is Linux-only. It needs `iw`, root, and a WiFi adapter. It ships a
  Docker image (host networking, `NET_ADMIN` + `NET_RAW`, `--device
/dev/rfkill`).
- This machine has `wlan0`, currently down and unused. Use it, so the wired
  network stays up.

## Why not the alternatives

- **tuya-cloudcutter**: does not support the BK7238 / TuyaOS3. UnTuyaOS3 is its successor for this chip.
- **OpenBeken**: its BK7238 support needs serial flashing on Tuya devices (no
  OTA bootloader path yet). It also needs MQTT in HA. Rejected.
- **tuya-local (no reflash)**: keeps the units bound to the Tuya cloud account
  and needs their local keys. The owner wants no cloud binding. Use only as a
  stopgap if the flash route fails on every unit.
- **Module swap into the `ANT` footprint**: needs soldering. Last resort.

## Known BK7238 pitfalls

- LibreTiny issue **#385**: on the BK7238, enabling BLE erases the bootloader
  sector on every boot. **Do not enable any BLE in the ESPHome config.** A
  TuyaMCU thermostat does not need BLE.
- LibreTiny issue **#393**: BK7238 GPIO edge interrupts do not fire. This
  breaks `pulse_counter` / `hlw8012` / `BL0937`. It does not affect this
  device, which talks to the MCU over UART.

## Procedure

1. **Review the tool first.** Clone UnTuyaOS3. Read `UnTuyaOS3.sh`,
   `ap-ota.py` and the Docker files before you run anything. Report what the
   scripts do. It is third-party code with network-admin rights.
2. **Pick the test unit.** Use the least critical room. If the flash fails
   mid-way, that room loses its thermostat until recovery. Other rooms keep
   heating.
3. **Enter AP mode.** Put the thermostat into AP pairing mode (slow blink,
   open `SmartLife-XXXX` AP). This also unbinds it from Smart Life. Ask the
   owner for the button or menu sequence (see Open questions).
4. **Flash kickstart.** Run UnTuyaOS3 from `wlan0`, platform `T1`. It uploads
   the ESPHome-kickstart UG image and disconnects.
5. **Adopt the kickstart device.** Join it to `ElTallerIoT2.4GHz`.
6. **Install the repo config.** Create `esphome/thermostat-<room>.yaml`, add
   `api_key_thermostat_<room>` to `esphome/secrets.example.yaml`, run
   `scripts/init-secrets.sh`, then flash with `scripts/flash-esphome.sh`.
7. **Map the datapoints.** The `tuya:` component logs every datapoint (DP) at
   boot. Read the DP ids, then build a `climate: platform: tuya` entity:
   target temp, current temp, on/off, mode, eco/away. See ESPHome config
   notes.
8. **Verify heating.** Set a high target. Confirm terminal 3 switches and the
   room calls for heat. Confirm HA shows the live state.
9. **Roll out.** Repeat steps 2–8 on each remaining unit. They are identical,
   so reuse the DP map.

## Progress

- **Living room: flashed on 2026-12-05.** It runs
  `esphome/thermostat-livingroom.yaml`. Its header holds the datapoint map.
  UART1 (`TX1`/`RX1`) at 9600 baud reaches the MCU. Step 8 passed: a 30 °C
  target over the API switched the relay. Added to HA through the ESPHome
  config flow. `docs/devices.md` lists the zone of each unit.
- **Studio: flashed on 2026-12-05.** Same datapoints. It needed a breaker
  cycle after the upload, and the SNTP time fix. Relay test passed. In HA.

## Verified procedure for the remaining units

The living room flash used these commands. The scratchpad paths are gone
after a reboot, so clone UnTuyaOS3 again
(`git clone https://github.com/tuya-cloudcutter/UnTuyaOS3`, reviewed at
commit `14b56c3`).

1. Build the image: `docker build -t untuyaos3 <clone>`.
2. Download the official kickstart image into `<fw>/T1/`:
   `kickstart-bk7238-tuya-2026-10-06.ota.ug.bin` from the libretiny-eu/esphome-kickstart
   release `v26.10.06`. Its SHA-256 is
   `905ed60557238f36028028e9b6505b7d5a89e89940f60c10d408af44b10f07f5`. Do
   not use the 10-01 image bundled with UnTuyaOS3: no upstream release
   contains it.
3. Put the unit in AP mode. Check that exactly one open `*-XXXX` network is
   visible: `nmcli dev wifi list ifname wlan0 --rescan yes`. The tool joins
   the first open match.
4. Take wlan0 from NetworkManager: `nmcli dev set wlan0 managed no`.
5. Flash:

   ```bash
   docker run --rm --network host --cap-add NET_ADMIN --cap-add NET_RAW \
     --device /dev/rfkill -v <fw>:/app/custom-firmware:ro untuyaos3 \
     -i wlan0 -p T1 -f kickstart-bk7238-tuya-2026-10-06.ota.ug.bin
   ```

   With `-v`, `ap-ota.py` prints "Socket timed out" even after a complete
   upload. Trust the last `file_offset` + `data_block_len`. It must equal
   the file size (432324).
6. Return wlan0: `nmcli dev set wlan0 managed yes`. About 15 s later the
   `kickstart-bk7238-tuya` AP appears. The studio unit did not reboot by
   itself after a complete upload. If no AP appears within 2 minutes,
   switch the thermostat's breaker off for 10 s. The kickstart AP then came
   up within 10 s.
7. Join that AP with a temporary profile that never takes the default route:
   `nmcli con add type wifi ifname wlan0 con-name kickstart-tmp ssid kickstart-bk7238-tuya ipv4.never-default yes ipv4.ignore-auto-dns yes`,
   then `nmcli con up kickstart-tmp`.
8. Send the IoT WiFi credentials. The portal accepts only **GET** on
   `/wifisave` (POST returns 404): `curl -G --data-urlencode ssid=... --data-urlencode psk@- http://192.168.4.1/wifisave`.
   Then delete the profile: `nmcli con delete kickstart-tmp`.
9. Find the device: `avahi-resolve -4 -n kickstart-bk7238-tuya.local`.
10. Copy `thermostat-livingroom.yaml` to `thermostat-<room>.yaml`. Add the
    API key (step 6 of Procedure).
11. The first OTA needs plaintext. The kickstart predates encrypted OTA, so
    the client refuses to upload. Build from a temporary copy of `esphome/`
    in which `common/base.yaml` has
    `encryption: {allow_plaintext_upload: true}`. Upload with
    `run <file> --no-logs --device <ip>`, as `scripts/flash-esphome.sh`
    does. Never commit that option.
12. After that, `scripts/flash-esphome.sh thermostat-<room>` works with
    encrypted OTA.
13. Add the unit to HA. Until HA connects, the thermostat blinks its WiFi
    icon: the firmware reports "cloud connected" only while an API client
    is connected.

A unit whose MCU clock was lost (the studio, after the breaker cycle) sends
`LOCAL_TIME_QUERY` and resets the WiFi module about 10 s after each boot if
nothing answers. The configs therefore give the `tuya` component an SNTP
time source.

## ESPHome config notes

Start from `esphome/thermostat-livingroom.yaml`. Change only the three
substitutions. UART1 (`TX1`/`RX1`) at 9600 baud is confirmed, and the file
header holds the datapoint map. Check the boot log of each new unit: its
datapoint list must match the map.

- `common/base.yaml` already gives the encrypted API, key-encrypted OTA, WiFi
  and the fallback AP. Do not add BLE.
- The tuya climate has no `active_state`. That datapoint doubles as the mode
  that the component writes, and DP3 is read-only. The *Heating* binary
  sensor shows the MCU's real heating state.

## Safety

- The device runs on 230 V mains. The Load terminal carries live 230 V.
- The WiFi flash route needs no opening and no serial adapter. Keep it that
  way.
- For the desolder fallback only: isolate the circuit at the breaker before
  you open a unit. The low-voltage side is not isolated from mains. Never
  connect a USB-serial adapter while the unit is on mains. Power it from the
  adapter's 3.3 V on the bench.
- Keep the switched load within the 3 A rating.

## Rollback and recovery

- There is no WiFi backup of the Tuya firmware. After the flash, there is no
  return to Smart Life without a serial dump.
- If the flash fails mid-way, only serial recovery fixes it (soldering to the
  T1-3S pads). The UnTuyaOS3 FAQ reports this as rare.
- The thermostat logic runs on U9, a separate chip. A failed WiFi side should
  not stop the room from heating.
- `git revert` plus `scripts/flash-esphome.sh` rolls back an ESPHome config
  change once the device runs ESPHome.

## Open questions for the owner

1. How do you enter AP pairing mode (slow blink)? Give the button or menu
   sequence.
2. Which room is the test unit?
3. What does terminal 3 drive: zone actuators, the Pressman wiring centre, or
   the heat pump input?
4. Are all units identical in model and firmware?

## Repo context

- Repo: `/home/thunkar/Repos/eltaller-automation`. Public. Deploy from this
  machine with `scripts/deploy.sh`. Never commit `.secrets/`.
- ESPHome devices: one `esphome/<name>.yaml` per device, including
  `common/base.yaml`. `studio` is a working example.
- Flash over the LAN: `scripts/flash-esphome.sh <name>`.
- IoT WiFi: `ElTallerIoT2.4GHz`, same LAN as the NAS. ESP boards use 2.4 GHz.
- Pinned ESPHome image: `2026.11.2`.
