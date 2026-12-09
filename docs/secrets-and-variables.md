# Secrets and variables: one source each

Status: **in use** since 2026-12-06.

## The design

Two sources, and nothing else holds a value:

| | Where | In git | Holds |
|---|---|---|---|
| **Secrets** | 1Password vault `eltaller` | no | credentials, keys, tokens, and anything private even if not a credential (home location, private domain names) |
| **Variables** | `config/variables.env` | yes (public repo) | everything else that describes this installation, or appears in more than one file |

Three more committed parts connect them to the code:

- **`config/secrets.env`** names every secret: one line per secret, holding
  only a 1Password reference, never a value.
  `BACKUP_RESTIC_PASSWORD=op://eltaller/backup/restic-password`
- **`config/secrets.dummy.env`** has the same names with dummy values, for CI
  and for the checks, which run without 1Password.
- **`config/templates/`** describes every file a service needs.
  `config/templates/<path>.tmpl` renders to `<path>`, and holds `${NAME}`
  placeholders.

### How a script gets the values

Every entry script (`deploy.sh`, `terraform.sh`, `flash-esphome.sh`,
`dashboard.sh`, `pull-from-nas.sh`, the checks) starts by sourcing
`scripts/lib/env.sh`. That file:

1. Does nothing if the environment is already loaded (`ELTALLER_ENV` is
   set). The deploy calls the checks, for example.
2. With `ELTALLER_SECRETS=dummy`, exports `config/variables.env` and
   `config/secrets.dummy.env`. CI sets it, and the `check-*.sh` scripts
   default to it.
3. Otherwise runs the script again under 1Password:
   `exec op run --env-file config/variables.env --env-file config/secrets.env -- "$0" "$@"`.
   The 1Password app asks for approval (system authentication), and the
   script runs with every value in its environment. `op run` also masks
   secret values in the script's output.

Scripts only read environment variables (`"$NAS_HOST"`). They never read a
secrets file.

`terraform.sh` sets `ELTALLER_NO_MASKING=1`, which adds `--no-masking`:
masking takes the terminal away, and `terraform apply` asks for
confirmation.

### Run without approval prompts

The app's approval lasts 10 minutes, and only in one terminal session. A
1Password service account removes the prompts for reads. It can read the
`eltaller` vault only, never your other vaults, and it can't change items.
`terraform.sh` writes the state and `backup/repository` through the app,
which asks for approval.

1. In 1Password on the web, go to **Developer** > **Service accounts**.
   Create an account named `eltaller-automation`.
2. Give it **Read** access to the `eltaller` vault, and no other access.
3. Save the token to the file that `env.sh` reads:

   ```sh
   mkdir -p ~/.config/eltaller
   (umask 077 && read -rs t && printf %s "$t" > ~/.config/eltaller/op-service-account-token)
   ```

   Paste the token and press Enter. The file is mode 600. `env.sh`
   refuses any other mode.

`env.sh` exports the token as `OP_SERVICE_ACCOUNT_TOKEN`, and `op` then
uses it in place of the app. Every process that runs as you can read the
file, and with it read every secret in `eltaller`. To stop using the token,
delete the file. If the token leaks, revoke it in 1Password.

### How a service gets its files

`scripts/render.py <out-dir> [subdir …]` renders the templates from the
environment into a directory. The deploy renders into its staging directory
and ships that, so nothing is rendered into the working tree.

| Template in `config/templates/` | Rendered to | Read by |
|---|---|---|
| `homeassistant/secrets.yaml.tmpl` | `homeassistant/secrets.yaml` | HA's `!secret` |
| `esphome/secrets.yaml.tmpl` | `esphome/secrets.yaml` | ESPHome's `!secret` (deploy, flash, checks) |
| `.env.tmpl` | `.env` | `docker compose` interpolation on the NAS |
| `backup/secrets/*.tmpl` | `backup/secrets/*` | the backup service (one value per file) |

HA and ESPHome have no environment of their own, so their `secrets.yaml`
also carries the variables they need: `timezone`, `internal_url` and
`shelly_em_status_url`.

`render.py` enforces these rules:

- An unset `${NAME}` is an error, and so is an empty value or `CHANGE_ME`.
  Nothing renders half-filled.
- In `.yaml` templates, a value that is exactly `${NAME}` is written as a
  JSON-quoted string, so any character is safe in YAML. HA and ESPHome
  convert numbers where they expect them. Placeholders inside longer text
  (`http://${NAS_HOST}:8123`) are only allowed for variables.
