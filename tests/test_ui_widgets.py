"""Tests for Flow TUI widgets."""

import pytest
from textual.app import App, ComposeResult

from flow.ui.widgets.response_panel import ResponsePanel
from flow.ui.widgets.transcript_bar import TranscriptBar
from flow.ui.widgets.status_bar import FlowStatusBar
from flow.ui.widgets.audio_meter import AudioMeter
from flow.ui.widgets.voice_indicator import VoiceIndicator


class _TestApp(App):
    """Minimal app for testing widgets."""
    def compose(self) -> ComposeResult:
        yield ResponsePanel(id="rp")
        yield TranscriptBar(id="tb")
        yield FlowStatusBar(id="sb")
        yield AudioMeter(id="am")
        yield VoiceIndicator(id="vi")


class TestResponsePanel:
    @pytest.mark.asyncio
    async def test_add_summary(self):
        async with _TestApp().run_test() as pilot:
            panel = pilot.app.query_one("#rp", ResponsePanel)
            panel.add_response("Hello from Claude", full_text="Full response here")
            assert len(panel._responses) == 1

    @pytest.mark.asyncio
    async def test_expand_collapse(self):
        async with _TestApp().run_test() as pilot:
            panel = pilot.app.query_one("#rp", ResponsePanel)
            panel.add_response("Summary", full_text="Full detailed text")
            panel.toggle_expand()
            assert panel._expanded is True
            panel.toggle_expand()
            assert panel._expanded is False

    @pytest.mark.asyncio
    async def test_expand_empty(self):
        async with _TestApp().run_test() as pilot:
            panel = pilot.app.query_one("#rp", ResponsePanel)
            panel.toggle_expand()  # Should not crash with no responses


class TestTranscriptBar:
    @pytest.mark.asyncio
    async def test_update_transcript(self):
        async with _TestApp().run_test() as pilot:
            bar = pilot.app.query_one("#tb", TranscriptBar)
            bar.update_transcript("Hello world")

    @pytest.mark.asyncio
    async def test_clear(self):
        async with _TestApp().run_test() as pilot:
            bar = pilot.app.query_one("#tb", TranscriptBar)
            bar.clear_transcript()


class TestFlowStatusBar:
    @pytest.mark.asyncio
    async def test_update_state(self):
        async with _TestApp().run_test() as pilot:
            sb = pilot.app.query_one("#sb", FlowStatusBar)
            sb.update_state("LISTENING")
            assert sb._state == "LISTENING"

    @pytest.mark.asyncio
    async def test_update_session(self):
        async with _TestApp().run_test() as pilot:
            sb = pilot.app.query_one("#sb", FlowStatusBar)
            sb.update_session("abc-12345678", 5200, 0.05)
            assert sb._session_id == "abc-1234"
            assert sb._tokens == 5200


class TestAudioMeter:
    @pytest.mark.asyncio
    async def test_push_level(self):
        async with _TestApp().run_test() as pilot:
            am = pilot.app.query_one("#am", AudioMeter)
            am.push_level(0.5)
            am.push_level(0.8)
            assert len(am.data) == 40

    @pytest.mark.asyncio
    async def test_clamps_values(self):
        async with _TestApp().run_test() as pilot:
            am = pilot.app.query_one("#am", AudioMeter)
            am.push_level(1.5)
            am.push_level(-0.5)
            assert am.data[-2] == 1.0
            assert am.data[-1] == 0.0


class TestVoiceIndicator:
    @pytest.mark.asyncio
    async def test_set_state(self):
        async with _TestApp().run_test() as pilot:
            vi = pilot.app.query_one("#vi", VoiceIndicator)
            vi.set_state("listening")
            assert vi._voice_state == "listening"
            vi.set_state("speaking")
            assert vi._voice_state == "speaking"
            vi.set_state("idle")
            assert vi._voice_state == "idle"

    @pytest.mark.asyncio
    async def test_set_state_working(self):
        async with _TestApp().run_test() as pilot:
            vi = pilot.app.query_one("#vi", VoiceIndicator)
            vi.set_state("working")
            assert vi._voice_state == "working"
