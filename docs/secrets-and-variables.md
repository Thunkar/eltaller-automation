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

### The NAS's copy

The NAS deploys `main` itself (*Deploying* in `README.md`), and has no access
to 1Password. A service account can only be limited by vault, and `eltaller`
also holds logins that no deploy needs. So `scripts/push-secrets.sh` copies only
the secrets that the templates and `scripts/deploy.sh` use, to
`/volume2/docker/deployer/secrets.env`. Only the NAS user can read that file.
The deployer sets `ELTALLER_SECRETS` to its path, and `env.sh` loads it.

The copy doesn't update itself. After you add a secret, run
`scripts/push-secrets.sh`. After you change a value, add `--deploy`. A deploy that misses a secret stops before it
changes anything.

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
| `dnsmasq/dnsmasq.conf.tmpl` | `dnsmasq/dnsmasq.conf` | dnsmasq |
| `caddy/sites.caddy.tmpl` | `caddy/sites.caddy` | Caddy (one value) |

`render.py` also writes `dnsmasq/devices.conf`, from `config/devices.toml`.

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
- `.conf` templates hold only variables.
- In `.env` output every value is single-quoted, because compose would
  otherwise expand a `$` inside a password. A value can't contain `'`.
- Multi-line values (the ssh private key, Caddy's sites) are only allowed in one-value
  files.
- Every rendered file is mode 600.

`scripts/check-env.sh` (run in CI) checks that:

- `secrets.env` and `secrets.dummy.env` have the same names;
- `secrets.env` contains only `op://` references;
- no name is both a variable and a secret;
- every placeholder in the templates and every `${…}` in `compose.yaml` is
  defined, and every `${…}` in `compose.yaml` is in `.env.tmpl`;
- every name defined is used by a template, `compose.yaml` or a script;
- `config/devices.toml` is well formed, repeats no MAC or IP, and has every
  `*_HOST` address in `variables.env`.

`compose.yaml` writes each one as `${NAME:?}`, so a missing value stops
compose instead of turning a data path into `/something`.

### Names

- Environment names: `UPPER_SNAKE`, prefixed by what they belong to: `NAS_`,
  `HA_`, `ESPHOME_`, `SHELLY_`, `WIFI_`, `PORTAINER_`, `IMMICH_`, `FILES_`,
  `BACKUP_`, `HETZNER_`, `CADDY_`.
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
  template that needs it. Run `scripts/check-env.sh`, and
  `scripts/push-secrets.sh` before you merge.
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

## The items in 1Password

`config/secrets.env` lists every secret and where it is. Two items in the
vault are not there, because no script reads them through it:

- `home-assistant-owner`: the Login of HA's owner account, for people.
- `terraform-state`: a Document that `terraform.sh` reads and writes.

Secure Notes hold their values in custom fields. Passwords, keys, tokens and
the webhook id are concealed; the rest are text. Login and SSH Key items use
their built-in fields (`username`, `password`, `private key`, `public key`).
The SSH key's field names contain a space, so `secrets.env` quotes those two
references.

## Set up a new machine

1. Install the 1Password app and the CLI (`paru -S 1password-cli`).
2. Turn on *Settings → Developer → Integrate with 1Password CLI*.
3. Check that `op vault list` shows `eltaller`.

## Notes

- **The NAS still holds secrets.** `secrets.yaml`, `.env` and
  `backup/secrets/` are there because the services need them at runtime.
  `deployer/secrets.env` is there for the deploys.
- **1Password's SSH agent** can also hold the deploy's ssh key for the NAS.
  Then no private key is left on disk on this machine either.
- **CI never sees a real secret.** It only uses `secrets.dummy.env`.
