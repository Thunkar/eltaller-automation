"""Run voice/tests.yaml on Voice Incubator's own matcher, without the house.

scripts/check-voice.sh runs it inside the app's image. It patches the app as
compose.yaml does when the container starts, gives it the areas, the entities
and the commands of voice/house.yaml, and types each sentence.

HA isn't there, so this guesses what the file doesn't hold: each entity's own
name, and what each kind of device can do. scripts/voice-sync.sh runs the same
tests on the real app after each deploy.

The sentences marked "live: true" run only there. They need the app's meaning
model, a download of 200 MB.
"""

import hashlib
import importlib.util
import subprocess
import sys
import tempfile
import time
import urllib.request
from itertools import takewhile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = "/usr/src/voice_incubator"

# What the app asks HA about a device before it offers it a command.
ABILITIES = {
    "climate": {"supported_features": 1, "hvac_modes": ["heat", "cool", "off"]},
    "cover": {"supported_features": 15, "device_class": "shutter"},
    "fan": {"supported_features": 49},
    "light": {"supported_color_modes": ["brightness"]},
    "media_player": {"supported_features": 0xFFFFF},
}
# Settings of the app that only its UI holds.
AUTO_NAMES = {"auto_names": True, "auto_unlock_open": True}


def patch_app(sync) -> None:
    """Run what the container runs before it starts the app."""
    compose = sync.yaml().load((ROOT / "compose.yaml").read_text("utf-8"))
    script = str(compose["services"]["voice-incubator"]["entrypoint"][2]).replace("$$", "$")
    patches, start, _ = script.partition("exec python3 -m voice_incubator ")
    if not start:
        sys.exit("compose.yaml: voice-incubator's entrypoint no longer ends with the app's start")
    subprocess.run(["sh", "-c", patches], check=True)


def entity_names(entities: dict) -> dict[str, str]:
    """Each entity's name in HA: its device's, then its own. The own name is
    what its id has after the part that all of the device's entities share."""
    devices: dict[str, list[list[str]]] = {}
    for entity_id, e in entities.items():
        if e.get("device_name"):
            devices.setdefault(e["device_name"], []).append(entity_id.split(".")[1].split("_"))
    names = {}
    for entity_id, e in entities.items():
        words = entity_id.split(".")[1].split("_")
        if device := e.get("device_name"):
            shared = len(list(takewhile(lambda column: len(set(column)) == 1, zip(*devices[device]))))
            own = e.get("name") or " ".join(words[shared:])
            names[entity_id] = f"{device} {own}".strip()
        else:
            names[entity_id] = e.get("name") or " ".join(words).capitalize()
    return names


def speech_tokens(folder: Path) -> None:
    """The Spanish speech model's word pieces, which the matcher spells with.
    The model itself (190 MB) isn't needed for typed text."""
    from voice_incubator.downloads import SPEECH

    file = next(f for model in SPEECH["es"] for f in model.files if f.name == "tokens.txt")
    for wait in (5, 20, None):
        try:
            data = urllib.request.urlopen(file.url, timeout=60).read()
            break
        except OSError as err:
            if wait is None:
                sys.exit(f"{file.url}: {err}")
            time.sleep(wait)
    if hashlib.sha256(data).hexdigest() != file.digest:
        sys.exit(f"{file.url}: wrong SHA-256")
    (folder / file.name).write_bytes(data)


def main() -> int:
    spec = importlib.util.spec_from_file_location("voice_sync", ROOT / "scripts/voice-sync.py")
    sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync)
    patch_app(sync)

    sys.path.insert(0, APP)
    from adapt_ctc.acoustic import Vocabulary
    from voice_incubator import auto_names, engine, languages
    from voice_incubator.hass import Area, Catalog, Entity
    from voice_incubator.store import compile_store, new_store
    from voice_incubator.web import load_library

    class TextModel:
        """The speech model's word pieces, without the model."""

        def __init__(self, folder: Path, num_threads: int = 1) -> None:
            self.model_dir = Path(folder)
            self.vocab = Vocabulary.from_tokens_txt(self.model_dir / "tokens.txt")
            self.frame_seconds = 0.08

    engine.CtcModel = TextModel
    languages.use("es")

    _, house = sync.load_file()
    catalog = Catalog()
    for area_id, a in house["areas"].items():
        catalog.areas[area_id] = Area(area_id, a["name"], a.get("aliases") or [])
    entities = {entity_id: e or {} for entity_id, e in house["entities"].items()}
    for entity_id, name in entity_names(entities).items():
        e, domain = entities[entity_id], entity_id.split(".")[0]
        platform = "music_assistant" if domain == "media_player" else None
        catalog.entities[entity_id] = Entity(
            entity_id, name, e.get("aliases") or [], e.get("area"), platform, attributes=ABILITIES.get(domain, {}),
        )
    catalog.exposed = set(catalog.entities)

    library = {e["id"]: e["spec"] for e in load_library()}
    commands = house["voice_incubator"]["commands"]
    if gone := sorted(commands.keys() - library.keys()):
        sys.exit(f"voice/house.yaml: not in the app's library: {', '.join(gone)}")
    store = new_store("es")
    store["commands"] = {c: sync.with_overrides(library[c], changes) for c, changes in commands.items()}

    with tempfile.TemporaryDirectory() as folder:
        speech_tokens(Path(folder))
        app = engine.Engine(Path(folder))
    app.build(compile_store(store, (), auto_names.derive(catalog, AUTO_NAMES)))
    app.entity_area = lambda entity_id: catalog.entities[entity_id].area_id if entity_id in catalog.entities else None

    data = sync.plain(sync.yaml().load(sync.TESTS.read_text("utf-8")))
    tests = [t for t in data["tests"] if not t.get("live")]
    failed = 0
    for t in tests:
        area = t.get("satellite", data["default_satellite"])  # a satellite's key here is its area
        satellite = engine.Satellite(area, area, area, catalog.areas[area].name)
        decision = app.recognize_text(t["say"], satellite)
        got = decision.command.id if decision.command else "claude"
        targets = decision.slots.get("entity") or []
        if got != t["expect"] or ("entity" in t and t["entity"] not in targets):
            failed += 1
            want = " ".join(filter(None, (t["expect"], t.get("entity"))))
            print(f"FAIL {t['say']!r}: expected {want}, got {' '.join((got, *targets))}. {decision.message or ''}".rstrip())
    print(f"voice tests: {len(tests) - failed} passed, {failed} failed, {len(data['tests']) - len(tests)} only on the live app")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
