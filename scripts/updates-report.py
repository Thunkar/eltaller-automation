#!/usr/bin/env python3
"""Turn Renovate's report into the one that Home Assistant reads.

  scripts/updates-report.py <Renovate's report>     prints JSON

One item per component: id, name, group, installed, latest, url, note, files.
Then the rules of config/updates.toml that HA needs, and `problems`: versions
that could not be looked up. docs/updates.md explains it.
"""
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("check_updates", ROOT / "scripts/check-updates.py")
check_updates = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_updates)

GROUPS = {"docker-compose": "service", "regex": "copied"}  # the rest: "build"
SHORT = 10  # digits of a digest or a commit


def short(digest):
    return digest.removeprefix("sha256:")[:SHORT]


def link(dep, update):
    source = (dep.get("sourceUrl") or "").rstrip("/").removesuffix(".git")
    if dep["datasource"] == "git-refs":
        return f"https://github.com/{dep['depName']}/compare/{dep['currentDigest'][:SHORT]}...{update['newDigest'][:SHORT]}"
    if dep["datasource"].startswith("github-"):
        source = f"https://github.com/{dep['packageName']}"
    if source.startswith("https://github.com/") and source.count("/") == 4:
        return source + "/releases"
    return source or dep.get("homepage")


def versions(dep):
    """Return (installed, latest, update). The latest is the highest version."""
    # A range (~> 1.60) has its real version in a lock file.
    installed, digest = dep.get("lockedVersion") or dep.get("currentValue").removeprefix("=="), dep.get("currentDigest")
    updates = {u["updateType"]: u for u in dep.get("updates", [])}
    update = next((updates[t] for t in ("major", "minor", "patch") if t in updates), None)
    if update:
        latest = update["newVersion"] if dep.get("lockedVersion") else update.get("newValue") or update["newVersion"]
        return installed, latest, update
    update = updates.get("digest")
    if not digest or dep["datasource"] == "github-tags":
        return installed, installed, None
    # The same version, built again: show the digest too.
    if dep["datasource"] == "git-refs":
        return short(digest), short(update["newDigest"]) if update else short(digest), update
    if update:
        return f"{installed} ({short(digest)})", f"{installed} ({short(update['newDigest'])})", update
    return installed, installed, None


def main(path):
    config = check_updates.load()
    copied = {e["repo"]: (folder, e) for folder, e in config["vendored"].items()}
    repository = next(iter(json.loads(Path(path).read_text())["repositories"].values()))
    firmware = {f["repo"]: (key, f) for key, f in config["firmware"].items()}
    items, devices, problems, seen = {}, {}, [], set()

    for manager, files in repository.get("packageFiles", {}).items():
        for file in files:
            for dep in file["deps"]:
                name, skip = dep.get("depName"), dep.get("skipReason")
                seen.add(name)
                where = file["packageFile"]
                if name in config["own"] or dep.get("depType") == "indirect" or skip == "unspecified-version" \
                        or dep.get("datasource") == "python-version" or dep.get("depType") == "required_version":
                    continue
                note = config["follows"].get(name)
                if skip and not (skip == "disabled" and note):
                    problems.append(f"{name} ({where}): {skip}")
                    continue
                problems += [f"{name} ({where}): {w['message']}" for w in dep.get("warnings", [])]
                # Without this field, Renovate did not understand the version. It then
                # finds no update and gives no warning.
                if dep["datasource"] != "git-refs" and not note and not dep.get("currentVersion"):
                    problems.append(f"{name} ({where}): Renovate can't compare its version, {dep.get('currentValue')}")
                installed, latest, update = versions(dep)
                if name in firmware:
                    key, entry = firmware[name]
                    if not update:
                        problems.append(f"{name} ({where}): no release found")
                    devices[key] = {"latest": latest, "url": link(dep, update), "note": entry["note"]}
                    continue
                key = f"{dep['datasource']}:{name}"
                if key in items:  # the same image in another Dockerfile
                    item = items[key]
                    item["files"] = sorted({*item["files"], where})
                    if installed != item["installed"] and latest != installed:
                        item |= {"installed": installed, "latest": latest}
                    continue
                group, title = GROUPS.get(manager, "build"), name
                if name in copied:
                    folder, _ = copied[name]
                    short_name = folder.rsplit("/", 1)[1]
                    title, where = f"{short_name} ({name})", folder
                    patch = f"config/patches/{short_name}.patch"
                    note = f"Changed here: {patch}" if (ROOT / patch).exists() else None
                elif manager == "regex":
                    group = "build"
                elif manager == "docker-compose":
                    title = name.split("/", 1)[1] if name.count("/") > 1 else name
                items[key] = {
                    # The last part of the name: caddy, for github.com/caddyserver/caddy/v2.
                    "id": re.sub(r"[^a-z0-9]+", "_", f"{group}_{re.sub(r'/v[0-9]+$', '', name).rsplit('/', 1)[-1]}".lower()),
                    "name": title, "group": group, "installed": installed, "latest": latest,
                    "url": link(dep, update or {"newDigest": dep.get("currentDigest") or ""}),
                    "note": note, "files": [where],
                }

    # Renovate skips what it can't read without a word.
    for file, image in check_updates.images():
        if (name := image.split("@")[0].rsplit(":", 1)[0]) not in seen:
            problems.append(f"{name} ({file}): Renovate did not see it")
    problems += [f"{repo} ({folder}): Renovate did not see it" for repo, (folder, _) in (copied | firmware).items() if repo not in seen]

    ids = [i["id"] for i in items.values()]
    problems += [f"{i}: two components have this id" for i in sorted({i for i in ids if ids.count(i) > 1})]
    print(json.dumps({
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commit": subprocess.run([ROOT / "scripts/deployed-commit.sh"], check=True, capture_output=True, text=True).stdout.strip(),
        "items": sorted(items.values(), key=lambda i: (i["group"], i["name"])),
        "firmware": devices,
        "problems": sorted(set(problems)),
        "manual": {k: v | {"reviewed": v["reviewed"].isoformat()} for k, v in config["manual"].items()},
        "integrations": config["integrations"],
    }, indent=1))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
