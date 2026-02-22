"""Tests for provider interfaces and Sarvam implementations."""

from flow.providers.base import STTProvider, TTSProvider
from flow.providers.sarvam import SarvamSTTProvider, SarvamTTSProvider


class TestSTTProviderProtocol:
    def test_protocol_has_start(self):
        assert hasattr(STTProvider, "start")

    def test_protocol_has_stop(self):
        assert hasattr(STTProvider, "stop")


class TestTTSProviderProtocol:
    def test_protocol_has_speak(self):
        assert hasattr(TTSProvider, "speak")

    def test_protocol_has_stop(self):
        assert hasattr(TTSProvider, "stop")


class TestSarvamProviderConformance:
    def test_stt_is_provider(self):
        assert issubclass(SarvamSTTProvider, STTProvider)

    def test_tts_is_provider(self):
        assert issubclass(SarvamTTSProvider, TTSProvider)
