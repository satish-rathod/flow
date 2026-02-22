"""Heuristic response summarizer for TTS output.

Condenses Claude's verbose, code-heavy responses into short spoken
summaries suitable for text-to-speech.
"""

import re


# Fenced code blocks: ```<optional lang>\n...\n```
_FENCED_CODE_BLOCK = re.compile(r"```[^\n]*\n.*?```", re.DOTALL)

# File-listing bullets:  - `path/to/file`  or  * `path/to/file`
_FILE_LISTING_LINE = re.compile(r"^[ \t]*[-*][ \t]+`[^`]*[/\\][^`]*`[ \t]*$", re.MULTILINE)

# Inline code that contains a file path (has / or \)
_INLINE_CODE_PATH = re.compile(r"`[^`]*[/\\][^`]*`")

# Runs of whitespace (2+ newlines, multiple spaces, etc.)
_EXCESS_WHITESPACE = re.compile(r"\s{2,}")


def _split_sentences(text: str) -> list[str]:
    """Split text into sentences on period, exclamation, or question mark
    followed by whitespace or end-of-string.  Preserves the trailing
    punctuation on each sentence."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p]


def summarize(text: str, max_sentences: int = 3) -> str:
    """Summarize a Claude response for spoken TTS output.

    Processing pipeline:
      1. Strip fenced code blocks
      2. Strip file-listing lines (- `path/to/file`)
      3. Strip inline code containing file paths
      4. Collapse whitespace
      5. Cap at *max_sentences*

    Returns "" for empty or code-only input.
    """
    if not text or not text.strip():
        return ""

    # 1. Remove fenced code blocks
    result = _FENCED_CODE_BLOCK.sub("", text)

    # 2. Remove file-listing bullet lines
    result = _FILE_LISTING_LINE.sub("", result)

    # 3. Remove inline code spans that contain paths
    result = _INLINE_CODE_PATH.sub("", result)

    # 4. Collapse excess whitespace
    result = _EXCESS_WHITESPACE.sub(" ", result).strip()

    if not result:
        return ""

    # 5. Cap at max_sentences
    sentences = _split_sentences(result)
    if len(sentences) > max_sentences:
        sentences = sentences[:max_sentences]

    return " ".join(sentences)
