# /// script
# requires-python = ">=3.12"
# dependencies = ["aiohttp==3.14.5", "ruamel.yaml==0.19.1"]
# ///
"""Make the house's voice settings match voice/house.yaml, and test them.

Run it through scripts/voice-sync.sh, which loads the secrets. The file is
the single source of truth for:

  - Home Assistant: which entities Assist sees, with their names, aliases,
    device names and areas, and the areas' names and aliases;
  - Voice Incubator: its settings, each area's settings, and its commands,
    as differences from the built-in library;
  - Soniox: the options of HA's Soniox entry, context included;
  - Music Assistant: which players HA sees, where that isn't the default.

  voice-sync.sh              show the differences, change nothing
  voice-sync.sh --apply      make the live settings match the file, then test
  voice-sync.sh --pull       write the live settings into the file
  voice-sync.sh --test       run voice/tests.yaml only
  voice-sync.sh --deploy     what scripts/deploy.sh runs: refuse when the live
                             settings changed since the last apply or pull,
                             else apply and test. With --force, apply anyway.

--apply also unexposes the entities that the file doesn't list: HA exposes
new entities by default. It leaves to-do lists that the file doesn't list:
the assistant creates those when the family asks. After --apply and --pull,
the NAS keeps what was applied in $NAS_DOCKER_DIR/voice-sync/applied.json, so
--deploy can tell a UI edit from a change in the file. An entity that HA
exposed by itself is no UI edit. The tests run as Voice Incubator's test runs
(/api/try), which change nothing.
"""

import argparse
import asyncio
import copy
import io
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import aiohttp
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

ROOT = Path(__file__).resolve().parent.parent
HOUSE = ROOT / "voice" / "house.yaml"
TESTS = ROOT / "voice" / "tests.yaml"
DOCKER = "/usr/local/bin/docker"  # as in scripts/lib/nas.sh
RECORD = "voice-sync/applied.json"  # under NAS_DOCKER_DIR, which the backups hold

# Voice Incubator settings that the file holds. The rest (wake words, Piper,
# satellites) stay in its UI.
APP_SETTINGS = (
    "agent", "stt", "stt_always", "stt_audio", "tts", "tts_voice", "tts_language",
    "keep_audio", "max_saved_calls", "sounds", "home", "tdt_model",
)
# Keys the store adds to each command's spec: where it came from.
SPEC_NOISE = {"library"}


def env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        sys.exit(f"{name} is not set: run this through scripts/voice-sync.sh")
    return value


# --- YAML -------------------------------------------------------------------

def yaml() -> YAML:
    y = YAML()
    y.width = 4096  # no wrapping: a wrapped plain scalar can keep a trailing space
    y.indent(mapping=2, sequence=4, offset=2)
    y.preserve_quotes = True
    return y


def plain(node: Any) -> Any:
    """A ruamel node as plain dicts and lists."""
    return json.loads(json.dumps(node, default=str))


def to_node(value: Any) -> Any:
    """A plain value as a ruamel node: short lists of scalars in flow style."""
    if isinstance(value, dict):
        m = CommentedMap()
        for k, v in value.items():
            m[k] = to_node(v)
        if not value:
            m.fa.set_flow_style()
        return m
    if isinstance(value, list):
        s = CommentedSeq(to_node(v) for v in value)
        if all(not isinstance(v, (dict, list)) for v in value) and len(json.dumps(value, ensure_ascii=False)) < 70:
            s.fa.set_flow_style()
        return s
    return value


def merge(old: Any, new: Any, sort_new_keys: bool = False) -> Any:
    """`new` (plain) over `old` (a ruamel node). Unchanged parts keep their
    comments and order. New keys go in sorted when `sort_new_keys`."""
    if isinstance(old, CommentedMap) and isinstance(new, dict):
        for k in [k for k in old if k not in new]:
            del old[k]
        for k, v in new.items():
            if k in old:
                old[k] = merge(old[k], v, sort_new_keys)
            elif sort_new_keys:
                pos = sum(1 for existing in old if str(existing) < str(k))
                old.insert(pos, k, to_node(v))
            else:
                old[k] = to_node(v)
        return old
    if plain(old) == new:
        return old
    return to_node(new)


