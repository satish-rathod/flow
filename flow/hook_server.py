"""Unix domain socket server for Claude Code hook events."""

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger(__name__)


@dataclass
class HookEvent:
    """Structured event from a Claude Code hook."""

    event: str  # "pre_tool_use" or "post_tool_use"
    tool: str  # "Edit", "Bash", "Read", etc.
    file: Optional[str] = None
    input: dict = field(default_factory=dict)
    response: Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict) -> "HookEvent":
        return cls(
            event=data.get("event", ""),
            tool=data.get("tool", ""),
            file=data.get("file"),
            input=data.get("input", {}),
            response=data.get("response"),
        )


def default_socket_path() -> str:
    """Return the default socket path for the current user."""
    return f"/tmp/flow-{os.getuid()}.sock"


class HookServer:
    """Listens for hook events on a Unix domain socket."""

    def __init__(
        self,
        socket_path: str | None = None,
        on_event: Callable[[HookEvent], None] | None = None,
    ) -> None:
        self._socket_path = socket_path or default_socket_path()
        self._on_event = on_event
        self._server: asyncio.Server | None = None

    async def start(self) -> None:
        """Start listening on the Unix domain socket."""
        path = Path(self._socket_path)
        if path.exists():
            path.unlink()

        self._server = await asyncio.start_unix_server(
            self._handle_client, path=self._socket_path
        )
        log.info("Hook server listening on %s", self._socket_path)

    async def stop(self) -> None:
        """Stop the server and clean up the socket file."""
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

        path = Path(self._socket_path)
        if path.exists():
            path.unlink()
        log.info("Hook server stopped")

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Handle a single hook connection."""
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=5.0)
            if not line:
                return

            try:
                data = json.loads(line.decode().strip())
                event = HookEvent.from_dict(data)

                if self._on_event:
                    self._on_event(event)

                response = json.dumps({"ack": True}) + "\n"
            except (json.JSONDecodeError, KeyError) as e:
                log.warning("Malformed hook event: %s", e)
                response = json.dumps({"error": str(e)}) + "\n"

            writer.write(response.encode())
            await writer.drain()
        except asyncio.TimeoutError:
            log.warning("Hook client timed out")
        except Exception as e:
            log.warning("Hook client error: %s", e)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
