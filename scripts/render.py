#!/usr/bin/env python3
"""Render the templates in config/templates/ from the environment.

    scripts/render.py <out-dir> [subdir ...]

Each config/templates/<path>.tmpl becomes <out-dir>/<path>, mode 600. With
subdirs (such as `esphome`), only the templates under them are rendered.
dnsmasq/devices.conf has no template: it is written from config/devices.toml.
The entry scripts call this with the environment that scripts/lib/env.sh
loaded.

A placeholder is ${NAME}. The rules depend on the output file:

- *.yaml: a value that is exactly one placeholder, or one word and a
  placeholder (such as `Bearer ${TOKEN}`), is written as a JSON-quoted
  string, so any character is safe. Placeholders inside longer
  text are allowed only for variables (config/variables.env), whose values
  are plain.
- *.conf: placeholders are allowed only for variables.
- .env: each line is NAME=${OTHER}, written single-quoted so that compose
  doesn't expand a $ inside a value.
- any other file holds one value: its whole content is one placeholder.
  Only these files may hold a multi-line value (an ssh key).

An unset or empty value, or CHANGE_ME, is an error: nothing renders
half-filled. Comment lines (#) are copied unchanged.
"""
import json
import os
import re
import sys
from pathlib import Path

import devices

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "config" / "templates"
PLACEHOLDER = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")
VARIABLES = set(
    re.findall(r"^([A-Z][A-Z0-9_]*)=", (ROOT / "config/variables.env").read_text(), re.M)
)

errors = []


def value(name, where, multiline=False):
    v = os.environ.get(name)
    if v is None:
        errors.append(f"{where}: {name} is not set")
        return ""
    if v.strip() in ("", "CHANGE_ME"):
        errors.append(f"{where}: {name} is empty or CHANGE_ME: set it in 1Password")
        return ""
    if "\n" in v.strip() and not multiline:
        errors.append(f"{where}: {name} has several lines, allowed only in a one-value file")
        return ""
    return v


def render_text(text, where):
    for name in PLACEHOLDER.findall(text):
        if name not in VARIABLES:
            errors.append(f"{where}: secret {name} inside text; give it a line of its own")
    return PLACEHOLDER.sub(lambda m: value(m[1], where), text)


def render_yaml(text, where):
    out = []
    for line in text.splitlines():
        whole = re.fullmatch(r"(\s*[\w-]+:\s*)([A-Za-z]+ )?\$\{([A-Z][A-Z0-9_]*)\}\s*", line)
        if line.lstrip().startswith("#"):
            out.append(line)
        elif whole:
            out.append(whole[1] + json.dumps((whole[2] or "") + value(whole[3], where)))
        else:
            out.append(render_text(line, where))
    return "\n".join(out) + "\n"


def render_env(text, where):
    out = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            out.append(line)
            continue
        m = re.fullmatch(r"([A-Z][A-Z0-9_]*)=\$\{([A-Z][A-Z0-9_]*)\}", line.strip())
        if not m:
            errors.append(f"{where}: expected NAME=${{NAME}}, got: {line}")
            continue
        v = value(m[2], where)
        if "'" in v:
            errors.append(f"{where}: {m[2]} contains ', which a compose .env can't quote")
        out.append(f"{m[1]}='{v}'")
    return "\n".join(out) + "\n"


def render_one(text, where):
    m = re.fullmatch(r"\$\{([A-Z][A-Z0-9_]*)\}", text.strip())
    if not m:
        errors.append(f"{where}: a one-value file must hold exactly one placeholder")
        return ""
    # op can return an ssh key with CRLF line ends, which ssh can't load. It did
    # in a deploy from a Mac, and the backup failed (2026-12-27).
    return value(m[1], where, multiline=True).replace("\r", "").strip("\n") + "\n"


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    out_dir = Path(sys.argv[1])
    roots = [TEMPLATES / d for d in sys.argv[2:]] or [TEMPLATES]
    rendered = {}
    for root in roots:
        if not root.is_dir():
            sys.exit(f"render.py: no templates in {root}")
        for tmpl in sorted(root.rglob("*.tmpl")):
            rel = tmpl.relative_to(TEMPLATES).with_suffix("")
            where = f"config/templates/{rel}.tmpl"
            text = tmpl.read_text()
            if rel.suffix == ".yaml":
                rendered[rel] = render_yaml(text, where)
            elif rel.suffix == ".conf":
                rendered[rel] = render_text(text, where)
            elif rel.name == ".env":
                rendered[rel] = render_env(text, where)
            else:
                rendered[rel] = render_one(text, where)
        if root in (TEMPLATES, TEMPLATES / "dnsmasq"):
            rendered[Path("dnsmasq/devices.conf")] = devices.dnsmasq_conf()
    if errors:
        sys.exit("render.py: nothing rendered:\n  " + "\n  ".join(errors))
    for rel, text in rendered.items():
        dest = out_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Created mode 600, so no other user can read it even for a moment.
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        dest.chmod(0o600)


main()
