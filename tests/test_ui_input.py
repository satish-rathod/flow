"""Tests for InputBar keyboard widget."""

import pytest
from textual.app import App, ComposeResult

from flow.ui.widgets.input_bar import InputBar


class _InputTestApp(App):
    def compose(self) -> ComposeResult:
        yield InputBar(id="input")


class TestInputBar:
    @pytest.mark.asyncio
    async def test_exists(self):
        async with _InputTestApp().run_test() as pilot:
            bar = pilot.app.query_one("#input", InputBar)
            assert bar is not None

    @pytest.mark.asyncio
    async def test_has_placeholder(self):
        async with _InputTestApp().run_test() as pilot:
            bar = pilot.app.query_one("#input", InputBar)
            assert "message" in bar.placeholder.lower() or "speak" in bar.placeholder.lower()

    @pytest.mark.asyncio
    async def test_set_placeholder(self):
        async with _InputTestApp().run_test() as pilot:
            bar = pilot.app.query_one("#input", InputBar)
            bar.set_placeholder("Say yes or no...")
            assert bar.placeholder == "Say yes or no..."

    @pytest.mark.asyncio
    async def test_submitted_message_class_exists(self):
        assert hasattr(InputBar, "Submitted")

    @pytest.mark.asyncio
    async def test_submit_clears_input(self):
        async with _InputTestApp().run_test() as pilot:
            bar = pilot.app.query_one("#input", InputBar)
            bar.value = "hello"
            bar.action_submit()
            assert bar.value == ""

    @pytest.mark.asyncio
    async def test_empty_submit_does_not_clear(self):
        async with _InputTestApp().run_test() as pilot:
            bar = pilot.app.query_one("#input", InputBar)
            bar.value = "   "
            bar.action_submit()
            # Empty/whitespace submit should not post message
            # value stays as-is since there's nothing meaningful
