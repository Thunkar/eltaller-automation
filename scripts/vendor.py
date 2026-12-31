#!/usr/bin/env python3
"""Check and update the code that is copied from other projects.

  scripts/vendor.py                          check every copy
  scripts/vendor.py check <name> ...         check only these
  scripts/vendor.py update <name> <version>  copy another release, or a commit
  scripts/vendor.py patch <name>             save our changes as its patch

<name> is the folder's name, such as soniox. [vendored] in config/updates.toml
says where each copy comes from. A copy must be equal to its release plus our
changes, which are in config/patches/<name>.patch. docs/updates.md explains it.

Needs git and the network, but no token: it downloads from GitHub.
"""
import hashlib
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config/updates.toml"
HA_CONFIG = ROOT / "homeassistant/configuration.yaml"
CARDS = "homeassistant/www/"


def download(url):
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            return response.read()
    except OSError as e:
        sys.exit(f"{url}: {e}")


def source(entry):
    """Return the files of the project at the entry's version: {path: content}."""
    ref = entry.get("commit") or f"refs/tags/{entry['version']}"
    data = download(f"https://codeload.github.com/{entry['repo']}/tar.gz/{ref}")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for member in tar:
            if member.isfile():  # the first folder is <repo>-<version>
                files[member.name.split("/", 1)[1]] = tar.extractfile(member).read()
    return files


def release(key, entry):
    """Return what the copy would be without our changes: {path here: content}."""
    files, name = source(entry), key.rsplit("/", 1)[1]
    if key.startswith(CARDS):
        # The built card is only in the release, not in the repo.
        url = f"https://github.com/{entry['repo']}/releases/download/{entry['version']}/{name}.js"
        found = {f"{key}/{name}.js": download(url)}
    else:
        found = {}
        for there, here in entry.get("copy", {f"custom_components/{name}": key}).items():
            part = {here + path.removeprefix(there): content for path, content in files.items()
                    if path == there or path.startswith(there + "/")}
            if not part:
                sys.exit(f"{name}: {entry['repo']} has no {there}")
            found |= part
    licence = next((c for p, c in sorted(files.items()) if re.fullmatch(r"licen[sc]e(\.\w+)?", p, re.I)), None)
    if licence is None:
        sys.exit(f"{name}: {entry['repo']} has no license file")
    # Some projects have it in the folder too.
    return found | {f"{key}/LICENSE": licence}


def with_version(files, key, entry, version=None):
    """Return the files with a version in manifest.json: the entry's, or another.

    Some projects write it only when they build a release's zip. A patch is made
    with version 0, so that it fits the next release too."""
    path = f"{key}/manifest.json"
    if path not in files or "version" not in entry:
        return files
    version = version or entry["version"].removeprefix("v")
    return files | {path: re.sub(rb'("version": )"[^"]*"', rb'\1"%s"' % version.encode(), files[path])}


def folders(key, entry):
    return [key, *entry.get("also", [])]


def ours(key, entry):
    """Return the copy as it is here, without what git ignores: {path: content}."""
    paths = subprocess.run(["git", "ls-files", "-coz", "--exclude-standard", "--", *folders(key, entry)], cwd=ROOT,
                           check=True, capture_output=True, text=True).stdout.split("\0")
    return {p: (ROOT / p).read_bytes() for p in paths if p and (ROOT / p).is_file()}


def write(root, files):
    for path, content in files.items():
        if ".." in PurePosixPath(path).parts:
            sys.exit(f"{path}: not a path in this repo")
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(content)


def patch_file(key):
    return ROOT / f"config/patches/{key.rsplit('/', 1)[1]}.patch"


def patched(key, entry, reject=False):
    """Return (the release with our patch, the patch's errors)."""
    files, patch = with_version(release(key, entry), key, entry, "0"), patch_file(key)
    if not patch.exists():
        return with_version(files, key, entry), ""
    with tempfile.TemporaryDirectory() as tmp:
        write(Path(tmp), files)
        # Without a repo around it, git apply takes the paths from this folder.
        run = subprocess.run(["git", "apply", "--whitespace=nowarn", *(["--reject"] if reject else []), str(patch)],
                             cwd=tmp, env=os.environ | {"GIT_CEILING_DIRECTORIES": str(Path(tmp).resolve().parent)},
                             capture_output=True, text=True)
        files = {str(f.relative_to(tmp)): f.read_bytes() for f in Path(tmp).rglob("*") if f.is_file()}
    return with_version(files, key, entry), run.stderr if run.returncode else ""