- In `.env` output every value is single-quoted, because compose would
  otherwise expand a `$` inside a password. A value can't contain `'`.
- Multi-line values (the ssh private key) are only allowed in one-value
  files.
- Every rendered file is mode 600.

`scripts/check-env.sh` (run in CI) checks that:

- `secrets.env` and `secrets.dummy.env` have the same names;
- `secrets.env` contains only `op://` references;
- no name is both a variable and a secret;
- every placeholder in the templates and every `${…}` in `compose.yaml` is
  defined, and every `${…}` in `compose.yaml` is in `.env.tmpl`;
- every name defined is used by a template, `compose.yaml` or a script.

`compose.yaml` writes each one as `${NAME:?}`, so a missing value stops
compose instead of turning a data path into `/something`.

### Names

- Environment names: `UPPER_SNAKE`, prefixed by what they belong to: `NAS_`,
  `HA_`, `ESPHOME_`, `SHELLY_`, `WIFI_`, `PORTAINER_`, `IMMICH_`, `WEBDAV_`,
  `BACKUP_`, `HETZNER_`.
- 1Password: vault `eltaller`. Item titles and field labels in kebab case,
  so references never need quoting: `op://eltaller/home-assistant/latitude`.
- One item per thing (a device, a service, an account), with one field per
  value.

### What counts as a variable

A value goes in `config/variables.env` if it describes this installation (an
address, a user, a path, the time zone, a plan) or if it is repeated in more
than one file. A service's own tuning, such as a port used in one place or
the backup's retention, stays in that service's config.

If a value would be fine in a public repo, it's a variable; otherwise it's a
secret. The repo is public, so the home location and private domain names
are secrets.

### Terraform state

The state contains the Storage Box's password, so it belongs in 1Password
too. It is a 1Password Document, `terraform-state`. `scripts/terraform.sh`:

1. Takes a lock, so two runs can't overwrite each other's state.
2. Downloads the state into a temporary directory, which Terraform's local
   backend reads as `/state`.
3. Runs Terraform.
4. If the state changed, uploads it again, even when the command failed: a
   failed apply can still create resources. If the upload fails, it keeps a
   copy in `terraform/.terraform/terraform.tfstate.unsaved` and says so.
5. After a successful `apply`, stores the restic repository location in
   the `backup` item (`repository`).

A shared backend such as Hetzner Object Storage would cost a monthly fee
for a few kilobytes, and there is one operator.

### Day-to-day

- **New secret:** add the field in the 1Password app. Then add its line to
  `secrets.env` and `secrets.dummy.env`, and the placeholder to the
  template that needs it. Run `scripts/check-env.sh`.
