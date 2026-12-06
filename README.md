# El Taller NAS stack

The services on the Synology NAS (`192.168.1.181`), configured from this
repo: Home Assistant and ESPHome for home automation, plus Jellyfin,
qBittorrent and Portainer, and an offsite backup to a Hetzner Storage Box. dangerous-inclinations has its own deploy and is
not part of this stack.

| | |
|---|---|
| Home Assistant | http://192.168.1.181:8123 (put your reverse proxy in front of this) |
| ESPHome dashboard | http://192.168.1.181:6052 (also in the HA sidebar) |
| Jellyfin | http://192.168.1.181:8096 |
| qBittorrent | http://192.168.1.181:9865 |
| Portainer | http://192.168.1.181:9000 |

`docs/services.md` lists each service's data folders and notes.

## Rules

1. **Local control only.** No cloud integrations at runtime. If a device can
   be made local (custom firmware, swapped WiFi module, wiring an ESP32 into a
   serial/Modbus port), we do it. Exceptions: the Tesla uses the Fleet API,
   and the backup service uploads encrypted backups to a Hetzner Storage Box
   every night.
2. A cloud account may be used **once, for setup**, never on a recurring basis.
3. **Before reverse engineering anything, look for an existing integration,
   HACS component or ESPHome recipe.**
4. **Everything is in git.** No credentials in git: they live in `.secrets/`
   on the deploying machine.
5. **Secure and updatable.** Images are pinned by version and digest, and
   Dependabot proposes updates that CI validates.

## Layout

```
compose.yaml            the stack: every service, one Compose project
homeassistant/          HA config dir (/config)
  configuration.yaml      core config, explicit integration list (no cloud)
  packages/               code-managed config, one file per topic
  automations.yaml …      UI-editable; see "UI edits"
  dashboards/             YAML dashboards, plus home.yaml: an export of the
                          UI-edited main dashboard (scripts/dashboard.sh)
esphome/                one <device>.yaml per device
  common/base.yaml        shared: encrypted API and OTA, WiFi, fallback AP
backup/                 offsite backup: restic profiles, ssh settings, HA report
terraform/              Hetzner resources: the backup's Storage Box
scripts/                deploy, checks, secrets, flashing, terraform
docs/devices.md         devices and their local-control plan
docs/services.md        services: ports, data folders, notes; backup setup and restore
site/                   public web folder (GitHub Pages, car.anothercoffeefor.me): Tesla key
```

## Deploying

From this machine (needs docker, jq, and key-based ssh to the NAS):

```sh
git commit … && git push
scripts/deploy.sh
```

`scripts/deploy.sh` runs these steps:

1. Stages the committed files plus the secrets from `.secrets/`.
2. Validates them with the exact images `compose.yaml` pins.
3. Ships them over ssh. A throwaway root container on the NAS applies them,
   since HA's config dir is root-owned.
4. Runs `docker compose up`, and restarts HA if its config changed.
5. Waits for HA to answer.
6. Applies `homeassistant/http.yaml` (HTTP server settings) through HA's API.

It only ever writes files tracked here. HA runtime state (`.storage/`, the
database, backups) is never touched. Flags: `--dirty` deploys uncommitted
changes (for trying things out); `--force` overwrites edits made on the NAS.

GitHub Actions only **validates** every push and PR (`.github/workflows/`),
with dummy secrets. It never touches the NAS.

Validate locally:

```sh
scripts/check-homeassistant.sh
scripts/check-esphome.sh                     # config validation, fast
scripts/check-esphome.sh --compile <device>  # full build, slow
scripts/check-backup.sh                      # backup profiles
scripts/terraform.sh validate
```

## UI edits

Integrations (Shelly, Tesla Fleet, ESPHome devices, …) are configured in the
UI. They are config entries holding credentials, stored in `.storage/`. Those
are covered by HA backups, not git.

Automations, scripts and scenes can be edited in the UI. They are written to
`automations.yaml` / `scripts.yaml` / `scenes.yaml`, which **are** tracked.
The deploy notices when a tracked file was changed on the NAS and refuses to
overwrite it. To bring the edits into git:

```sh
scripts/pull-from-nas.sh && git diff && git commit -am "…"
```

Prefer writing anything non-trivial as a package in `homeassistant/packages/`.

The main dashboard (Overview) is also edited in the UI, including its raw
YAML (*Edit dashboard → ⋮ → Raw configuration editor*). HA stores it in
`.storage`, so the deploy never touches it. `scripts/pull-from-nas.sh` exports
it to `homeassistant/dashboards/home.yaml`; commit that to keep its history.
`scripts/dashboard.sh push` loads the repo copy back into HA, for example to
restore it.

## Secrets

All secrets live in `.secrets/` (gitignored) on the deploying machine.

