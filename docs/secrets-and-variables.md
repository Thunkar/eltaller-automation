# Secrets and variables: one source each

Status: **proposed**. This document describes the system and how to migrate
to it. Run the migration on the machine that has `.secrets/`. Once it's done,
update this status line and the README.

## Today

Values live in too many places:

- **Secrets** are spread over about a dozen files in `.secrets/`: HA's and
  ESPHome's YAML, the compose env, loose token and login files, the
  backup's files, and the Terraform state. `scripts/init-secrets.sh` creates
  them, two `*.example.yaml` files hold the CI dummies, and backing them up
  to 1Password is a manual step.
  One value, the backup webhook id, is needed by both HA and the backup
  service, so the deploy copies it from one file to the other.
- **Settings** of this installation (the NAS's address and user, folder
  paths, time zone, uid/gid) are hard-coded across `compose.yaml`, the
  scripts, HA's and ESPHome's YAML and the docs. Changing one means
  searching for it.

## The design

Two sources, and nothing else holds a value:

| | Where | In git | Holds |
|---|---|---|---|
| **Secrets** | 1Password vault `eltaller` | no | credentials, keys, tokens, and anything private even if not a credential (home location, private domain names) |
| **Variables** | `config/variables.env` | yes (public repo) | everything else that describes this installation, or appears in more than one file |

Three committed files connect them to the code:

- **`config/secrets.env`** names every secret: one line per secret, holding
  only a 1Password reference, never a value.
  `BACKUP_RESTIC_PASSWORD=op://eltaller/backup/restic-password`
- **`config/secrets.dummy.env`** has the same names with dummy values, for CI
  and for local checks without 1Password.
- **Templates** describe every file a consumer needs, such as
  `homeassistant/secrets.yaml.tmpl`. They contain `${NAME}` placeholders.

### How a script gets the values

Every entry script (`deploy.sh`, `terraform.sh`, `flash-esphome.sh`,
`dashboard.sh`, `pull-from-nas.sh`, the checks) starts by sourcing
`scripts/lib/env.sh`. That file:

1. Returns at once if the environment is already loaded (`ELTALLER_ENV` is
   set).
2. With `ELTALLER_SECRETS=dummy` (CI and the checks), exports
   `config/variables.env` and `config/secrets.dummy.env`, then continues.
3. Otherwise re-executes the script under 1Password:
   `exec op run --env-file config/variables.env --env-file config/secrets.env -- "$0" "$@"`
   with `ELTALLER_ENV=1`. The 1Password app asks for approval once (Touch ID)
   and the script runs with every value in its environment. `op run` also
   masks secret values in the script's output.

Scripts only ever read environment variables (`"${NAS_HOST:?}"`). They never
read a secrets file.

Interactive commands (`terraform apply` asks for confirmation) run with
`op run --no-masking`, because masking buffers the output.

### How a consumer gets its files

`scripts/render.py <out-dir>` renders every template from the environment
into a staging directory. The deploy ships that directory, as it ships
`.secrets/` copies today. Nothing is rendered into the working tree.

| Template | Rendered to | Read by |
|---|---|---|
| `homeassistant/secrets.yaml.tmpl` | `homeassistant/secrets.yaml` | HA's `!secret` |
| `esphome/secrets.yaml.tmpl` | `esphome/secrets.yaml` | ESPHome's `!secret` (deploy, flash, checks) |
| `config/compose.env.tmpl` | `.env` | `docker compose` interpolation on the NAS |
| `backup/secrets.tmpl/*` | `backup/secrets/*` | the backup service (one value per file, mode 600) |

HA and ESPHome have no environment of their own, so their `secrets.yaml`
carries the variables they need too, such as `internal_url` and `timezone`.

Rendering rules, which `render.py` enforces:

- An unknown `${NAME}` is an error, and so is an empty value. Nothing
  renders half-filled.
- In `.yaml` templates, a value that is exactly `${NAME}` is written as a
  JSON-quoted string, so any character is safe in YAML. HA and ESPHome
  coerce numbers where they expect them. Placeholders inside longer text
  (`http://${NAS_HOST}:8123`) are only allowed for variables.
