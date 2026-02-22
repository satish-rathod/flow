"""Claude SDK client wrapper.

Wraps the official claude-agent-sdk, converting SDK message types into
Flow-specific FlowMessage objects for clean separation between the SDK
layer and the rest of the application.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import AsyncIterator, Optional

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ToolUseBlock,
)
from claude_agent_sdk.types import (
    CanUseTool,
    StreamEvent,
)


# ── Flow message types ────────────────────────────────────────────


class FlowMessageType(Enum):
    """Types of messages produced by the FlowClaudeClient."""

    TEXT_DELTA = "text_delta"
    ASSISTANT_MESSAGE = "assistant_message"
    PERMISSION_REQUEST = "permission_request"
    TOOL_USE = "tool_use"
    RESULT = "result"
    SYSTEM = "system"
    UNKNOWN = "unknown"


@dataclass
class FlowMessage:
    """A single message produced by FlowClaudeClient.read_messages().

    Fields are populated based on ``msg_type``:
    - TEXT_DELTA: ``text``
    - ASSISTANT_MESSAGE: ``text``
    - PERMISSION_REQUEST: ``tool_name``, ``tool_input``
    - TOOL_USE: ``tool_name``, ``tool_use_id``, ``tool_input``
    - RESULT: ``session_id``, ``cost_usd``, ``duration_ms``
    - SYSTEM: ``session_id``, ``text``
    - UNKNOWN: (none guaranteed)
    """

    msg_type: FlowMessageType
    text: Optional[str] = None
    tool_name: Optional[str] = None
    tool_use_id: Optional[str] = None
    tool_input: Optional[dict] = None
    session_id: Optional[str] = None
    cost_usd: Optional[float] = None
    duration_ms: Optional[int] = None


# ── Client wrapper ────────────────────────────────────────────────


class FlowClaudeClient:
    """Wrapper around :class:`ClaudeSDKClient` that yields :class:`FlowMessage`.

    Usage::

        client = FlowClaudeClient(model="claude-sonnet-4-5")
        await client.connect()
        await client.send("Hello!")
        async for msg in client.read_messages():
            print(msg)
        await client.disconnect()
    """

    def __init__(
        self,
        resume_session: Optional[str] = None,
        continue_session: bool = False,
        model: Optional[str] = None,
        permission_mode: Optional[str] = None,
        cwd: Optional[str] = None,
        can_use_tool: Optional[CanUseTool] = None,
    ) -> None:
        self._resume_session = resume_session
        self._continue_session = continue_session
        self._model = model
        self._permission_mode = permission_mode
        self._cwd = cwd
        self._can_use_tool = can_use_tool
        self._sdk_client: Optional[ClaudeSDKClient] = None
        self._session_id: Optional[str] = None

    # ── Public API ────────────────────────────────────────────────

    async def connect(self, initial_prompt: Optional[str] = None) -> None:
        """Create the SDK client and connect.

        Parameters
        ----------
        initial_prompt:
            If supplied, passed as the initial prompt to the SDK
            ``connect()`` call.
        """
        options = ClaudeAgentOptions(
            resume=self._resume_session,
            continue_conversation=self._continue_session,
            model=self._model,
            permission_mode=self._permission_mode,  # type: ignore[arg-type]
            cwd=self._cwd,
            include_partial_messages=True,
            can_use_tool=self._can_use_tool,
        )
        self._sdk_client = ClaudeSDKClient(options)
        await self._sdk_client.connect(prompt=initial_prompt)

    async def send(self, text: str) -> None:
        """Send a user message to Claude.

        Parameters
        ----------
        text:
            The plain-text message to send.
        """
        if self._sdk_client is None:
            raise RuntimeError("Client is not connected — call connect() first")
        await self._sdk_client.query(text)

    async def read_messages(self) -> AsyncIterator[FlowMessage]:
        """Iterate over incoming SDK messages, yielding :class:`FlowMessage`.

        Converts each SDK message type into one or more FlowMessages:

        * ``SystemMessage``  -> SYSTEM
        * ``AssistantMessage`` -> ASSISTANT_MESSAGE / TOOL_USE per content block
        * ``StreamEvent``    -> TEXT_DELTA (when delta type is ``text_delta``)
        * ``ResultMessage``  -> RESULT
        * anything else      -> UNKNOWN

        Unknown SDK message types (e.g. ``rate_limit_event``) are silently
        skipped to prevent the reader loop from crashing.
        """
        if self._sdk_client is None:
            raise RuntimeError("Client is not connected — call connect() first")

        async for sdk_msg in self._receive_messages_safe():
            async for flow_msg in self._convert(sdk_msg):
                yield flow_msg

    async def _receive_messages_safe(self) -> AsyncIterator[object]:
        """Wrap SDK receive_messages to catch parse errors on unknown types."""
        if self._sdk_client is None:
            return

        import logging
        logger = logging.getLogger(__name__)

        # The SDK's receive_messages() generator can throw MessageParseError
        # for unknown message types (e.g. rate_limit_event). We catch these
        # and continue the loop instead of letting them kill the reader.
        it = self._sdk_client.receive_messages().__aiter__()
        while True:
            try:
                msg = await it.__anext__()
                yield msg
            except StopAsyncIteration:
                break
            except Exception as e:
                # Log and skip unknown message types
                if "Unknown message type" in str(e):
                    logger.debug("Skipping unknown SDK message: %s", e)
                    continue
                raise

    async def interrupt(self) -> None:
        """Send an interrupt signal to Claude."""
        if self._sdk_client is None:
            raise RuntimeError("Client is not connected — call connect() first")
        await self._sdk_client.interrupt()

    async def disconnect(self) -> None:
        """Disconnect from the SDK client and release resources."""
        if self._sdk_client is not None:
            await self._sdk_client.disconnect()
            self._sdk_client = None

    @property
    def session_id(self) -> Optional[str]:
        """The session ID discovered from SDK messages, or *None*."""
        return self._session_id

    # ── Internal conversion ───────────────────────────────────────

    async def _convert(self, sdk_msg: object) -> AsyncIterator[FlowMessage]:
        """Convert a single SDK message into FlowMessage(s)."""

        # ── SystemMessage ──
        if isinstance(sdk_msg, SystemMessage):
            session_id = sdk_msg.data.get("session_id")
            if session_id:
                self._session_id = session_id
            yield FlowMessage(
                msg_type=FlowMessageType.SYSTEM,
                session_id=session_id,
                text=sdk_msg.subtype,
            )
            return

        # ── AssistantMessage ──
        if isinstance(sdk_msg, AssistantMessage):
            for block in sdk_msg.content:
                if isinstance(block, TextBlock):
                    yield FlowMessage(
                        msg_type=FlowMessageType.ASSISTANT_MESSAGE,
                        text=block.text,
                    )
                elif isinstance(block, ToolUseBlock):
                    yield FlowMessage(
                        msg_type=FlowMessageType.TOOL_USE,
                        tool_name=block.name,
                        tool_use_id=block.id,
                        tool_input=block.input,
                    )
            return

        # ── StreamEvent (text_delta) ──
        if isinstance(sdk_msg, StreamEvent):
            event = sdk_msg.event
            delta = event.get("delta", {})
            if delta.get("type") == "text_delta":
                yield FlowMessage(
                    msg_type=FlowMessageType.TEXT_DELTA,
                    text=delta.get("text", ""),
                )
                return
            # Non-text stream events fall through to UNKNOWN
            yield FlowMessage(msg_type=FlowMessageType.UNKNOWN)
            return

        # ── ResultMessage ──
        if isinstance(sdk_msg, ResultMessage):
            self._session_id = sdk_msg.session_id
            yield FlowMessage(
                msg_type=FlowMessageType.RESULT,
                session_id=sdk_msg.session_id,
                cost_usd=sdk_msg.total_cost_usd,
                duration_ms=sdk_msg.duration_ms,
            )
            return

        # ── Anything else ──
        yield FlowMessage(msg_type=FlowMessageType.UNKNOWN)
