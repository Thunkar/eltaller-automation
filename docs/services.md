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
| Backup | none: reports to HA | `/volume2/docker/restic` (cache, state) | git (`backup/`, `terraform/`) |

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

## Backup

Every night at 03:00 the `backup` service uploads `/volume1/Memories` and
`/volume2/docker` to a Hetzner Storage Box with restic. Every Sunday it reads
back 5% of the stored data to verify it. `backup/profiles.yaml` has the
sources, excludes, schedules and retention, and `terraform/` creates the
Storage Box.

- **Encrypted on the NAS.** Hetzner only stores encrypted data. The restic
  password (`.secrets/backup/restic-password`) is the one thing that can't be
  replaced: without it the backup can't be read. Keep it in 1Password.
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
  it. Turn on HA's automatic backups (*Settings → System → Backups*, local,
  daily, keep 3): they land in `homeassistant/backups`, which is backed up.
- **Synology files.** `@eaDir` (DSM thumbnails) and `#recycle` are excluded.

### Setting it up

1. In the Hetzner Console, open the project the Storage Box goes in, then
   *Security → API tokens → Generate API token* with read and write access.
   Save it with `(umask 077; cat > .secrets/hcloud-token)`.
2. Run `scripts/init-secrets.sh`. It creates the restic password, the ssh key
   and a placeholder repository location in `.secrets/backup/`. Save the
   password in 1Password now.
3. Run `scripts/terraform.sh plan`, then `scripts/terraform.sh apply`. It
   creates the Storage Box (a BX21, 5 TB, in Falkenstein) with the public key,
   and writes the repository location to `.secrets/backup/repository`.
4. Check that the `Memories` path in `compose.yaml` is right. If a source
   folder doesn't exist, the service doesn't start.
5. Commit, then run `scripts/deploy.sh`.
6. On the NAS, create the repository. The first connection also records the
   Storage Box's host key in `/volume2/docker/restic/known_hosts`:
   `docker exec backup resticprofile init`
7. Start the first upload now rather than waiting for 03:00:
   `docker exec -d backup sh -c 'resticprofile backup >/proc/1/fd/1 2>&1'`.
   Follow it with `docker logs -f backup`. At 2 TB it takes days, so HA
   reports a problem every morning until it finishes. Each night's scheduled
   run waits up to 2 hours for it, then gives up.

### Restoring

On the NAS (`docker exec backup resticprofile <command>`):

- List snapshots: `snapshots`.
- Restore a folder into `/volume2/docker/restic/restore`:
  `restore latest --include /source/memories/2024/05 --target /state/restore`.
  Check the files, then move them back.

With the NAS gone, from any machine with restic:

1. Get the restic password from 1Password.
2. Log in to the Storage Box with `.secrets/backup/storagebox_ed25519`. If
   that's gone too, use the box's password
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