- In `.env` output every value is single-quoted, because compose would
  otherwise expand a `$` inside a password.
- Multi-line values (the ssh private key) are only allowed in one-value
  files.

`scripts/check-env.sh` (run in CI) checks that:

- `secrets.env` and `secrets.dummy.env` have the same names;
- every placeholder in the templates and every `${…}` in `compose.yaml` is
  defined in `variables.env` or `secrets.env`;
- every name defined is used somewhere;
- `secrets.env` contains only `op://` references.

### Names

- Environment names: `UPPER_SNAKE`, prefixed by what they belong to: `NAS_`,
  `HA_`, `ESPHOME_`, `SHELLY_`, `PORTAINER_`, `BACKUP_`, `HETZNER_`.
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

1. Downloads it into a temporary directory
   (`op document get terraform-state --vault eltaller --out-file …`) and
   points the local backend there.
2. Runs Terraform.
3. If the command can change state (`apply`, `import`, `state …`,
   `destroy`), uploads it again with `op document edit terraform-state … `.
4. Deletes the temporary copy.

`terraform.sh` holds a lock file while it runs. There is one operator, so
that's enough. A shared backend such as Hetzner Object Storage would cost a
monthly fee for a few kilobytes.

After `apply`, the script also stores the restic repository location in
1Password (`op item edit backup repository=…`) instead of writing a file.

### Day-to-day

- **New secret:** add the field in 1Password
  (`op item edit <item> --vault eltaller '<field>[password]=…'`, or
  `--generate-password` for a random one). Then add its line to
  `secrets.env` and `secrets.dummy.env`, and the placeholder to the
  template that needs it.
- **New ESPHome device:**
  1. In the `esphome` item, add a concealed field `api_key_<name>` holding
     the output of `openssl rand -base64 32`.
  2. Add `ESPHOME_API_KEY_<NAME>` to both env files and
     `api_key_<name>: ${ESPHOME_API_KEY_<NAME>}` to
     `esphome/secrets.yaml.tmpl`.
- **New variable:** add it to `variables.env` and use it.
- **New anything, by hand:** add fields in the 1Password app rather than with
  `op item edit … field=value`, which puts the value on a command line.
- **Losing this machine** loses nothing: install the 1Password app and
  `op`, clone the repo, deploy.

## Inventory

### Secrets

| Today | Name | 1Password (`op://eltaller/…`) | Item type |
|---|---|---|---|
| `homeassistant.yaml` `home_latitude` | `HA_HOME_LATITUDE` | `home-assistant/latitude` | Secure Note |
| `homeassistant.yaml` `home_longitude` | `HA_HOME_LONGITUDE` | `home-assistant/longitude` | ″ |
| `homeassistant.yaml` `home_elevation` | `HA_HOME_ELEVATION` | `home-assistant/elevation` | ″ |
| `ha-token` | `HA_TOKEN` | `home-assistant/deploy-token` | ″ |
| `ha-owner.txt` | none (only for people) | `home-assistant-owner/username`, `/password` | Login |
| `homeassistant.yaml` `backup_webhook_id` | `BACKUP_HA_WEBHOOK_ID` | `backup/ha-webhook-id` | Secure Note |
| `homeassistant.yaml` `shelly_em_username` | `SHELLY_EM_USERNAME` | `shelly-em/username` | Login |
| `homeassistant.yaml` `shelly_em_password` | `SHELLY_EM_PASSWORD` | `shelly-em/password` | ″ |
| `devices.env` | merged into the Shelly item | `shelly-em/…` | ″ |
| `homeassistant.yaml` `esphome_dashboard_url` | `ESPHOME_DASHBOARD_URL` | `esphome/dashboard-url` | Secure Note |
| `stack.env` `ESPHOME_DASHBOARD_PASSWORD` | `ESPHOME_DASHBOARD_PASSWORD` | `esphome/dashboard-password` | ″ |
| `esphome.yaml` `fallback_ap_password` | `ESPHOME_FALLBACK_AP_PASSWORD` | `esphome/fallback-ap-password` | ″ |
| `esphome.yaml` `api_key_<device>` (6) | `ESPHOME_API_KEY_<DEVICE>` | `esphome/api_key_<device>` | ″ |
| `esphome.yaml` `wifi_ssid` | `WIFI_SSID` | `wifi/ssid` | Secure Note |
| `esphome.yaml` `wifi_password` | `WIFI_PASSWORD` | `wifi/password` | ″ |
| `stack.env` `PORTAINER_TRUSTED_ORIGINS` | `PORTAINER_TRUSTED_ORIGINS` | `portainer/trusted-origins` | Secure Note |
| `backup/restic-password` | `BACKUP_RESTIC_PASSWORD` | `backup/restic-password` | Secure Note |
| `backup/repository` | `BACKUP_REPOSITORY` | `backup/repository` (written by `terraform.sh apply`) | ″ |
| `backup/storagebox_ed25519` | `BACKUP_SSH_KEY` | `storagebox-key/private key?ssh-format=openssh` | SSH Key |
| `backup/storagebox_ed25519.pub` | `BACKUP_SSH_PUBLIC_KEY` | `storagebox-key/public key` | ″ |
| `hcloud-token` | `HETZNER_API_TOKEN` | `hetzner/api-token` | Secure Note |
| `terraform.tfstate` | none | Document `terraform-state` | Document |

