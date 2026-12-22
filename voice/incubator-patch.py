"""Fixes to Voice Incubator, applied when its container starts.

1. "pon la banda sonora de Interstellar" searched for an artist named
   "sonora de interstellar": the Spanish cue "banda <name>" means a band.
   "banda sonora de <film>" and "BSO de <film>" now search for the album
   <film>.
2. Search results are scored against their full title. "Interstellar
   (Original Motion Picture Soundtrack)" scored under the threshold for
   "Interstellar". Titles now also count without their bracketed part.
3. The Echo sends its wake word with each request. The app took "Alexa" as
   a word it couldn't explain, so "Alexa, pon una alarma a las 9 y media"
   matched no command. An "Alexa" in front is now left out, both of what the
   app matches and of the timer requests that it hands to HA's own agent.
4. The Echo gets the app's alarms, and its requests keep their audio and
   speech-to-text timing in their sessions. voice/incubator_echo.py does the
   work: this script copies it into the app as eltaller.py, and adds the calls
   to it in server.py.
5. The Voice PE's commands are matched on the speech-to-text's words first.
   The app's own model, which takes over a second, hears only the unclear
   ones. from_text() in voice/incubator_echo.py decides.
6. For a sentence that matches no command, the app compared its meaning with
   every command's, for a hint such as "it looks like you're trying to...".
   That took about a second, and Claude answers those sentences anyway. It now
   compares only sentences with a word such as "nada" or "déjalo": the
   comparison is what takes "nada, olvídalo" as "never mind".

Each change is skipped if the file already has it: a restarted container
keeps its files. If the image no longer has the text a change replaces,
the script exits with an error and the container stops. Check the fix then.
"""

import shutil
import sys
from pathlib import Path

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

MERIDIEM = "        text = _MERIDIEM_DOTS.sub(lambda m: m.group(1) + m.group(2), text)\n"
WAKE_WORD = '        text = re.sub(r"^\\W*alexa\\W+(?=\\w)", "", text, flags=re.IGNORECASE)\n'

HINT = "        if recognizer_has_meaning(self):\n            texts = "
CANCELS = r"\b(?:nada|olv[ií]d|d[eé]ja|cancel|igual|importa)"
HINT_CANCELS = (
    "        if recognizer_has_meaning(self) and re.search(\n"
    f'            r"{CANCELS}", recognition.tdt_transcript or recognition.transcript or "", re.IGNORECASE\n'
    "        ):\n            texts = "
)

IMPORT = "from . import night as night_mode\n"

STREAM_ENDS = """            hearing.stream.finish()
        record = self.calls.begin("wyoming", satellite.as_dict())
"""
STREAM_ENDS_QUICK = """            hearing.stream.finish()
        if (quick := await eltaller.transcribed(self, hearing, pcm)) is not None:
            return quick
        record = self.calls.begin("wyoming", satellite.as_dict())
"""

TAKE_HEARD = '        heard = self.heard.take(text, context.get("satellite_id")) if asked is None else None\n'
TAKE_SPOKEN = '        spoken = eltaller.spoken(text, context.get("satellite_id"))\n'

FROM_HASS = """            **({"heard": heard.record_id} if heard is not None else {}),
"""
FROM_HASS_STT = """            **({"stt": _stt_json(spoken.transcriber)} if spoken is not None else {}),
"""

HASS_TIMER_ASKED = """        elif decision.behavior is not None and decision.behavior.timer is not None and not satellite.timer_list:
"""
HASS_ALARM_ASKED = """        elif decision.behavior is not None and decision.behavior.timer in eltaller.ALARMS:
            speech, outcome, summary = await eltaller.alarm(self, decision, satellite, who.as_dict(), record, listens)
"""

FINISH = """            self.calls.finish(record, outcome, summary)
        if outcome == "asked" and decision.choices:
"""
FINISH_AUDIO = FINISH.replace("summary)", 'summary, {"command": spoken.audio} if spoken is not None else None)')

NO_SATELLITE = """        if not keys:
            _LOGGER.warning("%s is due, but no satellite of %s is connected", event.summary, place)
"""
RING_HASS = """        if alarm:
            self._spawn(eltaller.ring(self, place, event.summary, bool(keys)))
        elif not keys:
            _LOGGER.warning("%s is due, but no satellite of %s is connected", event.summary, place)
"""

RECOGNIZE = """        async with self._model_lock:
            assert self.engine is not None
            if asked is not None:
                # No wake word in it: all of it is the answer.
"""
RECOGNIZE_TEXT = """        quick = await eltaller.from_text(self, call, satellite)
        async with self._model_lock:
            assert self.engine is not None
            if quick is not None:
                decision, split = quick, None
            elif asked is not None:
                # No wake word in it: all of it is the answer.
"""

EDITS = {
    "languages/es/reading.py": [(BAND, SOUNDTRACK + BAND)],
    "music.py": [(SIMILARITY, SIMILARITY_FULL), (RATIO, BARE + RATIO)],
    "engine.py": [(MERIDIEM, WAKE_WORD + MERIDIEM), (HINT, HINT_CANCELS)],
    "server.py": [
        (HASS_TIMER, HASS_TIMER_BARE),
        (IMPORT, IMPORT + "from . import eltaller\n"),
        (STREAM_ENDS, STREAM_ENDS_QUICK),
        (TAKE_HEARD, TAKE_SPOKEN + TAKE_HEARD),
        (FROM_HASS, FROM_HASS + FROM_HASS_STT),
        (HASS_TIMER_ASKED, HASS_ALARM_ASKED + HASS_TIMER_ASKED),
        (FINISH, FINISH_AUDIO),
        (NO_SATELLITE, RING_HASS),
        (RECOGNIZE, RECOGNIZE_TEXT),
    ],
}


def main() -> int:
    shutil.copyfile(Path(__file__).with_name("incubator_echo.py"), f"{APP}/eltaller.py")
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
