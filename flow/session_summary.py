"""LLM-based session summary generator.

Unlike flow.summarizer (heuristic text cleaning for TTS), this module
calls Anthropic Haiku to produce a conversational summary of an entire
session's collected events.
"""

from __future__ import annotations

import logging

from anthropic import AsyncAnthropic

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "Summarize what happened in this coding session in 2-3 natural sentences. "
    "Focus on what was accomplished, not the process. Be conversational, "
    "like telling a friend what you did. Do not use markdown or code blocks."
)

_MODEL = "claude-haiku-4-5-20251001"
_TIMEOUT = 10.0
_MAX_INPUT_CHARS = 8000

_client: AsyncAnthropic | None = None


def _get_client() -> AsyncAnthropic:
    global _client
    if _client is None:
        _client = AsyncAnthropic()
    return _client


async def generate_summary(
    events: list[str],
    fallback: str | None = None,
) -> str:
    """Generate a conversational summary of session events.

    Parameters
    ----------
    events:
        List of event descriptions collected during the session.
        e.g. ["Read src/main.py", "Edited utils.py", "Ran pytest"]
    fallback:
        Text to return if the API call fails. If None, returns "Done."

    Returns
    -------
    str
        A 2-3 sentence conversational summary.
    """
    if not events:
        return "Done."

    joined = "\n".join(events)
    if len(joined) > _MAX_INPUT_CHARS:
        joined = joined[:_MAX_INPUT_CHARS] + "\n[...truncated]"

    try:
        client = _get_client()
        response = await client.messages.create(
            model=_MODEL,
            max_tokens=200,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": joined}],
            timeout=_TIMEOUT,
        )
        text = response.content[0].text.strip()
        return text if text else (fallback or "Done.")
    except Exception:
        logger.warning("Session summary API call failed, using fallback", exc_info=True)
        return fallback or "Done."
