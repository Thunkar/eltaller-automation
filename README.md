# El Taller NAS stack

The services on the Synology NAS (`192.168.1.181`), configured from this
repo: Home Assistant and ESPHome for home automation, plus Jellyfin,
qBittorrent and Portainer, the browser game dangerous-inclinations, and an
offsite backup to a Hetzner Storage Box.

| | |
|---|---|
| Home Assistant | http://192.168.1.181:8123 |
| ESPHome dashboard | in the HA sidebar, for admins |
| Jellyfin | http://192.168.1.181:8096 |
| qBittorrent | http://192.168.1.181:9865 |
| Portainer | http://portainer.local |

`docs/services.md` lists each service's data folders and notes.

## Rules

1. **Local control only.** No cloud integrations at runtime. If a device can
   be made local (custom firmware, swapped WiFi module, wiring an ESP32 into a
   serial/Modbus port), we do it. Exceptions: the Tesla uses the Fleet API,
   the backup service uploads encrypted backups to a Hetzner Storage Box
   every night, and the house assistant sends the requests HA can't answer
   to Claude, and its speech to Soniox for speech-to-text and the spoken
   replies (`docs/assistant.md`). The Roborock vacuum stays on Roborock's cloud, because its firmware closes
   the local API without it (`docs/devices.md`). The Updates tab reads its
   report from GitHub and Matter's public ledger (`docs/updates.md`).
2. A cloud account may be used **once, for setup**, never on a recurring basis.
3. **Before reverse engineering anything, look for an existing integration,
   HACS component or ESPHome recipe.**
4. **Everything is in git.** No credentials in git: they live in 1Password.
5. **Secure and updatable.** Images are pinned by version and digest, and
   Renovate proposes updates that CI validates. HA's Updates tab shows what is
   behind (`docs/updates.md`).

## Layout

```
compose.yaml            the stack: every service, one Compose project
homeassistant/          HA config dir (/config)
  configuration.yaml      core config, explicit integration list
  packages/               code-managed config, one file per topic
  scripts.yaml …          UI-editable; see "UI edits"
  dashboards/             home.yaml: an export of the UI-edited main
                          dashboard (scripts/dashboard.sh)
  custom_components/      vendored HACS components, pinned to a release,
                          and our own eltaller_voice
                          (see docs/devices.md for each one's source,
                          docs/assistant.md for webhook_conversation, and
                          docs/services.md for ingress)
  custom_templates/       Jinja macros that the packages import
  custom_sentences/       Assist sentences that replace HA's own
  command_line/           scripts that command_line sensors run, inside HA
  www/floorplan/          floor plans for the Heating, WiFi, and Lights and blinds tabs
  www/week-planner-card/  vendored custom card for the Calendar tab, pinned to
                          a release (configuration.yaml, lovelace resources)
  www/expander-card/      vendored custom card that folds each floor's controls
                          on the Lights and blinds tab, pinned the same way
assistant/              the house assistant's container: Claude behind HA's
                        Assist (docs/assistant.md)
esphome/                one <device>.yaml per device
  common/base.yaml        shared: encrypted API and OTA, WiFi, fallback AP
files/config.yaml       FileBrowser: the web file manager for the archive's
                        documents (docs/services.md)
frigate/config.yml      Frigate: the garage camera's recordings and person
                        detection (docs/services.md)
caddy/                  the reverse proxy: the .local names and access from the
                        internet (docs/services.md)
camera-cloud/           a stand-in for IMOU's cloud: the garage camera's
                        gateway, so it needs no internet (docs/devices.md)
heat-pump-gate/         the heat pump's gateway: it reaches Midea's cloud only
                        for 5 minutes after the pump starts (docs/devices.md)
voice/                  the voice settings of HA, Voice Incubator, Soniox and
                        Music Assistant, and the voice tests (docs/voice.md)
agent/                  the personal agent: Claude in Telegram, with its own jobs
                        (docs/agent.md)
deployer/               deploys main to the NAS when it changes
backup/                 offsite backup: restic profiles, ssh settings, HA report,
                        the export of DSM's settings
terraform/              Hetzner resources: the backup's Storage Box
config/                 variables.env, secret references, templates (see Secrets),
                        devices.toml (fixed addresses and internet blocks),
                        updates.toml (what the Updates tab can't discover)
scripts/                deploy, checks, rendering, flashing, terraform,
                        client certificates
docs/devices.md         devices and their local-control plan
docs/services.md        services: ports, data folders, notes; backup setup and restore
docs/assistant.md       the house assistant: how it works, setup, the Claude token
docs/agent.md           the personal agent: how it works, what it can reach, setup
docs/updates.md         the Updates tab: what is tracked, and how to add to it
docs/voice.md           voice settings: voice/house.yaml, the sync, tests, adding a device
site/                   public web folder (GitHub Pages, car.anothercoffeefor.me): Tesla key
```

## Deploying

A change reaches the NAS through a pull request:

1. GitHub checks it, with dummy secrets.
2. The owner merges it into `main`.
3. The `deployer` service on the NAS sees the new commit within 2 minutes. It
   waits for the checks of `main` to pass, and runs `scripts/deploy.sh`.
4. Telegram gets the result.

The deploy starts at once, and restarts HA if its config changed. A commit that
changes nothing on the NAS, such as one in `docs/`, starts no deploy.