Secure Notes hold their values in custom fields named as above. The fields
`restic-password`, `ha-webhook-id`, the API keys, tokens and passwords are
concealed; the rest are text. Login and SSH Key items use their built-in
fields (`username`, `password`, `private key`, `public key`). The SSH key's
field names contain a space, so quote those two references in
`secrets.env`.

### Variables (`config/variables.env`)

| Name | Value | Today hard-coded in |
|---|---|---|
| `NAS_HOST` | `192.168.1.181` | `deploy.sh`, `pull-from-nas.sh`, `dashboard.sh`, `configuration.yaml` |
| `NAS_SSH_USER` | `lookatflowersofthemountain` | the same three scripts |
| `NAS_UID` / `NAS_GID` | `1026` / `100` | `compose.yaml` (matter-server, Jellyfin, qBittorrent) |
| `NAS_STACK_DIR` | `/volume2/docker/eltaller` | `deploy.sh`, `pull-from-nas.sh`, `compose.yaml` |
| `NAS_DOCKER_DIR` | `/volume2/docker` | `compose.yaml` (every data folder) |
| `NAS_MEDIA_DIR` | `/volume3/torrent` | `compose.yaml` |
| `NAS_MEMORIES_DIR` | `/volume1/Memories` (confirm) | `compose.yaml` |
| `TZ` | `Europe/Madrid` | `compose.yaml` (×5), `configuration.yaml`, ESPHome devices (×5) |
| `HA_INTERNAL_URL` | `http://192.168.1.181:8123` | `configuration.yaml` |
| `SHELLY_EM_HOST` | `192.168.1.4` | `packages/energy.yaml` |
| `HETZNER_STORAGE_BOX_TYPE` | `bx21` | `terraform/main.tf` default |
| `HETZNER_LOCATION` | `fsn1` | `terraform/main.tf` default |

## Migration

Every step runs on the machine that has `.secrets/`.

### 0. Prerequisites

1. In the 1Password app, turn on *Settings → Developer → Integrate with
   1Password CLI*. Then install `op` (`brew install 1password-cli`, version
   2.23 or later) and check that `op whoami` works.
