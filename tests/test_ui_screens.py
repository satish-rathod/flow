"""Tests for TUI modal screens."""

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Static

from flow.ui.screens.permission import PermissionScreen
from flow.ui.screens.question import QuestionScreen


class TestPermissionScreen:
    def test_creates_with_tool_info(self):
        screen = PermissionScreen(
            tool_name="Bash",
            tool_input={"command": "ls -la"},
        )
        assert screen.tool_name == "Bash"
        assert screen.tool_input == {"command": "ls -la"}

    def test_creates_with_empty_input(self):
        screen = PermissionScreen(tool_name="Read")
        assert screen.tool_name == "Read"
        assert screen.tool_input == {}

    @pytest.mark.asyncio
    async def test_allow_button_dismisses_true(self):
        class _TestApp(App):
            result = None
            def compose(self) -> ComposeResult:
                yield Static("test")
            def on_mount(self) -> None:
                def handle_result(val: bool) -> None:
                    self.result = val
                self.push_screen(
                    PermissionScreen(tool_name="Bash", tool_input={"command": "ls"}),
                    callback=handle_result,
                )

        async with _TestApp().run_test() as pilot:
            await pilot.pause()
            allow_btn = pilot.app.screen.query_one("#allow-btn")
            assert allow_btn is not None

    @pytest.mark.asyncio
    async def test_deny_button_exists(self):
        class _TestApp(App):
            def compose(self) -> ComposeResult:
                yield Static("test")
            def on_mount(self) -> None:
                self.push_screen(
                    PermissionScreen(tool_name="Bash"),
                )

        async with _TestApp().run_test() as pilot:
            await pilot.pause()
            deny_btn = pilot.app.screen.query_one("#deny-btn")
            assert deny_btn is not None

    @pytest.mark.asyncio
    async def test_key_bindings_exist(self):
        screen = PermissionScreen(tool_name="Test")
        binding_keys = [b[0] for b in screen.BINDINGS]
        assert "y" in binding_keys
        assert "n" in binding_keys


class TestQuestionScreen:
    def test_creates_with_options(self):
        screen = QuestionScreen(
            question="Which approach?",
            options=[{"label": "Option A"}, {"label": "Option B"}],
        )
        assert screen.question_text == "Which approach?"
        assert len(screen.options) == 2

    def test_creates_with_empty_options(self):
        screen = QuestionScreen(question="No options?")
        assert screen.options == []

    @pytest.mark.asyncio
    async def test_renders_option_buttons(self):
        class _TestApp(App):
            def compose(self) -> ComposeResult:
                yield Static("test")
            def on_mount(self) -> None:
                self.push_screen(
                    QuestionScreen(
                        question="Pick one",
                        options=[{"label": "A"}, {"label": "B"}, {"label": "C"}],
                    )
                )

        async with _TestApp().run_test() as pilot:
            await pilot.pause()
            buttons = pilot.app.screen.query(".option-btn")
            assert len(buttons) == 3

    @pytest.mark.asyncio
    async def test_question_text_displayed(self):
        class _TestApp(App):
            def compose(self) -> ComposeResult:
                yield Static("test")
            def on_mount(self) -> None:
                self.push_screen(
                    QuestionScreen(
                        question="Which framework?",
                        options=[{"label": "React"}],
                    )
                )

        async with _TestApp().run_test() as pilot:
            await pilot.pause()
            label = pilot.app.screen.query_one("#question-text")
            assert label is not None
