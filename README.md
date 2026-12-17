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
   the backup service uploads encrypted backups to a Hetzner Storage Box
   every night, and the house assistant sends the requests HA can't answer
   to Claude, and its speech to Soniox for speech-to-text and the spoken
   replies (`docs/assistant.md`). The Roborock vacuum stays on Roborock's cloud, because its firmware closes
   the local API without it (`docs/devices.md`).
2. A cloud account may be used **once, for setup**, never on a recurring basis.
3. **Before reverse engineering anything, look for an existing integration,
   HACS component or ESPHome recipe.**
4. **Everything is in git.** No credentials in git: they live in 1Password.
5. **Secure and updatable.** Images are pinned by version and digest, and
   Dependabot proposes updates that CI validates.

## Layout

```
compose.yaml            the stack: every service, one Compose project
homeassistant/          HA config dir (/config)
  configuration.yaml      core config, explicit integration list
  packages/               code-managed config, one file per topic
  scripts.yaml …          UI-editable; see "UI edits"
  dashboards/             YAML dashboards, plus home.yaml: an export of the
                          UI-edited main dashboard (scripts/dashboard.sh)
  custom_components/      vendored HACS components, pinned to a release
                          (see docs/devices.md for each one's source, and
                          docs/assistant.md for webhook_conversation)
  custom_templates/       Jinja macros that the packages import
  custom_sentences/       Assist sentences that replace HA's own
  command_line/           scripts that command_line sensors run, inside HA
  www/floorplan/          floor plans for the Heating, WiFi, and Lights and blinds tabs
  www/week-planner-card/  vendored custom card for the Calendar tab, pinned to
                          a release (configuration.yaml, lovelace resources)
assistant/              the house assistant's container: Claude behind HA's
                        Assist (docs/assistant.md)
esphome/                one <device>.yaml per device
  common/base.yaml        shared: encrypted API and OTA, WiFi, fallback AP
frigate/config.yml      Frigate: the garage camera's recordings and person
                        detection (docs/services.md)
camera-cloud/           a stand-in for IMOU's cloud: the garage camera's
                        gateway, so it needs no internet (docs/devices.md)
voice/                  the voice settings of HA, Voice Incubator, Soniox and
                        Music Assistant, and the voice tests (docs/voice.md)
backup/                 offsite backup: restic profiles, ssh settings, HA report,
                        the export of DSM's settings
terraform/              Hetzner resources: the backup's Storage Box
config/                 variables.env, secret references, templates (see Secrets),
                        dhcp-reservations.txt (the router's fixed addresses and
                        internet blocks)
scripts/                deploy, checks, rendering, flashing, terraform
docs/devices.md         devices and their local-control plan
docs/services.md        services: ports, data folders, notes; backup setup and restore
docs/assistant.md       the house assistant: how it works, setup, the Claude token
docs/voice.md           voice settings: voice/house.yaml, the sync, tests, adding a device
site/                   public web folder (GitHub Pages, car.anothercoffeefor.me): Tesla key
```

## Deploying

From this machine (needs docker, jq, python3, uv, the 1Password CLI, and
key-based ssh to the NAS):

```sh
git commit … && git push
scripts/deploy.sh
```

`scripts/deploy.sh` runs these steps:

1. Stages the committed files, plus the files rendered from
   `config/templates/`: HA's and ESPHome's `secrets.yaml`, the compose `.env`
   and the backup's keys.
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
scripts/check-env.sh                         # config/ against its users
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

Automations made in the UI, and by the house assistant (docs/assistant.md),
go to `automations.yaml`. Git doesn't track it: the NAS owns it, and the
nightly backup keeps it. The deploy never replaces or removes it.

Scripts and scenes can be edited in the UI too. They are written to
`scripts.yaml` / `scenes.yaml`, which **are** tracked. The deploy notices
when a tracked file was changed on the NAS and refuses to overwrite it. To
bring the edits into git:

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

## Secrets and variables

Every value comes from one of two places:

- **Secrets** are in the 1Password vault `eltaller`. `config/secrets.env`
  names each one and holds only its `op://` reference.
- **Variables** describe this installation: the NAS's address and user,
  folder paths, the time zone. They are in `config/variables.env`, in git.

The router's fixed addresses are in `config/dhcp-reservations.txt`, one line
per device. The file also says which devices may reach the internet.
`scripts/router-sync.sh --apply --prune` makes the router match the file,
also after a router reset. The router holds at most 10 reservations.

The router's DHCP servers hand out Cloudflare's DNS servers, which
`ROUTER_DNS_IPV4` and `ROUTER_DNS_IPV6` in `config/variables.env` name.
router-sync.sh sets them too. The router's own resolver forwards to Digi,
which answers `127.0.0.1` for torrent indexers.

Each script loads both through `scripts/lib/env.sh`. It runs the script
under `op run`, and the 1Password app asks for approval. Templates in
`config/templates/` describe each file a service needs. The deploy renders
them into its staging directory, never into the working tree. CI and the
`check-*.sh` scripts use the dummy values in `config/secrets.dummy.env`.

`docs/secrets-and-variables.md` explains the design and how to add a
secret, a variable or a device. Its rules:

- Anything that would be unsafe in a public repo is a secret, even if it
  isn't a credential (the home location, private host names).
- Add new values in the 1Password app, not with `op item edit`, which puts
  the value on a command line.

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
2. Paste it into the `deploy-token` field of the `home-assistant` item in
   1Password.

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
  the `dashboard-url` field of the `esphome` item in 1Password. The ESPHome
  login has no IP bans: give it a long password.
- On the LAN, each service also has a `<name>.local` address through DSM's
  proxy. `docs/services.md` (*Local names*) explains it.

## Adding an ESPHome device

1. Create `esphome/<name>.yaml` including `common/base.yaml` (see the comment
   in it). `name` is the device's hostname: never change it after deploying.
2. Give it an API key in 1Password, and add it to `config/`, as
   `docs/secrets-and-variables.md` describes.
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

- This repo is public: secrets stay in 1Password. The repo holds only
  references to them, and CI never sees a real one.

- No ports are forwarded. Use Tailscale (already on the NAS) for remote
  access, or your reverse proxy.
- HA bans IPs after 5 failed logins and is not in `default_config` mode:
  `homeassistant_alerts`, `analytics` and `cloud` are not loaded.
- ESPHome's dashboard has its own login. Every ESPHome device uses an
  encrypted API, and OTA updates encrypted with the same per-device key.
  There is no unauthenticated `web_server` or improv provisioning.
- Containers run with `no-new-privileges` and without `privileged`.
- On the NAS, secrets are root-only (`.env` is owned by the NAS user so its
  `docker compose` can read it).
