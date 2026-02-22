"""WebSocket client for connecting to a FlowBridge server.

Provides the same :class:`FlowMessage` async-iterator interface as
:class:`FlowClaudeClient`, allowing FlowApp to transparently switch
between SDK mode (spawns new Claude process) and bridge mode (observes
a running Claude instance).
"""

from __future__ import annotations

import json
import logging
from typing import AsyncIterator, Optional

import websockets
from websockets.asyncio.client import ClientConnection

from flow.claude_client import FlowMessage, FlowMessageType

logger = logging.getLogger(__name__)

# Debug logger (shared with app.py)
import os as _os
_debug_handler = logging.FileHandler(_os.path.expanduser("~/.flow-debug.log"), mode="a")
_debug_handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d [%(name)s] %(message)s", datefmt="%H:%M:%S"))
_dbg = logging.getLogger("flow.debug.ws")
_dbg.setLevel(logging.DEBUG)
_dbg.addHandler(_debug_handler)
_dbg.propagate = False


class FlowBridgeClient:
    """WebSocket client that connects to a FlowBridge server.

    Usage::

        client = FlowBridgeClient("ws://localhost:9712")
        await client.connect()
        async for msg in client.read_messages():
            print(msg)
        await client.disconnect()
    """

    def __init__(self, url: str = "ws://localhost:9712") -> None:
        self._url = url
        self._ws: ClientConnection | None = None
        self._session_id: Optional[str] = None
        self._connected = False

    @property
    def url(self) -> str:
        return self._url

    @property
    def session_id(self) -> Optional[str]:
        return self._session_id

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        """Connect to the bridge WebSocket server."""
        self._ws = await websockets.connect(self._url)
        self._connected = True
        logger.info("Connected to bridge at %s", self._url)

    async def read_messages(self) -> AsyncIterator[FlowMessage]:
        """Receive WebSocket messages and yield FlowMessages.

        Handles session succession events transparently — the iterator
        continues yielding messages from the successor session.
        """
        if self._ws is None:
            raise RuntimeError("Client is not connected — call connect() first")

        try:
            async for raw_msg in self._ws:
                text = raw_msg if isinstance(raw_msg, str) else raw_msg.decode()
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError:
                    logger.warning("Invalid JSON from bridge: %r", text[:100])
                    continue

                msg_type = parsed.get("type", "")

                if msg_type == "output":
                    # Raw terminal output — yield as text delta
                    data = parsed.get("data", "")
                    if data:
                        yield FlowMessage(
                            msg_type=FlowMessageType.TEXT_DELTA,
                            text=data,
                        )

                elif msg_type == "message":
                    # Structured message from bridge
                    yield self._convert_message(parsed)

                elif msg_type == "session":
                    event = parsed.get("event", "")
                    if event == "started":
                        self._session_id = parsed.get("session_id")
                        yield FlowMessage(
                            msg_type=FlowMessageType.SYSTEM,
                            session_id=self._session_id,
                            text="session_start",
                        )
                    elif event == "ended":
                        exit_code = parsed.get("exit_code", 0)
                        yield FlowMessage(
                            msg_type=FlowMessageType.RESULT,
                            session_id=self._session_id,
                            cost_usd=0.0,
                            duration_ms=0,
                        )
                    elif event == "successor":
                        # Seamless transition — notify and keep reading
                        self._session_id = parsed.get("session_id")
                        yield FlowMessage(
                            msg_type=FlowMessageType.SYSTEM,
                            session_id=self._session_id,
                            text="session_successor",
                        )
                        # Continue reading from the new session
                        continue

                else:
                    yield FlowMessage(msg_type=FlowMessageType.UNKNOWN)

        except websockets.exceptions.ConnectionClosed:
            logger.info("Bridge connection closed")
            self._connected = False

    def _convert_message(self, parsed: dict) -> FlowMessage:
        """Convert a structured bridge message to FlowMessage."""
        msg_type_str = parsed.get("msg_type", "")

        if msg_type_str == "assistant_message":
            return FlowMessage(
                msg_type=FlowMessageType.ASSISTANT_MESSAGE,
                text=parsed.get("text", ""),
            )
        elif msg_type_str == "tool_use":
            return FlowMessage(
                msg_type=FlowMessageType.TOOL_USE,
                tool_name=parsed.get("tool_name"),
                tool_use_id=parsed.get("tool_use_id"),
                tool_input=parsed.get("tool_input"),
            )
        elif msg_type_str == "permission_request":
            return FlowMessage(
                msg_type=FlowMessageType.PERMISSION_REQUEST,
                tool_name=parsed.get("tool_name"),
                tool_input=parsed.get("tool_input"),
            )
        else:
            return FlowMessage(msg_type=FlowMessageType.UNKNOWN)

    async def send(self, text: str) -> None:
        """Send user input to the bridge (writes to Claude's pty stdin).

        The text appears in the original terminal as if typed there.
        A carriage return (\\r) is appended to simulate pressing Enter
        in the terminal. Pty line discipline will translate \\r to \\n
        for the child process.
        """
        if self._ws is None:
            raise RuntimeError("Client is not connected — call connect() first")

        # Use \r (carriage return) to simulate Enter key in terminal.
        # The pty line discipline (ICRNL) will translate \r -> \n for
        # the child process. Using \n directly may not trigger submission
        # in TUI apps that read raw keystrokes.
        if not text.endswith("\r") and not text.endswith("\n"):
            text += "\r"
        elif text.endswith("\n"):
            text = text[:-1] + "\r"

        _dbg.debug("WS send: text=%r (bytes=%s)", text[:60], text.encode("utf-8")[-5:].hex())
        msg = json.dumps({"type": "input", "text": text})
        await self._ws.send(msg)
        _dbg.debug("WS send completed")

    async def interrupt(self) -> None:
        """Send an interrupt signal (Ctrl+C) to the bridged process."""
        if self._ws is None:
            raise RuntimeError("Client is not connected — call connect() first")

        msg = json.dumps({"type": "control", "action": "interrupt"})
        await self._ws.send(msg)

    async def disconnect(self) -> None:
        """Close the WebSocket connection."""
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        self._connected = False
        logger.info("Disconnected from bridge")
