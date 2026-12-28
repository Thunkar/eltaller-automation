# Services

Every service on the NAS runs from `compose.yaml` as the `eltaller` stack.
git holds how each
service runs. Each app keeps its own settings and data in its data folder,
which `scripts/deploy.sh` never touches.

| Service | URL on the LAN | Data on the NAS | Settings managed in |
|---|---|---|---|
| Home Assistant | http://ha.local (port 8123) | `/volume2/docker/eltaller/homeassistant` | git (`homeassistant/`) + HA UI (`.storage`) |
| ESPHome | none: in the HA sidebar, for admins. See "ESPHome dashboard" below | `/volume2/docker/eltaller/esphome` | git (`esphome/`) |
| Frigate | http://frigate.local (port 8971), with login | `/volume2/docker/frigate` (database), recordings in `/volume3/surveillance` | git (`frigate/config.yml`) + Frigate UI (zones, masks: written to that file) |
| MQTT (`mqtt`) | none: `127.0.0.1:1883`, used by HA and Frigate only | none | git (`compose.yaml`) |
| Camera cloud (`camera-cloud`) | none: the garage camera's gateway, at `192.168.1.250` on the LAN | none | git (`camera-cloud/`). See `docs/devices.md`, *Garage camera* |
| Heat pump gate (`heat-pump-gate`) | none: the heat pump's gateway, at `192.168.1.249` on the LAN | none | git (`heat-pump-gate/`). See `docs/devices.md`, *Heat pump* |
| Matter server | none: localhost only, used by HA | `/volume2/docker/matter-server` | HA (*Settings → Devices*) |
| Prusa Connect | http://prusa.local (port 8080), on the LAN only, with login | `/volume2/docker/prusa-connect` (accounts, printers, print files) | git (`compose.yaml`) + Prusa Connect UI. See "3D printer" below |
| Jellyfin | http://jellyfin.local (port 8096) | `/volume2/docker/jellyfin/{config,cache}`, media in `/volume3/media` | Jellyfin UI |
| qBittorrent | http://qbittorrent.local (port 9865) | `/volume2/docker/qbittorrent/config`, downloads in `/volume3/media/downloads` | qBittorrent UI |
| Sonarr | http://sonarr.local (port 8989) | `/volume2/docker/sonarr/config`, shows in `/volume3/media/tv` | Sonarr UI |
| Radarr | http://radarr.local (port 7878) | `/volume2/docker/radarr/config`, films in `/volume3/media/movies` | Radarr UI |
| Prowlarr | http://prowlarr.local (port 9696) | `/volume2/docker/prowlarr/config` | Prowlarr UI |
| Jackett | http://jackett.local (port 9117) | `/volume2/docker/jackett/config` | Jackett UI |
| FlareSolverr | none: used by Prowlarr and Jackett only | none | nothing to set |
| Seerr | http://seerr.local (port 5055) | `/volume2/docker/seerr/config` | Seerr UI |
| Music Assistant | http://music.local (port 8095) | `/volume2/docker/music-assistant` | Music Assistant UI |
| PO token provider (`bgutil-pot`) | none: `127.0.0.1:4416`, used by Music Assistant only | none | nothing to set |
| Immich | http://immich.local (no port on the NAS: only Caddy reaches it) | originals in `/volume1/archive/memories/photoLibrary`, the rest in `/volume2/docker/immich` | git (`immich/config.yaml`) + Immich UI (accounts, albums) |
| Assistant | none: `127.0.0.1:8094`, used by HA only | none: stateless | git (`assistant/`) + HA UI (agent, pipeline, exposed entities). See `docs/assistant.md` |
| Agent | none: two Telegram chats | `/volume2/docker/agent` (memory, skills, jobs, conversations) | git (`agent/`) + the agent itself. See `docs/agent.md` |
| Voice Incubator | http://voiceincubator.local (port 8099), on the LAN only, with no login | `/volume2/docker/voice-incubator` (commands, names, sessions, models downloaded again if lost) | Voice Incubator UI + git (`compose.yaml`, `esphome/voice-livingroom.yaml`). See `docs/assistant.md` |
| Files (FileBrowser) | http://files.local (no port on the NAS: only Caddy reaches it) | `/volume2/docker/files` (database and cache, rebuilt if lost); serves `/volume1/archive/documents` | git (`files/config.yaml`) + 1Password (the login) |
| The game (`dangerous-inclinations`) | none: only Caddy reaches it | saved and recorded games, in the Docker volumes `eltaller_game-redis` and `eltaller_game-recordings`, not backed up | the game's repo (images) + git (`compose.yaml`). See "The game" below |
| Portainer | http://portainer.local (no port on the NAS: only Caddy reaches it) | `/volume2/docker/portainer` | Portainer UI |
| mDNS names (`mdns`) | none: announces the `.local` names, from `192.168.1.252` | none | git (`mdns/`, `caddy/local/`). See "Local names" below |
| DNS and DHCP (`dnsmasq`) | none: `192.168.1.181`, port 53 | leases, in the Docker volume `eltaller_dnsmasq` | git (`config/`). See "DNS and DHCP" below |
| Reverse proxy (`caddy`) | none: `192.168.1.251` | certificates, in the Docker volume `eltaller_caddy` | git (`caddy/`) + 1Password (the names for outside). See "Reverse proxy" below |
| Firewall | none: keeps Jellyfin, the agent and Prusa Connect off the LAN and the NAS | none | git (`firewall/`, `compose.yaml`) |
| Deployer | none: watches `main` on GitHub, reports to Telegram | `/volume2/docker/deployer` (checkout, copy of the secrets), not backed up | git (`deployer/`). See *Deploying* in `README.md` |
| Backup | none: reports to HA | `/volume2/docker/restic` (cache, state) | git (`backup/`, `terraform/`) |

## Shared folders

Besides `docker` (service data, on `/volume2`), the NAS has three shared
folders. Their paths are `NAS_ARCHIVE_DIR`, `NAS_MEDIA_DIR` and
`NAS_SURVEILLANCE_DIR` in `config/variables.env`.

