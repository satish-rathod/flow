"""Sarvam STT streaming client with event parsing."""

import asyncio
import base64
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable

from sarvamai import AsyncSarvamAI, SpeechToTextStreamingResponse

from flow.config import Config
from flow.audio import MicCapture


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


class STTStream:
    """Streams microphone audio to Sarvam STT and emits parsed events."""

    def __init__(self, config: Config, mic: MicCapture) -> None:
        self._config = config
        self._mic = mic
        self._running = False

    async def start(self, on_event: Callable[[STTEvent], None]) -> None:
        """Connect to Sarvam STT WebSocket and stream mic audio.

        Spawns a background task that reads mic chunks, base64-encodes them,
        and sends them via the WebSocket.  Incoming messages are parsed into
        STTEvents and dispatched to *on_event*.
        """
        self._running = True

        client = AsyncSarvamAI(
            api_subscription_key=self._config.sarvam_api_key,
        )

        async with client.speech_to_text_streaming.connect(
            model=self._config.stt_model,
            mode=self._config.stt_mode,
            language_code=self._config.language_code,
            sample_rate=self._config.sample_rate,
            high_vad_sensitivity=self._config.vad_sensitivity,
            vad_signals=True,
        ) as ws:
            send_task = asyncio.create_task(self._send_audio(ws))

            try:
                async for message in ws:
                    if not self._running:
                        break
                    event = parse_stt_event(message)
                    on_event(event)
            finally:
                self._running = False
                send_task.cancel()
                try:
                    await send_task
                except asyncio.CancelledError:
                    pass

    async def _send_audio(self, ws) -> None:
        """Read mic chunks and send them base64-encoded over the WebSocket."""
        while self._running:
            chunk = await self._mic.read_chunk()
            encoded = base64.b64encode(chunk).decode("ascii")
            await ws.transcribe(
                audio=encoded,
                encoding="audio/wav",
                sample_rate=self._config.sample_rate,
            )

    def stop(self) -> None:
        """Signal the stream to stop."""
        self._running = False
