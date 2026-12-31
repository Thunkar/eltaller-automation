# Updates

The *Updates* tab of HA's dashboard shows which components of the house have
an update. Each component is an `update` entity in HA. The tab lists them all,
so a new one needs no change there. Nothing installs an update by itself.

## Where the versions come from

| Components | Source |
|---|---|
| Images, Dockerfiles, Python and Go packages, Terraform, GitHub Actions | Renovate finds them by itself |
| Code copied from other projects | Renovate, from `[vendored]` in `config/updates.toml` |
| Tesla, Frigate, Shelly | their own integrations' `update` entities |
| ESPHome boards | the version they were built with, against the ESPHome image in `compose.yaml` |
| Echos | their hassmic version, against echo-dot-assist's releases |
| Matter devices | their firmware, against Matter's public ledger (DCL) |
| DSM and its packages | `backup/dsm-updates.sh`, which DSM's nightly task runs as root |
| This repo | the commit that the NAS runs, against `main` |
| Devices that publish no version | a review by hand, with a date (`[manual]`) |

`.github/workflows/updates.yaml` runs Renovate every day and after each push
to `main`. It publishes `updates.json` on the branch `updates-report`.
`custom_components/eltaller_updates` reads it every hour. The daily run then
opens the pull requests. They need GitHub's setting *Settings → Actions →
General → Allow GitHub Actions to create and approve pull requests*.

A row can also show a mistake in the tracking. The tab lists those first, as
problems, and the phone gets a message when one lasts a day:

- an integration in HA has no rule, or its devices have no `update` entity;
- a version could not be looked up;
- the report or DSM's check is more than 2 days old.

## When you add something

`scripts/check-updates.py` runs in CI and in the deploy. It fails until the new
thing is tracked.

- **An image or a package:** pin it by version and digest. Renovate finds it.
- **Code from another project:** add its folder to `[vendored]`, with the
  version. Then `scripts/vendor.py update <name> <version>` copies it.
- **Your own code** in one of those places: add it to `[own]`.
- **A device with a fixed address:** add it to `[devices]`.
- **An integration in HA's UI:** the tab shows it as untracked. Add its domain to
  a rule in `[integrations]`.
- **A device with no readable version:** add it to `[manual]`.

## Do an update

- **An image or a package:** merge Renovate's PR. The NAS then deploys it. GitHub
  runs CI on the PR after you click *Approve workflows*. Before that, the
  PR's green check is only Renovate's, for the release's age.
  Renovate opens at most 8 at a time, and linuxserver's on Mondays. A release
  must be 3 days old, but most `ghcr.io` images give no date and get their PR
  at once. HA's and ESPHome's `.0` releases usually get a fix within days.
- **Copied code:** run `scripts/vendor.py update <name> <version>` and read the
  diff. See *Copied code* below.
- **A GitHub Action or Renovate itself:** edit `.github/workflows/`. GitHub does
  not let Renovate's token change those files.
- **An ESPHome board:** `scripts/flash-esphome.sh <name>`.
- **A Matter device:** see *Matter server* in `docs/services.md`.
- **A review by hand:** look, then set `reviewed` to today.

To ignore a version, open *Settings → Updates*, pick it, and select *Skip*. The
next version shows again.

## Copied code

A copy is equal to its release plus our changes, which are in
`config/patches/<name>.patch`. `<name>` is the folder's name.
`scripts/vendor.py` checks that for every copy, and CI runs it on each pull
request. It doesn't run on `main`, so a project that disappears from GitHub
can't stop a deploy.

- **Update:** `scripts/vendor.py update soniox <version>`, or the 40 digits of
  the commit for a copy with `commit`. It downloads the release, applies our
  patch, and writes the version in `config/updates.toml`. When a part of the
  patch doesn't fit, it leaves that part in a `.rej` file. Make the change by
  hand, delete the file, and save the patch again.
- **Change a copy:** edit the files, and run `scripts/vendor.py patch <name>`.
  Say why in the docs of that component.
- **A card's address** in `homeassistant/configuration.yaml` ends in `?v=` and a
  hash of its file. The script writes it.

## Limits

- **Alpine packages** in our own images have no pinned version. They change
  only when the image is built again without the cache.
- **DSM's packages** are compared with Synology's Package Center only. Its
  Tailscale is often older than Tailscale's own release.
- **The Echos'** own entities always say that they are up to date, because their
  online updates are off. Look at the ones named `eltaller_esphome_…`.
- GitHub stops a scheduled workflow after 60 days without a commit. The tab
  shows it as an old report.

## Check it

```sh
scripts/check-updates.py                      # everything has an entry
scripts/vendor.py                             # copied code is its release plus our patch, 10 s
scripts/updates-lookup.sh /tmp/renovate.json  # what Renovate finds, 1 min
scripts/updates-report.py /tmp/renovate.json  # the report HA would read
```

Without `GITHUB_COM_TOKEN`, GitHub refuses some lookups, and the report lists
them as problems.