| Shared folder | Holds | Backed up |
|---|---|---|
| `/volume1/archive` | the family's own files | yes, as a whole |
| `/volume3/media` | Jellyfin's library and qBittorrent's downloads | no: it can be downloaded again |
| `/volume3/surveillance` | Frigate's recordings, clips and snapshots | no: Frigate deletes them after a few days |

`media` holds three folders. They must stay in one shared folder: Sonarr
and Radarr hardlink each finished download into the library, and a hardlink
can't cross shared folders.

- `downloads/`: qBittorrent's downloads, one folder per category (`tv/`,
  `movies/`). Jellyfin doesn't read it.
- `tv/`: shows, one folder per show, managed by Sonarr.
- `movies/`: films, one folder per film, managed by Radarr.

`archive` holds one folder per kind of file:

- `memories/`: photos and videos only, in `photoLibrary/`, which is
  Immich's (see Immich below).
- `documents/`: important documentation.
- `code/`: old code repositories. Each keeps its git name.

Name new folders in camelCase (`photoArchive`, `elegooMars`). This applies
to the shared folders and the two levels below them. Deeper folders, such
as events inside a year, keep their own names. Shared folders are renamed in
DSM (*Control Panel → Shared Folder → Edit*), never with `mv`.

Add a new kind of file as a new folder inside `archive`, not as a new
shared folder. The backup keeps covering it, and its list of sources stays
the same (see *Changing it* under Backup).

## DNS and DHCP

`dnsmasq` on the NAS is the house's only DNS server and only DHCP server. Its
settings are in `config/templates/dnsmasq/dnsmasq.conf.tmpl`.

- **Addresses.** Each device in `config/devices.toml` gets its fixed address.
  The others get a free one.
- **Names.** Each device has the name `<name>.ehome`. dnsmasq sends other
  names to Cloudflare.
- **IPv6.** Devices make their own addresses. The router announces the prefix
  and the way out, because only it knows both. The NAS and the router both
  announce the NAS as the only DNS server, with its link-local address. That
  address stays the same when Digi changes the prefix.
- **Internet blocks.** The router blocks the devices with `internet = false`:
  their traffic goes through it, not through the NAS.

To add or change a device, edit `config/devices.toml`. Merge the
change for its address, and run `scripts/router-sync.sh --apply` for its block.

**When the NAS is off,** names don't resolve, so the internet looks dead in
the whole house, and new devices get no address. The NAS starts by itself
after a power failure (*Control Panel → Hardware & Power → General*).

**After a router reset,** run `scripts/router-sync.sh --apply`. It turns the
router's DHCP servers off again: two DHCP servers give out conflicting
addresses. It also makes the router announce the NAS as the DNS server,
instead of Digi's servers.

### Give DHCP back to the router

Do this if the NAS will be off for a long time.

1. If the NAS is on, stop its server: `docker stop dnsmasq`.
2. Run `scripts/router-sync.sh --dhcp-on`. The script needs 1Password, and so
   a computer with working DNS (set it to 1.1.1.1). Without the script, open
   http://192.168.1.1 and go to *Red local → LAN*. Turn on *Servidor DHCP*
   under IPv4 and *Servidor DHCPv6* under IPv6. In the DHCPv6 form, also
   choose *DNS Address Through*.
3. Reconnect each device to the WiFi. Until then it keeps the NAS as its DNS
   server.

The router keeps the fixed addresses it had on 2026-12-19. It doesn't know
the devices added later.

To go back to the NAS, run `scripts/router-sync.sh --apply`, then
`docker start dnsmasq`.

## Reverse proxy

Caddy is the house's only reverse proxy. It has its own address on the LAN,
`192.168.1.251`, and serves two separate groups of names:

- `http://<name>.local`, on port 80, for the LAN. See *Local names*.
- The names on the house's domain, on port 8443, for the internet. See
  *Access from outside*.

The router forwards only port 8443, and a `.local` name gets nothing there.
Each component has one job: Caddy is the proxy, `mdns` announces the `.local`
names, and `dnsmasq` is the DNS and DHCP server. DSM does none of them.

Caddy has its own address because DSM's nginx holds ports 80 and 443 on the
NAS, and because Docker on DSM hides each client's address behind a published
port. It reaches the services over a private Docker network, where the NAS
is `172.30.0.1`. So a service must listen on that address or on all of them.
The NAS itself can't reach Caddy's LAN address, because of how macvlan works.
The other devices can.

## Local names

On the LAN, each service with a web page has a `<name>.local` address, such
as `http://sonarr.local`. `caddy/local/sites.caddy` lists them, with the port
of each service. To add a name, add a block there and deploy.

The `mdns` service reads that file and announces each name with Caddy's
address. Devices resolve the names over mDNS, not over DNS. It runs its own
Avahi at `192.168.1.252`, apart from DSM's.

- Each name has Caddy's IPv4 address only. Linux clients keep only one of
  an IPv4 and an IPv6 answer, so an IPv6 address where nothing listens made
  their connections fail at random.
- `http://echo-livingroom.local`, `http://echo-kitchen.local`,
  `http://echo-mainbedroom.local` and `http://echo-attic.local` open the
  Echos' settings pages. Each browser logs in once per address, with the
  Echo's action button. The Echo Pop in the attic has none: press both volume
  buttons together, briefly.
- `http://dsm.local` opens DSM. DSM announces its own name, `vault.local`,
  by itself, and that name doesn't go through Caddy.

## Access from outside

Caddy receives the traffic from the internet and sends each name to its
service on the NAS. The names belong to the house's domain. Most are under
one subdomain, such as `app.sub.example.com`. The names and the services behind
them stay out of this public repo. They are in the `caddy` item in
1Password:

| Field | Holds |
|---|---|
| `zone` | the domain at OVH, such as `example.com` |
| `subdomain` | the part before it, such as `sub` |
| `extra-names` | names outside the subdomain, separated by spaces, such as `shop` for `shop.example.com` |
| `sites` | one block for each service, as below |

```
app.sub.example.com {
	import service 8000
}
```

`service` takes the service's port on the NAS. A service on an internal
Docker network that Caddy shares has no port on the NAS. Its block uses
`reverse_proxy <container>:<port>` instead.

- **Path.** The router forwards port 443 to Caddy's port 8443
  (`CADDY_HOST`).
