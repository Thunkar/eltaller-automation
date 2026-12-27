"""Let people with high voices finish their sentences (docs/voice.md).

HA ends a request after 1.25 s of silence ("relaxed", its longest setting).
Its speech detector scores high voices low, and HA counts a score under 0.5 as
silence. That silence adds up over the whole sentence: only 1 s of unbroken
speech clears it. HA has no setting for either value, so this changes them in
HA's class, for every pipeline.

The import fails if HA no longer has the code this changes. The deploy's
check_config then refuses that HA version. Check the fix then.
"""

from dataclasses import fields

from homeassistant.components.assist_pipeline import default_pipeline
from homeassistant.components.assist_pipeline.vad import VoiceCommandSegmenter
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

DOMAIN = "eltaller_voice"
CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)

SPEECH_THRESHOLD = 0.35
"""Score that counts as speech during a command. HA uses 0.5. At 0.3 and
under, the kitchen's noise counted as speech, and a request ran on for 12 s."""
CLEAR_SECONDS = 0.3
"""Unbroken speech that clears the silence so far, during a command."""
HA_VALUES = {"in_command_speech_threshold": 0.5, "reset_seconds": 1.0}

_found = {f.name: f.default for f in fields(VoiceCommandSegmenter) if f.name in HA_VALUES}
if _found != HA_VALUES or default_pipeline.VoiceCommandSegmenter is not VoiceCommandSegmenter:
    raise ImportError(f"HA's end-of-speech code changed ({_found}): check eltaller_voice")

_process = VoiceCommandSegmenter.process


def process(self: VoiceCommandSegmenter, chunk_seconds: float, speech_probability: float | None) -> bool:
    """HA's process, with this house's values during a command."""
    self.in_command_speech_threshold = SPEECH_THRESHOLD
    self.reset_seconds = CLEAR_SECONDS if self.in_command else HA_VALUES["reset_seconds"]
    return _process(self, chunk_seconds, speech_probability)


VoiceCommandSegmenter.process = process


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Nothing to set up: the import made the change."""
    return True
