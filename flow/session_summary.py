"""LLM-based session summary generator.

After a Claude Code session completes, generates a short conversational
summary of what happened using Anthropic Haiku.
"""

from __future__ import annotations

import logging
from typing import Optional

from anthropic import AsyncAnthropic

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "Summarize what happened in this coding session in 2-3 natural sentences. "
    "Focus on what was accomplished, not the process. Be conversational, "
    "like telling a friend what you did. Do not use markdown or code blocks."
)

_MODEL = "claude-haiku-4-5-20251001"
_TIMEOUT = 10.0


async def generate_summary(
    events: list[str],
    fallback: Optional[str] = None,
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

    try:
        client = AsyncAnthropic()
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
        logger.warning("Session summary API call failed, using fallback")
        return fallback or "Done."