- **DNS.** Caddy keeps the record `*.<subdomain>` and one record for each
  extra name at OVH equal to the house's public IPv4 address. There is no
  IPv6 record. Caddy replaces the address of any name in `extra-names`, so
  never put there a name that another site uses.
- **Certificate.** Caddy gets one wildcard certificate from Let's Encrypt and
  renews it. Public certificate logs show the wildcard, not the names. Each
  extra name gets a certificate of its own, and the logs show that name.
- **Other names.** Caddy closes the connection.
- **OVH key.** It is in the `ovh` item, and it can change only this domain's
  zone.

To add, change or remove a service, edit `sites` in 1Password and run
`scripts/push-secrets.sh --deploy`. For a name outside the subdomain, edit `extra-names`
too.

### Client certificates

HA, Immich and FileBrowser require a certificate of each device, before
their login pages. Without one, Caddy refuses the connection. Jellyfin and
the game don't ask, and the `.local` names never ask.

- `caddy/clients/ca.pem` is the authority. Its key is in the `client-ca` item
  in 1Password.
- `caddy/clients/devices/` has one certificate for each device. The device's
  own file, with its key, is in the item `client-cert-<device>`.
- Caddy accepts a certificate only if the authority signed it and its file
  is in `caddy/clients/devices/`. To shut out a lost device, delete its file
  and deploy.
- To require certificates for a service, add `import client-cert` to its
  block in `sites`.

To add a device, run `scripts/client-cert.sh <device>`, commit the new file
and deploy. Then install the certificate on the device. On Android:

1. In the 1Password app, open `client-cert-<device>`. Copy the password, and
   save the `.p12` file to the phone.
2. In Android's settings, search for *Install a certificate*. Choose *VPN & app
   user certificate*, then the file, and paste the password.
3. Open the app or the browser. When it asks for a certificate, choose
   `eltaller <device>`.
4. Delete the `.p12` file from the phone.

On a Mac, open the `.p12` file to add it to the login keychain, then
choose the certificate in Safari when it asks.

Device certificates last 5 years. `openssl x509 -enddate -noout -in <file>`
shows the last day.

## ESPHome dashboard

The dashboard can reflash every ESPHome device, so it is reachable only
through HA. ESPHome listens on the NAS's localhost (`compose.yaml`). HA
serves the dashboard in the sidebar, under its own address
(`configuration.yaml`, `ingress`). The dashboard then asks for its own login:
user `admin`, password in the `esphome` item in 1Password.

