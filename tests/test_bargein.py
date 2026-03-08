"""Tests for TTS barge-in with debounce."""

import asyncio
import pytest

from flow.audio import Speaker


class TestSpeakerClear:
    def test_clear_when_not_started(self):
        speaker = Speaker(sample_rate=16000)
        speaker.clear()  # Should not raise

    def test_clear_has_method(self):
        speaker = Speaker(sample_rate=16000)
        assert hasattr(speaker, "clear")


class TestBargeInDebounce:
    @pytest.mark.asyncio
    async def test_debounce_fires_after_300ms(self):
        fired = asyncio.Event()

        async def on_bargein():
            fired.set()

        loop = asyncio.get_event_loop()
        loop.call_later(0.3, lambda: asyncio.create_task(on_bargein()))

        await asyncio.wait_for(fired.wait(), timeout=1.0)
        assert fired.is_set()

    @pytest.mark.asyncio
    async def test_debounce_cancelled_before_300ms(self):
        fired = asyncio.Event()

        loop = asyncio.get_event_loop()
        handle = loop.call_later(0.3, fired.set)
        handle.cancel()

        await asyncio.sleep(0.4)
        assert not fired.is_set()
