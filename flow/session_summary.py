"""LLM-based session summary generator.

Unlike flow.summarizer (heuristic text cleaning for TTS), this module
calls OpenAI GPT-4o-mini to produce a conversational summary of an
entire session's collected events.
"""

from __future__ import annotations

import asyncio
import logging

from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "Summarize what happened in this coding session in 2-3 natural sentences. "
    "Focus on what was accomplished, not the process. Be conversational, "
    "like telling a friend what you did. Do not use markdown or code blocks."
)

_MODEL = "gpt-4o-mini"
_TIMEOUT = 10.0
_MAX_INPUT_CHARS = 8000

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI()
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
        response = await client.chat.completions.create(
            model=_MODEL,
            max_tokens=200,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": joined},
            ],
            timeout=_TIMEOUT,
        )
        text = (response.choices[0].message.content or "").strip()
        return text if text else (fallback or "Done.")
    except Exception:
        logger.warning("Session summary API call failed, using fallback", exc_info=True)
        return fallback or "Done."


_RESPONSE_PROMPT = (
    "You are summarizing a Claude Code response for text-to-speech. "
    "Summarize what was done and the outcome in 1-2 conversational sentences. "
    "Be concise and natural — this will be spoken aloud. "
    "Do not include code, file paths, or markdown formatting."
)


async def generate_response_summary(
    text: str, fallback: str | None = None,
) -> str:
    """Summarize a single Claude response for TTS (Tier 2)."""
    fallback = fallback or "Done."
    if not text or not text.strip():
        return fallback

    try:
        client = _get_client()
        truncated = text[:_MAX_INPUT_CHARS]
        resp = await asyncio.wait_for(
            client.chat.completions.create(
                model=_MODEL,
                messages=[
                    {"role": "system", "content": _RESPONSE_PROMPT},
                    {"role": "user", "content": truncated},
                ],
                max_tokens=150,
            ),
            timeout=_TIMEOUT,
        )
        summary = resp.choices[0].message.content
        return summary.strip() if summary else fallback
    except Exception as e:
        logger.warning("Response summary failed: %s", e)
        return fallback
