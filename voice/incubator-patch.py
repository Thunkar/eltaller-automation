"""Fixes to Voice Incubator's music search, applied when its container starts.

1. "pon la banda sonora de Interstellar" searched for an artist named
   "sonora de interstellar": the Spanish cue "banda <name>" means a band.
   "banda sonora de <film>" and "BSO de <film>" now search for the album
   <film>.
2. Search results are scored against their full title. "Interstellar
   (Original Motion Picture Soundtrack)" scored under the threshold for
   "Interstellar". Titles now also count without their bracketed part.
3. A timer asked on the Echo goes to Home Assistant's own agent, which sets
   it there. The Echo sends its wake word with each request ("Alexa, pon un
   temporizador..."), and HA's sentences don't match with it in front. The
   "Alexa" in front is now left out of what HA gets.

Each change is skipped if the file already has it: a restarted container
keeps its files. If the image no longer has the text a change replaces,
the script exits with an error and the container stops. Check the fix then.
"""

import sys

APP = "/usr/src/voice_incubator/voice_incubator"

BAND = '    (re.compile(r"^(?:al |a la |el |la )?(?:artista|grupo|cantante|banda) (?P<q>.+)$"), "artist"),\n'
SOUNDTRACK = '    (re.compile(r"^(?:la )?(?:banda sonora(?: original)?|bso) de (?:la película )?(?P<q>.+)$"), "album"),\n'

SIMILARITY = "def _similarity(query: Query, item: Item) -> float:\n    name = _norm(item.name)\n"
SIMILARITY_FULL = SIMILARITY.replace("def _similarity(", "def _similarity_full(")

RATIO = "def _ratio(a: str, b: str) -> float:\n"
BARE = '''def _similarity(query: Query, item: Item) -> float:
    """Patched by eltaller (voice/incubator-patch.py): the title also
    counts without its bracketed part, such as "(Remastered)"."""
    score = _similarity_full(query, item)
    bare = re.sub(r"\\s*[\\(\\[][^\\)\\]]*[\\)\\]]", "", item.name).strip()
    if bare and bare != item.name:
        score = max(score, _similarity_full(query, Item(bare, item.uri, item.media_type, item.artist)))
    return score


'''

HASS_TIMER = "            result = await self.agent.run_trigger(text, satellite.device_id, self.language.code)\n"
HASS_TIMER_BARE = (
    '            result = await self.agent.run_trigger(re.sub(r"^\\W*alexa\\W*", "", text, flags=re.IGNORECASE),'
    " satellite.device_id, self.language.code)\n"
)

EDITS = {
    "languages/es/reading.py": [(BAND, SOUNDTRACK + BAND)],
    "music.py": [(SIMILARITY, SIMILARITY_FULL), (RATIO, BARE + RATIO)],
    "server.py": [(HASS_TIMER, HASS_TIMER_BARE)],
}


def main() -> int:
    for name, edits in EDITS.items():
        path = f"{APP}/{name}"
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for old, new in edits:
            if new in text:
                continue
            if text.count(old) != 1:
                print(f"{name}: the text to patch is not there once: check the fix", file=sys.stderr)
                return 1
            text = text.replace(old, new)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
