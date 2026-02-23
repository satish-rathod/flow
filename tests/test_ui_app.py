"""Tests for Flow TUI application."""

import pytest

from flow.ui.app import FlowApp


class TestFlowAppStructure:
    @pytest.mark.asyncio
    async def test_app_starts(self):
        async with FlowApp().run_test() as pilot:
            assert pilot.app is not None

    @pytest.mark.asyncio
    async def test_has_header(self):
        async with FlowApp().run_test() as pilot:
            header = pilot.app.query_one("#flow-header")
            assert header is not None

    @pytest.mark.asyncio
    async def test_has_response_panel(self):
        async with FlowApp().run_test() as pilot:
            panel = pilot.app.query_one("#response-panel")
            assert panel is not None

    @pytest.mark.asyncio
    async def test_has_transcript_bar(self):
        async with FlowApp().run_test() as pilot:
            bar = pilot.app.query_one("#transcript-bar")
            assert bar is not None

    @pytest.mark.asyncio
    async def test_has_status_bar(self):
        async with FlowApp().run_test() as pilot:
            bar = pilot.app.query_one("#status-bar")
            assert bar is not None

    @pytest.mark.asyncio
    async def test_has_footer(self):
        async with FlowApp().run_test() as pilot:
            footer = pilot.app.query_one("Footer")
            assert footer is not None

    @pytest.mark.asyncio
    async def test_title(self):
        async with FlowApp().run_test() as pilot:
            assert pilot.app.title == "Flow"

    @pytest.mark.asyncio
    async def test_quit_binding(self):
        async with FlowApp().run_test() as pilot:
            # Verify the app has bindings
            bindings = [b.key for b in pilot.app.BINDINGS]
            assert "q" in bindings
            assert "m" in bindings
            assert "s" in bindings
            assert "e" in bindings

    @pytest.mark.asyncio
    async def test_session_events_initialized_empty(self):
        async with FlowApp().run_test() as pilot:
            assert pilot.app._session_events == []

    @pytest.mark.asyncio
    async def test_last_assistant_text_initialized_empty(self):
        async with FlowApp().run_test() as pilot:
            assert pilot.app._last_assistant_text == ""
