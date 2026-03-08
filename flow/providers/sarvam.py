"""Sarvam AI implementations of STT/TTS provider interfaces."""

import asyncio
import base64

from sarvamai import AsyncSarvamAI, AudioOutput, EventResponse

from flow.audio import MicCapture, Speaker
from flow.config import Config
from flow.stt import STTEvent, parse_stt_event

from typing import Callable


class SarvamSTTProvider:
    """Speech-to-text provider backed by Sarvam AI streaming API.

    Reads microphone audio via *MicCapture* and dispatches parsed
    ``STTEvent`` objects to a caller-supplied callback.
    """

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

    async def _send_audio(self, ws) -> None:  # type: ignore[no-untyped-def]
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


class SarvamTTSProvider:
    """Text-to-speech provider backed by Sarvam AI streaming API.

    Converts text to speech via Sarvam's WebSocket TTS and plays the
    resulting audio through the *Speaker*.
    """

    def __init__(self, config: Config, speaker: Speaker) -> None:
        self._config = config
        self._speaker = speaker
        self._cancelled = False
        self._ws = None

    async def speak(self, text: str) -> None:
        """Convert *text* to speech via Sarvam streaming TTS and play it."""
        if not text or not text.strip():
            return

        self._cancelled = False

        client = AsyncSarvamAI(
            api_subscription_key=self._config.sarvam_api_key,
        )

        async with client.text_to_speech_streaming.connect(
            model=self._config.tts_model,
            send_completion_event=True,
        ) as ws:
            self._ws = ws
            try:
                await ws.configure(
                    target_language_code=self._config.language_code,
                    speaker=self._config.tts_speaker,
                    output_audio_codec=self._config.tts_codec,
                )
                await ws.convert(text)
                await ws.flush()

                async for message in ws:
                    if self._cancelled:
                        break
                    if isinstance(message, AudioOutput):
                        pcm_data = base64.b64decode(message.data.audio)
                        await self._speaker.play_chunk(pcm_data)
                    elif isinstance(message, EventResponse):
                        if message.data.event_type == "final":
                            break
            finally:
                self._ws = None

    async def stop(self) -> None:
        """Cancel ongoing TTS playback."""
        self._cancelled = True
        self._speaker.clear()
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
