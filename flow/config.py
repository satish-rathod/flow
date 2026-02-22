import os
from dataclasses import dataclass
from dotenv import load_dotenv


@dataclass
class Config:
    sarvam_api_key: str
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
        load_dotenv()
        api_key = os.environ.get("SARVAM_API_KEY", "")
        if not api_key:
            raise ValueError("SARVAM_API_KEY environment variable is required")
        return cls(sarvam_api_key=api_key)
