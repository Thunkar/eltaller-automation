# Devices

Status legend: ✅ in HA · 🔧 planned · ❓ need info

## Energy meter: Shelly EM ✅

Gen1 Shelly EM (`SHEM`, MAC C45BBE6B7292) at **192.168.1.4**. Channel 1 is the
house mains; channel 2 has no clamp.

- Core `shelly` integration, fully local. Config entry made 2026-12-04.
- Hardened on the device:
  - Shelly cloud disabled.
  - Web login enabled (`admin`, password in `.secrets/devices.env`).
  - CoIoT pushes to `192.168.1.181:5683` every 15 s, the firmware minimum.
  - Device name `Shelly EM`.
  - Firmware v1.14.0, the latest for Gen1.
- `packages/energy.yaml` also polls `/status` every 2 s, so the EV balancer
  reacts quickly. It exposes `sensor.grid_power`, `sensor.grid_voltage` and
  `sensor.grid_headroom`.
- 🔧 Router: give it a DHCP reservation for 192.168.1.4. The 2 s poll uses
  that IP.
- Energy dashboard: grid consumption is `sensor.shelly_em_channel_1_energy`
  (power `sensor.shelly_em_channel_1_power`). The EV is an individual device,
  `sensor.ev_charging_energy`. HA stores these settings in `.storage`, not
  git. Change them in *Settings → Dashboards → Energy*.
- Phone alert: `grid_over_limit_alert` (in `packages/energy.yaml`) notifies
  every companion-app phone when the grid stays above 5,400 W for 10 s.

## EV: Tesla, charged within the 5.4 kW limit ✅

The logic lives in `homeassistant/packages/ev_charging.yaml`. Control goes
through the core **Tesla Fleet** integration (cloud API, accepted for the car).

- Config entry made 2026-12-04. The car is "Model 3", so its entities are
  `model_3_*`.
- The car reports 16 A as its maximum charging current.

Setup (one time):

1. Register an app at https://developer.tesla.com:
   - Allowed Origin: `https://car.anothercoffeefor.me/`
   - Allowed Redirect URI: `https://my.home-assistant.io/redirect/oauth`
   - Allowed Returned URL: leave empty
   - Grant types: Authorization Code + Machine-to-Machine

   `car.anothercoffeefor.me` is GitHub Pages serving this repo's `site/`
   folder (`.github/workflows/pages.yaml`). The OVH DNS has `car` CNAME
   `thunkar.github.io.`. Avoid "tesla" in the hostname: Tesla rejects it.
2. In HA: *Settings → Devices & services → Add integration → Tesla Fleet*.
   Enter the client ID and secret, then log in with your Tesla account.
   The OAuth callback goes through my.home-assistant.io to your own HA URL,
   so HA doesn't need to be reachable from the internet.
3. HA shows the public key it generated. Commit it to
   `site/.well-known/appspecific/com.tesla.3p.public-key.pem` and push.
   Check that
   `https://car.anothercoffeefor.me/.well-known/appspecific/com.tesla.3p.public-key.pem`
   serves it, then continue in HA.
4. On your phone, open `https://tesla.com/_ak/car.anothercoffeefor.me` to add
   the key to the car.
5. Fix the placeholder entity IDs in the "Car adapter" section of
   `ev_charging.yaml`. Set `max_a` to the charger or circuit rating. Deploy.
6. Turn on `input_boolean.ev_smart_charging`.

The Fleet API bills per use (about $1 per 1,000 commands, with a monthly
free credit). The balancer only sends a command when the current it wants
changes. It raises the current at most once a minute; it lowers it
immediately.

