# Devices

Status legend: ✅ works in HA · 🔧 something is left to do, and the text says what

## Energy meter: Shelly EM ✅

Gen1 Shelly EM (`SHEM`, MAC C45BBE6B7292) at **192.168.1.4**. Channel 1 is the
house mains; channel 2 has no clamp.

- Core `shelly` integration, fully local. Config entry made 2026-12-04.
- Hardened on the device:
  - Shelly cloud disabled.
  - Web login enabled (`admin`, password in the `shelly-em` item in 1Password).
  - CoIoT pushes to `192.168.1.181:5683` every 15 s, the firmware minimum.
  - Device name `Shelly EM`.
  - Firmware v1.14.0, the latest for Gen1.
- `packages/energy.yaml` also polls `/status` every 2 s, so the EV balancer
  reacts quickly. It exposes `sensor.grid_power`, `sensor.grid_voltage` and
  `sensor.grid_headroom`.
- Its address 192.168.1.4 is fixed (`config/devices.toml`). The 2 s poll
  uses that IP.
- Energy dashboard: grid consumption is `sensor.shelly_em_channel_1_energy`
  (power `sensor.shelly_em_channel_1_power`). The EV and the heat pump are
  individual devices: `sensor.ev_charging_energy` and
  `sensor.heat_pump_energy`. HA stores these settings in `.storage`, not
  git. Change them in *Settings → Dashboards → Energy*.
- Phone alert: `grid_over_limit_alert` (in `packages/energy.yaml`) notifies
  every companion-app phone when the grid stays above 5,400 W for 10 s.

## EV: Tesla, charged within the 5.4 kW limit ✅

The logic lives in `homeassistant/packages/ev_charging.yaml`. Control goes
through the core **Tesla Fleet** integration (cloud API, accepted for the car).

- Config entry made 2026-12-04. The car is "Model 3", so its entities are
  `model_3_*`.
- The car sets the maximum charging current. It reported 16 A, then 13 A.
  The balancer reads it from `number.model_3_charge_current`, through
  `sensor.ev_current_setpoint`.
- The balancer controls the car, and counts its load, only at home. It
  lowers the current when the grid is above 5,300 W and raises it only up to
  5,100 W.
- When the house leaves less than 5 A, the balancer pauses the charge. It
  resumes after 2 minutes of room, and wakes the car if needed. A failed
  resume is retried every 10 minutes. It never restarts a charge that
  someone else stopped.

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
5. If the car has another name, change its entity IDs (`model_3_*`) in the
   "Car adapter" section of `ev_charging.yaml`. Deploy.
6. Turn on `input_boolean.ev_smart_charging`.

The Fleet API bills per use (about $1 per 1,000 commands, with a monthly
free credit). The balancer only sends a command when the current it wants
changes. It raises the current at most once a minute, and it lowers it
immediately. After each command it waits 10 s for the car to follow.

