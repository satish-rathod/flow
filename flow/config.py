import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

# .env search paths (highest to lowest priority):
# 1. Source directory — works during development
_FLOW_ENV = Path(__file__).resolve().parent.parent / ".env"
# 2. User-level config — works with global installs (uv tool install / pip)
_USER_ENV = Path.home() / ".config" / "flow" / ".env"


@dataclass
class Config:
    sarvam_api_key: str = ""
    # Provider selection
    stt_provider: str = "sarvam"  # sarvam | deepgram | whisper
    tts_provider: str = "sarvam"  # sarvam | elevenlabs | openai
    # Claude settings
    claude_model: str | None = None
    claude_permission_mode: str = "default"
    # Sarvam STT/TTS settings
    stt_model: str = "saaras:v3"
    stt_mode: str = "transcribe"
    tts_model: str = "bulbul:v3"
    tts_speaker: str = "shubh"
    language_code: str = "en-IN"
    sample_rate: int = 16000
    vad_sensitivity: bool = True
    tts_codec: str = "pcm"
    feedback_delay_ms: int = 200

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv(_FLOW_ENV)
        load_dotenv(_USER_ENV)
        load_dotenv()  # also check cwd .env (lowest priority)
        api_key = os.environ.get("SARVAM_API_KEY", "")
        stt_provider = os.environ.get("STT_PROVIDER", "sarvam")
        tts_provider = os.environ.get("TTS_PROVIDER", "sarvam")
        claude_model = os.environ.get("CLAUDE_MODEL") or None
        claude_permission_mode = os.environ.get(
            "CLAUDE_PERMISSION_MODE", "default"
        )
        return cls(
            sarvam_api_key=api_key,
            stt_provider=stt_provider,
            tts_provider=tts_provider,
            claude_model=claude_model,
            claude_permission_mode=claude_permission_mode,
        )
