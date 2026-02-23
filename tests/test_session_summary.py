"""Tests for session summary generation."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from flow.session_summary import generate_summary


class TestGenerateSummary:
    """Tests for the LLM-based session summary generator."""

    @pytest.mark.asyncio
    async def test_returns_string(self):
        """Summary should be a non-empty string."""
        mock_response = MagicMock()
        mock_response.content = [MagicMock(text="Fixed the login bug.")]
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)

        with patch("flow.session_summary.AsyncAnthropic", return_value=mock_client):
            result = await generate_summary(["Used Read", "Used Edit", "Ran tests"])
        assert isinstance(result, str)
        assert len(result) > 0

    @pytest.mark.asyncio
    async def test_empty_events_returns_done(self):
        """No events should return a simple 'Done.' message."""
        result = await generate_summary([])
        assert result == "Done."

    @pytest.mark.asyncio
    async def test_calls_haiku_with_events(self):
        """Should call Anthropic API with joined event text."""
        mock_response = MagicMock()
        mock_response.content = [MagicMock(text="Summary text.")]
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)

        events = ["Read src/main.py", "Edited utils.py", "Ran pytest — 3 passed"]

        with patch("flow.session_summary.AsyncAnthropic", return_value=mock_client):
            await generate_summary(events)

        mock_client.messages.create.assert_called_once()
        call_kwargs = mock_client.messages.create.call_args.kwargs
        assert call_kwargs["model"] == "claude-haiku-4-5-20251001"
        assert "src/main.py" in call_kwargs["messages"][0]["content"]

    @pytest.mark.asyncio
    async def test_fallback_on_api_error(self):
        """Should return fallback text if API call fails."""
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(side_effect=Exception("API down"))

        events = ["Used Read", "Used Edit"]
        with patch("flow.session_summary.AsyncAnthropic", return_value=mock_client):
            result = await generate_summary(events, fallback="Edited some files.")
        assert result == "Edited some files."

    @pytest.mark.asyncio
    async def test_fallback_on_api_error_no_fallback(self):
        """Should return 'Done.' if API fails and no fallback provided."""
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(side_effect=Exception("API down"))

        events = ["Used Read"]
        with patch("flow.session_summary.AsyncAnthropic", return_value=mock_client):
            result = await generate_summary(events)
        assert result == "Done."