- **New ESPHome device `<name>`:**
  1. In the `esphome` item, add a concealed field `api-key-<name>` holding
     the output of `openssl rand -base64 32`.
  2. Add `ESPHOME_API_KEY_<NAME>` to `secrets.env` (the reference) and
     `secrets.dummy.env` (any valid key, such as the others' dummy).
  3. Add `api_key_<name>: ${ESPHOME_API_KEY_<NAME>}` to
     `config/templates/esphome/secrets.yaml.tmpl`, and use
     `!secret api_key_<name>` in the device's YAML.
- **New variable:** add it to `variables.env` and use it.
- **Add values in the 1Password app** rather than with
  `op item edit … field=value`, which puts the value on a command line.
- **Losing this machine** loses nothing: install the 1Password app and
  `op`, clone the repo, deploy. Revoke the lost machine's service account
  token, and create a new one if you want no prompts.

## Inventory

### Secrets

| Before | Name | 1Password (`op://eltaller/…`) | Item type |
|---|---|---|---|
| `homeassistant.yaml` `home_latitude` | `HA_HOME_LATITUDE` | `home-assistant/latitude` | Secure Note |
| `homeassistant.yaml` `home_longitude` | `HA_HOME_LONGITUDE` | `home-assistant/longitude` | ″ |
| `homeassistant.yaml` `home_elevation` | `HA_HOME_ELEVATION` | `home-assistant/elevation` | ″ |
| `ha-token` | `HA_TOKEN` | `home-assistant/deploy-token` | ″ |
| `ha-owner.txt` | none (only for people) | `home-assistant-owner/username`, `/password` | Login |
| `homeassistant.yaml` `shelly_em_username` | `SHELLY_EM_USERNAME` | `shelly-em/username` | Login |
| `homeassistant.yaml` `shelly_em_password` | `SHELLY_EM_PASSWORD` | `shelly-em/password` | ″ |
| `devices.env` | the same login as above | `shelly-em/…` | ″ |
| `homeassistant.yaml` `esphome_dashboard_url` | `ESPHOME_DASHBOARD_URL` | `esphome/dashboard-url` | Secure Note |
| `stack.env` `ESPHOME_DASHBOARD_PASSWORD` | `ESPHOME_DASHBOARD_PASSWORD` | `esphome/dashboard-password` | ″ |
| `esphome.yaml` `fallback_ap_password` | `ESPHOME_FALLBACK_AP_PASSWORD` | `esphome/fallback-ap-password` | ″ |
| `esphome.yaml` `api_key_<device>` (6) | `ESPHOME_API_KEY_<DEVICE>` | `esphome/api-key-<device>` | ″ |
| `esphome.yaml` `wifi_ssid` | `WIFI_SSID` | `wifi/ssid` | Secure Note |
| `esphome.yaml` `wifi_password` | `WIFI_PASSWORD` | `wifi/password` | ″ |
| `stack.env` `PORTAINER_TRUSTED_ORIGINS` | `PORTAINER_TRUSTED_ORIGINS` | `portainer/trusted-origins` | Secure Note |
| new | `IMMICH_DB_PASSWORD` | `immich/db-password` | Login (Immich's admin account) |
| new | `WEBDAV_USERNAME` | `webdav/username` | Login |
| new | `WEBDAV_PASSWORD` | `webdav/password` | ″ |
| new | `BACKUP_HA_WEBHOOK_ID` | `backup/ha-webhook-id` | Secure Note |
| new | `BACKUP_RESTIC_PASSWORD` | `backup/restic-password` | ″ |
| new | `BACKUP_REPOSITORY` | `backup/repository` (written by `terraform.sh apply`) | ″ |
| new | `BACKUP_SSH_KEY` | `storagebox-key/private key?ssh-format=openssh` | SSH Key |
| new | `BACKUP_SSH_PUBLIC_KEY` | `storagebox-key/public key` | ″ |
| new | `HETZNER_API_TOKEN` | `hetzner/api-token` | Secure Note |
| new | none | Document `terraform-state` | Document |

Secure Notes hold their values in custom fields named as above. Passwords,
keys, tokens and the webhook id are concealed; the rest are text. Login and
SSH Key items use their built-in fields (`username`, `password`,
`private key`, `public key`). The SSH key's field names contain a space, so
`secrets.env` quotes those two references.

### Variables (`config/variables.env`)

| Name | Value | Used by |
|---|---|---|
| `NAS_HOST` | `192.168.1.181` | the scripts; HA's `internal_url` |
| `NAS_SSH_USER` | `lookatflowersofthemountain` | the scripts |
| `NAS_UID` / `NAS_GID` | `1026` / `100` | `compose.yaml` (matter-server, Jellyfin, qBittorrent) |
| `NAS_STACK_DIR` | `/volume2/docker/eltaller` | `deploy.sh`, `pull-from-nas.sh` |
| `NAS_DOCKER_DIR` | `/volume2/docker` | `compose.yaml` (every data folder) |
| `NAS_MEDIA_DIR` | `/volume3/media` | `compose.yaml` |
| `NAS_ARCHIVE_DIR` | `/volume1/archive` | `compose.yaml` (backup source) |
| `TZ` | `Europe/Madrid` | `compose.yaml`, HA, ESPHome thermostats |
| `SHELLY_EM_HOST` | `192.168.1.4` | `packages/energy.yaml` |
| `HETZNER_STORAGE_BOX_TYPE` | `bx21` | `terraform.sh` |
| `HETZNER_LOCATION` | `fsn1` | `terraform.sh` |

## History

Until 2026-12-06 the secrets were files in `.secrets/` on the deploying
machine, created by `scripts/init-secrets.sh`. A one-off script moved them
into 1Password, and a check confirmed that every value matched. The old
folder is kept as the Document `secrets-backup-2026-12-06` in the vault.
Delete it once you no longer need a fallback.

To set up a new machine, install the 1Password app and the CLI
(`paru -S 1password-cli`), turn on *Settings → Developer → Integrate with
1Password CLI*, and check that `op vault list` shows `eltaller`.

## Notes

- **The NAS still holds rendered secrets.** `secrets.yaml`, `.env` and
  `backup/secrets/` are root-only files there, as before. The services need
  them at runtime, and 1Password doesn't reach the NAS.
- **1Password's SSH agent** can also hold the deploy's ssh key for the NAS.
  Then no private key is left on disk on this machine either.
- **CI never sees a real secret.** It only uses `secrets.dummy.env`.
