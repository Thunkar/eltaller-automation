"""What Voice Incubator lacks for the Echo, a satellite of Home Assistant's
own. voice/incubator-patch.py copies this file into the app as
voice_incubator/eltaller.py, and adds the calls to it in server.py.

- Alarms. The app keeps alarms on its calendar in HA, but rings them only on
  its own satellites. When one is due, ``ring`` also starts a one-second timer
  on the timer list of each HA satellite in the alarm's area. The Echo then
  rings by itself.
- Sessions. The app ran its own model over the Echo's audio, which added
  1.3 s to each request. ``transcribed`` returns the STT entity's words at
  once. ``spoken`` gives their audio and timing to the request's session.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from . import alarms, timers
from .hass import HassError
from .wyoming_server import Heard, HeardCache

_LOGGER = logging.getLogger(__name__)

ALARMS = ("alarm", "cancel_alarm", "alarm_status")
NO_ALARMS_HERE = "Desde aquí no puedo poner alarmas. Pídesela al altavoz de la habitación."
RETRY = 10.0
"""Seconds between tries to ring while HA can't be reached."""

HASS_ERRORS = (HassError, ConnectionError, OSError, TimeoutError)

_SPOKEN = HeardCache()


# ------------------------------------------------------------------ sessions


async def transcribed(app: Any, hearing: Any, pcm: bytes) -> str | None:
    """The STT entity's words for audio from HA, which it heard as it was
    said. None: it failed, or doesn't run always, so the app does it."""
    stream = hearing.stream
    if stream is None or (text := await stream.result()) is None:
        return None
    stream.asked, stream._text, stream.seconds = True, text, stream.waited
    satellite_id = hearing.context.get("satellite_id")
    if text.strip():
        _SPOKEN.keep(Heard(text, pcm, None, stream, satellite_id, ""))
    else:
        # HA ends the request here, so it needs a session of its own.
        record = app.calls.begin("wyoming", hearing.satellite.as_dict())
        record.stage("transcript", text="", seconds=stream.seconds)
        app.calls.finish(record, "not recognized", "nothing heard", {"command": pcm})
    return text


def spoken(text: str, satellite_id: str | None) -> Heard | None:
    """The audio (``audio``, as PCM) and the STT entity (``transcriber``) that
    gave ``text`` a moment ago. None: it was typed."""
    return _SPOKEN.take(text, satellite_id)


# -------------------------------------------------------------------- alarms


async def _registry(app: Any) -> list[dict[str, Any]]:
    return await app.hass.call({"type": "config/entity_registry/list"}) or []


async def _timer_lists(app: Any, place: str | None) -> list[str]:
    """The timer lists of HA's own satellites in an area (None: in any)."""
    areas = app.hass.catalog.device_areas
    return [
        e["entity_id"] for e in await _registry(app)
        if e["entity_id"].startswith("timer_list.") and e.get("platform") != "voice_incubator" and not e.get("disabled_by")
        and (place is None or (e.get("area_id") or areas.get(e.get("device_id"))) == place)
    ]


async def ring(app: Any, place: str | None, name: str, rung: bool) -> None:
    """An alarm is due: ring HA's satellites in its area. ``rung``: one of the
    app's own rings too. HA may be restarting, so it tries for a while."""
    deadline = time.monotonic() + alarms.LATE.total_seconds()
    while True:
        try:
            lists = await _timer_lists(app, place)
            for entity_id in lists:
                await app.hass.call_service(
                    "timer_list", "create_timer", {"name": name, "duration": {"seconds": 1}}, {"entity_id": entity_id}
                )
        except HASS_ERRORS as err:
            _LOGGER.warning("Could not ring %s in %s: %s", name, place, err)
            if time.monotonic() > deadline:
                return
            await asyncio.sleep(RETRY)
            continue
        if lists:
            _LOGGER.info("Alarm %s rings on %s", name, ", ".join(lists))
        elif not rung:
            _LOGGER.warning("%s is due, but %s has no satellite to ring", name, place)
        return


async def _stop_ring(app: Any, device_id: str | None) -> bool:
    """Stop the timer or alarm that rings on an HA satellite. False: none
    rings there."""
    own = [e["entity_id"] for e in await _registry(app) if device_id and e.get("device_id") == device_id]
    ringing = next((e for e in own if e.startswith("binary_sensor.") and e.endswith("_timer_ringing")), None)
    button = next((e for e in own if e.startswith("button.") and e.endswith("_stop_ringing")), None)
    if ringing is None or button is None:
        return False
    states = await app.hass.call({"type": "get_states"}) or []
    if not any(s["entity_id"] == ringing and s["state"] == "on" for s in states):
        return False
    await app.hass.call_service("button", "press", target={"entity_id": button})
    return True


async def alarm(app: Any, decision: Any, satellite: Any, speaker: dict, record: Any, listens: bool) -> tuple[Any, str, str]:
    """An alarm command from an HA satellite, or typed. Returns what
    ``_carry_out`` does."""
    said = decision.recognition.get("tdt_transcript") or decision.transcript
    try:
        # "Para la alarma" while it rings stops the ring. It must not delete
        # an alarm that repeats.
        if timers.stops_ringing(decision.behavior.timer, decision.slots) and await _stop_ring(app, satellite.device_id):
            record.stage("timer_stopped", by="call", heard=said)
            return None, "done", f"{said!r}: stopped the ring"
        # An alarm that nothing would ring is worse than none.
        area = satellite.area_id
        own = any(s.writer is not None and app.alarm_place(k) == area for k, s in app.sessions.items())
        if area is None or not (own or await _timer_lists(app, area)):
            return NO_ALARMS_HERE, "answered", f"{said!r}: no satellite to ring here"
    except HASS_ERRORS as err:
        record.stage("error", error=str(err))
        return app.language.speech.FAILED, "error", f"{said!r}: {err}"
    return await app._carry_out(decision, satellite, speaker, False, record, listens=listens)