| File | Contents |
|---|---|
| `.secrets/homeassistant.yaml` | HA `secrets.yaml`: home location, Shelly login |
| `.secrets/esphome.yaml` | WiFi, fallback AP password, per-device API keys (also used for OTA) |
| `.secrets/stack.env` | compose `.env`: ESPHome dashboard password, Portainer's proxy hostname |
| `.secrets/ha-owner.txt` | HA owner login created during setup |
| `.secrets/devices.env` | device logins (Shelly EM web UI) |
| `.secrets/ha-token` | HA long-lived access token, used by the deploy for HTTP settings |
| `.secrets/backup/` | restic password, Storage Box ssh key, repository location |
| `.secrets/hcloud-token` | Hetzner Console API token, for `scripts/terraform.sh` |
| `.secrets/terraform.tfstate` | Terraform state: the Storage Box's id and password |

`scripts/init-secrets.sh` creates or extends them from the
`secrets.example.yaml` templates, generating random values where it can.
Every key used with `!secret` must be in the matching template, because CI
validates with those dummy values.

**Back up `.secrets/` in a password manager.** It exists only on this
machine (and, deployed, on the NAS).

## HTTP settings and the deploy token

Since 2026.x, HA ignores an `http:` block in `configuration.yaml` (it only
imports it once). The HTTP server settings (IP bans, reverse proxy) live in
`homeassistant/http.yaml` instead, and the deploy applies them through HA's
API:

- HA restarts with the new settings as a trial.
- The deploy confirms them once HA answers. If HA never comes back, HA
  reverts on its own after 5 minutes.

The deploy needs an admin token for this:

1. In HA, go to *Profile → Security → Long-lived access tokens → Create
   token*.
2. Save it with `(umask 077; cat > .secrets/ha-token)`, paste the token,
   then press Ctrl-D.

Without the token, the deploy skips this step and warns.

## Reverse proxy

HA uses host networking (it needs it for discovery and the Shelly's UDP
pushes), so it listens directly on the NAS's port 8123. Point the proxy at
`http://192.168.1.181:8123`, or at `127.0.0.1:8123` if it runs on the NAS.

- The proxy must pass WebSocket upgrades.
- HA only accepts proxied requests from `trusted_proxies` in
  `homeassistant/http.yaml`: localhost and the docker networks. Add your
  proxy's IP if it runs elsewhere. The rest get a 400.
- Set `external_url` (next to `internal_url` in `configuration.yaml`).
- The sidebar ESPHome panel is an iframe, and browsers block an `http://`
  iframe on an HTTPS page. Proxy ESPHome (`http://127.0.0.1:6052`) on its
  own hostname, with WebSocket upgrades, and put that `https://` URL in
  `esphome_dashboard_url` in `.secrets/homeassistant.yaml`. Limit that proxy
  entry to the LAN and Tailscale: the ESPHome login has no IP bans.

## Adding an ESPHome device

1. Create `esphome/<name>.yaml` including `common/base.yaml` (see the comment
   in it). `name` is the device's hostname: never change it after deploying.
2. Add `api_key_<name>` to `esphome/secrets.example.yaml`, then run
   `scripts/init-secrets.sh`.
3. Commit, push, `scripts/deploy.sh`.
4. Flash it:
   - The first time, over USB: compile it, then flash the `.bin` with
     web.esphome.io. Tuya devices flash over WiFi instead: see
     `docs/tuya-flashing.md`.
   - After that, OTA from here with `scripts/flash-esphome.sh <name>`.
5. HA discovers it. Adopt it with the device's API key.

## Updates

- **Every image** in `compose.yaml`: once a release has settled for a few
  days, Dependabot opens a PR. CI checks the HA and ESPHome configs against
  new versions of those two. Read the release notes for breaking changes,
  merge, pull, and run `scripts/deploy.sh`. It recreates only the services
  whose image changed.
- **Roll back** with `git revert` and redeploy. HA refuses to start on a
  database from a newer version; if that happens, restore a backup.
- **DSM**: keep auto-updates on for security fixes.

## Security notes

- This repo is public: never commit anything from `.secrets/`. The deploy
  only reads secrets from there, and `.gitignore` excludes it.

- No ports are forwarded. Use Tailscale (already on the NAS) for remote
  access, or your reverse proxy.
- HA bans IPs after 5 failed logins and is not in `default_config` mode:
  `cloud`, `homeassistant_alerts` and `analytics` are not loaded.
- ESPHome's dashboard has its own login. Every ESPHome device uses an
  encrypted API, and OTA updates encrypted with the same per-device key.
  There is no unauthenticated `web_server` or improv provisioning.
- Containers run with `no-new-privileges` and without `privileged`.
- On the NAS, secrets are root-only (`.env` is owned by the NAS user so its
  `docker compose` can read it).
