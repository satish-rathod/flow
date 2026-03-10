"""Tests for SessionPicker modal screen."""

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Static

from flow.ui.screens.session_picker import SessionPicker, find_sessions


MOCK_SESSIONS = [
    {"id": "abc12345-full-id", "summary": "Fix the login bug", "age_mins": 5},
    {"id": "def67890-full-id", "summary": "Add user auth", "age_mins": 120},
    {"id": "ghi11111-full-id", "summary": "Refactor tests", "age_mins": 1440},
]


class TestSessionPickerCreation:
    def test_creates_with_sessions(self):
        picker = SessionPicker(sessions=MOCK_SESSIONS, bridges=[])
        assert len(picker.sessions) == 3

    def test_creates_with_empty_sessions(self):
        picker = SessionPicker(sessions=[], bridges=[])
        assert picker.sessions == []

    def test_stores_sessions(self):
        picker = SessionPicker(sessions=MOCK_SESSIONS, bridges=[])
        assert picker.sessions[0]["id"] == "abc12345-full-id"
        assert picker.sessions[0]["summary"] == "Fix the login bug"


class TestSessionPickerRendering:
    @pytest.mark.asyncio
    async def test_has_new_session_button(self):
        class _TestApp(App):
            def compose(self) -> ComposeResult:
                yield Static("test")
            def on_mount(self) -> None:
                self.push_screen(SessionPicker(sessions=MOCK_SESSIONS, bridges=[]))

        async with _TestApp().run_test() as pilot:
            await pilot.pause()
            screen = pilot.app.screen
            btn = screen.query_one("#new-session-btn")
            assert btn is not None

    @pytest.mark.asyncio
    async def test_has_continue_button_when_sessions_exist(self):
        class _TestApp(App):
            def compose(self) -> ComposeResult:
                yield Static("test")
            def on_mount(self) -> None:
                self.push_screen(SessionPicker(sessions=MOCK_SESSIONS, bridges=[]))

        async with _TestApp().run_test() as pilot:
            await pilot.pause()
            screen = pilot.app.screen
            btn = screen.query_one("#continue-btn")
            assert btn is not None

    @pytest.mark.asyncio
    async def test_no_continue_button_when_empty(self):
        class _TestApp(App):
            def compose(self) -> ComposeResult:
                yield Static("test")
            def on_mount(self) -> None:
                self.push_screen(SessionPicker(sessions=[], bridges=[]))

        async with _TestApp().run_test() as pilot:
            await pilot.pause()
            screen = pilot.app.screen
            results = screen.query("#continue-btn")
            assert len(results) == 0

    @pytest.mark.asyncio
    async def test_renders_session_buttons(self):
        class _TestApp(App):
            def compose(self) -> ComposeResult:
                yield Static("test")
            def on_mount(self) -> None:
                self.push_screen(SessionPicker(sessions=MOCK_SESSIONS, bridges=[]))

        async with _TestApp().run_test() as pilot:
            await pilot.pause()
            screen = pilot.app.screen
            buttons = screen.query(".session-btn")
            assert len(buttons) == 3

    @pytest.mark.asyncio
    async def test_title_displayed(self):
        class _TestApp(App):
            def compose(self) -> ComposeResult:
                yield Static("test")
            def on_mount(self) -> None:
                self.push_screen(SessionPicker(sessions=[], bridges=[]))

        async with _TestApp().run_test() as pilot:
            await pilot.pause()
            screen = pilot.app.screen
            label = screen.query_one("#session-title")
            assert label is not None


class TestFindSessions:
    def test_returns_list(self):
        # find_sessions returns a list even if no sessions directory exists
        result = find_sessions()
        assert isinstance(result, list)
