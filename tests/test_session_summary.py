"""Tests for session summary generation."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from flow.session_summary import generate_summary
import flow.session_summary as session_summary_mod


@pytest.fixture(autouse=True)
def _reset_client():
    """Reset the module-level singleton client between tests."""
    session_summary_mod._client = None
    yield
    session_summary_mod._client = None


def _mock_openai_response(text: str):
    """Create a mock OpenAI chat completion response."""
    msg = MagicMock()
    msg.content = text
    choice = MagicMock()
    choice.message = msg
    response = MagicMock()
    response.choices = [choice]
    return response


class TestGenerateSummary:
    """Tests for the LLM-based session summary generator."""

    @pytest.mark.asyncio
    async def test_returns_string(self):
        """Summary should be a non-empty string."""
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            return_value=_mock_openai_response("Fixed the login bug.")
        )

        with patch("flow.session_summary._get_client", return_value=mock_client):
            result = await generate_summary(["Used Read", "Used Edit", "Ran tests"])
        assert isinstance(result, str)
        assert len(result) > 0

    @pytest.mark.asyncio
    async def test_empty_events_returns_done(self):
        """No events should return a simple 'Done.' message."""
        result = await generate_summary([])
        assert result == "Done."

    @pytest.mark.asyncio
    async def test_calls_openai_with_events(self):
        """Should call OpenAI API with joined event text."""
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            return_value=_mock_openai_response("Summary text.")
        )

        events = ["Read src/main.py", "Edited utils.py", "Ran pytest — 3 passed"]

        with patch("flow.session_summary._get_client", return_value=mock_client):
            await generate_summary(events)

        mock_client.chat.completions.create.assert_called_once()
        call_kwargs = mock_client.chat.completions.create.call_args.kwargs
        assert call_kwargs["model"] == "gpt-4o-mini"
        # User message is the second message (after system)
        assert "src/main.py" in call_kwargs["messages"][1]["content"]

    @pytest.mark.asyncio
    async def test_fallback_on_api_error(self):
        """Should return fallback text if API call fails."""
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(side_effect=Exception("API down"))

        events = ["Used Read", "Used Edit"]
        with patch("flow.session_summary._get_client", return_value=mock_client):
            result = await generate_summary(events, fallback="Edited some files.")
        assert result == "Edited some files."

    @pytest.mark.asyncio
    async def test_fallback_on_api_error_no_fallback(self):
        """Should return 'Done.' if API fails and no fallback provided."""
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(side_effect=Exception("API down"))

        events = ["Used Read"]
        with patch("flow.session_summary._get_client", return_value=mock_client):
            result = await generate_summary(events)
        assert result == "Done."

    @pytest.mark.asyncio
    async def test_empty_api_response_uses_fallback(self):
        """Should use fallback if API returns empty text."""
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            return_value=_mock_openai_response("   ")
        )

        with patch("flow.session_summary._get_client", return_value=mock_client):
            result = await generate_summary(["Used Read"], fallback="Read a file.")
        assert result == "Read a file."

    @pytest.mark.asyncio
    async def test_truncates_large_input(self):
        """Should truncate events that exceed max input size."""
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            return_value=_mock_openai_response("Did a lot of work.")
        )

        # Create events that exceed 8000 chars
        events = ["x" * 1000 for _ in range(10)]

        with patch("flow.session_summary._get_client", return_value=mock_client):
            await generate_summary(events)

        call_kwargs = mock_client.chat.completions.create.call_args.kwargs
        content = call_kwargs["messages"][1]["content"]
        assert len(content) <= 8000 + len("\n[...truncated]") + 10
        assert "[...truncated]" in content