def card_url(key):
    """Return (a pattern for the card's ?v=, the right value). HA serves cards
    with a long cache, so the address must change with the file."""
    name = key.rsplit("/", 1)[1]
    digest = hashlib.sha256((ROOT / key / f"{name}.js").read_bytes()).hexdigest()[:10]
    return re.compile(rf"(/local/{re.escape(name)}/{re.escape(name)}\.js\?v=)(\S*)"), digest


def check(key, entry):
    """Return what is wrong with a copy."""
    wanted, failed = patched(key, entry)
    if failed:
        return [f"{patch_file(key).relative_to(ROOT)} does not apply:\n{failed}"]
    here = ours(key, entry)
    errors = [f"{p}: missing here" for p in sorted(wanted.keys() - here.keys())]
    errors += [f"{p}: not in the release" for p in sorted(here.keys() - wanted.keys())]
    errors += [f"{p}: differs from the release" + (" plus our patch" if patch_file(key).exists() else "")
               for p in sorted(wanted.keys() & here.keys()) if wanted[p] != here[p]]
    if key.startswith(CARDS):
        pattern, digest = card_url(key)
        if [v for _, v in pattern.findall(HA_CONFIG.read_text())] != [digest]:
            errors.append(f"homeassistant/configuration.yaml: the card's address needs ?v={digest}")
    return errors


def set_card_url(key):
    if key.startswith(CARDS):
        pattern, digest = card_url(key)
        HA_CONFIG.write_text(pattern.sub(rf"\g<1>{digest}", HA_CONFIG.read_text()))


def update(key, entry, version):
    field = "commit" if "commit" in entry else "version"
    if field == "commit" and not re.fullmatch(r"[0-9a-f]{40}", version):
        sys.exit(f"{key} is a copy of a commit: give all its 40 digits")
    old, entry = entry[field], entry | {field: version}
    files, failed = patched(key, entry, reject=True)
    for path in ours(key, entry).keys() - files.keys():
        (ROOT / path).unlink()
    write(ROOT, files)
    start, end = f'[vendored."{key}"]\n', f'{field} = "{old}"\n'
    before, rest = CONFIG.read_text().split(start)
    CONFIG.write_text(before + start + rest.replace(end, f'{field} = "{version}"\n', 1))
    set_card_url(key)
    print(f"{key}: {old} -> {version}")
    if failed:
        name = key.rsplit("/", 1)[1]
        sys.exit(f"{failed}\nPart of our patch does not fit this release. Make the changes of the .rej files by hand,\n"
                 f"delete those files, and run: scripts/vendor.py patch {name}")


def save_patch(key, entry):
    theirs, here = (with_version(f, key, entry, "0") for f in (release(key, entry), ours(key, entry)))
    patch = patch_file(key)
    if left := [p for p in here if p.endswith((".rej", ".orig"))]:
        sys.exit("Delete these first: " + ", ".join(left))
    set_card_url(key)
    with tempfile.TemporaryDirectory() as tmp:
        write(Path(tmp) / "a", theirs)
        write(Path(tmp) / "b", here)
        # The paths are a/<path> and b/<path> already.
        run = subprocess.run(["git", "diff", "--no-index", "--no-color", "--no-ext-diff", "--no-renames", "--no-prefix", "a", "b"],
                             cwd=tmp, capture_output=True)
    if run.returncode not in (0, 1):
        sys.exit(run.stderr.decode())
    if not run.stdout:
        patch.unlink(missing_ok=True)
        print(f"{key}: equal to its release, so it needs no patch")
        return
    patch.parent.mkdir(exist_ok=True)
    patch.write_bytes(run.stdout)
    print(f"{patch.relative_to(ROOT)} written")


def main(args):
    entries = {}
    for key, entry in tomllib.loads(CONFIG.read_text())["vendored"].items():
        entries[key.rsplit("/", 1)[1]] = (key, entry)
    command, names = (args[0], args[1:]) if args else ("check", [])
    version = names.pop() if command == "update" and len(names) == 2 else None
    if command not in ("check", "update", "patch") or command != "check" and len(names) != 1 or (command == "update") != bool(version):
        sys.exit(__doc__)
    if unknown := [n for n in names if n not in entries]:
        sys.exit(f"No copy with the name {', '.join(unknown)}. There are: {', '.join(sorted(entries))}")
    if command == "update":
        return update(*entries[names[0]], version)
    if command == "patch":
        return save_patch(*entries[names[0]])
    wrong = 0
    for name in names or entries:
        errors = check(*entries[name])
        wrong += bool(errors)
        print(f"{name}: " + ("OK" if not errors else "\n  " + "\n  ".join(errors)))
    if wrong:
        sys.exit("Put a change of ours in the patch with: scripts/vendor.py patch <name>")


if __name__ == "__main__":
    main(sys.argv[1:])
