"""Integration tests for FlowApp orchestration."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from flow.ui.app import FlowApp
from flow.config import Config


class TestFlowAppInit:
    """Test FlowApp initialization."""

    def test_creates_with_defaults(self):
        app = FlowApp()
        assert app._config is not None
        assert app._resume_session is None
        assert app._continue_session is False
        assert app._show_session_picker is False

    def test_creates_with_config(self):
        config = Config(sarvam_api_key="test-key")
        app = FlowApp(config=config)
        assert app._config.sarvam_api_key == "test-key"

    def test_creates_with_resume(self):
        app = FlowApp(resume_session="abc-123")
        assert app._resume_session == "abc-123"

    def test_creates_with_continue(self):
        app = FlowApp(continue_session=True)
        assert app._continue_session is True

    def test_creates_with_session_picker(self):
        app = FlowApp(show_session_picker=True)
        assert app._show_session_picker is True


class TestFlowAppCompose:
    """Test that FlowApp composes all required widgets."""

    @pytest.mark.asyncio
    async def test_has_response_panel(self):
        async with FlowApp().run_test() as pilot:
            from flow.ui.widgets.response_panel import ResponsePanel

            panel = pilot.app.query_one("#response-panel", ResponsePanel)
            assert panel is not None

    @pytest.mark.asyncio
    async def test_has_transcript_bar(self):
        async with FlowApp().run_test() as pilot:
            from flow.ui.widgets.transcript_bar import TranscriptBar

            bar = pilot.app.query_one("#transcript-bar", TranscriptBar)
            assert bar is not None

    @pytest.mark.asyncio
    async def test_has_input_bar(self):
        async with FlowApp().run_test() as pilot:
            from flow.ui.widgets.input_bar import InputBar

            bar = pilot.app.query_one("#input-bar", InputBar)
            assert bar is not None

    @pytest.mark.asyncio
    async def test_has_status_bar(self):
        async with FlowApp().run_test() as pilot:
            from flow.ui.widgets.status_bar import FlowStatusBar

            sb = pilot.app.query_one("#status-bar", FlowStatusBar)
            assert sb is not None

    @pytest.mark.asyncio
    async def test_has_voice_indicator(self):
        async with FlowApp().run_test() as pilot:
            from flow.ui.widgets.voice_indicator import VoiceIndicator

            vi = pilot.app.query_one("#voice-indicator", VoiceIndicator)
            assert vi is not None

    @pytest.mark.asyncio
    async def test_has_audio_meter(self):
        async with FlowApp().run_test() as pilot:
            from flow.ui.widgets.audio_meter import AudioMeter

            am = pilot.app.query_one("#audio-meter", AudioMeter)
            assert am is not None

    @pytest.mark.asyncio
    async def test_has_header_and_footer(self):
        async with FlowApp().run_test() as pilot:
            header = pilot.app.query_one("Header")
            footer = pilot.app.query_one("Footer")
            assert header is not None
            assert footer is not None


class TestFlowAppActions:
    """Test action methods exist and don't crash."""

    @pytest.mark.asyncio
    async def test_expand_response(self):
        async with FlowApp().run_test() as pilot:
            pilot.app.action_expand_response()

    @pytest.mark.asyncio
    async def test_toggle_mute(self):
        async with FlowApp().run_test() as pilot:
            pilot.app.action_toggle_mute()
            assert pilot.app._muted is True
            pilot.app.action_toggle_mute()
            assert pilot.app._muted is False


class TestFlowAppState:
    """Test state machine integration."""

    def test_state_machine_initialized(self):
        app = FlowApp()
        assert app._sm.state.value == "idle"

    def test_muted_default_false(self):
        app = FlowApp()
        assert app._muted is False

    def test_response_buffer_empty(self):
        app = FlowApp()
        assert app._response_buffer == ""

    def test_transcript_buffer_empty(self):
        app = FlowApp()
        assert app._transcript_buffer == ""

    def test_subsystems_none_before_mount(self):
        app = FlowApp()
        assert app._claude is None
        assert app._mic is None
        assert app._speaker is None
        assert app._stt is None
        assert app._tts is None
