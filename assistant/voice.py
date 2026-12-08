"""A text-to-speech router: each reply in the voice of its own language.

A voice pipeline in HA has one voice, but Claude answers in the language of
the question. This Wyoming server sits between HA and Piper (the `tts`
service). It forwards each request to Piper, with the pipeline's voice when
the text is in that voice's language, and with VOICES' voice for the
text's language otherwise.
"""

import logging
import re
from collections.abc import AsyncIterator

from aiohttp import web
from wyoming.audio import AudioStop
from wyoming.client import AsyncTcpClient
from wyoming.event import Event
from wyoming.info import Describe, Info
from wyoming.server import AsyncEventHandler, AsyncTcpServer
from wyoming.tts import (
    Synthesize,
    SynthesizeChunk,
    SynthesizeStart,
    SynthesizeStop,
    SynthesizeStopped,
    SynthesizeVoice,
)

PORT = 10201
PIPER = ("tts", 10200)  # the Piper service, on this Compose project's network
VOICES = {"es": "es_ES-davefx-medium", "en": "en_US-lessac-medium"}

# Common short words that only one of the two languages uses.
SPANISH = set(
    "el la los las del que y es está están estás he has ha hay un una por para con "
    "se lo le al muy más ya sí su tu mi pero como cuando qué cuál dónde".split()
)
ENGLISH = set(
    "the and is are was of to in on it i i've you your have has with for not yes "
    "this that be at all what which where when how there their".split()
)

log = logging.getLogger("assistant.voice")


def language_of(text: str) -> str | None:
    """'en' or 'es': whichever language's common words the text uses more.
    None on a tie, such as "24 grados" or "24 degrees"."""
    words = re.findall(r"[\w']+", text.lower())
    es = sum(w in SPANISH for w in words) + 2 * len(re.findall(r"[áéíóúñ¿¡]", text.lower()))
    en = sum(w in ENGLISH for w in words)
    return "en" if en > es else "es" if es > en else None


class Handler(AsyncEventHandler):
    """One HA connection. HA either sends a whole reply (synthesize) or
    streams it (synthesize-start, synthesize-chunk..., synthesize-stop,
    with a synthesize in between for older servers, which streaming ignores).
    The router buffers a stream's text until its end, then picks the voice
    and streams Piper's audio back, sentence by sentence."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.stream: SynthesizeStart | None = None
        self.text = ""

    async def handle_event(self, event: Event) -> bool:
        if Describe.is_type(event.type):
            async with AsyncTcpClient(*PIPER) as piper:
                await piper.write_event(event)
                while not Info.is_type((reply := await piper.read_event()).type):
                    pass
            await self.write_event(reply)
            return True
        if SynthesizeStart.is_type(event.type):
            self.stream, self.text = SynthesizeStart.from_event(event), ""
        elif SynthesizeChunk.is_type(event.type):
            self.text += SynthesizeChunk.from_event(event).text
        elif SynthesizeStop.is_type(event.type) and self.stream:
            voice = self.pick(self.text, self.stream.voice)
            self.stream = None
            return await self.relay(
                [
                    SynthesizeStart(voice=voice).event(),
                    SynthesizeChunk(text=self.text).event(),
                    SynthesizeStop().event(),
                ],
                until=SynthesizeStopped,
            )
        elif Synthesize.is_type(event.type) and not self.stream:
            request = Synthesize.from_event(event)
            request.voice = self.pick(request.text, request.voice)
            return await self.relay([request.event()], until=AudioStop)
        return True

    @staticmethod
    def pick(text: str, voice: SynthesizeVoice | None) -> SynthesizeVoice:
        """The pipeline's voice, unless the text is in the other language."""
        wanted = voice.name if voice and voice.name else ""
        language = language_of(text)
        if language and not wanted.startswith(language):
            wanted = VOICES[language]
        wanted = wanted or VOICES["es"]
        log.info("speaking %s with %s", language or "either language", wanted)
        return SynthesizeVoice(name=wanted, speaker=voice.speaker if voice else None)

    async def relay(self, events: list[Event], until: type) -> bool:
        """Send events to Piper, and pass its replies to HA up to `until`."""
        async with AsyncTcpClient(*PIPER) as piper:
            for e in events:
                await piper.write_event(e)
            while (reply := await piper.read_event()) is not None:
                await self.write_event(reply)
                if until.is_type(reply.type):
                    return True
        return False


async def serve(app: web.Application) -> AsyncIterator[None]:
    """Run the router next to the web app (aiohttp's cleanup_ctx)."""
    server = AsyncTcpServer("0.0.0.0", PORT)
    await server.start(Handler)
    yield
    await server.stop()
