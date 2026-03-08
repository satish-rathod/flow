"""Tests for hybrid summarization pipeline."""

import pytest
from unittest.mock import AsyncMock, patch

from flow.session_summary import generate_response_summary


class TestGenerateResponseSummary:
    """Test per-response LLM summarization (Tier 2)."""

    @pytest.mark.asyncio
    async def test_summarizes_raw_text(self):
        with patch("flow.session_summary._get_client") as mock_client:
            mock_response = AsyncMock()
            mock_response.choices = [AsyncMock()]
            mock_response.choices[0].message.content = "Added input validation to login."
            mock_client.return_value.chat.completions.create = AsyncMock(return_value=mock_response)

            result = await generate_response_summary("I've added email validation to the login function with proper error messages.")
            assert result == "Added input validation to login."

    @pytest.mark.asyncio
    async def test_fallback_on_empty(self):
        result = await generate_response_summary("")
        assert result == "Done."

    @pytest.mark.asyncio
    async def test_fallback_on_whitespace(self):
        result = await generate_response_summary("   ")
        assert result == "Done."

    @pytest.mark.asyncio
    async def test_fallback_on_error(self):
        with patch("flow.session_summary._get_client") as mock_client:
            mock_client.return_value.chat.completions.create = AsyncMock(
                side_effect=Exception("API error")
            )
            result = await generate_response_summary("some text")
            assert result == "Done."

    @pytest.mark.asyncio
    async def test_custom_fallback(self):
        result = await generate_response_summary("", fallback="No summary available.")
        assert result == "No summary available."
