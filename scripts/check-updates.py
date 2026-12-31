#!/usr/bin/env python3
"""Check that everything here is tracked for updates (docs/updates.md).

Fails when something has no entry in config/updates.toml: a folder of copied
code, a pinned download, or a device of config/devices.toml. Also when an
image has no version and digest, or a copied integration's version differs from
its entry. Needs no network. CI and the deploy run it.
"""
import json
import re
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Each folder in these is either copied from a project or our own.
CODE_DIRS = ["homeassistant/custom_components", "homeassistant/www", "esphome", "esphome/components"]
VENDORED = {"from", "repo", "version", "branch", "commit", "also", "copy"}
MANUAL = {"name": str, "how": str, "reviewed": date, "days": int}
# Code that ESPHome or a script downloads: a release's file, or a repo at a ref.
DOWNLOAD = re.compile(r"github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/(?:releases/download|raw|archive)/|"
                      r"raw\.githubusercontent\.com/([\w.-]+/[\w.-]+)/|"
                      r"^\s*(?:-\s*)?(?:source|url):\s*(?:github://|https://github\.com/)([\w.-]+/[\w.-]+)", re.M)


def load():
    return tomllib.loads((ROOT / "config/updates.toml").read_text())


def images():
    """Return [(file, image)] for compose.yaml and every Dockerfile."""
    found = [("compose.yaml", i) for i in re.findall(r"^\s+image:\s*(\S+)", (ROOT / "compose.yaml").read_text(), re.M)]
    for path in sorted(ROOT.glob("*/Dockerfile")):
        text = path.read_text()
        stages = set(re.findall(r"^FROM\s+\S+\s+AS\s+(\S+)", text, re.M | re.I))
        found += [(str(path.relative_to(ROOT)), i) for i in re.findall(r"^FROM\s+(\S+)", text, re.M) if i not in stages]
    return found


def check():
    config, errors = load(), []
    vendored, own, manual = config["vendored"], config["own"], config["manual"]
    # Only files that git has or would add, not a build's leftovers.
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, check=True,
                           capture_output=True, text=True).stdout.splitlines()
    files = [f for f in files if (ROOT / f).is_file()]

    folders = {}  # folder -> the entry it belongs to
    for key, entry in vendored.items():
        for folder in [key, *entry.get("also", [])]:
            folders[folder] = key
            if not (ROOT / folder).is_dir():
                errors.append(f"vendored {key}: {folder} is not a folder here")
        if entry.keys() - VENDORED or not (entry.keys() >= {"from", "repo", "version"}
                                           or entry.keys() >= {"from", "repo", "branch", "commit"}):
            errors.append(f"vendored {key}: needs from, repo, and version or branch and commit")
        manifest = ROOT / key / "manifest.json"
        if manifest.exists() and "version" in entry:
            version = json.loads(manifest.read_text()).get("version")
            if version != entry["version"].removeprefix("v"):
                errors.append(f"vendored {key}: its manifest.json has version {version}, not {entry['version']}")
    # scripts/vendor.py finds an entry and its patch by the folder's name.
    names = [key.rsplit("/", 1)[1] for key in vendored]
    errors += [f"vendored: two folders have the name {n}" for n in sorted({n for n in names if names.count(n) > 1})]
    errors += [f"config/patches/{p.name}: no copy has this name" for p in sorted((ROOT / "config/patches").glob("*"))
               if p.name.removesuffix(".patch") not in names]
    for parent in CODE_DIRS:
        depth = parent.count("/") + 1
        children = {"/".join(f.split("/")[: depth + 1]) for f in files
                    if f.startswith(parent + "/") and f.count("/") > depth}
        for folder in sorted(children - folders.keys() - own.keys() - set(CODE_DIRS)):
            errors.append(f"{folder}: no entry in [vendored] or [own]")
        errors += [f"{f}: put it in a folder with an entry in [vendored] or [own]" for f in files
                   if parent.endswith("/www") and re.fullmatch(re.escape(parent) + r"/[^/]+\.m?js", f)]

    repos = {e["repo"].lower() for e in vendored.values()}
    for f in files:
        if not f.startswith(("esphome/", "scripts/")) and not f.endswith("Dockerfile") or f.startswith(tuple(folders)) or f == "scripts/check-updates.py":
            continue
        for match in DOWNLOAD.finditer((ROOT / f).read_text(errors="ignore")):
            repo = next(filter(None, match.groups()))
            if repo.lower() not in repos:
                errors.append(f"{f}: downloads from {repo}, which has no entry in [vendored]")

    for f, image in images():
        if not re.fullmatch(r"[^:@\s]+:[^@\s]+@sha256:[0-9a-f]{64}", image):
            errors.append(f"{f}: {image} needs a version and a digest")

    for name, entry in manual.items():
        if {k: type(v) for k, v in entry.items()} != MANUAL:
            errors.append(f"manual {name}: needs exactly name, how, reviewed (a date) and days")

    integrations = config["integrations"]
    rules = {"manual": integrations["manual"].keys()} | {k: v for k, v in integrations.items() if k != "manual"}
    if rules.keys() != {"entity", "esphome", "matter", "software", "manual"}:
        errors.append("integrations: the rules are entity, esphome, matter, software and manual")
    domains = [d for rule in rules.values() for d in rule]
    errors += [f"integrations: {d} has more than one rule" for d in sorted({d for d in domains if domains.count(d) > 1})]
    errors += [f"integrations.manual {d}: no [manual.{m}]" for d, m in integrations["manual"].items() if m not in manual]

    devices = tomllib.loads((ROOT / "config/devices.toml").read_text())
    services = set(re.findall(r"^  ([\w-]+):\n", (ROOT / "compose.yaml").read_text().split("\nservices:\n")[1].split("\nnetworks:\n")[0], re.M))
    known = {"integration": set(domains), "manual": manual.keys(), "service": services}
    errors += [f"devices.toml: {d} has no entry in [devices]" for d in devices.keys() - config["devices"].keys()]
    for name, rule in config["devices"].items():
        kind, _, target = rule.partition(":")
        if name not in devices:
            errors.append(f"devices {name}: not in config/devices.toml")
        if rule != "dsm" and target not in known.get(kind, ()):
            errors.append(f"devices {name}: {rule} does not exist")

    if errors:
        sys.exit("config/updates.toml:\n  " + "\n  ".join(errors))
    print(f"config/updates.toml OK ({len(vendored)} copied, {len(images())} images, "
          f"{len(devices)} devices, {len(domains)} integrations)")


if __name__ == "__main__":
    check()
