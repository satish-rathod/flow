"""Claude Code bridge: stream-json subprocess management.

Manages Claude Code as an async subprocess using the stream-json protocol
for structured input/output communication.
"""

import asyncio
import json
import os
from dataclasses import dataclass, field
from enum import Enum
from typing import AsyncIterator, Optional


# ── Message builders ───────────────────────────────────────────────


def build_user_message(content: str) -> str:
    """Build a user message for the stream-json protocol."""
    return json.dumps({"type": "user", "content": content})


def build_tool_approval(tool_use_id: str, approved: bool) -> str:
    """Build a tool approval/denial response."""
    return json.dumps(
        {"type": "tool_approval", "tool_use_id": tool_use_id, "approved": approved}
    )


def build_option_selection(question_id: str, selected_options: list[str]) -> str:
    """Build an option selection response for an elicitation dialog."""
    return json.dumps(
        {
            "type": "option_selection",
            "question_id": question_id,
            "selected_options": selected_options,
        }
    )


def build_interrupt() -> str:
    """Build an interrupt message to cancel the current operation."""
    return json.dumps({"type": "interrupt"})


# ── Message types and parser ──────────────────────────────────────


class ClaudeMessageType(Enum):
    """Types of messages received from Claude Code."""

    TEXT_DELTA = "text_delta"
    PERMISSION_REQUEST = "permission_request"
    QUESTION = "question"
    ASSISTANT_MESSAGE = "assistant_message"
    RESULT = "result"
    UNKNOWN = "unknown"


@dataclass
class ClaudeMessage:
    """Parsed message from Claude Code's stream-json output."""

    msg_type: ClaudeMessageType
    raw: str
    text: Optional[str] = None
    tool_name: Optional[str] = None
    tool_use_id: Optional[str] = None
    tool_input: Optional[dict] = None
    question_id: Optional[str] = None
    question_text: Optional[str] = None
    options: Optional[list[str]] = None


def parse_claude_message(raw_line: str) -> ClaudeMessage:
    """Parse a single line of stream-json output from Claude Code.

    Recognises the following message shapes:
    - stream_event with text_delta -> TEXT_DELTA
    - permission_request -> PERMISSION_REQUEST
    - elicitation_dialog -> QUESTION
    - assistant_message -> ASSISTANT_MESSAGE
    - result -> RESULT
    - anything else -> UNKNOWN
    """
    try:
        data = json.loads(raw_line)
    except (json.JSONDecodeError, ValueError):
        return ClaudeMessage(msg_type=ClaudeMessageType.UNKNOWN, raw=raw_line)

    msg_type = data.get("type")

    # ── stream_event with text_delta ──
    if msg_type == "stream_event":
        event = data.get("event", {})
        event_type = event.get("type", "")

        # Direct text_delta event
        if event_type == "text_delta":
            delta_text = event.get("delta", {}).get("text", "")
            return ClaudeMessage(
                msg_type=ClaudeMessageType.TEXT_DELTA,
                raw=raw_line,
                text=delta_text,
            )

        # content_block_delta wrapping a text_delta
        if event_type == "content_block_delta":
            delta = event.get("delta", {})
            if delta.get("type") == "text_delta":
                return ClaudeMessage(
                    msg_type=ClaudeMessageType.TEXT_DELTA,
                    raw=raw_line,
                    text=delta.get("text", ""),
                )

        # Non-text stream events are unknown to us
        return ClaudeMessage(msg_type=ClaudeMessageType.UNKNOWN, raw=raw_line)

    # ── permission_request ──
    if msg_type == "permission_request":
        return ClaudeMessage(
            msg_type=ClaudeMessageType.PERMISSION_REQUEST,
            raw=raw_line,
            tool_name=data.get("tool_name"),
            tool_use_id=data.get("tool_use_id"),
            tool_input=data.get("input"),
        )

    # ── elicitation_dialog ──
    if msg_type == "elicitation_dialog":
        questions = data.get("questions", [])
        question_text = None
        options = None
        if questions:
            first = questions[0]
            question_text = first.get("question") or first.get("text")
            options = first.get("options")
        return ClaudeMessage(
            msg_type=ClaudeMessageType.QUESTION,
            raw=raw_line,
            question_id=data.get("question_id"),
            question_text=question_text,
            options=options,
        )

    # ── assistant_message ──
    if msg_type == "assistant_message":
        content_blocks = data.get("content", [])
        text_parts = [
            block.get("text", "")
            for block in content_blocks
            if block.get("type") == "text"
        ]
        return ClaudeMessage(
            msg_type=ClaudeMessageType.ASSISTANT_MESSAGE,
            raw=raw_line,
            text="".join(text_parts),
        )

    # ── result ──
    if msg_type == "result":
        return ClaudeMessage(
            msg_type=ClaudeMessageType.RESULT,
            raw=raw_line,
        )

    # ── unknown ──
    return ClaudeMessage(msg_type=ClaudeMessageType.UNKNOWN, raw=raw_line)


# ── Bridge class ──────────────────────────────────────────────────


class ClaudeBridge:
    """Manages Claude Code as an async subprocess with stream-json I/O.

    Usage::

        bridge = ClaudeBridge()
        await bridge.start()
        await bridge.send(build_user_message("Hello"))
        async for msg in bridge.read_messages():
            print(msg)
        await bridge.stop()
    """

    def __init__(
        self,
        resume_session: Optional[str] = None,
        continue_session: bool = False,
    ) -> None:
        self._process: Optional[asyncio.subprocess.Process] = None
        self._resume_session = resume_session
        self._continue_session = continue_session

    async def start(self) -> None:
        """Launch Claude Code as an async subprocess.

        Uses stream-json for both input and output formats and includes
        partial messages for real-time streaming.  Removes CLAUDECODE
        from the environment to prevent nested session errors.
        """
        env = os.environ.copy()
        # Remove CLAUDECODE env var to avoid nested session detection
        env.pop("CLAUDECODE", None)

        cmd = [
            "claude",
            "-p",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--include-partial-messages",
        ]

        if self._resume_session:
            cmd.extend(["--resume", self._resume_session])
        elif self._continue_session:
            cmd.append("--continue")

        self._process = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

    async def send(self, message: str) -> None:
        """Write a message to Claude Code's stdin.

        The message should be a JSON string produced by one of the
        ``build_*`` helper functions.
        """
        if self._process is None or self._process.stdin is None:
            raise RuntimeError("Bridge is not running — call start() first")
        self._process.stdin.write((message + "\n").encode())
        await self._process.stdin.drain()

    async def read_messages(self) -> AsyncIterator[ClaudeMessage]:
        """Read and parse messages from Claude Code's stdout.

        Yields ``ClaudeMessage`` objects one per line until the stream
        ends (process exits or stdout closes).
        """
        if self._process is None or self._process.stdout is None:
            raise RuntimeError("Bridge is not running — call start() first")

        while True:
            line = await self._process.stdout.readline()
            if not line:
                break
            raw = line.decode().rstrip("\n")
            if raw:
                yield parse_claude_message(raw)

    async def stop(self) -> None:
        """Terminate the Claude Code subprocess."""
        if self._process is not None:
            try:
                self._process.terminate()
                try:
                    await asyncio.wait_for(self._process.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    self._process.kill()
                    await self._process.wait()
            except ProcessLookupError:
                pass  # Already exited
            finally:
                self._process = None

    @property
    def is_running(self) -> bool:
        """Return True if the subprocess is alive."""
        return (
            self._process is not None and self._process.returncode is None
        )
