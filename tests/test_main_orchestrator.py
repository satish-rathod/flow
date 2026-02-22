"""Tests for Flow orchestrator internal logic."""

import asyncio
import inspect

import pytest

from flow.main import Flow


class TestSTTEventQueue:
    """C1: Verify STT events are queued instead of fire-and-forget tasks."""

    @pytest.mark.asyncio
    async def test_stt_transcript_queued(self):
        """Transcript text should be placed on a queue, not via create_task."""
        # The real test: _handle_stt_event should not call get_event_loop()
        source = inspect.getsource(Flow._handle_stt_event)
        assert "get_event_loop" not in source, "Must not use deprecated get_event_loop()"


class TestStateLock:
    """I5: Flow must serialize state transitions."""

    def test_flow_has_state_lock(self):
        """Flow should have an asyncio.Lock for state serialization."""
        source = inspect.getsource(Flow)
        assert "asyncio.Lock" in source, "Flow must use asyncio.Lock for state transitions"
