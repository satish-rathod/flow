"""Tests for Config provider selection."""

import os
from flow.config import Config


class TestConfigProviderDefaults:
    def test_default_stt_provider(self):
        config = Config(sarvam_api_key="test")
        assert config.stt_provider == "sarvam"

    def test_default_tts_provider(self):
        config = Config(sarvam_api_key="test")
        assert config.tts_provider == "sarvam"

    def test_default_permission_mode(self):
        config = Config(sarvam_api_key="test")
        assert config.claude_permission_mode == "default"

    def test_default_claude_model_is_none(self):
        config = Config(sarvam_api_key="test")
        assert config.claude_model is None

    def test_custom_provider(self):
        config = Config(sarvam_api_key="test", stt_provider="deepgram")
        assert config.stt_provider == "deepgram"


class TestConfigFromEnv:
    def test_from_env_reads_providers(self, monkeypatch):
        monkeypatch.setenv("SARVAM_API_KEY", "key123")
        monkeypatch.setenv("STT_PROVIDER", "deepgram")
        monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
        config = Config.from_env()
        assert config.stt_provider == "deepgram"
        assert config.tts_provider == "elevenlabs"
        assert config.sarvam_api_key == "key123"

    def test_from_env_reads_claude_settings(self, monkeypatch):
        monkeypatch.setenv("SARVAM_API_KEY", "key123")
        monkeypatch.setenv("CLAUDE_MODEL", "claude-sonnet-4-20250514")
        monkeypatch.setenv("CLAUDE_PERMISSION_MODE", "accept-edits")
        config = Config.from_env()
        assert config.claude_model == "claude-sonnet-4-20250514"
        assert config.claude_permission_mode == "accept-edits"

    def test_from_env_defaults_without_sarvam_key(self, monkeypatch):
        monkeypatch.delenv("SARVAM_API_KEY", raising=False)
        monkeypatch.delenv("STT_PROVIDER", raising=False)
        monkeypatch.delenv("TTS_PROVIDER", raising=False)
        monkeypatch.delenv("CLAUDE_MODEL", raising=False)
        monkeypatch.delenv("CLAUDE_PERMISSION_MODE", raising=False)
        # Prevent load_dotenv from re-injecting values from .env file
        monkeypatch.setattr("flow.config.load_dotenv", lambda *a, **kw: None)
        config = Config.from_env()
        assert config.sarvam_api_key == ""
        assert config.stt_provider == "sarvam"
        assert config.tts_provider == "sarvam"
        assert config.claude_model is None
        assert config.claude_permission_mode == "default"

    def test_from_env_claude_model_empty_string_becomes_none(self, monkeypatch):
        monkeypatch.setenv("SARVAM_API_KEY", "key123")
        monkeypatch.setenv("CLAUDE_MODEL", "")
        config = Config.from_env()
        assert config.claude_model is None
