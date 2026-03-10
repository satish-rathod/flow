"""Async client for connecting to a Flow bridge.

Connects to the Unix socket exposed by ``FlowBridge`` and provides
methods to send voice-transcribed text and receive terminal output.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Callable, Optional

log = logging.getLogger(__name__)

# Strip ANSI escape sequences (CSI, OSC, charset selection, etc.)
_ANSI_RE = re.compile(
    r"\x1b\[[0-9;]*[a-zA-Z]"     # CSI sequences
    r"|\x1b\][^\x07]*\x07"        # OSC sequences
    r"|\x1b[()][0-9A-B]"          # Charset selection
    r"|\x1b[=>NH]"                 # Mode set / reset
    r"|\x1b\[[\?]?[0-9;]*[hlm]"   # Mode/SGR
    r"|\r"                         # Carriage returns
)


class BridgeClient:
    """Async Unix socket client for a running FlowBridge.

    Usage::

        client = BridgeClient(
            socket_path="/tmp/flow-bridge-501-1234.sock",
            on_output=handle_output,
        )
        await client.connect()
        await client.send_input("list files in src/")
        ...
        await client.disconnect()
    """

    def __init__(
        self,
        socket_path: str,
        on_output: Callable[[str], None] | None = None,
        on_exit: Callable[[int], None] | None = None,
    ) -> None:
        self._socket_path = socket_path
        self._on_output = on_output
        self._on_exit = on_exit
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._read_task: asyncio.Task | None = None

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    # ── Connection lifecycle ──────────────────────────────────────

    async def connect(self) -> None:
        """Connect to the bridge socket and start the reader loop."""
        self._reader, self._writer = await asyncio.open_unix_connection(
            self._socket_path
        )
        self._read_task = asyncio.create_task(self._read_loop())
        log.info("Connected to bridge at %s", self._socket_path)

    async def disconnect(self) -> None:
        """Disconnect from the bridge."""
        if self._read_task:
            self._read_task.cancel()
            try:
                await self._read_task
            except asyncio.CancelledError:
                pass
            self._read_task = None
        if self._writer:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except Exception:
                pass
            self._writer = None
        self._reader = None

    # ── Sending ───────────────────────────────────────────────────

    async def send_input(self, text: str) -> None:
        """Send text as a line of input to Claude Code (appends newline)."""
        await self._send({"type": "input", "text": text})

    async def send_key(self, data: str) -> None:
        """Send raw key data (e.g. 'y' for a permission prompt)."""
        await self._send({"type": "key", "data": data})

    async def ping(self) -> bool:
        """Send a ping. Returns True if sent successfully."""
        try:
            await self._send({"type": "ping"})
            return True
        except Exception:
            return False

    async def _send(self, payload: dict) -> None:
        if not self._writer or self._writer.is_closing():
            raise ConnectionError("Not connected to bridge")
        data = (json.dumps(payload) + "\n").encode()
        self._writer.write(data)
        await self._writer.drain()

    # ── Receiving ─────────────────────────────────────────────────

    async def _read_loop(self) -> None:
        if not self._reader:
            return
        try:
            while True:
                line = await self._reader.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode().strip())
                    self._dispatch(msg)
                except json.JSONDecodeError:
                    pass
        except (asyncio.CancelledError, ConnectionError):
            pass

    def _dispatch(self, msg: dict) -> None:
        msg_type = msg.get("type")
        if msg_type == "output" and self._on_output:
            self._on_output(msg.get("data", ""))
        elif msg_type == "exit" and self._on_exit:
            self._on_exit(msg.get("code", 1))
        # pong is silently consumed

    # ── Utilities ─────────────────────────────────────────────────

    @staticmethod
    def strip_ansi(text: str) -> str:
        """Remove ANSI escape codes from terminal output."""
        return _ANSI_RE.sub("", text)
