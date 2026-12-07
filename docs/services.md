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
| Jellyfin | http://192.168.1.181:8096 | `/volume2/docker/jellyfin/{config,cache}`, media in `/volume3/media` | Jellyfin UI |
| qBittorrent | http://192.168.1.181:9865 | `/volume2/docker/qbittorrent/config`, downloads in `/volume3/media` | qBittorrent UI |
| Immich | http://192.168.1.181:2283 | originals in `/volume1/archive/memories/photoLibrary`, the rest in `/volume2/docker/immich` | git (`immich/config.yaml`) + Immich UI (accounts, albums) |
| Portainer | http://192.168.1.181:9000 | `/volume2/docker/portainer` | Portainer UI |
| Backup | none: reports to HA | `/volume2/docker/restic` (cache, state) | git (`backup/`, `terraform/`) |

## Shared folders

Besides `docker` (service data, on `/volume2`), the NAS has two shared
folders. Their paths are `NAS_ARCHIVE_DIR` and `NAS_MEDIA_DIR` in
`config/variables.env`.

| Shared folder | Holds | Backed up |
|---|---|---|
| `/volume1/archive` | the family's own files | yes, as a whole |
| `/volume3/media` | Jellyfin's library and qBittorrent's downloads | no: it can be downloaded again |

`archive` holds one folder per kind of file:

- `memories/`: photos and videos only. `photoLibrary/` is Immich's (see
  Immich below). `photoArchive/<year>/<MM>-<mes>/`, `vhs/`, and the
  `<name>PhotoReel/` folders hold what Immich hasn't imported yet.
- `documents/`: important documentation.
- `code/`: old code repositories. Each keeps its git name.

Name new folders in camelCase (`photoArchive`, `elegooMars`). This applies
to the shared folders and the two levels below them. Deeper folders, such
as events inside a year, keep their own names. Shared folders are renamed in
DSM (*Control Panel → Shared Folder → Edit*), never with `mv`.

Add a new kind of file as a new folder inside `archive`, not as a new
shared folder. The backup keeps covering it, and its list of sources stays
the same (see *Changing it* under Backup).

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

## Immich

Phone backup and the family photo gallery, for both phones (Android or
iOS), on one shared account. Its login is in 1Password.

- **Originals:** `archive/memories/photoLibrary/library/<storage label>/`,
  filed by the storage template in `immich/config.yaml`:
  `2025/06-June/PXL_20250601_101500000.jpg`. Immich owns this tree: never
  move, rename or delete files in it by hand. Do it in Immich, which moves
  the file when a date changes.
- **Hidden photos:** *Archive* (or the PIN-protected *Locked Folder*) hides
  a photo from the timeline. The file stays in the library.
- **Settings** are in `immich/config.yaml`, which locks Immich's admin
  settings page. Accounts, albums and shared links stay in the UI.
- **No machine learning:** the NAS's Celeron has no AVX, so there is no
  face or smart search. The timeline, dates, places and albums work.
- **Video transcoding** uses Intel Quick Sync through `/dev/dri`.
- **Backup:** the originals are in `archive`. Immich dumps its database to
  `/volume2/docker/immich/backups` at 02:00, before the offsite backup. The
  backup skips the live database, the thumbnails, the transcoded videos and
  Redis, which Immich rebuilds.
- **Updates:** read the release notes first. Update the server, Postgres
  and Valkey images together, as the release's `docker-compose.yml` pins
  them. Dependabot only proposes the server.

### Setting it up

1. Create the folders. Synology's Docker doesn't create bind-mount folders:

   ```sh
   mkdir -p /volume2/docker/immich/{postgres,redis,thumbs,encoded-video,profile,backups}
   mkdir /volume1/archive/memories/photoLibrary
   ```

2. Add a Secure Note `immich` to the `eltaller` vault, with a field
   `db-password` of letters and digits only. Deploy.
3. Open http://192.168.1.181:2283 and create the account. The first account
   is the admin. Save its login in a 1Password vault you both use.
4. In *Administration → Users*, set the account's storage label to
   `family`.
5. Add Immich to the reverse proxy, port 2283. Allow large request bodies
   (videos are several GB) and long timeouts.
6. On each phone, install the Immich app, log in with the proxy's URL, and
   turn on backup for the camera folder.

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
- `TRUSTED_ORIGINS` (its proxy origin, `https://host`) comes from the
  `portainer` item in 1Password.
- Port 8000 is the Edge agent tunnel. It's only used if you add Edge agents.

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
  it. Turn on HA's automatic backups (*Settings → System → Backups*, local,
  daily, keep 3): they land in `homeassistant/backups`, which is backed up.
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