Local fallback if the API ever goes away: an ESP32 next to the car running
[esphome-tesla-ble](https://github.com/PedroKTFC/esphome-tesla-ble). It
controls charging over Bluetooth, and only the car adapter section would
change.

## Studio ceiling fan and light (ESPHome `studio`) ✅

`esphome/studio.yaml`. A NodeMCU v2 (ESP8266, MAC C8C9A369B32B) with a
433 MHz transmitter replays the codes cloned from the fan's remote: light
toggle, fan off and speeds 1-6. The file header lists the codes.

- Moved to the new WiFi through its old fallback hotspot, then updated over
  the air. Added to HA on 2026-12-04 as `light.studio_ceiling_light` and
  `fan.studio_ceiling_fan`.
- 🔧 Router: give it a DHCP reservation (it's at 192.168.1.15). HA finds it
  by name, so this is optional.

- The remote is one-way, so HA shows the state it last commanded, not the
  fan's real state.
- Planned: a smart wall switch reports to HA as a sensor. It doesn't cut the
  fan's power.

## Living room lights: Sonoff MINIR4M (Matter) 🔧

- ✅ Living room light 1 (`switch.living_room_light_1`): Matter node 1 at
  192.168.1.20 on ElTallerIoT2.4GHz, paired 2026-12-05. Its firmware
  entity is disabled because Matter firmware updates are off (see
  `docs/services.md`).

Sonoff MINIR4M relays, controlled locally over Matter through the
`matter-server` container. One is installed; three more are planned. The
wall switch stays wired to the relay's S1/S2 input, so it keeps working.

- Matter is local, so no flashing or vendor app is needed.
- Pair each relay with the HA app on the phone, which has the Bluetooth the
  NAS lacks: *Settings → Devices & services → Add device → Add Matter
  device*, then scan the code on the relay or its box. The phone sends the
  WiFi details over Bluetooth, then hands the relay to HA's Matter server.
  The relay joins only HA's fabric.
- The phone must be on the home WiFi. The relay only supports 2.4 GHz.
- The Amazon Echos at 192.168.1.5 and .7 are Matter controllers with their
  own fabrics. Don't pair the relays with Alexa: that adds a cloud path.

## Thermostats: Pressman WiFi (Tuya / Smart Life) 🔧❓

Several identical Pressman thermostats, ref. **0180085003** ([manual](https://sistemasdetuberiapressman.com/wp-content/uploads/2024/10/0180085003-Manual-on-line-TERMOSTATO-DIGITAL-PROGRAMABLE-CWIFI-PRESSMAN.pdf)),
today on the Tuya Smart Life cloud.

- From the manual:
  - 230 V supply, 3 A max load.
  - Terminal 3 ("Load") switches 230 V phase when heat is needed. It's a live
    output, not a dry contact.
  - NTC sensor plus a humidity sensor; heat and cool modes; presets; a 7-day
    schedule.
  - Pairs over "BLE + Wi-Fi", so the radio is a BLE/WiFi combo module.
- Not confirmed:
  - The OEM. It doesn't match Beca/Moes BHT-002.
  - The module. Likely a Tuya BK7231N or RTL8720CF module (CB3S, CBU, T1,
    WBR3) bridging to a separate TuyaMCU over UART, as in most Tuya
    thermostats.
- **Plan: ESPHome on the WiFi module.** Use ESPHome's `tuya` MCU component
  with `climate: platform: tuya`, on LibreTiny (`bk72xx`/`rtl87xx`). LibreTiny
  doesn't support the T2-U, T3 or T1-LC5 modules.
  - A 2024 firmware is probably patched against tuya-cloudcutter, so expect
    to open one unit and flash it over serial with ltchiptool.
  - No datapoint map is published. The `tuya` component logs every datapoint
    at boot, so the first flashed unit gives us the map.
- Fallbacks:
  - OpenBeken, which supports more chips but needs MQTT.
  - Without reflashing: the tuya-local HACS integration with the device's
    local key, fetched once from the cloud. The thermostat must then be cut
    off from the internet, and re-pairing changes the key.
- ❓ Needed:
  - The label, and whether all units are identical.
  - Smart Life *Device information*: module and MCU firmware versions.
  - What terminal 3 drives.
  - With one unit opened, a photo of the WiFi module's markings.
- ⚠ Mains-powered. Switch off at the breaker before opening. Never connect a
  USB-serial adapter while the thermostat is on mains: flash it on the bench,
  powered from the adapter's 3.3 V only.

## Heat pump: Kosner Aquaris MD 12 Integra + iLetComfort 🔧❓

iLetComfort is a Midea OEM app running on Midea's "Dollin" cloud. Kosner units
paired with it are reported to be Midea M-Thermal heat pumps with a
**KJRH-120F** wired controller.

- **Plan: [Mosibi/Midea-heat-pump-ESPHome](https://github.com/Mosibi/Midea-heat-pump-ESPHome).**
  Wire an ESP32 with an RS485 transceiver to the **H1/H2/E** terminals on the
  back of the wired controller. It speaks Modbus RTU (slave 1, 9600 8N1) with
  full read/write, no cloud and no reverse engineering.
  - If the controller doesn't answer, swap A and B.
  - Some setups also need a 120 Ω terminator.
- Rejected:
  - `tgenov/ha-iletcomfort`: cloud only.
  - Core Midea integration: needs a Midea cloud key and is reported not to
    decode these units.
- ❓ Before buying hardware, check:
  - The outdoor unit's rating-plate model. The model is a Kosner Aquaris
    MD 12 Integra; the plate should confirm the Midea model behind it.
  - The wired controller's back label, which should read `KJRH-120F/…`. If it
    reads `KDA-120`, the unit is the newer Aquaris D HT and
    [eibidia/kosner-aerotermia-esphome](https://github.com/eibidia/kosner-aerotermia-esphome)
    applies instead.
  - A photo of the terminal block.
- Once it's in HA, it becomes the second large load the energy limiter can
  shed.