GitHub has no access to the NAS and holds no secret. The NAS has no access to
1Password. It keeps a copy of the secrets that a deploy needs, in
`/volume2/docker/deployer/secrets.env`. After you add a secret, run
`scripts/push-secrets.sh`, and then merge the change that uses it. After you
change a value, run `scripts/push-secrets.sh --deploy`.

When a deploy fails:

- **Files or voice settings changed in a UI.** Put them in a pull request (see
  *UI edits*). Its merge starts a new deploy.
- **A missing secret.** Run `scripts/push-secrets.sh --deploy`.
- **Anything else.** Read the whole log with
  `docker logs eltaller-deploy` on the NAS.
- **Deploy the same commit again** with
  `ssh <NAS> touch /volume2/docker/deployer/again`.

### Deploy from another machine

Use this when the NAS can't deploy itself, or to try something out. It needs
docker, jq, python3, uv, the 1Password CLI, and key-based ssh to the NAS:

```sh
scripts/deploy.sh
```

If the NAS's DNS is down, the NAS can't download `main`. This way still works,
because it uses the NAS's address.

### What a deploy does

`scripts/deploy.sh` runs these steps:

1. Stages the committed files, plus the files rendered from
   `config/templates/`: HA's and ESPHome's `secrets.yaml`, the compose `.env`
   and the backup's keys.
2. Validates them with the exact images `compose.yaml` pins.
3. Ships them, over ssh from another machine. A throwaway root container on the NAS applies them,
   since HA's config dir is root-owned.
4. Runs `docker compose up`, and restarts HA if its config changed.
5. Waits for HA to answer.
6. Applies `homeassistant/http.yaml` (HTTP server settings) through HA's API.
7. Applies `voice/house.yaml` and runs the voice tests (docs/voice.md).

It only ever writes files tracked here. HA runtime state (`.storage/`, the
database, backups) is never touched. Flags: `--dirty` deploys uncommitted
changes (for trying things out); `--force` overwrites edits made on the NAS.

GitHub Actions only **validates** every push and PR (`.github/workflows/`),
with dummy secrets. It never touches the NAS.

Validate locally:

```sh
scripts/check-env.sh                         # config/ against its users
scripts/check-updates.py                     # everything is tracked for updates
scripts/check-homeassistant.sh
scripts/check-esphome.sh                     # config validation, fast
scripts/check-esphome.sh --compile <device>  # full build, slow
scripts/check-backup.sh                      # backup profiles
scripts/check-caddy.sh                       # the reverse proxy
scripts/check-voice.sh                       # voice/tests.yaml, without the house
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
scripts/pull-from-nas.sh && git diff      # then commit them in a pull request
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

The NAS is the house's DNS and DHCP server. `config/devices.toml` lists the
devices with a fixed address, and which of them may reach the internet.
`docs/services.md` (*DNS and DHCP*) explains it.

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

Caddy serves the `<name>.local` addresses on the LAN, and the names for access
from the internet. `docs/services.md` (*Reverse proxy*) explains it.

HA accepts proxied requests only from `trusted_proxies` in
`homeassistant/http.yaml`: Caddy's Docker network. The rest get a 400.

ESPHome needs no proxy entry: HA serves its dashboard (`docs/services.md`,
*ESPHome dashboard*).

## Adding an ESPHome device

1. Create `esphome/<name>.yaml` including `common/base.yaml` (see the comment
   in it). `name` is the device's hostname: never change it after deploying.
2. Give it an API key in 1Password, and add it to `config/`, as
   `docs/secrets-and-variables.md` describes.
3. Run `scripts/push-secrets.sh`, and merge the change into `main`.
4. Flash it:
   - The first time, over USB: compile it, then flash the `.bin` with
     web.esphome.io. Tuya devices flash over WiFi instead: see
     `docs/tuya-flashing.md`.
   - After that, OTA from here with `scripts/flash-esphome.sh <name>`.
5. HA discovers it. Adopt it with the device's API key.

## Updates

- **What is behind:** the Updates tab of HA's dashboard. `docs/updates.md`
  says where each version comes from.
- **Images and packages:** Renovate opens a PR every night for each new one.
  Click *Approve workflows* on it, so CI checks it. Read the release notes
  for breaking changes, and merge. The deploy recreates only the services whose
  image changed.
- **Copied code** (`custom_components/`, `www/`, `esphome/voice-incubator/`):
  copy the newer release by hand, then change its version in
  `config/updates.toml`.
- **Roll back** with *Revert* on the merged pull request, and merge that. HA refuses to start on a
  database from a newer version; if that happens, restore a backup.
- **DSM**: keep auto-updates on for security fixes.

## Security notes

- This repo is public: secrets stay in 1Password. The repo holds only
  references to them, and CI never sees a real one.
- For remote access, use Tailscale (already on the NAS) or Caddy. The names
  that Caddy publishes are not in this repo.
- HA bans IPs after 5 failed logins and is not in `default_config` mode:
  `homeassistant_alerts`, `analytics` and `cloud` are not loaded.
- ESPHome's dashboard is reachable only through HA, for admins, and has its
  own login. Every ESPHome device uses an
  encrypted API, and OTA updates encrypted with the same per-device key.
  There is no unauthenticated `web_server` or improv provisioning.
- Containers run with `no-new-privileges` and without `privileged`.
- On the NAS, secrets are root-only (`.env` is owned by the NAS user so its
  `docker compose` can read it).