# --- Clients ----------------------------------------------------------------

class HA:
    def __init__(self, session: aiohttp.ClientSession, host: str, token: str) -> None:
        self.session, self.url, self.token, self.n = session, f"http://{host}:8123", token, 0

    async def __aenter__(self) -> "HA":
        self.ws = await self.session.ws_connect(self.url + "/api/websocket", max_msg_size=0)
        await self.ws.receive_json()
        await self.ws.send_json({"type": "auth", "access_token": self.token})
        if (await self.ws.receive_json())["type"] != "auth_ok":
            sys.exit("Home Assistant refused the token")
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.ws.close()

    async def cmd(self, type_: str, **data: Any) -> Any:
        self.n += 1
        await self.ws.send_json({"id": self.n, "type": type_, **data})
        while True:
            m = await self.ws.receive_json()
            if m.get("id") == self.n and m.get("type") == "result":
                if not m["success"]:
                    raise RuntimeError(f"{type_}: {m['error']['message']}")
                return m["result"]

    async def rest(self, method: str, path: str, body: Any = None) -> Any:
        async with self.session.request(
            method, self.url + path, json=body, headers={"Authorization": f"Bearer {self.token}"}
        ) as r:
            data = await r.json(content_type=None) if r.content_length != 0 else None
            if r.status >= 400:
                raise RuntimeError(f"{method} {path}: HTTP {r.status} {data}")
            return data


