# Flash Tuya devices to ESPHome over WiFi

This guide replaces the cloud firmware of a Tuya WiFi device with ESPHome,
with no soldering and no opening of the case. It uses
[UnTuyaOS3](https://github.com/tuya-cloudcutter/UnTuyaOS3) to write an
ESPHome "kickstart" image, then installs the device's config from this repo.
The Pressman thermostats were done this way. `docs/devices.md` lists each
flashed device.

Flash only devices you own, on your own network. A flash that fails can
leave a device that only serial flashing recovers.

## Check the device first

1. **Find the chip.** Look up the module (for example a T1-3S is a Beken
   BK7238) from photos, the FCC ID or the board list in the
   [LibreTiny docs](https://docs.libretiny.eu/). UnTuyaOS3 supports three
   platforms:

   | Platform | Chips | Kickstart image on the release page |
   | --- | --- | --- |
   | `T1` | BK7238 (Tuya T1 modules) | `kickstart-bk7238-tuya-<date>.ota.ug.bin` |
   | `BK7231N` | BK7231N (CB2S, CB3S, WB3S…) | `kickstart-bk7231n-tuya-<date>.ota.ug.bin` |
   | `RTL8720CF` | RTL8720CF (WBR3, CBU…) | None as `.ug.bin` (v26.10.06). Find out which file UnTuyaOS3's signature check accepts before you use one. |

   Confirmed here on TuyaMCU thermostats: `T1` with Tuya firmware 3.0.22,
   and `BK7231N` (CB3S) with firmware 3.1.17. In ESPHome the board is
   `t1-3s` or `cb3s`. The rest of the config is the same.

2. **Check the firmware.** In the Smart Life app, open the device's *Device
   information* and *Device update*. Note the main module version. Compare it
   with the
   [UnTuyaOS3 compatibility wiki](https://github.com/tuya-cloudcutter/UnTuyaOS3/wiki/Device-Compatibility).
   Turn *Auto Upgrade* off: an update can move a device past the working
   range.
3. **Find out the device type.** Most thermostats, heaters and dimmers use a
   *TuyaMCU*: a second chip runs the device and talks to the WiFi module over
   UART. ESPHome then uses the `tuya:` component. Simple plugs and bulbs
   drive GPIOs directly.
4. **Check that ESPHome supports the board.** The board id must exist in the
   pinned ESPHome image. Run `scripts/check-esphome.sh --compile <name>` on a
   first draft of the config.

Known BK7238 limits (LibreTiny issues):

- **#385:** enabling BLE erases the bootloader on every boot. Never enable
  BLE on a BK7238.
- **#393:** GPIO edge interrupts do not fire. `pulse_counter`, `hlw8012` and
  `BL0937` (power metering) do not work.

## Get the tool and the image

1. Clone UnTuyaOS3. Read its scripts before you run them: it is third-party
   code that needs network-admin rights. Commit `14b56c3` was reviewed. It
   only scans WiFi, joins the device's open AP, and sends the image to that
   device.

   ```bash
   git clone https://github.com/tuya-cloudcutter/UnTuyaOS3
   ```

2. Download the kickstart image for the platform from the official
   [esphome-kickstart releases](https://github.com/libretiny-eu/esphome-kickstart/releases).
   Put it in `<fw>/<platform>/`, for example `<fw>/T1/`.
3. Check its SHA-256 against the digest GitHub publishes:

   ```bash
   gh api repos/libretiny-eu/esphome-kickstart/releases/latest \
     --jq '.assets[] | "\(.digest) \(.name)"'
   sha256sum <fw>/T1/*.bin       # macOS: shasum -a 256
   ```

   Do not use the images bundled in UnTuyaOS3 without this check. Its
   BK7238 image (dated 10-01) is in no upstream release.

## Flash the kickstart image

Put the device into AP pairing mode first: the WiFi icon blinks slowly, and
an open `SmartLife-XXXX` network appears. Pairing mode also unbinds the
device from Smart Life. The AP turns off after about 3 minutes, so be ready
before you start it.

The flashing machine must be close to the device. At -75 dBm the link was
unusable. At -60 dBm it worked. If the device is far away, bring it to the
machine. For the Pressman thermostats, the front unit (WiFi module, MCU and
settings) fits any base. Switch off the breaker of the nearby base, fit the
front unit, switch the breaker back on, and flash. The device keeps its
name and config when it goes back to its own base.

Check that the AP you flash is the device in front of you, and check its
module before you pick the image. Units of the same model can carry
different WiFi modules. Five Pressman thermostats were bought together:
four have a T1-3S (BK7238, Tuya firmware 3.0.22, MAC prefix BC:35:1E), and
the main bedroom has a CB3S (BK7231N, firmware 3.1.17, MAC prefix
38:A5:C9). Upstairs, the main bedroom's AP was in range of a bedroom whose
own AP was too weak, so the wrong unit was probed at first. Run
`scripts/tuya-ap-devinfo.py`, and flash only when the product key, the
firmware and the module all match the image. The Tuya firmware version
points to the module type: compare it with the compatibility wiki, then
confirm by reading the module's marking.

### From the Linux machine (`wlan0`)

This uses UnTuyaOS3's Docker image on the spare `wlan0`. The wired network
stays up.

1. Build the image: `docker build -t untuyaos3 <UnTuyaOS3 clone>`.
2. Check that exactly one open network ends in `-XXXX`. UnTuyaOS3 joins the
   first open match, which could be a neighbour's device.

   ```bash
   nmcli -f SSID,BSSID,SECURITY,SIGNAL dev wifi list ifname wlan0 --rescan yes
   ```

3. Optional: read the device info before you flash. Join the AP, run the
   read-only probe, then leave:

   ```bash
   nmcli con add type wifi ifname wlan0 con-name tuya-probe ssid SmartLife-XXXX \
     ipv4.never-default yes ipv4.ignore-auto-dns yes connection.autoconnect no
   nmcli con up tuya-probe
   docker run --rm --network host -v "$PWD/scripts:/s:ro" --entrypoint python3 \
     untuyaos3 -I /s/tuya-ap-devinfo.py /app
   nmcli con delete tuya-probe
   ```

4. Take `wlan0` from NetworkManager, flash, and give it back:

   ```bash
   nmcli dev set wlan0 managed no
   docker run --rm --network host --cap-add NET_ADMIN --cap-add NET_RAW \
     --device /dev/rfkill -v <fw>:/app/custom-firmware:ro untuyaos3 \
     -i wlan0 -p T1 -f <image file name>
   nmcli dev set wlan0 managed yes
   ```

   Success ends with "Uploading … 100.0%". The message "OTA upload
   completed, but we didn't get a final confirmation packet" is normal. Do
   not use `-v`: in verbose mode the script reports "Socket timed out" even
   after a complete upload.

### From a Mac (untested)

Docker on macOS runs in a VM and cannot use the Mac's WiFi. Run UnTuyaOS3's
Python flasher natively instead, and join the device's AP from the WiFi
menu. These steps were not tested yet. `sslpsk3` builds from source and
needs OpenSSL headers.

1. Install the tools and the Python requirements:

   ```bash
   brew install python openssl@3
   cd <UnTuyaOS3 clone>
   "$(brew --prefix)/bin/python3" -m venv venv
   . venv/bin/activate
   CFLAGS="-I$(brew --prefix openssl@3)/include" \
   LDFLAGS="-L$(brew --prefix openssl@3)/lib" \
     pip install -r requirements.txt
   ```

2. Turn off *Auto-Join* for your usual WiFi networks while you flash. Else
   macOS leaves the SmartLife AP because it has no internet.
3. Put the device into AP mode. Join `SmartLife-XXXX` from the WiFi menu.
   Check that the Mac got a 192.168.176.x address:
   `ipconfig getifaddr en0`.
4. Optional: read the device info. macOS may ask to let the terminal find
   devices on the local network. Allow it.

   ```bash
   python3 <this repo>/scripts/tuya-ap-devinfo.py .
   ```

5. Flash: `python3 scripts/ap-ota.py <fw>/T1/<image file name>`.
6. Turn *Auto-Join* back on afterwards.

## Get the kickstart device onto the IoT WiFi

1. Wait for the `kickstart-<chip>-tuya` AP, for example
   `kickstart-bk7238-tuya`. It appeared about 15 s after the upload on two
   thermostats. Three others did not reboot by themselves. If no AP appears
   within 2 minutes, switch the device's power off for 10 s. The AP then came
   up within 10 s.
2. Give it the IoT WiFi credentials (`ElTallerIoT2.4GHz`, from
   `.secrets/esphome.yaml`):
   - **Any OS:** join the kickstart AP and open <http://192.168.4.1>. Pick
     the network, enter the password, and save.
   - **Linux, scripted:** join with a temporary profile that never takes the
     default route, then call the portal. It accepts only GET on
     `/wifisave`. POST returns 404.

     ```bash
     nmcli con add type wifi ifname wlan0 con-name kickstart-tmp \
       ssid kickstart-bk7238-tuya ipv4.never-default yes \
       ipv4.ignore-auto-dns yes connection.autoconnect no
     nmcli con up kickstart-tmp
     curl -G --data-urlencode "ssid=ElTallerIoT2.4GHz" \
       --data-urlencode "psk@-" http://192.168.4.1/wifisave   # password on stdin
     nmcli con delete kickstart-tmp
     ```

3. Find the device on the LAN:
   `avahi-resolve -4 -n kickstart-bk7238-tuya.local`
   (macOS: `dns-sd -G v4 kickstart-bk7238-tuya.local`). The T1 units joined
   within a minute. The CB3S (BK7231N) unit took about 10 minutes and did
   not answer meanwhile, with no AP either. Wait, then sweep the LAN and
   look for its MAC:
   `for i in $(seq 1 254); do (ping -c1 -W1 192.168.1.$i >/dev/null &); done; sleep 3; ip neigh | grep -i <mac prefix>`.

From here on, the device is on the LAN. Run the rest from the Linux machine,
which holds `.secrets/`.

## Install the device's config

1. Create `esphome/<name>.yaml` from a similar device. Add
   `api_key_<name>` to `esphome/secrets.example.yaml`, then run
   `scripts/init-secrets.sh`. `<name>` is the hostname: never change it after
   the install. The repo is public, so name rooms without people's names.
2. Install it once without OTA encryption. The kickstart firmware predates
   encrypted OTA, so the ESPHome client refuses to upload. Copy `esphome/`
   to a temporary folder, put the real secrets in it, and change
   `common/base.yaml` there to `encryption: {allow_plaintext_upload: true}`.
   Then run the pinned ESPHome image as `scripts/flash-esphome.sh` does,
   with `run /config/<name>.yaml --no-logs --device <ip>`. Delete the
   folder afterwards. Never commit that option.
3. From then on, `scripts/flash-esphome.sh <name>` works with encrypted OTA.
4. Add the device to HA. HA discovers it, or use the ESPHome config flow
   with `<name>.local` and the API key.
5. Commit, push and run `scripts/deploy.sh`.

## TuyaMCU devices

- **UART.** On the T1-3S, the MCU sits on UART1 (`TX1`/`RX1`). Keep the
  logger on `UART2`. The Pressman MCU runs at 9600 baud. Some MCUs use
  115200.
- **Datapoints.** The `tuya:` component logs every datapoint (DP) at boot,
  for example with `esphome logs`. Change one setting at a time on the
  device and watch which DP changes. Record the map in the config header.
- **Time.** An MCU that lost its clock sends `LOCAL_TIME_QUERY`. The
  Pressman MCU then resets the WiFi module about 10 s after each boot. Give
  the `tuya:` component a `time_id` (SNTP) on every TuyaMCU device.
- **WiFi icon.** The firmware reports "cloud connected" (status 0x04) only
  while an API client is connected. The device's WiFi icon blinks until HA
  connects.
- **Climate.** The `tuya` climate writes its `active_state` datapoint when HA
  changes the mode. Do not point it at a read-only state datapoint. Map such
  datapoints to sensors with `on_datapoint_update` instead.

## Recovery

- There is no WiFi backup of the Tuya firmware. Going back to Smart Life
  needs a serial dump taken before the flash.
- A broken transfer during the upload leaves the Tuya firmware in place:
  the device checks the image before it installs it. Retry.
- A device that is dead after the upload needs serial flashing with
  `ltchiptool`. That means opening it. For mains devices, switch off at the
  breaker and flash on the bench from the adapter's 3.3 V only.
- Once a device runs ESPHome, `git revert` plus
  `scripts/flash-esphome.sh <name>` rolls back a config change.
