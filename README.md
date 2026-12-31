# El Taller NAS stack

This repo configures the services on the house's Synology NAS: Home Assistant
and ESPHome for home automation, voice control, media, photos, documents, the
house's DNS and DHCP, and an offsite backup. They all run from `compose.yaml`.
`docs/services.md` lists each service with its address and data folders.

| Document | Holds |
|---|---|
| `docs/services.md` | services: addresses, data folders, setup, backup and restore |
| `docs/devices.md` | devices, and how HA controls each one locally |
| `docs/assistant.md` | the house assistant: Claude behind HA's Assist |
| `docs/voice.md` | the voice settings, their sync and tests |
| `docs/agent.md` | the personal agent: Claude in Telegram |
| `docs/updates.md` | the Updates tab, and how to do each update |
| `docs/secrets-and-variables.md` | where each value lives, and how to add one |
| `docs/tuya-flashing.md` | how to flash Tuya devices with ESPHome over WiFi |

## Rules

1. **Local control only.** No cloud integrations at runtime. If a device can
   be made local (custom firmware, swapped WiFi module, wiring an ESP32 into a
   serial/Modbus port), we do it. The exceptions are:
   - The Tesla uses the Fleet API.
   - The Roborock vacuum stays on Roborock's cloud, because its firmware closes
     the local API without it.
   - The heat pump reaches Midea's cloud for 5 minutes after it starts.
   - The house assistant and the personal agent use Claude, and Soniox for
     speech. The agent talks through Telegram.
   - Music comes from YouTube Music, the calendars from Google, and the weather
     from met.no.
   - The backup service uploads encrypted backups to a Hetzner Storage Box.
   - The NAS deploys from GitHub. The Updates tab reads its report from GitHub
     and Matter's public ledger.
2. A cloud account may be used **once, for setup**, never on a recurring basis.
3. **Before reverse engineering anything, look for an existing integration,
   HACS component or ESPHome recipe.**
4. **Everything is in git.** No credentials in git: they live in 1Password.
5. **Secure and updatable.** Images are pinned by version and digest, and
   Renovate proposes updates that CI validates. HA's Updates tab shows what is
   behind.

## Layout

```
compose.yaml            the stack: every service, one Compose project
config/                 variables.env, secret references, templates,
                        devices.toml (fixed addresses and internet blocks),
                        updates.toml (what the Updates tab can't discover)
scripts/                deploy, checks, rendering, flashing, terraform, router,
                        client certificates

homeassistant/          HA's config dir (/config)
  configuration.yaml      core config, explicit integration list
  packages/               code-managed config, one file per topic
  scripts.yaml …          UI-editable; see "UI edits"
  dashboards/             an export of the UI-edited main dashboard
  custom_components/      vendored integrations, and our own eltaller_*
  custom_templates/       Jinja macros that the packages import
  custom_sentences/       Assist sentences that replace HA's own
  command_line/           scripts that command_line sensors run, inside HA
  www/                    floor plans, and vendored dashboard cards
esphome/                one <device>.yaml per device
  common/                 shared by several devices
  components/             the Voice PE's vendored components
  voice-incubator/        the Voice PE's vendored firmware config
voice/                  voice settings, voice tests, Voice Incubator patches

agent/                  the personal agent
assistant/              the house assistant
backup/                 restic profiles, HA report, export of DSM's settings
caddy/                  the reverse proxy
camera-cloud/           a stand-in for IMOU's cloud, for the IMOU cameras
deployer/               deploys main to the NAS when it changes
dnsmasq/                the DNS and DHCP server
files/                  FileBrowser, the web file manager
firewall/               keeps some containers off the LAN and the NAS
frigate/                the cameras' recordings and person detection
heat-pump-gate/         the heat pump's gateway to Midea's cloud
immich/                 the photo gallery
mdns/                   announces the .local names

terraform/              Hetzner resources: the backup's Storage Box
site/                   public web folder (GitHub Pages): the Tesla key
```

`config/updates.toml` names the source and version of each vendored folder, and
`config/patches/` has our changes to them. `scripts/vendor.py` updates them.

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
   `config/templates/`.
2. Validates them with the exact images `compose.yaml` pins.
3. Ships them to the NAS, where a throwaway root container applies them. HA's
   config dir belongs to root.
4. Runs `docker compose up`, and restarts the services whose config changed.
5. Waits for HA to answer.
6. Applies `homeassistant/http.yaml` (HTTP server settings) through HA's API.
7. Applies `voice/house.yaml` and runs the voice tests (`docs/voice.md`).

It writes only files tracked here. It never touches HA's runtime state
(`.storage/`, the database, backups). `--dirty` deploys uncommitted changes, to
try things out. `--force` overwrites edits made on the NAS.

### Validate locally

GitHub Actions runs these checks on every push and pull request. They use dummy
secrets, and need docker:

```sh
scripts/check-env.sh                         # config/ against its users
scripts/check-updates.py                     # everything is tracked for updates
scripts/check-homeassistant.sh
scripts/check-voice.sh                       # voice/tests.yaml, without the house
scripts/check-esphome.sh                     # config validation, fast
scripts/check-esphome.sh --compile <device>  # full build, slow; not in CI
scripts/check-backup.sh                      # backup profiles
scripts/check-frigate.sh
scripts/check-dnsmasq.sh                     # DNS and DHCP
scripts/check-caddy.sh                       # the reverse proxy
scripts/terraform.sh validate
```

## UI edits

Integrations (Shelly, Tesla Fleet, ESPHome devices, …) are configured in the
UI. They are config entries holding credentials, stored in `.storage/`. Those
are covered by HA backups, not git.

Automations made in the UI, and by the house assistant (`docs/assistant.md`),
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

Anything that would be unsafe in a public repo is a secret, even if it isn't a
credential (the home location, private host names). Add new values in the
1Password app, not with `op item edit`, which puts the value on a command line.

## HTTP settings and the deploy token

HA ignores an `http:` block in `configuration.yaml`. Its HTTP server settings
(IP bans, reverse proxy) are in `homeassistant/http.yaml`. The deploy applies
them through HA's API, and the file's header explains how.

The deploy needs an admin token for this:

1. In HA, go to *Profile → Security → Long-lived access tokens → Create
   token*.
2. Paste it into the `deploy-token` field of the `home-assistant` item in
   1Password.
3. Run `scripts/push-secrets.sh --deploy`.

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

HA's Updates tab shows what is behind. Renovate opens a pull request for each
new image or package. `docs/updates.md` explains how to do each kind of update.

To roll back, use *Revert* on the merged pull request, and merge that. HA
refuses to start on a database from a newer version. If that happens, restore a
backup.

Keep DSM's auto-updates on for security fixes.

## Security notes

- This repo is public: secrets stay in 1Password. The repo holds only
  references to them, and CI never sees a real one.
- For remote access, use Tailscale (already on the NAS) or Caddy. The names
  that Caddy publishes are not in this repo.
- HA bans IPs after 5 failed logins. It is not in `default_config` mode, so it
  doesn't load `homeassistant_alerts` and `cloud`. Its analytics are off.
- ESPHome's dashboard is reachable only through HA, for admins, and has its own
  login. Every ESPHome device uses an encrypted API, and OTA updates encrypted
  with the same per-device key. There is no unauthenticated `web_server` or
  improv provisioning.
- Containers run with `no-new-privileges` and without `privileged`.
- On the NAS, secrets are root-only (`.env` is owned by the NAS user so its
  `docker compose` can read it).