2. Create the vault: `op vault create eltaller`.
3. `git switch offsite-backup && git pull` (or `main` once it's merged).

### 1. Safety copy, before anything changes

Put the current `.secrets/` into 1Password as one archive:

```sh
tar -czf - .secrets | op document create - --vault eltaller \
  --title "secrets-backup-$(date +%F)" --file-name secrets.tgz
```

Until the migration is verified, this archive is the fallback.

### 2. Build the system

Make the changes described above, in one branch:

- `config/variables.env`, `config/secrets.env`, `config/secrets.dummy.env`.
- `scripts/lib/env.sh`, `scripts/render.py`, `scripts/check-env.sh`.
- The templates: `homeassistant/secrets.yaml.tmpl`,
  `esphome/secrets.yaml.tmpl`, `config/compose.env.tmpl`,
  `backup/secrets.tmpl/`.
- Replace hard-coded values with variables: `${NAS_…}` and `${TZ}` in
  `compose.yaml`; `!secret internal_url` and `!secret timezone` in HA and
  ESPHome; environment variables in the scripts.
- `deploy.sh` renders into its staging directory instead of copying from
  `.secrets/`. `dashboard.sh`, `pull-from-nas.sh` and `ha-*.py` take
  `HA_TOKEN` from the environment. `terraform.sh` handles the state as
  described above.
- CI sets `ELTALLER_SECRETS=dummy` and runs `check-env.sh`. `image-of.sh`
  loads the dummy environment instead of its two hard-coded variables.
- Delete `scripts/init-secrets.sh` and the two `secrets.example.yaml` files.
  Update the README's *Secrets* section and the backup setup steps in
  `docs/services.md`.

### 3. Import the values, in one go

A one-off script, `scripts/migrate-secrets.sh`, reads `.secrets/` and creates
every item in the inventory. It is deleted after the migration.

- It builds each item as a JSON item template and pipes it to
  `op item create --vault eltaller -`, so no value ever appears in a
  command line or in shell history.
- For the backup values that don't exist yet, it generates them in
  1Password instead:
  - `op item create --category "SSH Key" --title storagebox-key --vault eltaller --ssh-generate-key ed25519`
  - `--generate-password` for the restic password and the webhook id.
  It does this only if `.secrets/backup/` doesn't have them; if it does,
  it imports them, because a restic repository may already use that
  password.
- It uploads the Terraform state as the `terraform-state` document, if it
  exists.
- It skips an item that already exists, so it is safe to run again.

### 4. Verify, before deploying

Give `render.py` a temporary `--compare <dir>` option. It renders into a
temporary directory, loads both sides (YAML, env and one-value files), and
lists every key whose value differs from the file in `.secrets/`. Quoting
doesn't count as a difference.

```sh
scripts/render.py --compare .secrets     # runs under op run, via lib/env.sh
```

Expect no differences, apart from the new keys such as `internal_url` and
`timezone`. Then run the checks:
`check-env.sh`, `check-homeassistant.sh`, `check-esphome.sh`,
`check-backup.sh`, `terraform.sh validate`.

### 5. Switch over

1. Commit, then deploy with `scripts/deploy.sh`. Confirm that HA comes up,
   the ESPHome devices stay connected (their API keys are unchanged), and
   Portainer and ESPHome still accept logins.
2. Run `scripts/terraform.sh plan`. With the state now coming from
   1Password, it should show no changes (or the Storage Box to create, if
   that hasn't happened yet).
3. Delete `.secrets/`: `rm -rf .secrets`. The safety archive from step 1
   stays in 1Password. Delete it once a few deploys have worked.
4. Delete `scripts/migrate-secrets.sh`, set this document's status to
   *in use*, and merge.

### 6. Then finish the backup

Continue with the backup setup in `docs/services.md`. With this system in
place, the steps change:

- Put the Hetzner API token in `hetzner/api-token`.
- The restic password and the ssh key already exist in 1Password.
- `terraform.sh apply` stores the repository location there too.

## Notes

- **The NAS still holds rendered secrets.** `secrets.yaml`, `.env` and
  `backup/secrets/` are root-only files there, as today. The services need
  them at runtime, and 1Password doesn't reach the NAS.
- **1Password's SSH agent** can also hold the deploy's ssh key for the NAS.
  Then no private key is left on disk on this machine either.
- **CI never sees a real secret.** It only uses `secrets.dummy.env`.
