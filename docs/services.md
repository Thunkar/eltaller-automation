# Services

Every service on the NAS runs from `compose.yaml` as the `eltaller` stack,
except dangerous-inclinations, which has its own deploy. git holds how each
service runs. Each app keeps its own settings and data in its data folder,
which `scripts/deploy.sh` never touches.

| Service | URL on the LAN | Data on the NAS | Settings managed in |
|---|---|---|---|
| Home Assistant | http://192.168.1.181:8123 | `/volume2/docker/eltaller/homeassistant` | git (`homeassistant/`) + HA UI (`.storage`) |
| ESPHome | http://192.168.1.181:6052 | `/volume2/docker/eltaller/esphome` | git (`esphome/`) |
| Matter server | none: localhost only, used by HA | `/volume2/docker/matter-server` | HA (*Settings → Devices*) |
| Jellyfin | http://192.168.1.181:8096 | `/volume2/docker/jellyfin/{config,cache}`, media in `/volume3/torrent` | Jellyfin UI |
| qBittorrent | http://192.168.1.181:9865 | `/volume2/docker/qbittorrent/config`, downloads in `/volume3/torrent` | qBittorrent UI |
| Portainer | http://192.168.1.181:9000 | `/volume2/docker/portainer` | Portainer UI |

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
- Host networking, so clients on the LAN can discover the server.
- Before a major upgrade, read the release notes. Database migrations can't
  be undone except by restoring a backup of `config/`.

## qBittorrent

- linuxserver.io image: it starts as root, then drops to `PUID`/`PGID`.
- Port 6881 (tcp and udp) is the BitTorrent listening port. The web UI
  login is in qBittorrent's own config.
- `stop_grace_period: 60s` gives it time to save resume data when it stops.

## Portainer

- It holds the docker socket, so it controls every container on the NAS,
  which is root access. Keep its reverse proxy entry LAN-only.
- It shows this stack as created outside Portainer. Don't edit the stack in
  Portainer: the next deploy reverts it.
- `TRUSTED_ORIGINS` (its proxy origin, `https://host`) comes from
  `.secrets/stack.env`.
- Port 8000 is the Edge agent tunnel. It's only used if you add Edge agents.

## History

The three services above ran as hand-made containers (Container Manager)
until 2026-12-05. They moved into this stack with the same data folders and
ports. The config folders were backed up first, while the containers were
stopped, to `/volume2/docker/_backup-20261205/`.
