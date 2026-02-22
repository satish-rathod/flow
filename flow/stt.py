"""STT event types and parser.

The ``STTStream`` class that previously lived here has been replaced by
:class:`flow.providers.sarvam.SarvamSTTProvider`.  This module now only
exports the event types and parsing utility used across the codebase.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any


class STTEventType(Enum):
    """Types of events emitted by the Sarvam STT stream."""

    SPEECH_START = "speech_start"
    SPEECH_END = "speech_end"
    TRANSCRIPT = "transcript"
    UNKNOWN = "unknown"


@dataclass
class STTEvent:
    """A single event from the Sarvam STT stream."""

    event_type: STTEventType
    text: str = ""


def parse_stt_event(message: Any) -> STTEvent:
    """Parse a Sarvam STT streaming response into an STTEvent.

    The Sarvam SDK returns SpeechToTextStreamingResponse pydantic objects:
        type="events", data.signal_type="START_SPEECH" -> SPEECH_START
        type="events", data.signal_type="END_SPEECH"   -> SPEECH_END
        type="data",   data.transcript="..."            -> TRANSCRIPT
        anything else                                   -> UNKNOWN
    """
    try:
        msg_type = getattr(message, "type", None)
        data = getattr(message, "data", None)

        if msg_type == "events" and data is not None:
            signal = getattr(data, "signal_type", None)
            if signal == "START_SPEECH":
                return STTEvent(event_type=STTEventType.SPEECH_START)
            if signal == "END_SPEECH":
                return STTEvent(event_type=STTEventType.SPEECH_END)

        if msg_type == "data" and data is not None:
            transcript = getattr(data, "transcript", "")
            return STTEvent(
                event_type=STTEventType.TRANSCRIPT,
                text=transcript or "",
            )
    except Exception:
        pass

    return STTEvent(event_type=STTEventType.UNKNOWN)