class App:
    """Voice Incubator's API. It listens only on the NAS's localhost, so
    RELAY runs in its container and passes the requests on: one line of JSON
    for each request, and one for each answer."""

    RELAY = """
import json, sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
for line in sys.stdin:
    method, path, body = json.loads(line)
    data = None if body is None else json.dumps(body).encode()
    request = Request("http://127.0.0.1:8099" + path, data, {"Content-Type": "application/json"}, method=method)
    try:
        answer = urlopen(request, timeout=60)
    except HTTPError as e:
        answer = e
    print(json.dumps([answer.status, answer.read().decode()]), flush=True)
"""

    async def __aenter__(self) -> "App":
        self.relay = await asyncio.create_subprocess_exec(
            *nas_shell(), f"{DOCKER} exec -i voice-incubator python3 -c {shlex.quote(self.RELAY)}",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=64 * 1024**2,
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        self.relay.stdin.close()
        await self.relay.wait()

    async def call(self, method: str, path: str, body: Any = None) -> Any:
        self.relay.stdin.write(json.dumps([method, path, body]).encode() + b"\n")
        await self.relay.stdin.drain()
        line = await self.relay.stdout.readline()
        if not line:  # its error is above, on stderr
            raise RuntimeError(f"Voice Incubator {method} {path}: no answer")
        status, text = json.loads(line)
        if status >= 400:
            raise RuntimeError(f"Voice Incubator {method} {path}: HTTP {status} {text}")
        return json.loads(text)


class MA:
    def __init__(self, session: aiohttp.ClientSession, host: str, token: str) -> None:
        self.session, self.url, self.token = session, f"http://{host}:8095", token

    async def call(self, command: str, token: str | None = None, **args: Any) -> Any:
        headers = {"Authorization": f"Bearer {token or self.token}"}
        async with self.session.post(self.url + "/api", json={"command": command, "args": args}, headers=headers) as r:
            data = await r.json(content_type=None)
            if r.status >= 400:
                raise RuntimeError(f"Music Assistant {command}: HTTP {r.status} {data}")
            return data

    async def admin_token(self) -> str:
        """A short-lived admin token, from the login in 1Password."""
        async with self.session.post(
            self.url + "/auth/login",
            json={"provider_id": "builtin", "credentials": {
                "username": env("MUSIC_ASSISTANT_USERNAME"), "password": env("MUSIC_ASSISTANT_PASSWORD")},
                "device_name": "eltaller voice-sync"},
        ) as r:
            data = await r.json(content_type=None)
            if not data.get("success") or not data.get("token"):
                raise RuntimeError(f"Music Assistant login failed: {data.get('error')}")
            return data["token"]


# --- Reading the live settings ----------------------------------------------

async def read_ha(ha: HA) -> dict:
    exposed = sorted(
        e for e, v in (await ha.cmd("homeassistant/expose_entity/list"))["exposed_entities"].items()
        if v.get("conversation")
    )
    entries = await ha.cmd("config/entity_registry/get_entries", entity_ids=exposed)
    devices = {d["id"]: d for d in await ha.cmd("config/device_registry/list")}
    entities = {}
    for entity_id in exposed:
        e = entries.get(entity_id)
        m: dict[str, Any] = {}
        if e is not None:
            dev = devices.get(e.get("device_id") or "") or {}
            if e.get("name"):
                m["name"] = e["name"]
            if dev.get("name_by_user"):
                m["device_name"] = dev["name_by_user"]
            aliases = e.get("aliases") or []
            if None in aliases:
                m["own_name_alias"] = True
            if rest := [a for a in aliases if a is not None]:
                m["aliases"] = rest
            if area := e.get("area_id") or dev.get("area_id"):
                m["area"] = area
        entities[entity_id] = m
    areas = {
        a["area_id"]: {"name": a["name"], "aliases": a.get("aliases") or []}
        for a in await ha.cmd("config/area_registry/list")
    }
    return {"areas": areas, "entities": entities}


async def library(app: App) -> dict[str, dict]:
    return {e["id"]: e["spec"] for e in (await app.call("GET", "/api/library"))["entries"]}


def overrides(spec: dict, base: dict) -> dict:
    """A command's differences from its built-in spec. A list that only adds
    to the built-in one is "key+": the additions."""
    out = {}
    for key in [k for k in base if k not in SPEC_NOISE] + [k for k in spec if k not in base and k not in SPEC_NOISE]:
        live, built_in = spec.get(key), base.get(key)
        if live == built_in:
            continue
        if isinstance(live, list) and isinstance(built_in, list) and live[: len(built_in)] == built_in:
            out[f"{key}+"] = live[len(built_in):]
        else:
            out[key] = live
    return out


def with_overrides(base: dict, changes: dict) -> dict:
    spec = copy.deepcopy(base)
    for key, value in (changes or {}).items():
        if key.endswith("+"):
            spec[key[:-1]] = list(spec.get(key[:-1]) or []) + list(value)
        elif value is None:
            spec.pop(key, None)
        else:
            spec[key] = value
    return spec


async def read_app(app: App, lib: dict) -> dict:
    store = await app.call("GET", "/api/store")
    auto = set(store.get("auto_commands") or [])
    commands = {}
    for cid in sorted(store["commands"]):
        if cid in auto:
            continue
        if cid not in lib:
            raise RuntimeError(f"Voice Incubator command {cid} isn't in its library: custom commands aren't supported")
        commands[cid] = overrides(store["commands"][cid], lib[cid])
    settings = await app.call("GET", "/api/settings")
    areas = {a["id"]: a.get("own") or {} for a in (await app.call("GET", "/api/areas"))["areas"] if a.get("listed")}
    return {
        "settings": {k: settings[k] for k in APP_SETTINGS if k in settings},
        "areas": areas,
        "commands": commands,
    }


async def soniox_form(ha: HA) -> tuple[str, dict]:
    entries = await ha.rest("GET", "/api/config/config_entries/entry?domain=soniox")
    if len(entries) != 1:
        raise RuntimeError(f"expected one Soniox entry, found {len(entries)}")
    entry = entries[0]["entry_id"]
    flow = await ha.rest("POST", "/api/config/config_entries/options/flow", {"handler": entry})
    return entry, flow


async def read_soniox(ha: HA) -> dict:
    _, flow = await soniox_form(ha)
    await ha.rest("DELETE", f"/api/config/config_entries/options/flow/{flow['flow_id']}")
    options = {f["name"]: f.get("default") for f in flow["data_schema"]}
    if isinstance(options.get("stt_context"), str) and options["stt_context"].strip():
        options["stt_context"] = json.loads(options["stt_context"])
    return {"options": options}


async def read_ma(ma: MA) -> dict:
    players = {}
    for p in await ma.call("config/players"):
        config = await ma.call("config/players/get", player_id=p["player_id"])
        entry = (config.get("values") or {}).get("expose_player_to_ha") or {}
        if "value" in entry and entry["value"] != entry.get("default_value"):
            name = config.get("name") or config.get("default_name") or p["player_id"]
            players[p["player_id"]] = {"name": name, "expose_to_ha": entry["value"]}
    return {"players": players}


async def read_live(ha: HA, app: App, ma: MA, lib: dict) -> dict:
    h = await read_ha(ha)
    return {
        "areas": h["areas"],
        "entities": h["entities"],
        "voice_incubator": await read_app(app, lib),
        "soniox": await read_soniox(ha),
        "music_assistant": await read_ma(ma),
    }


# --- Comparing ----------------------------------------------------------------

FILE_ONLY = {"note"}  # in the file for Claude (assistant/app.py), not live


def comparable(model: dict) -> dict:
    """The model without file-only keys, with alias lists sorted."""
    m = copy.deepcopy(model)
    for e in (m.get("entities") or {}).values():
        for k in FILE_ONLY:
            e.pop(k, None)
        if "aliases" in e:
            e["aliases"] = sorted(e["aliases"])
    for a in (m.get("areas") or {}).values():
        a["aliases"] = sorted(a.get("aliases") or [])
    return m


def changes(want: dict, have: dict, path: str = "") -> list[tuple[str, Any, Any]]:
    """(path, wanted, live) for each difference."""
    if isinstance(want, dict) and isinstance(have, dict):
        out = []
        for k in list(want) + [k for k in have if k not in want]:
            out += changes(want.get(k), have.get(k), f"{path}/{k}" if path else str(k))
        return out
    return [] if want == have else [(path, want, have)]


def show(value: Any) -> str:
    return "(absent)" if value is None else json.dumps(value, ensure_ascii=False)


def report(diffs: list[tuple[str, Any, Any]], want_label: str, have_label: str) -> None:
    for path, want, have in diffs:
        print(f"  {path}\n    {want_label}: {show(want)}\n    {have_label}: {show(have)}")


# --- Applying -----------------------------------------------------------------

async def apply_ha(ha: HA, want: dict, have: dict) -> None:
    wanted, live = want["entities"], have["entities"]
    expose = [e for e in wanted if e not in live]
    hide = [e for e in live if e not in wanted]
    if expose:
        await ha.cmd("homeassistant/expose_entity", assistants=["conversation"], entity_ids=expose, should_expose=True)
        print(f"exposed {', '.join(expose)}")
    if hide:
        await ha.cmd("homeassistant/expose_entity", assistants=["conversation"], entity_ids=hide, should_expose=False)
        print(f"unexposed {', '.join(hide)}")
    entries = await ha.cmd("config/entity_registry/get_entries", entity_ids=list(wanted))
    devices = {d["id"]: d for d in await ha.cmd("config/device_registry/list")}
    for entity_id, w in wanted.items():
        w = {k: v for k, v in w.items() if k not in FILE_ONLY}
        e = entries.get(entity_id)
        if e is None:
            if w:
                raise RuntimeError(f"{entity_id} has no registry entry, so it can't take {sorted(w)}")
            continue
        dev = devices.get(e.get("device_id") or "") or {}
        update: dict[str, Any] = {}
        if w.get("name") != e.get("name"):
            update["name"] = w.get("name")
        aliases = ([None] if w.get("own_name_alias") else []) + list(w.get("aliases") or [])
        current = e.get("aliases") or []
        if sorted(aliases, key=str) != sorted(current, key=str):
            update["aliases"] = aliases
        area = w.get("area")
        if area != (e.get("area_id") or dev.get("area_id")):
            update["area_id"] = None if area == dev.get("area_id") else area
        if update:
            await ha.cmd("config/entity_registry/update", entity_id=entity_id, **update)
            print(f"updated {entity_id}: {', '.join(update)}")
        if dev and w.get("device_name") != dev.get("name_by_user"):
            await ha.cmd("config/device_registry/update", device_id=dev["id"], name_by_user=w.get("device_name"))
            print(f"renamed {entity_id}'s device: {w.get('device_name')}")
    for area_id, w in want["areas"].items():
        h = have["areas"].get(area_id)
        if h is None:
            raise RuntimeError(f"area {area_id} doesn't exist in HA: create it there first")
        if w["name"] != h["name"] or sorted(w.get("aliases") or []) != sorted(h.get("aliases") or []):
            await ha.cmd("config/area_registry/update", area_id=area_id, name=w["name"], aliases=w.get("aliases") or [])
            print(f"updated area {area_id}")


async def apply_app(app: App, want: dict, have: dict, lib: dict) -> None:
    settings = {k: want["settings"].get(k) for k in APP_SETTINGS if want["settings"].get(k) != have["settings"].get(k)}
    if settings:
        await app.call("PUT", "/api/settings", settings)
        print(f"Voice Incubator settings: {', '.join(settings)}")
    for area_id in sorted(set(want["areas"]) | set(have["areas"])):
        w, h = want["areas"].get(area_id), have["areas"].get(area_id)
        if w is None:
            print(f"Voice Incubator lists area {area_id}, which the file doesn't: left as it is")
            continue
        changed = {k: w.get(k) for k in set(w) | set(h or {}) if w.get(k) != (h or {}).get(k)}
        if changed or h is None:
            await app.call("PUT", f"/api/areas/{area_id}", {"settings": changed})
            print(f"Voice Incubator area {area_id}: {', '.join(changed) or 'added'}")
    for cid in sorted(set(want["commands"]) | set(have["commands"])):
        if cid not in want["commands"]:
            await app.call("DELETE", f"/api/commands/{cid}")
            print(f"Voice Incubator command {cid}: removed")
        elif want["commands"][cid] != have["commands"].get(cid):
            if cid not in lib:
                raise RuntimeError(f"Voice Incubator command {cid} isn't in its library")
            await app.call("PUT", f"/api/commands/{cid}", {"spec": with_overrides(lib[cid], want["commands"][cid])})
            print(f"Voice Incubator command {cid}: set")


async def apply_soniox(ha: HA, want: dict, have: dict) -> None:
    if want["options"] == have["options"]:
        return
    _, flow = await soniox_form(ha)
    values = dict(want["options"])
    if isinstance(values.get("stt_context"), dict):
        values["stt_context"] = json.dumps(values["stt_context"], ensure_ascii=False)
    names = {f["name"] for f in flow["data_schema"]}
    if set(values) != names:
        await ha.rest("DELETE", f"/api/config/config_entries/options/flow/{flow['flow_id']}")
        raise RuntimeError(f"Soniox options: the form has {sorted(names)}, the file {sorted(values)}")
    result = await ha.rest("POST", f"/api/config/config_entries/options/flow/{flow['flow_id']}", values)
    if result.get("type") != "create_entry":
        raise RuntimeError(f"Soniox options refused: {result.get('errors')}")
    print("Soniox options: set")


async def apply_ma(ma: MA, want: dict, have: dict) -> None:
    todo = {
        pid: w for pid, w in want["players"].items()
        if (have["players"].get(pid) or {}).get("expose_to_ha") != w["expose_to_ha"]
    }
    for pid in have["players"]:
        if pid not in want["players"]:
            print(f"Music Assistant player {have['players'][pid]['name']} has a setting the file doesn't: left as it is")
    if not todo:
        return
    token = await ma.admin_token()
    for pid, w in todo.items():
        await ma.call("config/players/save", token=token, player_id=pid, values={"expose_player_to_ha": w["expose_to_ha"]})
        print(f"Music Assistant player {w['name']}: expose to HA {w['expose_to_ha']}")


# --- Tests ----------------------------------------------------------------------

async def wait_until_ready(app: App, satellites: list[str]) -> None:
    """Voice Incubator answers before it knows the house. After a restart it
    reads the areas and devices only once HA has finished starting, which
    takes longer than HA's web page. Until then, most sentences match no
    command."""
    for _ in range(120):
        areas = {s["key"]: s["area_name"] for s in (await app.call("GET", "/api/satellites"))["satellites"]}
        if (await app.call("GET", "/api/status"))["hass"] and all(areas.get(s) for s in satellites):
            return
        await asyncio.sleep(5)
    raise RuntimeError("Voice Incubator did not load the areas and devices from Home Assistant within 10 minutes")


async def run_tests(app: App) -> bool:
    data = plain(yaml().load(TESTS.read_text("utf-8")))
    satellites = data["satellites"]
    await wait_until_ready(app, list(satellites.values()))
    failed = 0
    for t in data["tests"]:
        satellite = satellites[t.get("satellite", data["default_satellite"])]
        r = await app.call("POST", "/api/try", {"text": t["say"], "satellite": satellite})
        rec = next((s for s in r.get("stages", []) if s.get("stage") == "recognition"), {})
        got = rec.get("command") or "claude"
        entities = (rec.get("slots") or {}).get("entity") or []
        ok = got == t["expect"] and ("entity" not in t or t["entity"] in entities)
        if not ok:
            failed += 1
            want = t["expect"] + (f" {t['entity']}" if "entity" in t else "")
            print(f"FAIL {t['say']!r}: expected {want}, got {got} {' '.join(entities)}".rstrip())
    print(f"tests: {len(data['tests']) - failed} passed, {failed} failed")
    return failed == 0


# --- The applied record on the NAS ----------------------------------------------

def nas_shell() -> list[str]:
    """What runs a command on the NAS, when the command is added to it."""
    if os.environ.get("NAS_LOCAL") == "1":  # the deploy already runs on the NAS
        return ["bash", "-c"]
    return ["ssh", "-o", "BatchMode=yes", f"{env('NAS_SSH_USER')}@{env('NAS_HOST')}"]


def nas(command: str, data: str | None = None) -> str:
    shell = nas_shell()
    r = subprocess.run([*shell, command], input=data, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{shell[0]} {command}: {r.stderr.strip()}")
    return r.stdout


def read_record() -> dict | None:
    text = nas(f"cat {env('NAS_DOCKER_DIR')}/{RECORD} 2>/dev/null || true")
    return json.loads(text) if text.strip() else None


def write_record(model: dict) -> None:
    path = f"{env('NAS_DOCKER_DIR')}/{RECORD}"
    nas(f"mkdir -p $(dirname {path}) && cat > {path}", json.dumps(comparable(model), ensure_ascii=False, indent=1))


# --- Main -----------------------------------------------------------------------

def load_file() -> tuple[Any, dict]:
    doc = yaml().load(HOUSE.read_text("utf-8"))
    return doc, plain(doc)


def pulled(doc: Any, live: dict) -> dict:
    """The live model with the file's notes and alias order kept."""
    model = copy.deepcopy(live)
    old = plain(doc) if doc is not None else {}
    for entity_id, e in model["entities"].items():
        before = (old.get("entities") or {}).get(entity_id) or {}
        for k in FILE_ONLY:
            if k in before:
                e[k] = before[k]
        if "aliases" in e and sorted(before.get("aliases") or []) == sorted(e["aliases"]):
            e["aliases"] = before["aliases"]
    for area_id, a in model["areas"].items():
        before = (old.get("areas") or {}).get(area_id) or {}
        if sorted(before.get("aliases") or []) == sorted(a["aliases"]):
            a["aliases"] = before.get("aliases") or []
    return model


def keep_offline(live: dict, model: dict) -> dict:
    """``live`` with the players ``model`` names that Music Assistant doesn't
    list now, as ``model`` has them. A browser's player exists only while its
    tab is open, so a closed tab is no change."""
    have = live["music_assistant"]["players"]
    for pid, p in ((model.get("music_assistant") or {}).get("players") or {}).items():
        if pid not in have:
            have[pid] = copy.deepcopy(p)
            print(f"Music Assistant player {p['name']} is offline (a closed browser tab?): not checked")
    return live


def without_new_lists(model: dict, file: dict) -> dict:
    """``model`` without the to-do lists that the file doesn't name. The
    family creates lists by voice (create_list in assistant/house.py), so
    they are no difference, and --apply must not unexpose them."""
    named = file.get("entities") or {}
    entities = model.get("entities") or {}
    for e in [e for e in entities if e.startswith("todo.") and e not in named]:
        del entities[e]
    return model


def without_new_entities(live: dict, record: dict) -> dict:
    """``live`` without the entities that HA exposed by itself since the last
    apply: they aren't in the record, and nobody gave them an alias."""
    known = record.get("entities") or {}
    entities = {e: v for e, v in live["entities"].items() if e in known or v.get("aliases")}
    return {**live, "entities": entities}


async def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = p.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true")
    g.add_argument("--pull", action="store_true")
    g.add_argument("--test", action="store_true")
    g.add_argument("--deploy", action="store_true")
    p.add_argument("--force", action="store_true", help="with --deploy: apply over changes made in the UIs")
    args = p.parse_args()
    host = env("NAS_HOST")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session, App() as app:
        if args.test:
            return 0 if await run_tests(app) else 1
        async with HA(session, host, env("HA_TOKEN")) as ha:
            ma = MA(session, host, env("MUSIC_ASSISTANT_HA_TOKEN"))
            lib = await library(app)
            live = await read_live(ha, app, ma, lib)
            if args.pull:
                doc = yaml().load(HOUSE.read_text("utf-8")) if HOUSE.exists() else CommentedMap()
                live = without_new_lists(keep_offline(live, plain(doc)), plain(doc))
                doc = merge(doc, pulled(doc, live), sort_new_keys=True)
                out = io.StringIO()
                yaml().dump(doc, out)
                HOUSE.write_text(out.getvalue(), "utf-8")
                write_record(live)
                print(f"wrote {HOUSE.relative_to(ROOT)}")
                return 0
            _, want = load_file()
            live = without_new_lists(keep_offline(live, want), want)
            diffs = changes(comparable(want), comparable(live))
            if not (args.apply or args.deploy):
                if diffs:
                    print("The file and the live settings differ:")
                    report(diffs, "file", "live")
                else:
                    print("The live settings match the file.")
                return 0
            if args.deploy and not args.force:
                record = read_record()
                drift = []
                if record is not None:
                    edited = without_new_entities(live, record)
                    drift = changes(without_new_lists(record, want), comparable(edited))
                if drift:
                    print("The live voice settings changed since the last apply or pull (a UI edit?):")
                    report(drift, "applied", "live now")
                    print("Run scripts/voice-sync.sh --pull and commit, or deploy with --force to undo them.")
                    return 2
            if diffs:
                await apply_ha(ha, want, live)
                await apply_app(app, want["voice_incubator"], live["voice_incubator"], lib)
                await apply_soniox(ha, want["soniox"], live["soniox"])
                await apply_ma(ma, want["music_assistant"], live["music_assistant"])
                live = without_new_lists(keep_offline(await read_live(ha, app, ma, lib), want), want)
                left = changes(comparable(want), comparable(live))
                if left:
                    print("Still different after applying:")
                    report(left, "file", "live")
                    return 1
            else:
                print("The live settings match the file.")
            write_record(live)
        return 0 if await run_tests(app) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
