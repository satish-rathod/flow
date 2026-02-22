"""Tests for audio device guard checks."""

import pytest
from unittest.mock import patch


class TestSpeakerGuard:
    """C2: Speaker.play_chunk must raise RuntimeError when stream is None."""

    @pytest.mark.asyncio
    async def test_play_chunk_before_start_raises(self):
        with patch("flow.audio.sd"):
            from flow.audio import Speaker
            speaker = Speaker()
            # stream is None — never started
            with pytest.raises(RuntimeError, match="not started"):
                await speaker.play_chunk(b"\x00\x00")

    @pytest.mark.asyncio
    async def test_play_chunk_after_stop_raises(self):
        with patch("flow.audio.sd"):
            from flow.audio import Speaker
            speaker = Speaker()
            speaker._stream = None  # simulate stopped
            with pytest.raises(RuntimeError, match="not started"):
                await speaker.play_chunk(b"\x00\x00")


class TestMicCaptureGuard:
    """C2: MicCapture.read_chunk must raise RuntimeError when stream is None."""

    @pytest.mark.asyncio
    async def test_read_chunk_before_start_raises(self):
        with patch("flow.audio.sd"):
            from flow.audio import MicCapture
            mic = MicCapture()
            with pytest.raises(RuntimeError, match="not started"):
                await mic.read_chunk()