HA does this with `ingress`, vendored in
`homeassistant/custom_components/ingress` from
[lovelylain/hass_ingress](https://github.com/lovelylain/hass_ingress) 1.4.0
(commit 6c88cc7), with no local changes. It lets a request through only with
two cookies:

- The panel's token. HA gives it only to admins.
- A session, which HA gives only to a logged-in user. It expires 5 minutes
  after its last use.

Never set `static_token`: it opens the panel without an HA login. To update
the integration, copy a newer release's `custom_components/ingress` over it.

## Frigate

Frigate records the garage camera and detects people in its video. The
camera is in `docs/devices.md` (*Garage camera*).

- **Recording:** every second of the main stream, kept for 3 days, in
  `/volume3/surveillance`. Clips of alerts and detections stay longer, with
  Frigate's default retention. To keep a clip, export it in Frigate's UI.
- **Detection:** the camera's low-resolution stream, with the bundled
  OpenVINO model on the iGPU. Frigate tracks only `person`.
- **Camera connection:** go2rtc, inside Frigate, opens one connection per
  camera stream. Frigate and HA's live view read its restream on
  `127.0.0.1:8554`. The camera's password reaches Frigate as an environment
  variable (`GARAGE_CAMERA_PASSWORD`), never in `frigate/config.yml`.
- **HA:** the Frigate integration (vendored in
  `homeassistant/custom_components/frigate` from
  [frigate-hass-integration](https://github.com/blakeblackshear/frigate-hass-integration)
  v5.16.0) connects to `http://127.0.0.1:5005`, Frigate's API without login
  (port 5000 in the container: DSM's web UI holds 5000 on the NAS).
  It also needs the MQTT integration, connected to the `mqtt` broker on
  `127.0.0.1:1883`. To update the integration, copy a newer release's
  `custom_components/frigate` over it.
- **Config:** `frigate/config.yml`, checked by `scripts/check-frigate.sh`
  on each deploy and in CI. Frigate's UI writes zones and masks to the same
  file on the NAS: run `scripts/pull-from-nas.sh` and commit before the next
  deploy.
- **Backup:** the database in `/volume2/docker/frigate` is backed up with
  the docker folder. The recordings are not.

### Setting it up

1. In DSM, create the shared folder `surveillance` on volume 3. Turn off
   its recycle bin: Frigate deletes old recordings all the time.
2. Create Frigate's data folder. Synology's Docker doesn't create
   bind-mount folders:

   ```sh
   mkdir -p /volume2/docker/frigate
   ```

3. Add the camera's password to the `garage-camera` item in the `eltaller`
   vault, as the field `password`. Deploy.
4. Read the admin password that Frigate makes on its first start, and save
   it in 1Password:

   ```sh
   docker logs frigate 2>&1 | grep -A2 -i password
   ```

5. In HA, add the MQTT integration with the broker `127.0.0.1`, port 1883,
   and no login. Then add the Frigate integration with the URL
   `http://127.0.0.1:5005`.

## 3D printer

[Prusa Connect](https://github.com/prusa3d/prusa-connect), Prusa's own
server, runs on the NAS for the Prusa MK4S. The printer connects to it
instead of Prusa's cloud. It is in beta: read the release notes before you
merge an update.

- **Addresses:** http://prusa.local for browsers. The printer connects to
  `192.168.1.181:8080`, because it can't resolve `.local` names. The
  connection has no encryption, so keep the port on the LAN.
- **Settings:** in `compose.yaml` (`prusa-connect`). The setup wizard and the
  UI keep theirs in the data folder. The firewall service keeps the server
  and its extensions off the LAN and the NAS, but not off the internet.
- **Updates:** Renovate proposes each new image. The server's *Updates* page
  can check a new release against the database first, but can't install it: the
  image does that.
- **Extensions:** the *Extensions* page reads Prusa's marketplace.
  PrusaSlicer 3 can send prints to the server with *PrusaSlicer 3 Connector*.
  An extension that needs a port of its own, such as the one for
  PrusaSlicer 2, also needs that port in `compose.yaml`. One that opens
  connections to devices on the LAN doesn't work, because of the firewall.
- **HA:** the `prusa_connect` integration, vendored in
  `homeassistant/custom_components/prusa_connect` from
  [prusa-connect-homeassistant](https://github.com/prusa3d/prusa-connect-homeassistant)
  v0.1.1, with no local changes. To update it, copy a newer release's folder
  over it.
- **Voice:** `sensor.3d_printer` (`homeassistant/packages/printer_3d.yaml`)
  holds the status as one phrase. Voice Incubator answers "¿cómo va la
  impresora?" with it, and Claude reads it too. Voice can't pause or stop a
  print: HA's buttons are not exposed to Assist.
- **Backup:** the server copies its databases, settings and extensions every
  day and before each start, into `config/config.d/upgrade/backups`. The nightly
  backup takes those copies and the print files (`storage/`), not the live
  databases. To restore, stop the server and put the data folder back. Then
  choose a copy from the list:

  ```sh
  cd /volume2/docker/eltaller && docker compose stop prusa-connect
  docker compose run --rm --entrypoint /prusa_connect prusa-connect backup list
  docker compose run --rm --entrypoint /prusa_connect prusa-connect backup restore <id>
  docker compose up -d prusa-connect
  ```


### Setting it up

The printer needs firmware 6.4.0 or later.

1. Before the first deploy, create the data folder as the NAS user.
   Synology's Docker doesn't create bind-mount folders:

   ```sh
   mkdir -p /volume2/docker/prusa-connect
   ```

2. In Prusa's cloud, open the printer's settings and download its
   configuration file. It brings the printer back to the cloud, if you want
   to go back. It holds a token: keep it private.
3. Read the setup code, open http://prusa.local and enter it:

   ```sh
   docker logs prusa-connect 2>&1 | grep -A5 'setup code'
   ```

   Choose that everybody signs in, and that you approve each printer. Leave
   the port at 8080 and the encryption off. Save the account in 1Password.
4. In http://prusa.local/printers/add, download `prusa_printer_settings.ini`
   to a USB drive.
5. On the printer, go to *Settings → Network → Prusa Connect*. Choose *Load
   Settings*, then *Add Printer to Connect*. Approve the code on the web page.
6. In HA, add the integration *Prusa Connect (on-premise)*. Choose *Connect to
   a server*, with the address `http://192.168.1.181:8080`, and pair with a code.
   The `read` permission is enough for the sensors. `operate` adds the
   buttons that pause, resume and stop a print.
7. In the integration's options, turn off the web app in the sidebar. The
   login doesn't work inside HA's page.
8. In HA, go to *Settings → Voice assistants → Expose* and remove every entity
   of the printer except *3D printer*. HA exposes new temperature
   sensors by default, and the next deploy refuses to run while they are
   exposed (docs/voice.md).

## Matter server

- matterjs-server, the successor of the archived python-matter-server. HA's
  Matter integration connects to it at `ws://127.0.0.1:5580/ws`.
- Its data folder holds the Matter fabric (keys and paired devices). Back it
  up: without it, every Matter device must be reset and paired again.
- Its API has no authentication, so it listens on 127.0.0.1 only.
- It needs IPv6 on the NAS's LAN interface. In DSM, *Control Panel → Network
  → Network Interface → LAN → Edit → IPv6*: Link-Local Only is enough for
  WiFi devices and doesn't give the NAS a public IPv6 address.
- No recurring internet access: `DISABLE_OTA` and `DCL_OFFLINE` are on.
  Device firmware updates over Matter are off. Turn `DISABLE_OTA` off for a
  while to update devices.
- The NAS has no Bluetooth, so new devices are paired from the HA app on a
  phone. See `docs/devices.md`.

## Jellyfin

- Runs as the NAS user (`1026:100`), which owns the config and media.
- Hardware transcoding uses Intel Quick Sync through `/dev/dri`. It's set in
  *Dashboard → Playback → Transcoding*.
- It has a Docker network of its own. The `firewall` service stops it from
  opening connections to the LAN, the NAS and the other services. It still
  reaches the internet, for metadata and subtitles.
- It sees only `movies/` and `tv/`, not `downloads/`. It can write to them,
  to delete films and to save subtitles.
- Two libraries: *Films* on `/media/movies` and *Shows* on `/media/tv`.
  Never add `/media` itself: it holds `downloads/`, so every film would
  show twice, once as the download and once as the hardlinked copy.
- Titi's account can open only the libraries listed in its access
  settings (*Dashboard → Users → Titi → Access*). Add each new library
  there too.
- Before a major upgrade, read the release notes. Database migrations can't
  be undone except by restoring a backup of `config/`.

## Music Assistant

Plays YouTube Music on the speakers. HA's `music_assistant` integration
connects to it at `http://127.0.0.1:8095` and shows each of its players as
a media player.

- Runs as the NAS user, with host networking. Players fetch the music from
  its stream server on port 8097.
- **Players:** the four Echos are Sendspin players at `192.168.1.7:28928`
  (living room), `192.168.1.229:28928` (kitchen), `192.168.1.118:28928`
  (main bedroom) and `192.168.1.76:28928` (attic), which are set under the
  Sendspin provider's manual IP addresses. Music Assistant must be paired
  with an Echo before it can play there. Pair it with the Echo's token: in
  HA, the diagnostic entity *Sendspin pairing token* of the Echo, which is
  disabled by default. Leave the Echo's setting *Music Assistant without
  pairing* off: with it on, anything on the network can play on the Echo.
- **Echo player settings:** *Volume Control* and *Mute Control* follow
  the Sendspin player, on every Echo. Without that, HA's Echo player has
  no volume, and "sube el volumen" goes to the TV. *Don't stop the music*
  is on for the four queues, so similar songs follow a request.
- **Names:** the Echos are *Living room Echo*, *Kitchen Echo*, *Main bedroom
  Echo* and *Attic Echo* in Music Assistant and HA. Their HA players have the
  aliases *Echo salón*, *Echo cocina*, *Echo dormitorio* and *Echo ático*,
  and all have *Echo*. Voice Incubator pairs *Echo* with "del salón", "de la
  cocina", "del dormitorio" or "del ático".
- **PC:** the web player of Firefox on the PC is exposed to HA as
  `media_player.pc`, with the alias *ordenador*. Its HA device is renamed
  *PC*, and the entity has no name of its own: with one, HA puts the
  device's name in front, and Claude's media tool can't find "PC". It exists
  only while Music Assistant is open in that browser. A web player is
  hidden and not exposed to HA by default. Turn on *Expose this player to
  Home Assistant* in its settings. Each browser origin is a separate web
  player: open Music Assistant at the same address each time. If Firefox
  loses the site's data, the player gets a new ID and a new HA entity.
  Don't add the alias *el ordenador*: Voice Incubator then keeps "en el
  ordenador" in the music search.
- **Other players:** the TV is the only other speaker. It plays over
  AirPlay, Chromecast or DLNA. HA's `media_player.smart_tv_pro` is Music
  Assistant's dashboard cast to the TV, not a player, and is disabled.
  The Voice PE is disabled in Music Assistant: its speaker is too poor for
  music. Besides the PC, five Music Assistant players are exposed to
  Assist: the living room Echo's, `media_player.echo_aeocz_f367e0`, the
  kitchen Echo's, `media_player.echo_dot_5_1707f7`, the main bedroom
  Echo's, `media_player.echo_dot_4_04991f`, the attic Echo's,
  `media_player.echo_pop_0a6534`, and the TV's,
  `media_player.smart_tv_pro_2`. The TV's is named *Living room TV
  music*, with the alias *música de la tele*, apart from the TV itself
  (`media_player.living_room_tv`, *Tele*). It has no area, so "pon
  música en el salón" plays only on the living room Echo. Claude plays on
  the TV only when asked.
- **Voice:** Voice Incubator's commands play music without Claude: "pon
  Bomba Estéreo", "pon el disco Mapas en el salón", "pausa", "siguiente",
  "pon el volumen al 25" (`docs/assistant.md`). Claude handles the rest
  with HA's media search tool (`assistant/prompt.md`, *Music*). Each
  music player keeps its own name as an alias (`null`): without it, the
  tool can't find "Living room Echo".
- **Login:** the Login item `music-assistant` in 1Password.
- **YouTube Music** needs a Premium account, a login cookie and a PO
  token. `bgutil-pot` makes the PO tokens, at the source's default URL.
  The cookie expires. When the source reports `401: Unauthorized` or a PO
  token error, give it a new cookie.
- **Cookie alert:** HA reads the source's status every 15 minutes
  (`packages/music.yaml`). When the status is `auth_required`, it alerts
  Grego's phone, then every morning at 09:00 until the cookie is
  replaced. It reads with the long-lived token of the read-only Music
  Assistant account `ha-monitor`, in 1Password at
  `music-assistant/ha-token`. The token expires after a year. When it
  fails, the alert says that the check is failing. To replace it, log in
  to Music Assistant as the admin and create a token for `ha-monitor`.
- Streams are AAC at 256 kbps at most. Three streams at most play at once.

### Setting it up

1. Create the data folder as the NAS user. Synology's Docker doesn't
   create bind-mount folders:

   ```sh
   mkdir /volume2/docker/music-assistant
   ```

2. Deploy. Open http://192.168.1.181:8095 and finish the first setup.
3. Add the YouTube Music source. Export the cookie from a private browser
   window logged in to YouTube Music, then close the window without
   logging out. Logging out ends the cookie.
4. In HA, add the *Music Assistant* integration with
   `http://127.0.0.1:8095`.

## Immich

Phone backup and the family photo gallery, for both phones (Android or
iOS), on one shared account. Its login is in 1Password.

- **Originals:** `archive/memories/photoLibrary/library/<storage label>/`,
  filed by the storage template in `immich/config.yaml`:
  `2025/06-June/PXL_20250601_101500000.jpg`. Immich owns this tree: never
  move, rename or delete files in it by hand. Do it in Immich, which moves
  the file when a date changes. A file whose metadata Immich can't read
  stays in `photoLibrary/upload/`. Open it in Immich and run *Refresh
  metadata* to file it.
- **Hidden photos:** *Archive* (or the PIN-protected *Locked Folder*) hides
  a photo from the timeline. The file stays in the library.
- **Settings** are in `immich/config.yaml`, which locks Immich's admin
  settings page. Accounts, albums and shared links stay in the UI.
- **No machine learning:** the NAS's Celeron has no AVX, so there is no
  face or smart search. The timeline, dates, places and albums work.
- **Video transcoding** uses Intel Quick Sync through `/dev/dri`.
- **Isolated:** the server shares the internal Docker network `immich-web`
  with Caddy, and `immich` with its database and Redis. None of them can
  reach the internet, the LAN or the NAS. The server has no port on the
  NAS, and its new-version check is off.
- **Backup:** the originals are in `archive`. Immich dumps its database to
  `/volume2/docker/immich/backups` at 02:00, before the offsite backup. The
  backup skips the live database, the thumbnails, the transcoded videos and
  Redis, which Immich rebuilds.
- **Updates:** read the release notes first. Update the server, Postgres
  and Valkey images together, as the release's `docker-compose.yml` pins
  them. Renovate only proposes the server.
  A new major version of Postgres can't read the old data. Stop Immich and
  Postgres, and run the same image with the suffix `-upgrade` once on
  `immich/postgres`. It keeps the old data in `<old version>.bak` there.

### Setting it up

1. Create the folders. Synology's Docker doesn't create bind-mount folders:

   ```sh
   mkdir -p /volume2/docker/immich/{postgres,redis,thumbs,encoded-video,profile,backups}
   mkdir /volume1/archive/memories/photoLibrary
   ```

2. Add a Login item `immich` to the `eltaller` vault, with a password
   field `db-password` of letters and digits only. Deploy.
3. Open http://immich.local and create the account. The first account is
   the admin. Save its login in the `immich` item.
4. In *Administration → Users*, set the account's storage label to
   `family`.
5. Add Immich to Caddy with `reverse_proxy immich:2283` (*Access from
   outside*).
6. On each phone, install the Immich app, log in with Caddy's URL, and
   turn on backup for the camera folder. Set the app's battery use to
   *Unrestricted*, or Android stops the background backup.

## Files

FileBrowser Quantum, a web file manager for `archive/documents`. It can
upload, download, rename, move and delete. The rest of `archive` isn't
served. Phones and the Mac use it in the browser, which sends the device's
certificate. It replaced a WebDAV server on 2026-12-21.

- **Login:** the Login item `files` in 1Password, one login for everyone.
  It is the admin account. FileBrowser sets its password again from
  1Password at each start. A session lasts a week.
- **Isolated:** it is on the internal Docker network `files`, with Caddy
  only. It can't reach the internet, the LAN or the NAS, and it has no
  port on the NAS.
- **Deletes** skip Synology's recycle bin. Restore a deleted file from
  the backup (see *Restoring* under Backup).
- **Hidden:** Synology's `@eaDir` thumbnails, the `#recycle` bin and
  `.DS_Store` files.
- **Off:** share links and FileBrowser's own WebDAV server.
- **Image:** the `slim` one, without ffmpeg and the PDF reader. There are no
  thumbnails for videos and PDFs.

### Setting it up

1. Add a Login item `files` to the `eltaller` vault, with a username and
   a password.
2. Create `/volume2/docker/files`, owned by the NAS user. Deploy.
3. Add it to Caddy with `import client-cert` and
   `reverse_proxy files:8080` (*Access from outside*).
4. On each device, open Caddy's URL in the browser. Choose the device's
   certificate and log in. In Chrome on Android, choose *Add to home
   screen* in the menu.

## The game

dangerous-inclinations, the browser game, runs as three containers: the
web server (nginx), the game server and Redis. Its own repo builds the web
and server images. They reach only each other and Caddy, through the
internal Docker networks `game` and `game-backend`, and have no port on the
NAS.

To release a new version:

1. In the game's repo, run `DOCKERHUB_USER=thunkar scripts/publish.sh`. It
   builds and pushes both images, and prints their `image:` lines.
2. Put the lines in `compose.yaml`, commit and deploy.

## Sonarr, Radarr and Prowlarr

Sonarr follows shows and Radarr follows films. Each searches the indexers
for a release, sends it to qBittorrent, and imports the finished files into
the library. Prowlarr holds the indexers and pushes them to both.

- linuxserver.io images, like qBittorrent's. They run as the NAS user.
- Each mounts the whole `media` folder once, at `/media`. A hardlink can't
  cross two mounts, even of the same folder.
- An import is a hardlink, so a file in `downloads/` and its copy in `tv/`
  or `movies/` share the same disk space. qBittorrent keeps seeding from
  `downloads/`, and Sonarr or Radarr rename only the library copy.
- Deleting a torrent in qBittorrent doesn't remove the library copy.
- Any torrent in qBittorrent's `tv` or `movies` category is theirs: Sonarr
  or Radarr imports it when it finishes, even one added by hand. Leave
  other torrents without a category.
- Folder names carry the TMDB or TVDB id (`Cars (2006) [tmdbid-920]`), so
  Jellyfin matches each title exactly.
- Upgrades are off in every quality profile, and *Settings → Media
  Management → Propers and Repacks* is *Do Not Upgrade Automatically*:
  neither replaces a file that's already in the library.
- A Seerr request for a film already in Radarr keeps the film's profile, so
  it can't bring a better version. To replace a film, open it in Radarr,
  set its profile (*Edit*), then *Interactive Search* and grab a release.
  A grab started by hand replaces the file.
- Seerr gives new films the Ultra-HD profile. A film with no 4K release,
  such as *Bluey's Big Play*, stays "processing" in Seerr. Set its profile
  to HD-1080p in Radarr, and Radarr then grabs a 1080p release.
- Film size: Radarr's Ultra-HD profile excludes 4K remuxes (50-80 GB), and
  *Settings → Quality* caps the other 2160p qualities at 170 MB per minute,
  about 20 GB for a 2-hour film. Shows are monitored for every episode,
  so a missing episode is downloaded when an indexer announces it.
- Radarr tracks one file per film. *Iron Man (2008)* and *Luca (2021)* keep
  two versions each (`<title> - 4k.mkv`, `<title> - 1080p.mp4`). Radarr
  knows only one of them, so don't rename those two in Radarr.
- Their logins are the `sonarr`, `radarr`, `prowlarr` and `jackett` items
  in 1Password.
- Fake releases carry an executable instead of a video, such as
  `<episode>.exe`. Sonarr and Radarr refuse to import them, and the queue
  shows "Found executable file". Remove the item from the queue with
  *Blocklist Release* on: the app deletes the files and searches again.
- The NAS must use public DNS servers (*Control Panel → Network → General*:
  1.1.1.1 and 1.0.0.1, Cloudflare). The ISP's resolver, and the router's,
  answer `127.0.0.1` for torrent indexers. Containers use the NAS's servers.
- FlareSolverr passes Cloudflare's browser check for indexers behind it,
  such as 1337x. In Prowlarr, add it under *Settings → Indexers* as a
  FlareSolverr proxy at `http://flaresolverr:8191`, with the tag
  `flaresolverr` and a request timeout of 120 s: 1337x's check takes over
  60 s to pass. Then give that tag to each indexer that needs it. Its API
  has no authentication, so its port stays off the LAN.
- After a check passes, Prowlarr reuses Cloudflare's cookie, so later
  searches are fast. When the cookie expires, the next search is slow
  again, and Sonarr's or Radarr's indexer test can time out. Test again.
- Jackett serves Spanish sites that Prowlarr has no definition for:
  DonTorrent, MejorTorrent and DivxTotal. Each one is a *Generic Torznab*
  indexer in Prowlarr, named `<site> (Jackett)`, at
  `http://jackett:9117/api/v2.0/indexers/<site>/results/torznab` with
  Jackett's API key. Jackett uses FlareSolverr (*Jackett → FlareSolverr
  API URL* `http://flaresolverr:8191`, timeout 120000 ms).
- These sites change domains every few weeks. Renovate's Jackett update
  brings the new domains, and Jackett's own updater stays off. Between
  updates, pick a working domain in the indexer's *Site Link* in Jackett.
- Their titles often lack the year, such as `Primos.DVD.XviD.avi`. Radarr
  then grabs the release but can't import the file ("Unable to parse
  file"). Import it by hand: *Activity → Queue → Manual Import*, and set
  the film, quality and language.
- The backup skips their live databases. Each app zips its database every
  week into `config/Backups`, which is backed up. Restore one in the app's
  *System → Backup*.

### Setting them up

1. Create the folders. Synology's Docker doesn't create bind-mount folders:

   ```sh
   mkdir -p /volume2/docker/{sonarr,radarr,prowlarr,jackett,seerr}/config
   mkdir -p /volume3/media/{downloads/tv,downloads/movies,tv,movies}
   ```

2. Deploy.
3. In each of Sonarr, Radarr and Prowlarr, create the login (Forms, required
   for all addresses). Save each login in 1Password.
4. In qBittorrent, *Options → Downloads*: set *Default Torrent Management
   Mode* to Automatic, so each category saves into its own folder. Set the
   default save path to `/downloads/downloads/`.
5. In Sonarr, *Settings → Media Management*: turn on renaming, keep
   *Use Hardlinks instead of Copy* on, import extra files (`srt,sub,idx,ass`),
   and add the root folder `/media/tv`. Set the series folder format to
   `{Series TitleYear} [tvdbid-{TvdbId}]` and the season folder format to
   `Season {season:00}`. In Radarr, do the same with `/media/movies` and
   `{Movie Title} ({Release Year}) [tmdbid-{TmdbId}]`.
6. In Sonarr, *Settings → Download Clients*: add qBittorrent, host
   `qbittorrent`, port 9865, category `tv`. In Radarr, use category
   `movies`.
7. In both, *Settings → Download Clients → Remote Path Mappings*: host
   `qbittorrent`, remote path `/downloads/`, local path `/media/`.
8. In Prowlarr, *Settings → Apps*: add Sonarr (`http://sonarr:8989`) and
   Radarr (`http://radarr:7878`) with each app's API key (its *Settings →
   General*). Prowlarr's own address is `http://prowlarr:9696`. Then add
   the indexers in Prowlarr only.
9. In Jackett, set the admin password from the `jackett` item, and the
   FlareSolverr URL. Add DonTorrent, MejorTorrent and DivxTotal. Then add
   each one to Prowlarr as a Generic Torznab indexer, as described above.

## Seerr

A request page. Family members log in with their Jellyfin account, pick a
show or film, and Seerr sends it to Sonarr or Radarr. Seerr is the merged
successor of Jellyseerr and Overseerr.

- It runs as the NAS user, with no capabilities.
- Setup, at http://192.168.1.181:5055: sign in with a Jellyfin admin at
  `http://192.168.1.181:8096` (Jellyfin has its own network, so Seerr
  can't reach it by name). Then add Sonarr (`sonarr`, 8989, root folder
  `/media/tv`) and Radarr (`radarr`, 7878, root folder `/media/movies`).
- *Allow Special Episodes Requests* stays off. TVDB's specials (Bluey's 73
  songs and clips, for example) are rarely on the indexers, so the
  requests never complete.

## qBittorrent

- linuxserver.io image: it starts as root, then drops to `PUID`/`PGID`.
- Port 6881 (tcp and udp) is the BitTorrent listening port. The router
  forwards it to the NAS, so peers can connect in. The connection icon at
  the bottom of the web UI is green when they do. The web UI login is in
  qBittorrent's own config.
- *Options → BitTorrent → Do not count slow torrents in these limits* is
  on, so a stalled torrent doesn't hold one of the 3 download slots.
- `stop_grace_period: 60s` gives it time to save resume data when it stops.

## Portainer

- It holds the docker socket, so it controls every container on the NAS,
  which is root access. Never publish it outside the LAN.
- It shows this stack as created outside Portainer. Don't edit the stack in
  Portainer: the next deploy reverts it.
- `TRUSTED_ORIGINS` (its proxy origin, `http://portainer.local`) comes from the
  `portainer` item in 1Password.
- **Isolated:** it shares the internal Docker network `portainer` with
  Caddy only. It can't reach the internet, the LAN or the NAS, so its app
  templates and update notices don't load. It has no Edge agent port: add
  one only with Edge agents.

## Backup

Every night at 03:00 the `backup` service uploads `/volume1/archive` and
`/volume2/docker` to a Hetzner Storage Box with restic. Every Sunday it reads
back 5% of the stored data to verify it. `backup/profiles.yaml` has the
sources, excludes, schedules and retention, and `terraform/` creates the
Storage Box.

- **Encrypted on the NAS.** Hetzner only stores encrypted data. The restic
  password (`restic-password` in the `backup` item in 1Password) is the one
  thing that can't be replaced: without it the backup can't be read.
- **History.** Snapshots are kept 7 daily, 4 weekly, 24 monthly and 5 yearly,
  so a deleted photo can be restored for up to 5 years.
- **Protection against a compromised NAS.** The Storage Box also takes its
  own daily snapshots, kept 14 days. They are managed only through Hetzner's
  API, so the NAS's ssh key can't delete them.
- **Monitoring.** After each run, `backup/notify.sh` reports to HA
  (`homeassistant/packages/backup.yaml`). *Offsite backup problem* turns on
  when no backup has succeeded for 36 hours, or the last backup or check
  failed, and HA notifies the phones then and every morning at 09:00 while it
  lasts.
- **HA's database** is excluded, since it can't be copied while HA writes to
  it. HA makes its own backup every night at 02:30, with the database
  (*Settings → System → Backups*: local, keep 3, not encrypted, since restic
  encrypts it). They land in `homeassistant/backups`, which is backed up.
- **DSM's settings.** DSM's Task Scheduler runs `backup/dsm-config.sh` as
  root every night at 02:45. It exports DSM's configuration backup (a `.dss`
  file) to `/volume2/docker/dsm-config`, which is backed up. It keeps the
  last 7. The export holds the users and groups, shared folders and their
  permissions, network, SSH, firewall, file services and scheduled tasks. It doesn't hold the certificates: issue
  them again. The script then looks for DSM's updates. If the task stops, the
  Updates tab says that DSM's check is old (`docs/updates.md`).
- **Synology files.** `@eaDir` (DSM thumbnails) and `#recycle` are excluded.

### Setting it up

The restic password and the webhook id are in the `backup` item in
1Password, and the ssh key is the `storagebox-key` item. On a fresh setup,
create them in the 1Password app first: two concealed random fields in
`backup`, and an SSH Key item (ed25519) named `storagebox-key`.

1. In the Hetzner Console, open the project the Storage Box goes in, then
   *Security → API tokens → Generate API token* with read and write access.
   Paste it into the `api-token` field of the `hetzner` item in 1Password.
2. Run `scripts/terraform.sh plan`, then `scripts/terraform.sh apply`. It
   creates the Storage Box (`HETZNER_STORAGE_BOX_TYPE` in `HETZNER_LOCATION`,
   from `config/variables.env`) with the public key. It saves the state in
   1Password and puts the repository location in the `backup` item.
3. Check `NAS_ARCHIVE_DIR` in `config/variables.env`. If a source folder
   doesn't exist, the service doesn't start. Synology's Docker doesn't create
   missing bind-mount folders, so create the state folder as root, mode 700:
   `docker run --rm -v /volume2/docker:/d alpine sh -c 'mkdir /d/restic && chmod 700 /d/restic'`.
4. Run `scripts/deploy.sh`.
5. On the NAS, create the repository. The first connection also records the
   Storage Box's host key in `/volume2/docker/restic/known_hosts`:
   `docker exec backup resticprofile init`
6. Start the first upload now rather than waiting for 03:00:
   `docker exec -d backup sh -c 'resticprofile backup >/proc/1/fd/1 2>&1'`.
   Follow it with `docker logs -f backup`. At 1.2 TB it takes days, so HA
   reports a problem every morning until it finishes. Each night's scheduled
   run waits up to 2 hours for it, then gives up.
7. In DSM, create the export of DSM's settings: *Control Panel → Task
   Scheduler → Create → Scheduled Task → User-defined script*. Name it
   `dsm-config`, with user `root`. Run it daily at 02:45, with the script
   `sh /volume2/docker/eltaller/backup/dsm-config.sh`. Select it and click
   *Run*, then check for a new file in `/volume2/docker/dsm-config`.

### Restoring

On the NAS (`docker exec backup resticprofile <command>`):

- List snapshots: `snapshots`.
- Restore a folder into `/volume2/docker/restic/restore`:
  `restore latest --include /source/archive/memories/photoArchive/2024 --target /state/restore`.
  Check the files, then move them back.

With the NAS gone, from any machine with restic:

1. Get the restic password from 1Password (`backup` item).
2. Log in to the Storage Box with the private key of the `storagebox-key`
   item in 1Password, saved to a file as `storagebox_ed25519`
   (`op read 'op://eltaller/storagebox-key/private key?ssh-format=openssh'`).
   If that key is gone, use the box's password
   (`scripts/terraform.sh output -raw storage_box_password`), or reset it in
   the Hetzner Console.
3. Run `restic -r sftp://<user>@<server>:23/restic -o sftp.args='-i
   storagebox_ed25519' restore latest --target ./restore` (drop `-o …` when
   using the password). `scripts/terraform.sh output` shows the user and
   server.

If the repository itself is damaged or deleted, restore from one of the
Storage Box's snapshots. They are read-only folders under
`.zfs/snapshot/<name>/` on the box, or the Hetzner Console can roll the
whole box back to one.

### Rebuilding the NAS

1. Install DSM. Create volumes 1, 2 and 3 again: the paths in
   `config/variables.env` use their numbers.
2. Restore `/volume2/docker/dsm-config` from the backup, as above. In DSM,
   restore the newest `.dss` file: *Control Panel → Update & Restore →
   Configuration Backup → Restore*.
3. Restore `/volume2/docker` and `/volume1/archive` from the backup.
4. Install Container Manager. Run `scripts/push-secrets.sh`, which also makes
   the deployer's folder. Then deploy the stack from another machine, as
   *Deploying* in `README.md` describes.
5. Restore HA's history database: in HA, *Settings → System → Backups*,
   restore the newest backup from `homeassistant/backups`.
6. New hardware has a new MAC address. Change it in `config/devices.toml`.
   In DSM, give the NAS its static address again. Deploy, then run
   `scripts/router-sync.sh --apply`: the NAS's IPv6 address comes from its
   MAC address.

### Changing it

- **Sources.** Retention groups snapshots by their list of sources. After
  adding or removing a source, the older snapshots are a group of their own
  that is never pruned. Once the new snapshots cover them, find their ids
  with `snapshots` and remove them with `forget <id>… --prune`.
- **The ssh key.** Hetzner can't change the keys of an existing box, so
  Terraform ignores `ssh_keys` after creation instead of replacing the box.
  To rotate the key, add the new one over ssh
  (`ssh -p 23 <user>@<server> install-ssh-key < new.pub`), then remove the old
  one from `.ssh/authorized_keys` on the box.
- **Schedules.** They are installed into crond when the container starts.
  `scripts/deploy.sh` restarts the service when `backup/` changes. That stops
  a run in progress; the next run resumes it.

## History

The three services above ran as hand-made containers (Container Manager)
until 2026-12-05. They moved into this stack with the same data folders and
ports. The config folders were backed up first, while the containers were
stopped, to `/volume2/docker/_backup-20261205/`.

On 2026-12-08 the media folder, flat until then, was sorted into
`downloads/`, `movies/` and `tv/`. qBittorrent moved its torrents itself,
Sonarr and Radarr imported everything, and Jellyfin's single mixed library
*The Vault* became *Films* and *Shows*. A check by inode found all 2,909
files. `/volume2/docker/_backup-20261208/` holds Jellyfin's config from
before, the old library definition, the file manifest and the torrent list.