Local fallback if the API ever goes away: an ESP32 next to the car running
[esphome-tesla-ble](https://github.com/PedroKTFC/esphome-tesla-ble). It
controls charging over Bluetooth, and only the car adapter section would
change.

## Studio ceiling fan and light (ESPHome `fan-studio`) ✅

`esphome/fan-studio.yaml`. A NodeMCU v2 (ESP8266, MAC C8C9A369B32B) with a
433 MHz transmitter acts as the fan's remote: light toggle, fan off and
speeds 1-6. All the fans share `esphome/common/ceiling-fan.yaml`, which has
the protocols and the sending code.

- Named `studio` until 2026-12-26. Its API key is still the 1Password field
  `api-key-studio`.
- Moved to the new WiFi through its old fallback hotspot, then updated over
  the air. Added to HA on 2026-12-04 as `light.studio_ceiling_light` and
  `fan.studio_ceiling_fan`.
- HA finds it by name (`fan-studio.local`), so it needs no fixed address.
- The remote is one-way, so HA shows the state it last commanded, not the
  fan's real state. The board restores that state when it restarts. After a
  power cut it assumes the light on and the blades stopped, as the fan does.
- ✅ Studio wall switch (`switch.studio_wall_switch`): a Sonoff MINIR4M,
  Matter node 4 at 192.168.1.78, paired 2026-12-07, in switch A's box. Each
  flip toggles the light through `packages/studio.yaml`. It never cuts the
  fan's power, so the receiver no longer resets.
  - The fan is on a two-way circuit, but switch B sits behind the 3D printer.
    In box A, the common and both travellers from the tube join one
    connector, which also feeds L In. The fan then has power whatever the
    switches do, and switch B has no effect.
  - Switch A's common and one traveller terminal go to S1 and S2. N comes
    from the fan circuit's neutral. L Out is empty.
  - If HA is down, the wall switch does nothing. The remote still works.
  - The switch isn't exposed to Assist (2026-12-14). Its state means
    nothing, and Claude turned the light on or off through it by mistake.
    Claude uses the light itself.

## Bedroom ceiling fans (ESPHome `fan-bedroom-l`, `fan-bedroom-a`) ✅

The same make and model as the studio's, from other years. An ESP32-C3
SuperMini with a 433 MHz transmitter goes inside each fan's housing and acts
as its remote. `esphome/common/ceiling-fan-c3.yaml` has the hardware.

- `esphome/rf-receiver.yaml` is the bench tool that decodes a remote: a
  second ESP32-C3 with a 433 MHz receiver, read over USB. Both bedroom
  remotes were decoded with it on 2026-12-26.
- ✅ Bedroom L (Lucas's room): MAC 50787D911A40, 24-bit protocol, address
  0x3CEE. Added to HA on 2026-12-26 as `light.bedroom_l_ceiling_light` and
  `fan.bedroom_l_ceiling_fan`. Fitted in the housing on 2026-12-27.
- ✅ Bedroom A (Amelia's room): MAC 50787D911C24, 32-bit protocol, address
  0x020C0. Added to HA on 2026-12-26 as `light.bedroom_a_ceiling_light` and
  `fan.bedroom_a_ceiling_fan`. The fan responds to it. With 4 sends per
  command, the light sometimes went on and off again, so its *Command
  repeats* starts at 1. The other fans need 4. Fitted on 2026-12-28.
- As in the studio, the remote is one-way: HA shows the state it last
  commanded.
- ✅ Lucas's room has two wall switches, each with its own Sonoff MINIR4M,
  paired 2026-12-28: `switch.bedroom_l_door_switch` and
  `switch.bedroom_l_bed_switch`. A flip of either one toggles the light
  through `packages/bedroom_l.yaml`. Neither is exposed to Assist.
  - One relay can't serve both switches: that takes two more wires between
    the boxes, and nothing can be pulled through that tube.
  - Bed: the relay is in the junction box near the bed. L In goes to the
    black line joint, and N to the blue joint. S1 takes the black from the
    switch's common, and S2 one of its greys.
  - Door: the relay is behind the switch. One of the two old brown
    travellers now carries line to it from the box near the bed. It joins
    L In and the brown that goes to the fan. The other brown is a spare.
  - The door relay's neutral comes from the fan's blue, in the hallway
    junction box.
  - L Out is empty on both, so the fan always has power. If HA is down, the
    switches do nothing. The remote still works.
- ✅ Amelia's room is wired the same way, since 2026-12-28:
  `switch.bedroom_a_door_switch` and `switch.bedroom_a_bed_switch` toggle her
  light through `packages/bedroom_a.yaml`.

## Studio speaker: Home Assistant Voice PE (ESPHome `voice-livingroom`) ✅

`esphome/voice-livingroom.yaml`. A Home Assistant Voice Preview Edition
(MAC 20F83B0B07FF), in HA since 2026-12-14. Its wake word is "Okay Nabu".

- Since 2026-12-16 it runs the Voice Incubator firmware. The device detects the
  wake word generously. The `voice-incubator` container checks each detection
  again and answers (`docs/assistant.md`).
- It was in the living room first, and its names stay. The hostname is
  `voice-livingroom`, and its entities start with `living_room_voice_`.
- The firmware's config and components are unchanged copies of OHF's
  [firmware-voice-incubator](https://github.com/OHF-Voice/firmware-voice-incubator).
  `voice-pe.yaml` loads its components with `path: components`, which ESPHome
  resolves from `esphome/`, so they are in `esphome/components/`.
- To update it, copy the new commit (`docs/updates.md`). Then run
  `scripts/check-esphome.sh --compile voice-livingroom` and
  `scripts/flash-esphome.sh voice-livingroom`. The firmware and the
  `voice-incubator` container in `compose.yaml` speak one protocol
  (`PROTOCOL.md`): update them together when it changes.
- Nabu Casa's stock firmware can't receive an encrypted upload. To install this
  config over it, set `allow_plaintext_upload: true` in a temporary copy of
  `common/base.yaml`. Later installs are encrypted.
- HA finds it by name (`voice-livingroom.local`), so it needs no fixed address.

## Living room TV: TCL Smart TV Pro (Google TV) ✅

HA's Android TV Remote integration controls it over the LAN, with Google's
remote protocol (MAC 84:C8:A0:16:80:7C). Paired on 2026-12-14 with the code
that the TV shows. HA found it by zeroconf, so it needs no fixed address.

- `media_player.living_room_tv`: on, off, volume and the current app.
  Exposed to Assist, with the aliases Tele, Televisión and Tele del salón.
  The Home tab has a tile.
- `remote.living_room_tv`: sends remote keys. Not exposed to Assist.
- To turn on, the TV must keep its network on in standby. If "enciende la
  tele" stops working, look for network standby in the TV's power
  settings.
- Turning the TV on or off also turns the soundbar on or off, through CEC.

## Sonoff MINIR4M relays (Matter) ✅

- ✅ Living room lamp (`light.living_room_light_1`): Matter node 1 at
  192.168.1.20 on ElTallerIoT2.4GHz, paired 2026-12-05. Its firmware
  entity is disabled because Matter firmware updates are off (see
  `docs/services.md`).
- ✅ Living room LEDs (`light.living_room_light_2`): Matter node 3 at
  192.168.1.57 on ElTallerIoT2.4GHz, paired 2026-12-07. Its firmware entity
  is disabled too. It is a two-way light with two wall switches, A and B.
  - The relay sits in the false ceiling, where the switch wires meet. A
    switch box holds only the common and the two grey travellers, so a relay
    there cannot reach the lamp.
  - Wiring: L In to the line joint, N to the lamp's neutral joint, L Out to
    the lamp's brown. S1 takes the black from switch A's common, and S2 the
    brown from switch B's common. The grey travellers stay spliced.
  - The relay toggles on every change of S1/S2, so each switch works in
    either position. Matter does not expose this switch mode.
- ✅ Living room lamp 2 (`light.living_room_light_3`): Matter node 6 at
  192.168.1.112, paired 2026-12-08 with HA's fabric only. Its firmware
  entity is disabled too. It is the ceiling lamp near the living room's
  top-left corner on the plan. The living room lamp is the one below it.
  - The two lamps switch together, like a 3-way switch: either wall switch
    turns both lamps on or off (`packages/living_room.yaml`).
- Each relay's switch is shown as a light (a `switch_as_x` helper), since
  2026-12-15. The light has the aliases, the icon and the Assist
  exposure. The switch entity (`switch.living_room_light_1` and so on) is
  hidden, and only the automation above uses it.
  - Assist turns on "la luz del salón" only for `light` entities. Before
    this change, it reached only the two plugs in the living room.
  - A helper copies the switch's name and exposure, but not its aliases or
    icon. It also names the light after the device, so rename the entity
    to match the switch.

Sonoff MINIR4M relays, controlled locally over Matter through the
`matter-server` container: the living room's two lamps and LEDs, the studio
wall switch and Lucas's two wall switches. The wall switches stay wired to the
relay's S1/S2 input, so they keep working.

- Matter is local, so no flashing or vendor app is needed.
- Their firmware is v1.0. Matter's ledger lists v2.0 without a download, so
  only Sonoff's app can install it. It is skipped in HA (2026-12-27).
- Pair each relay with the HA app on the phone, which has the Bluetooth the
  NAS lacks: *Settings → Devices & services → Add device → Add Matter
  device*, then scan the code on the relay or its box. The phone sends the
  WiFi details over Bluetooth, then hands the relay to HA's Matter server.
- Android pairs through Google's Matter service, which adds its own fabric
  (vendor 0x6006) before it shares the relay with HA. If the share fails,
  the relay ends up only on Google's fabric and HA never sees it: link it
  from the phone (*Settings → Google → Devices & sharing → Matter devices*)
  or reset the relay and pair again.
- After pairing, remove Google's fabric with the Operational Credentials
  RemoveFabric command, so HA's fabric is the only one. Never delete the
  device in HA instead: that removes HA's fabric, the last one.
- The phone must be on the home WiFi. The relay only supports 2.4 GHz.
- An Amazon Echo with its own firmware is a Matter controller with its own
  fabric. Don't pair the relays with Alexa: that adds a cloud path.

## Blinds: Sonoff MINI-RBS (Matter) ✅

Sonoff MINI-RBS roller shutter switches (Matter over WiFi, ESP32), one per
shutter motor, in the wall box of the shutter's switch. HA controls them
locally over Matter, like the MINIR4M relays above. Pair them the same way,
and remove Google's fabric afterwards. All 11 blinds of the house have one.

- ✅ Living room blind 1 (`cover.living_room_blind_1`): Matter node 7 at
  192.168.1.119 (MAC 20E7C8C510C4), paired 2026-12-10 with HA's fabric only.
  It is in the living room's outer wall, next to the Christmas lights.
  Rewired and calibrated 2026-12-10. Its *Reverse motor direction* switch
  stays off.
  - Its WiFi signal read -69 dBm at pairing.
- ✅ Living room blind 2 (`cover.living_room_blind_2`): Matter node 8 at
  192.168.1.125 (MAC 20E7C8C5A1E8), paired 2026-12-11 with HA's fabric only.
  It is in the same outer wall as blind 1, at the opposite corner.
  - Its WiFi signal read -65 dBm at pairing.
- ✅ Living room blind 3 (`cover.living_room_blind_3`): Matter node 9 at
  192.168.1.127 (MAC 20E7C8C51CF8), paired 2026-12-11 with HA's fabric only.
  It is in the living room's top wall, next to blind 2's corner.
  - Its WiFi signal read -65 dBm at pairing.
  - The first pairing never reached HA. The second, from the HA app, named
    it "SONOFF WiFi Smart Switch 5", and half its entity IDs took that name.
    Rename every entity when you rename a blind.
- ✅ Living room blind 4 (`cover.living_room_blind_4`): Matter node 10 at
  192.168.1.128 (MAC 20E7C8C5C6A8), paired 2026-12-11 with HA's fabric only.
  It is in the living room's top wall, at the other end from blind 3.
  - Its WiFi signal read -51 dBm at pairing.
- ✅ Studio blind 1 (`cover.studio_blind_1`): Matter node 11 at
  192.168.1.141 (MAC 20E7C8C59488), paired 2026-12-12 with HA's fabric only.
  It is in the studio's bottom wall, the outer wall.
  - Its WiFi signal read -65 dBm at pairing.
- ✅ Bedroom A blind 1 (`cover.bedroom_a_blind_1`): Matter node 12 at
  192.168.1.92 (MAC 20E7C8C5FC98), paired 2026-12-20 with HA's fabric only.
  It is in the middle of the bottom wall of Bedroom A (Amelia's room).
  - Its WiFi signal read -76 dBm at pairing.
- ✅ Bedroom L blind 1 (`cover.bedroom_l_blind_1`): Matter node 13 at
  192.168.1.233 (MAC 20E7C8C4E428), paired 2026-12-20 with HA's fabric only.
  It is in the middle of the bottom wall of Bedroom L (Lucas's room).
  - Its WiFi signal read -74 dBm at pairing.
- ✅ Main bedroom blind 1 (`cover.main_bedroom_blind_1`): Matter node 14 at
  192.168.1.103 (MAC 20E7C8C50E60), paired 2026-12-21 with HA's fabric only.
  It is in the main bedroom's top wall, which faces the terrace.
  - Its WiFi signal read -60 dBm at pairing.
- ✅ Attic blind 1 (`cover.attic_blind_1`): Matter node 15 at
  192.168.1.198 (MAC 20E7C8C62A9C), paired 2026-12-21 with HA's fabric only.
  It is in the attic's terrace wall, in front of the stairs.
  - Its WiFi signal read -77 dBm at pairing.
- ✅ Kitchen blind 1 (`cover.kitchen_blind_1`): Matter node 17 at
  192.168.1.158 (MAC 20E7C8C5ACA0), paired 2026-12-21 with HA's fabric only.
  It is in the kitchen's bottom wall, at the corner it shares with blind 2.
  - Its WiFi signal read -67 dBm at pairing.
- ✅ Kitchen blind 2 (`cover.kitchen_blind_2`): Matter node 16 at
  192.168.1.153 (MAC 20E7C8C5BF34), paired 2026-12-21 with HA's fabric only.
  It is in the kitchen's short outer wall that faces the entrance recess,
  at the corner it shares with blind 1's window. That wall is short, so
  the plan draws its mark at two thirds of the usual size.
  - Its WiFi signal read -71 dBm at pairing.

Each blind gets these settings in HA:

- Device name "<Room> blind <n>", in the room's area. Entity IDs follow the
  name, for example `cover.living_room_blind_1`.
- Show as *Shutter* (the entity's device class). Matter reports *Shade*.
- Two numbered Spanish aliases, such as "persiana 1 del salón" and
  "persiana 1". Voice Incubator removes a room name only from the front of
  a name, so it hears "persiana 1 del salón" only with the room said. The
  short alias is heard in the speaker's own room. No alias without a
  number: Assist reaches all the blinds of a room through its area
  ("cierra las persianas del salón"). Keep the entity's own name in the
  list.
- Exposed to Assist.
- Its firmware entity disabled, as for the relays.
- On the Lights and blinds tab: a window mark in the wall of its window on the
  floor plan, and a tile in the folding section under its floor's plan (an
  Expander Card, `www/expander-card/`). The tile shows the blind's short name,
  such as "Kitchen 1", with its buttons inline. The mark is an `image` element
  with `www/floorplan/blind-vertical-open.svg` (light glass), and
  `blind-vertical-closed.svg` (dark slats) while the blind is closed. It fades
  while the blind moves. Tap it for the controls. A blind in a horizontal wall
  uses the `blind-horizontal-*.svg` pair instead.

Calibrate each blind once, at the device:

1. Hold the device's button for more than 10 s, until the LED breathes.
2. Wait. The device runs the motor to both ends and measures the travel
   time.
3. In HA, open the blind to 100 %, then close it to 0 %. Check that 100 % is
   fully open.

Until it is calibrated, the blind reports 50 %, and its position is only a
guess.

HA cannot calibrate a blind remotely. The device accepts Matter's
calibration mode (Mode attribute bit 1), but then only rejects commands and
runs nothing. This was tested on blind 4 on 2026-12-11.

The wiring sets the direction. The *Reverse motor direction* switch that
Matter exposes has no effect on the motor: on the first blind, Close
raised it with the switch on and with it off. If Close raises a blind, the
motor and the wall switch are crossed against the device's up and down:

1. Switch off the breaker.
2. Swap the motor wires on L out1 and L out2.
3. Swap the wall switch wires on S1 and S2. Skip this step if the wall
   switch already moved the blind the wrong way.
4. Switch the power on, and calibrate again.

The first blind needed both swaps.

If the wall switch acts wrongly, press the button three times quickly to
change the switch mode.

## Smart plugs: Tuya (`tuya_local`) ✅

Older Tuya smart plugs, paired in the Smart Life app. They keep their Tuya
firmware. HA controls them on the LAN through `tuya_local`, vendored in
`homeassistant/custom_components/tuya_local` from
[make-all/tuya-local](https://github.com/make-all/tuya-local).

- ✅ Living room "Ambient light" (`light.living_room_ambient_light`): the
  plug of the LED strip behind the TV, at 192.168.1.59. Type
  `smartplugv2_energy` (product id 99oomugbqvd1axj0, protocol 3.3), with
  power, current and voltage sensors. Added 2026-12-07. Its switch is shown
  as a light (a `switch_as_x` helper), and the switch entity is hidden.
- ✅ Living room "Christmas Lights" (`light.living_room_christmas_lights`):
  at 192.168.1.68. Type `blitzwolf_bwshp6_smartplug` (product id
  tkn2s79mzedk6pwr, protocol 3.3), with power, current and voltage
  sensors. Added 2026-12-07, shown as a light like the one above.
- The power sensors report every few seconds to a minute, so they read
  0 W for a while after a switch.
- Each plug needs its device id and local key. `tuya_local` gets both from
  the Tuya cloud once, with a normal Smart Life login: no Tuya IoT
  developer account. After that, control is local.
- The local key changes only when the plug is paired again in the app. A
  router reset that keeps the WiFi names and passwords keeps the keys.
- `tuya_local` stores the plug's IP address and does not look for it
  again. Give each plug a fixed address in `config/devices.toml`.
- The router blocks their internet access: they have `internet = false` in
  that file. Set it only after you add the plug to HA, because the setup
  needs the cloud.

Add a plug:

1. In HA, open *Settings → Devices & services → Add integration → Tuya
   Local*.
2. Choose the cloud-assisted setup. Enter the user code from the Smart
   Life app (*Settings → Account and Security → User Code*). It is case
   sensitive.
3. Scan the QR code that HA shows with the Smart Life app, and confirm the
   login in the app.
4. Pick the plug. HA searches the LAN for its IP address for up to 20 s.
   Accept the device type that `tuya_local` suggests.
5. Add it to `config/devices.toml`, with `internet = false`. Merge
   the change to fix its address, and run
   `scripts/router-sync.sh --apply` to block its internet access.

## Thermostats: Pressman WiFi (Tuya → ESPHome) ✅

Six Pressman thermostats, ref. **0180085003** ([manual](https://sistemasdetuberiapressman.com/wp-content/uploads/2024/10/0180085003-Manual-on-line-TERMOSTATO-DIGITAL-PROGRAMABLE-CWIFI-PRESSMAN.pdf)).
Five are flashed to ESPHome over WiFi, so they no longer use the Tuya cloud.
`docs/tuya-flashing.md` has the procedure. The attic unit was damaged in a
serial flash attempt. They are the same model, with the
same product key and MCU, but not the same WiFi module: the main bedroom has
a CB3S (BK7231N) where the others have a T1-3S (BK7238). Every unit shares
`esphome/common/thermostat-pressman.yaml`, whose header lists the datapoint map.

| Floor | Thermostat | Controls | Status |
| --- | --- | --- | --- |
| Ground | Living room (`thermostat-livingroom`) | Living-dining room, hallway, kitchen | ✅ |
| Ground | Studio (`thermostat-studio`) | The studio | ✅ |
| First | Bedroom A (`thermostat-bedroom-a`), front, next to the hall bathroom | The bedroom | ✅ |
| First | Bedroom L (`thermostat-bedroom-l`), front, next to the stairs | The bedroom | ✅ |
| First | Main bedroom (`thermostat-main-bedroom`), rear, with the terrace | The bedroom and its en-suite bathroom | ✅ |
| Top ("bajo cubierta") | Attic (Meross MTS215B, `climate.thermostat_attic`) | The attic room | ✅ |

The ground-floor bathroom and the first-floor hall bathroom have no heating
control.

- Flashed units, all on 2026-12-05 and in HA:

  | Unit | Module | Tuya firmware | MAC | IP |
  | --- | --- | --- | --- | --- |
  | Living room | T1-3S | 3.0.22 | BC351E8D1E21 | 192.168.1.21 |
  | Studio | T1-3S | 3.0.22 | BC351E8D1EBC | 192.168.1.22 |
  | Bedroom A | T1-3S | 3.0.22 | BC351E8D19B5 | 192.168.1.23 |
  | Bedroom L | T1-3S | 3.0.22 | BC351E1AE1C1 | 192.168.1.24 |
  | Main bedroom | CB3S | 3.1.17 | 38A5C9C1CAE4 | 192.168.1.25 |

  - Entities per unit, for example `thermostat_living_room`: a `climate`
    with heat, cool and off, a `binary_sensor` *Heating* (the MCU's real work
    state: on while the valve output is on, in either mode), a `select`
    *Preset*, and a `sensor` *Humidity*.
  - The House mode and House target helpers on the Heating tab switch every
    unit together. See `homeassistant/packages/heating.yaml`.
  - Each unit passed a relay test: a target change over the API switched
    the relay on terminal 3 within 10 s.
  - HA finds them by name, so they need no fixed addresses.
- The upstairs units are out of range of the Linux machine. Bedroom L and
  the main bedroom were flashed with their front units fitted to the studio
  base, next to the machine. See `docs/tuya-flashing.md`.
- Main bedroom: the CB3S MCU never reports DP104 (the away setpoint). The
  config does not use DP104, so this changes nothing.
- ✅ Attic: a Meross MTS215B (Matter SKU MTS215BMA, MAC C4E7AE266532,
  firmware 9.3.12), at 192.168.1.40, replaced the Pressman unit. It is a 230 V
  water-heating thermostat with a 3 A relay.
  - Wiring: the relay is a dry contact, so a bridge links L to COM. The
    valve wire is on NO, because the actuators open when powered.
  - Matter (node 5, `climate.attic_thermostat_attic_matter`) offers only
    heat and off. Matter Cool mode changes the screen but not the relay.
  - Cooling is the thermostat's *summer mode*, set over its local HTTP API
    (`Appliance.Control.Thermostat.SummerMode`: 2 cool, 1 heat). That API
    also reports the relay state. It checks no key or signature, so any
    device on the LAN can control the thermostat.
  - After a summer mode change, the relay re-checks the temperature only
    after an off and on cycle.
  - HA reaches that API through `meross_lan`, vendored in
    `homeassistant/custom_components/meross_lan` from
    [nilvanis/meross_lan](https://github.com/nilvanis/meross_lan), unchanged.
    That fork adds the Summer mode switch.
  - In HA since 2026-12-06 as device "Thermostat attic" (Attic area):
    `climate.thermostat_attic` (off, auto and the season the switch
    selects, with the relay as its action), `switch.thermostat_attic_summer_mode`
    and `sensor.thermostat_attic_humidity`. Tested: cooling to 22 °C with
    the room at 23.6 °C switched the relay on, and the season switch needs
    no off and on cycle.
  - The thermostat must stay paired over Matter, because Matter gave it its
    WiFi settings. On 2026-12-07, deleting its Matter device in HA removed
    its last fabric, and it left the WiFi. It was paired again as node 5,
    and Google's fabric was removed. The device "Thermostat attic (Matter)"
    is disabled, not deleted.
  - Hysteresis: in heat mode the relay turned on 1.0 °C below the target and
    off 0.2 °C above it. `number.thermostat_attic_differential_temperature`
    sets the lower distance (0.3 to 5.0 °C). It is 0.5 °C since 2026-12-12,
    closer to the other rooms. The thermostat stores it, not this repo.
  - The house mode and House target include it. `packages/heating.yaml`
    sets its Summer mode switch to the house mode first.
  - The Heating tab shows it like the other rooms.
    `binary_sensor.thermostat_attic_heating` (in `packages/heating.yaml`) is
    on while the relay is on, from the climate's action.
  - Meross cloud: offline since its removal from the Meross app
    (`Appliance.System.All` reports online status 2, link "disconnect").
    It is still configured for `mqtt.meross.com:443` (user 4899841), so it
    keeps trying. The local API refuses to change that server
    (`Appliance.Config.Key` closes the connection), and meross_lan's unbind
    is a factory reset. The router blocks its internet access instead:
    it has `internet = false` in `config/devices.toml`.
- The original attic unit had a CB3S (BK7231N) on board E66A-019-V1.3,
  with Tuya firmware 2.1.17. UnTuyaOS3 does not support that firmware, so
  the module was flashed over serial, in place on the board. The ESPHome
  flash worked. Lifting CB3S pin 15 (RX1) tore the pad of pin 14, and the
  board's MCU stopped running. The dump of its original flash was deleted
  with the unit.
- The WiFi icon blinks until HA connects: the firmware reports "cloud
  connected" only while an API client is connected.
- Hardware:
  - Front board `2698 E66D-01S-V1.1`: a Tuya **T1-3S** WiFi module (Beken
    BK7238) and the TuyaMCU U9 (`0C019L2 535FZ01`). U9 runs the setpoint,
    relay and schedule. They talk over UART1 at 9600 baud. A coin cell
    (BAT1) backs up the clock.
  - U9 is a Renesas R7F0C019L2DFB (RL78, LQFP-64, with an LCD driver).
    On the attic board, the module's TX reached U9 pin 45 (RxD1), so the
    MCU's TX is pin 44 (TxD1). Pin 1 is at the corner with the dimple.
    Section 1.3 of the
    [hardware manual](https://www.renesas.com/en/document/mah/r7f0c019l2dfb-users-manual-hardware)
    has the pinout.
  - An empty 16-pad footprint next to the T1-3S (`ANT`/`RF1`) fits an
    ESP-12F. It is the soldering fallback.
  - Base board `2581(P588) OB-Y-10A-V1.0`: a non-isolated mains supply and
    the relay. The low-voltage side is **not isolated from mains**.
  - Tuya firmware before the flash: main module 3.0.22, MCU 1.0.1, product
    key `5v8n6dnmpspmwovl`.
- Mains-powered: 230 V supply, 3 A max load. Terminal 3 ("Load") switches
  230 V phase to the zone's electrovalves. They open the flow to that zone's
  underfloor heating. It is a live output, not a dry contact. The WiFi flash
  needs no opening. If a unit must be opened, switch it off at the breaker
  first.

## Vacuum: Roborock S8 "Jeffrey" ✅

A Roborock S8 (`roborock.vacuum.a51`, firmware 02.17.42) with its dock. It
lives on the ground floor. Sometimes it is carried upstairs to clean there.
It has three maps: "primera planta" (ground floor), "segunda planta" (first
floor) and "buhardilla" (attic).

- Core `roborock` integration, added 2026-12-08 with a one-time login code
  from the Roborock account. Device "Jeffrey" (Living room area), entities
  `*.living_room_jeffrey_*`.
- HA connects to the robot on the LAN (TCP port 58867) and sends commands
  that way. It also keeps a cloud MQTT session, which it uses for the map
  images, map switching, and as a fallback.
- The robot stays on the internet. With its internet blocked, the robot
  still answered ping, but it refused connections on port 58867, and every
  HA command failed. The port opened again 15 s after the block was lifted.
  So this firmware gives local control only while it reaches Roborock's
  cloud.
- Its address 192.168.1.116 (MAC B0:4A:39:69:20:62) is fixed. HA saves
  the address and looks up a new one only through the cloud.
- HA saves the device list, the three map images and the robot's address in
  `.storage/roborock/`, when the integration unloads.
- The robot finds its floor by itself. The Vacuum tab shows the image of
  the current map, from `select.living_room_jeffrey_selected_map`.
- The rooms are named in the Roborock app: five on "primera planta", five
  on "segunda planta", none on "buhardilla". The integration caches the
  maps and rooms in `.storage/roborock/`, and a reload keeps that cache.
  After renaming rooms, disable the integration, move the cache file out,
  and enable the integration again. It then reads every map, which takes
  about a minute, with the robot idle.
- Assist and Claude reach the robot, and its battery, status and error
  sensors, with Spanish aliases ("la aspiradora", "el robot"). They can
  start it, send it to its dock, clean a room ("limpia la cocina"), and
  answer questions about it.
- `area_mapping`, in the vacuum's entity options, maps each HA area to a
  robot room. The attic has no rooms yet. HA cleans only the rooms on the
  robot's current map (`select.living_room_jeffrey_selected_map`). A
  room on another floor is skipped without an error.
- The integration hides the consumable reset buttons by default. They are
  enabled and on the Vacuum tab. Press one after you clean or replace that
  part.
- The local alternative is
  [Valetudo](https://valetudo.cloud), which replaces the robot's firmware.
  Check first that it supports the S8 (`a51`). It needs the robot opened,
  and the Roborock app stops working.

## Garage camera: IMOU (Frigate) ✅

An IMOU WiFi camera that looks at the garage, at 192.168.1.228 (MAC
`a8:31:62:25:ef:2f`). IMOU is Dahua's consumer brand. The camera also
answers on 192.168.1.108, Dahua's factory address, with the same MAC.

- Frigate reads its RTSP streams and detects people (`docs/services.md`,
  *Frigate*). The camera's own person detection is not used: its local
  HTTP API (`/cgi-bin/`) accepts connections but never answers.
- Login: user `admin`, with the password in the `garage-camera` item in
  1Password. Each failed login counts: after a few, the camera blocks the
  sender's address for about 30 minutes.
- Streams: `rtsp://<camera>:554/cam/realmonitor?channel=1&subtype=0` (main:
  HEVC 1920x1080, 25 fps, about 0.3 Mbit/s on a still scene) and `subtype=1`
  (H.264 640x480, for detection: a 16:9 picture squeezed into 4:3, which
  Frigate scales to 640x360). Both carry AAC audio. ONVIF answers on port 80.
  The main stream is capped at 1024 kbit/s. On 2026-12-18 the detection stream
  went from 25 fps and 512 kbit/s to 5 fps and 256 kbit/s, set over ONVIF:
  Frigate detects at 5 fps, and the camera's weak WiFi can't carry more.
  Browsers other than Chrome, Edge and Safari can't play the HEVC recordings.
- Keep the camera's TLS setting off. With it on, port 554 speaks only
  RTSP over TLS, with a self-signed certificate, and plain RTSP is reset.
- `automation.garage_person_alert` (`packages/garage_camera.yaml`) sends
  Grego's and Cris's phones a snapshot when Frigate sees a new person in
  the garage.
- The Overview's Camera tab shows the live view, the detection sensors,
  the last person seen, and a button that opens Frigate.
- It has no internet access. Its gateway is `camera-cloud` (`compose.yaml`,
  `camera-cloud/`), a container at 192.168.1.250 that stands in for IMOU's
  cloud and forwards nothing. The IMOU app shows the camera offline.
- Without its cloud, the camera drops off the WiFi every 2 minutes, for 8 to
  60 seconds each time. It does this with the router's internet block, and
  with a gateway that drops its traffic. So it must reach a cloud: the real
  one or `camera-cloud`. On 2026-12-17, with `camera-cloud`, it dropped 0
  times in 30 minutes.
- The NAS's DHCP gives the camera its address, and `camera-cloud` as its
  gateway (`gateway = "camera-gateway"` in `config/devices.toml`). So it needs
  no settings on the camera, also after a reset. The router also blocks its
  own internet access (`internet = false`), in case it skips the gateway.
  `scripts/garage-camera-network.sh` shows the address and gateway that the
  camera uses.
- To use the IMOU app again, set `internet = true` for the camera in
  `config/devices.toml` and remove its `gateway` line. Run `scripts/deploy.sh`
  and `scripts/router-sync.sh --apply`, then restart the camera. Undo it all
  afterwards, and restart the camera again.
- How `camera-cloud` works: the camera sends its DNS queries to fixed
  servers (8.8.8.8), and `camera-cloud` answers them all with its own
  address. Its cloud services speak HTTP with JSON over TLS on ports 10000,
  12337, 15301 and 42045. The camera accepts any certificate. On UDP ports
  8800-8815, it sends plain-text `NFGET` messages. `camera-cloud/cloud.py`
  answers each request the way IMOU's servers did, in a recording made on
  2026-12-17. If a firmware update changes the protocol, the camera starts
  to drop again. The camera can't update its firmware without the cloud.

## Living room camera: IMOU (Frigate) ✅

An IMOU WiFi camera that pans and tilts, in the living room, at
192.168.1.227 (MAC `fc:b6:9d:36:df:a0`). It is a Lechange IPC-TA22C-G, with
the garage camera's firmware (2.680, 2023-10-26). Added on 2026-12-28.

- Login: user `admin`, with the password in the `living-room-camera` item
  in 1Password. The same login lockout as the garage camera.
- Streams, ONVIF and the TLS setting: the same as the garage camera's. Its
  detection stream is set to 5 fps and 256 kbit/s too.
- It has no internet access. Its network settings are the same as the garage
  camera's, and so are the steps to use the IMOU app again.
- Privacy: Frigate records it and detects people only while nobody is home
  (`zone.home` counts 0 people). `packages/living_room_camera.yaml` turns
  Frigate's recording and detection switches on and off. When the count is
  unknown, the house counts as occupied. Frigate starts with both on. After
  a restart of Frigate, HA turns them off again when the switches come
  back, and at most 5 minutes later. The live view always works.
- While nobody is home, a new person in view sends Grego's and Cris's
  phones a snapshot. Frigate also detects the cat then, with no alert: the
  Camera tab shows whether it is in view and the last picture of it.
- Pan and tilt: ONVIF continuous moves only, with no presets and no home
  position. Frigate's UI has the arrows. On the Camera tab, each arrow button
  runs a script that moves the camera for half a second.

## Garage door (ESPHome `garage-door`) 🔧

The garage's tilting door, on springs. A Leroy Merlin "Motor puerta
basculante 800" (ref. 15281364) drives it on a chain. Obramat sells the same
unit as ref. 10593863. Its board looks like the Dimoel/Joytech CK800 in
Leroy Merlin's
[Kit Seccional 800 manual](https://media.adeo.com/media/3387920/media.pdf).
The opener has two rolling-code remotes (Dimoel YKF06, 433.92 MHz). The
front gate's receiver also learned them.

`esphome/garage-door.yaml` runs on an LC Technology ESP32 relay board x2
(LC-Relay-ESP32-2R-D5) in a small box beside the motor head. HA shows
`cover.garage_door` and diagnostic sensors for each end and for movement.
The file header explains how the cover drives the step-by-step input.

| Opener terminal | Connects to |
|---|---|
| +24V | ESP board DC 5-60 V input (+) |
| GND | ESP board GND, relay 1 COM, PC817 input (-) |
| PB | Relay 1 NO |
| FLASH | PC817 input (+), through 2.2 kΩ if the module takes 3-5 V |

- The PC817 module's output side: VCC to the ESP board's 3V3, GND to GND,
  OUT to GPIO25. The module fitted on 2026-12-27 drives OUT high while
  FLASH is lit. The first one pulled it low. FLASH blinks about 1.2 s on
  and 1.2 s off while the door moves, and a few more times after a run.
- The opener has no limit switches to read. It sets its stops in software
  from the motor's encoder (manual, section 3.3), so the reeds give the
  ends.
- The closed-end reed sits on the door frame, so a door that someone moved
  by hand still reads right. It connects GPIO33 to GND. The open-end reed
  sits on the rail, at the carriage's open stop, and connects GPIO32 to
  GND. The reeds are QWORK MC-38, sold as normally open.
- Board MAC `48:af:f3:c6:67:2c` (the second board), at 192.168.1.223 by DHCP.
  Flashed over serial and added to HA on 2026-12-27. It browns out and
  boot-loops on a weak supply, such as a USB adapter's 3V3 pin or 5 V into the
  screw terminal. Bench power is 12-24 V on the screw terminal or 5 V on the
  5V pin.
- Tested on the door on 2026-12-22, without the reeds: the relay drives PB,
  and "Moving" follows the motor. A press while the door opens stops it,
  and the next press closes it. A full close takes about 19 s, and a full
  open about 15 s.
- The first board died on 2026-12-23, during the reed wiring. At 11:20
  GPIO32 latched low and stayed low with nothing connected to it. After a
  power cycle the board stayed dark: with 24 V in, its 5 V rail read
  1.2-1.5 V and its 3V3 rail 0.5 V. The likely cause is a reed wire that
  touched +24V or FLASH while the board was powered. Solder the reed
  wires with the board off the 24 V, and tape their bare ends until they
  go into the reeds. The remote works without the ESP.
- A replacement board has a new MAC. Flash it over serial with the same
  config. HA didn't connect to the second board under the old entry, so
  delete the "Garage door" entry and add the device again. The entity IDs
  stay the same. HA then exposes the cover to Assist again: run
  `scripts/voice-sync.sh --apply` to hide it.
- Tested with both reeds on 2026-12-27: the cover closes in 19 s and opens
  in 14 s, and HA shows opening, closing, open and closed.
- Both door covers report a position: 100 % at the open end, 0 % at the
  closed end and 50 % in between. HA's tile keeps "open" enabled on a cover
  that only says "open", since it can't tell fully open from partly open.
  The Home tiles show the state without the position.
- Assist never sees the cover. It sees "Puerta del garaje", a voice-only
  cover in `homeassistant/packages/doors.yaml` that mirrors the door,
  closes it and refuses to open it. Both phones get an alert when the door
  stays open 10 minutes, then every 30 minutes.
- 🔧 The opener has no photocell yet. Its force limit reverses the door on an
  obstacle. Add a photocell before any automation closes the door.

## Front gate (ESPHome `front-gate`) ✅

The sliding gate at the front: a Nice motor with an aftermarket
Italian-style board. The board has no maker's name. Its upper terminal
strip, from the top: START, an unlabelled common, PED, STOP (bridged to the
next terminal), then the limits and the photocell. The lower block has 24V,
0V and LAMP. It also has a RADIO card (the YKF06 remote is paired), PROG
RADIO, OPEN and CLOSE buttons, an 8-way DIP and POWER/SLOW trimmers.

An LC Technology ESP32 relay board (`esphome/front-gate.yaml`, the same model
as the garage door's) drives it:

| Gate board | ESP relay board |
|---|---|
| START (terminal 1) | relay 1 NO (GPIO16) |
| Terminal 2, between START and PED | relay 1 COM |
| 24V, lower block | power VCC |
| 0V, lower block | power GND |
| Terminal 7, closed limit | GPIO32 |
| Terminal 8, open limit | GPIO33 |

- The limit inputs are logic level. A limit switch holds its terminal at
  0 V until the gate reaches that end. Then the board pulls the terminal up
  to 3.4 V (measured 2026-12-27). Terminal 6 is the limits' common, at 0 V.
- The ESP reads terminals 7 and 8 directly, with no pull-up. It shares the
  gate's 0V through its power wires. An optocoupler can't work here: it
  needs more current than the board's pull-up gives, and it would hide the
  limit from the board. A 1-47 kOhm resistor in series protects each pin
  from spikes.
- Board MAC `c8:8a:7b:8d:64:c8`, at 192.168.1.246 by DHCP. WiFi signal
  -73 dBm. Flashed over serial and added to HA on 2026-12-27.
- Tested on 2026-12-27: a START press opens the gate, and a press on an open
  gate closes it. The cover's close took 22 s from the open limit to the
  closed limit.
- The gate has no "moving" signal. The limits stand in for one: a gate that
  leaves the closed limit shows as opening, and one that leaves the open
  limit as closing, until it reaches an end or for 35 s at most.
- A cover command presses START once and never retries. A gate that ends
  short of the target stays there.
- Assist never sees the cover. It sees "Puerta de fuera", a voice-only
  cover in `homeassistant/packages/doors.yaml` that mirrors the gate,
  closes it and refuses to open it. Voice Incubator's cover commands take
  every "puerta" phrase, so the doors must be covers for its local answers.
- Both phones get an alert when the gate stays open 10 minutes, then every
  30 minutes, and a message when it closes.

## Heat pump: Kosner Aquaris MD 12 Integra ✅

A Midea M-Thermal heat pump with a **KJRH-120F** wired controller (model code
`171H120F`, type C3). The controller has its own WiFi module.

- Core `midea` integration, over the LAN (port 6444). Added 2026-12-12 as
  "Heat pump", at 192.168.1.140. The integration stores that address, so
  it is fixed in `config/devices.toml`.
- The controller needs a token and a key. HA got them once from Midea's cloud
  with a SmartHome (MSmartHome) account. They are in HA's `.storage`, which
  the offsite backup covers. Keep them: Midea may stop issuing them.
- It reaches Midea's cloud only for 5 minutes after it starts.
  - After each power-up, the WiFi module accepts HA's local key only after
    it talks to Midea's cloud. Then it runs without the cloud. On
    2026-12-12 it ran three hours with its internet blocked, through HA
    restarts. On 2026-12-21, after a power cut with the block on, it
    answered HA's handshake with `ERROR` (port 6444 open, same token and
    key). Thirty seconds after the block was lifted, the same key worked.
  - At start-up it looks up `module-eu.msmartlife.net` and connects to TCP
    port 28443. The link is not TLS: it is Midea's 8370 protocol, the one HA
    uses on the LAN. The module encrypts even its first message, with a key
    that HA's token and key don't match, so a stand-in like `camera-cloud`
    is not possible.
  - `heat-pump-gate` (`compose.yaml`, `heat-pump-gate/`) is its gateway, at
    192.168.1.249. DHCP gives it that gateway: `gateway = "heat-pump-gate"`
    in `config/devices.toml`. The gate forwards only TCP to port 28443, and
    only for 5 minutes after the pump's DHCP broadcast at start-up, or after
    the gate itself starts. Then the cloud connection dies. `docker logs
    heat-pump-gate` shows each window.
  - The router also blocks the pump's own internet access (`internet =
    false`), in case it skips the gateway.
  - If HA loses the pump after a power cut, run `docker restart
    heat-pump-gate` on the NAS: that opens a window. Then reload the
    integration.
  - The SmartHome app does not work, except during a window.
  - A way without any cloud is parked: see "Local control without the
    cloud" below.
- Entities:
  - `climate.garage_heat_pump_zone_1_thermostat`: the water for the rooms.
    Its temperatures are water temperatures, and its mode is the pump's
    season. The house mode does not change it.
  - `water_heater.garage_heat_pump`: the hot water tank.
  - Sensors for the water inlet, water outlet and tank temperatures.
  - `sensor.garage_heat_pump_power` is 10 times too low. Use
    `sensor.heat_pump_electric_power`, which `packages/heat_pump.yaml`
    corrects.
  - `select.garage_heat_pump_silent_level` shows "unknown".
  - `sensor.heat_pump_outdoor_temperature` is the outdoor unit's own sensor
    (T4), which the weather curve uses.
    `sensor.heat_pump_buffer_tank_temperature` is Tbt1, the buffer tank
    that feeds the rooms.
  - `sensor.heat_pump_activity` is what the pump is doing: Hot water (the
    tank for the taps), Heating or Cooling (the rooms), Defrosting, Freeze
    protection or Idle.
  - The integration leaves these three out, so
    `command_line/midea_read.py` reads them every minute.
- The water inlet and outlet temperatures are the pump's own, before the
  3-way valve. While it heats the hot water tank, they belong to that tank
  and not to the rooms. The climate entity's current temperature is the
  water outlet too.
- `packages/heat_pump.yaml` also has `sensor.heat_pump_energy` for the Energy
  dashboard, and `sensor.rest_of_house_power`: the house without the car and
  the heat pump.
- It can become the second large load that the energy limiter sheds.

Pair it again:

1. On the controller, open *Menu → WLAN setting → Restore WLAN setting*. If
   pairing still fails, cut the controller's power for a minute.
2. In the SmartHome app, add the model `KJRH-120F/K`. Use a 2.4 GHz network.
3. On the controller, open *Menu → WLAN setting → AP mode*.
4. Join the `midea_c3_xxxx` network with the password `12345678`. Manuals
   call it `net_xx_xxxx`.
5. The app and HA's setup need the cloud for longer than the gate's window,
   and on other ports. In `config/devices.toml`, set `internet = true` for
   the pump and remove its `gateway` line. Run `scripts/deploy.sh` and
   `scripts/router-sync.sh --apply`, then cut the controller's power for a
   minute so that it gets the router as its gateway.
6. Add it to HA. Give HA the IP address: its automatic search did not find
   the pump.
7. Undo step 5, and cut the controller's power again.

### Local control without the cloud (parked)

The user wants the pump to work with no cloud at all, not even at start-up.
On 2026-12-21 the user parked this and kept `heat-pump-gate`. These are the
findings and the options.

- A stand-in for the cloud is not possible. The pump's first message to
  `module-eu.msmartlife.net:28443` is encrypted with a key that only the
  module and Midea have (see the gate above).
- **Modbus RTU** gives the pump's data and controls with no keys. Midea
  M-Thermal units use slave 1, 9600 8N1. The published register maps
  include on/off (0), mode (1), setpoints (2), water in and out (104, 105),
  outdoor (107) and tank (115), and also power, energy and error codes.
  Sources:
  [ha-midea-thermal-arctic](https://github.com/gompper/ha-midea-thermal-arctic),
  [Mosibi/Midea-heat-pump-ESPHome](https://github.com/Mosibi/Midea-heat-pump-ESPHome),
  [kosner-aerotermia-esphome](https://github.com/eibidia/kosner-aerotermia-esphome).
  - The KJRH-120F controller has no Modbus terminals. Its terminal block
    has A and B, E, and X and Y (also labelled D1 and D2). The cable from
    the unit has four wires and a shield.
  - On Kosner's sister model, the Modbus terminals (H1, H2) are on the
    control board in the outdoor unit, next to the controller's terminals
    and a 12 V supply. The outdoor unit is on the attic terrace.
  - The user does not want to open the outdoor unit: the maintenance
    company could blame it for a fault. The plan is to ask them, at a
    6-monthly maintenance visit, to connect a two-wire cable to H1/H2 and
    run it indoors. An ESP32-C3 with ESPHome reads it there.
  - Parts: the user's ESP32-C3 and a TTL to RS-485 module with automatic
    direction control (VCC, TXD, RXD, GND; MAX13487-type, 3.3 V and 5 V).
    Power the module from the ESP's 3V3 pin, not 5 V: the ESP's pins take
    only 3.3 V. Its 接大地 terminal ("to earth") is the ground of its surge
    diodes: connect it to the shield, or leave it free. H1/H2 polarity
    differs between Midea documents: if the pump does not answer, swap A and
    B.
- **Replace the controller's WiFi module with an ESP32.** The module is the
  small board with a QR code on the controller's board. It passes the same
  C3 messages that `midea-local` builds, over a serial line with no
  encryption. So an ESP in its place needs no cloud and no keys, and it is
  indoors. It is reversible: put the original module back before a
  maintenance visit. Nobody has published this for these heat pumps, so it
  needs development, and the connector's pins must be measured first.
- `tgenov/ha-iletcomfort` is not an option: it only works through the cloud.
