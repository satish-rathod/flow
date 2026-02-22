"""Sarvam TTS streaming client with speaker playback."""

import base64

from sarvamai import AsyncSarvamAI, AudioOutput, EventResponse

from flow.audio import Speaker
from flow.config import Config


class TTSStream:
    """Streams text through Sarvam's TTS WebSocket and plays audio."""

    def __init__(self, config: Config, speaker: Speaker) -> None:
        self.config = config
        self.speaker = speaker

    async def speak(self, text: str) -> None:
        """Convert *text* to speech via Sarvam streaming TTS and play it."""
        if not text or not text.strip():
            return

        client = AsyncSarvamAI(api_subscription_key=self.config.sarvam_api_key)

        async with client.text_to_speech_streaming.connect(
            model=self.config.tts_model,
            send_completion_event=True,
        ) as ws:
            await ws.configure(
                target_language_code=self.config.language_code,
                speaker=self.config.tts_speaker,
                output_audio_codec=self.config.tts_codec,
            )
            await ws.convert(text)
            await ws.flush()

            async for message in ws:
                if isinstance(message, AudioOutput):
                    pcm_data = base64.b64decode(message.data.audio)
                    await self.speaker.play_chunk(pcm_data)
                elif isinstance(message, EventResponse):
                    if message.data.event_type == "final":
                        break
