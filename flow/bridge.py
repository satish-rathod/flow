"""WebSocket bridge — pty wrapper + WebSocket server for Claude CLI.

Wraps a Claude Code CLI process in a pseudo-terminal and runs a local
WebSocket server so that Flow clients can observe output and inject input
that appears in the original terminal.

The bridge acts as a transparent terminal proxy:
  - Forwards Claude's pty output → real stdout (user sees Claude TUI)
  - Forwards real stdin → Claude's pty stdin (user can type normally)
  - Broadcasts pty output → WebSocket clients (Flow observes)
  - Receives WebSocket input → Claude's pty stdin (Flow injects voice)

Usage::

    flow-bridge claude                    # wrap Claude with bridge
    flow-bridge --port 9713 claude        # custom WebSocket port
    flow-bridge claude --resume abc123    # wrap with resume
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import pty
import select
import signal
import subprocess
import sys
import termios
import tty
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import websockets
from websockets.asyncio.server import Server, ServerConnection

logger = logging.getLogger(__name__)

DEFAULT_PORT = 9712
OUTPUT_BUFFER_LINES = 200


def _split_key_sequence(keys: str) -> list[str]:
    """Split a keystroke string into individual key events.

    Escape sequences (ESC [ ...) are kept as single units.
    Plain characters are split individually.
    """
    parts: list[str] = []
    i = 0
    while i < len(keys):
        if keys[i] == "\x1b" and i + 1 < len(keys) and keys[i + 1] == "[":
            # CSI escape sequence: ESC [ (params) final_byte
            j = i + 2
            while j < len(keys) and keys[j] not in "ABCDEFGHJKSTfmnsulh~":
                j += 1
            if j < len(keys):
                j += 1  # include the final byte
            parts.append(keys[i:j])
            i = j
        else:
            parts.append(keys[i])
            i += 1
    return parts


@dataclass
class BridgeMessage:
    """A message in the bridge WebSocket protocol."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps({"type": self.type, **self.data})

    @classmethod
    def from_json(cls, raw: str) -> BridgeMessage:
        parsed = json.loads(raw)
        msg_type = parsed.pop("type", "unknown")
        return cls(type=msg_type, data=parsed)


class FlowBridge:
    """Pty wrapper + WebSocket server for Claude CLI.

    Spawns the given command in a pty, starts a WebSocket server, and
    bridges I/O between the pty, the real terminal, and WebSocket clients.

    Args:
        command: The command to wrap (e.g. ["claude"]).
        port: WebSocket server port (default 9712).
        host: WebSocket server host (default "localhost").
        auto_continue: If True, auto-restart Claude with --continue on exit.
    """

    def __init__(
        self,
        command: list[str],
        port: int = DEFAULT_PORT,
        host: str = "localhost",
        auto_continue: bool = False,
    ) -> None:
        self._command = command
        self._port = port
        self._host = host
        self._auto_continue = auto_continue

        # Pty state
        self._master_fd: int | None = None
        self._process: subprocess.Popen | None = None

        # WebSocket state
        self._ws_server: Server | None = None
        self._clients: set[ServerConnection] = set()

        # Output buffer for late-joining clients
        self._output_buffer: deque[str] = deque(maxlen=OUTPUT_BUFFER_LINES)

        # Control
        self._running = False
        self._session_id: str | None = None

        # Original terminal settings (restored on exit)
        self._old_termios: list | None = None

    @property
    def port(self) -> int:
        return self._port

    @property
    def is_running(self) -> bool:
        return self._running

    async def start(self) -> None:
        """Start the bridge: spawn pty process and WebSocket server."""
        self._running = True

        # Start the pty process
        self._spawn_process(self._command)

        # Start WebSocket server
        self._ws_server = await websockets.serve(
            self._handle_ws_client,
            self._host,
            self._port,
        )
        logger.info("WebSocket server listening on ws://%s:%d", self._host, self._port)

        # Broadcast session started
        await self._broadcast(BridgeMessage(
            type="session",
            data={"event": "started", "command": " ".join(self._command)},
        ))

        # Put real terminal in raw mode so keystrokes pass through immediately
        self._setup_raw_terminal()

        # Forward SIGWINCH (terminal resize) to child
        self._setup_sigwinch()

        # Start pty reader + stdin forwarder
        try:
            await asyncio.gather(
                self._pty_reader(),
                self._stdin_reader(),
            )
        finally:
            self._restore_terminal()
            await self.stop()

    def _spawn_process(self, command: list[str]) -> None:
        """Spawn a subprocess with a pty."""
        master_fd, slave_fd = pty.openpty()

        # Set terminal size on the slave to match real terminal
        try:
            import struct
            import fcntl
            try:
                size = os.get_terminal_size()
                rows, cols = size.lines, size.columns
            except OSError:
                rows, cols = 24, 80
            winsize = struct.pack("HHHH", rows, cols, 0, 0)
            fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, winsize)
        except (ImportError, OSError):
            pass

        env = os.environ.copy()
        env["TERM"] = env.get("TERM", "xterm-256color")

        self._process = subprocess.Popen(
            command,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            preexec_fn=os.setsid,
            env=env,
        )
        os.close(slave_fd)
        self._master_fd = master_fd
        logger.info("Spawned process PID %d: %s", self._process.pid, " ".join(command))

    def _setup_raw_terminal(self) -> None:
        """Put the real terminal in raw mode for transparent I/O."""
        try:
            stdin_fd = sys.stdin.fileno()
            self._old_termios = termios.tcgetattr(stdin_fd)
            tty.setraw(stdin_fd)
        except (termios.error, OSError, ValueError):
            self._old_termios = None

    def _restore_terminal(self) -> None:
        """Restore original terminal settings."""
        if self._old_termios is not None:
            try:
                termios.tcsetattr(
                    sys.stdin.fileno(),
                    termios.TCSADRAIN,
                    self._old_termios,
                )
            except (termios.error, OSError, ValueError):
                pass
            self._old_termios = None

    def _setup_sigwinch(self) -> None:
        """Forward terminal resize events to the child process."""
        def _on_resize(signum, frame):
            if self._master_fd is None or self._process is None:
                return
            try:
                import struct
                import fcntl
                size = os.get_terminal_size()
                winsize = struct.pack("HHHH", size.lines, size.columns, 0, 0)
                fcntl.ioctl(self._master_fd, termios.TIOCSWINSZ, winsize)
                # Notify child of resize
                os.killpg(os.getpgid(self._process.pid), signal.SIGWINCH)
            except (OSError, ProcessLookupError):
                pass

        try:
            signal.signal(signal.SIGWINCH, _on_resize)
        except (OSError, ValueError):
            pass

    async def _pty_reader(self) -> None:
        """Read from pty master fd, forward to real stdout + WebSocket clients."""
        loop = asyncio.get_event_loop()

        while self._running:
            try:
                data = await loop.run_in_executor(
                    None, self._read_pty_chunk,
                )
            except OSError:
                break

            # None = EOF or error, b"" = timeout (no data yet)
            if data is None:
                break
            if not data:
                continue

            # Forward to real stdout so user sees Claude's TUI
            try:
                os.write(sys.stdout.fileno(), data)
            except OSError:
                pass

            # Store in output buffer for late-joining WebSocket clients
            text = data.decode("utf-8", errors="replace")
            for line in text.splitlines(keepends=True):
                self._output_buffer.append(line)

            # Broadcast to WebSocket clients
            await self._broadcast(BridgeMessage(
                type="output",
                data={"data": text},
            ))

        # Process exited
        exit_code = self._process.returncode if self._process else -1
        if self._process and exit_code is None:
            self._process.wait()
            exit_code = self._process.returncode

        logger.info("Process exited with code %d", exit_code)

        await self._broadcast(BridgeMessage(
            type="session",
            data={"event": "ended", "exit_code": exit_code},
        ))

        # Auto-continue if enabled
        if self._auto_continue and self._running:
            await self._restart_with_continue()

    async def _stdin_reader(self) -> None:
        """Read from real stdin and forward to pty master (user keyboard → Claude)."""
        loop = asyncio.get_event_loop()
        stdin_fd = sys.stdin.fileno()

        while self._running and self._master_fd is not None:
            try:
                data = await loop.run_in_executor(
                    None, self._read_stdin_chunk, stdin_fd,
                )
            except OSError:
                break

            # None = EOF or error, b"" = timeout (no data yet)
            if data is None:
                break
            if not data:
                continue

            # Forward to pty master (Claude's stdin)
            if self._master_fd is not None:
                try:
                    os.write(self._master_fd, data)
                except OSError:
                    break

    def _read_stdin_chunk(self, stdin_fd: int) -> bytes | None:
        """Read a chunk from real stdin (blocking, run in executor).

        Returns bytes on success, b"" on timeout, None on EOF/error.
        """
        try:
            ready, _, _ = select.select([stdin_fd], [], [], 0.5)
            if ready:
                data = os.read(stdin_fd, 4096)
                return data if data else None  # Empty read = EOF
            return b""  # Timeout — no data yet
        except OSError:
            return None

    def _read_pty_chunk(self) -> bytes | None:
        """Read a chunk from the pty master fd (blocking, run in executor).

        Returns bytes on success, b"" on timeout, None on EOF/error.
        """
        if self._master_fd is None:
            return None
        try:
            ready, _, _ = select.select([self._master_fd], [], [], 0.5)
            if ready:
                data = os.read(self._master_fd, 4096)
                return data if data else None  # Empty read = EOF
            return b""  # Timeout — no data yet
        except OSError:
            return None

    async def _write_to_pty(self, text: str) -> None:
        """Write text to the pty master, simulating keyboard input.

        Claude Code's ink-based TUI processes stdin data events in
        bulk.  When the text body and the Enter keypress (\\r) arrive
        in the same ``os.write()`` call, ink may treat \\r as part of
        the text rather than a submit action.

        To work around this we:
        1. Write the text body (everything before the trailing \\r/\\n).
        2. Wait a short delay so ink processes the text.
        3. Write \\r separately so ink sees it as a distinct keypress.
        """
        if self._master_fd is None:
            return

        # Split trailing Enter (\\r or \\n) from body
        enter = b""
        if text.endswith("\r") or text.endswith("\n"):
            enter = text[-1:].encode("utf-8")
            body = text[:-1]
        else:
            body = text

        try:
            if body:
                body_bytes = body.encode("utf-8")
                logger.info(
                    "Writing %d body bytes to pty: %s",
                    len(body_bytes), body_bytes.hex()[:40],
                )
                os.write(self._master_fd, body_bytes)

            if enter:
                # Small delay so the TUI processes the text first
                await asyncio.sleep(0.05)
                os.write(self._master_fd, enter)
                logger.info("Wrote Enter (0x%s) to pty fd=%d", enter.hex(), self._master_fd)
        except OSError as e:
            logger.warning("Failed to write to pty: %s", e)

    async def _restart_with_continue(self) -> None:
        """Restart Claude with --continue flag for session succession."""
        if self._master_fd is not None:
            try:
                os.close(self._master_fd)
            except OSError:
                pass
            self._master_fd = None

        continue_cmd = list(self._command)
        if "--continue" not in continue_cmd:
            continue_cmd.append("--continue")

        logger.info("Auto-continuing with: %s", " ".join(continue_cmd))

        await self._broadcast(BridgeMessage(
            type="session",
            data={"event": "successor", "command": " ".join(continue_cmd)},
        ))

        self._output_buffer.clear()
        self._spawn_process(continue_cmd)

        # Resume reading (stdin reader is still running)
        await self._pty_reader()

    async def _handle_ws_client(self, websocket: ServerConnection) -> None:
        """Handle a new WebSocket client connection."""
        self._clients.add(websocket)
        remote = websocket.remote_address
        logger.info("Client connected: %s", remote)

        try:
            # Send buffered output to catch up the new client
            if self._output_buffer:
                buffered = "".join(self._output_buffer)
                await websocket.send(BridgeMessage(
                    type="output",
                    data={"data": buffered, "buffered": True},
                ).to_json())

            # Listen for client messages
            async for raw_msg in websocket:
                await self._handle_client_message(raw_msg)

        except websockets.exceptions.ConnectionClosed:
            logger.info("Client disconnected: %s", remote)
        finally:
            self._clients.discard(websocket)

    async def _handle_client_message(self, raw: str | bytes) -> None:
        """Handle an incoming message from a WebSocket client."""
        try:
            msg = BridgeMessage.from_json(raw if isinstance(raw, str) else raw.decode())
        except (json.JSONDecodeError, UnicodeDecodeError):
            logger.warning("Invalid message from client: %r", raw[:100])
            return

        if msg.type == "input":
            # Write text to pty stdin (appears in Terminal A as if typed)
            text = msg.data.get("text", "")
            logger.info("Input from WS client: %r (len=%d)", text[:60], len(text))
            if text and self._master_fd is not None:
                await self._write_to_pty(text)

        elif msg.type == "keys":
            # Raw keystrokes — split into individual events with delays
            # so ink TUI processes each before the next arrives
            keys = msg.data.get("text", "")
            logger.info("Keys from WS client: %r (len=%d)", keys[:60], len(keys))
            if keys and self._master_fd is not None:
                parts = _split_key_sequence(keys)
                try:
                    for i, part in enumerate(parts):
                        os.write(self._master_fd, part.encode("utf-8"))
                        if i < len(parts) - 1:
                            await asyncio.sleep(0.1)
                except OSError as e:
                    logger.warning("Failed to write keys to pty: %s", e)

        elif msg.type == "control":
            action = msg.data.get("action", "")
            if action == "interrupt":
                if self._process and self._process.poll() is None:
                    try:
                        os.killpg(os.getpgid(self._process.pid), signal.SIGINT)
                    except (OSError, ProcessLookupError):
                        logger.warning("Failed to send SIGINT")

    async def _broadcast(self, msg: BridgeMessage) -> None:
        """Send a message to all connected WebSocket clients."""
        if not self._clients:
            return
        payload = msg.to_json()
        dead = set()
        for ws in self._clients:
            try:
                await ws.send(payload)
            except websockets.exceptions.ConnectionClosed:
                dead.add(ws)
        self._clients -= dead

    async def stop(self) -> None:
        """Stop the bridge: kill process and close WebSocket server."""
        self._running = False

        # Restore terminal first
        self._restore_terminal()

        # Close pty
        if self._master_fd is not None:
            try:
                os.close(self._master_fd)
            except OSError:
                pass
            self._master_fd = None

        # Kill process
        if self._process and self._process.poll() is None:
            try:
                os.killpg(os.getpgid(self._process.pid), signal.SIGTERM)
                self._process.wait(timeout=5)
            except (OSError, ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    self._process.kill()
                except OSError:
                    pass

        # Close WebSocket server
        if self._ws_server:
            self._ws_server.close()
            await self._ws_server.wait_closed()
            self._ws_server = None

        # Close all client connections
        for ws in list(self._clients):
            try:
                await ws.close()
            except Exception:
                pass
        self._clients.clear()


def main() -> None:
    """CLI entry point for flow-bridge."""
    parser = argparse.ArgumentParser(
        description="Flow Bridge: Wrap Claude CLI with WebSocket server",
        usage="flow-bridge [--port PORT] [--auto-continue] command [args...]",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"WebSocket server port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--host",
        type=str,
        default="localhost",
        help="WebSocket server host (default: localhost)",
    )
    parser.add_argument(
        "--auto-continue",
        action="store_true",
        help="Auto-restart Claude with --continue when it exits",
    )
    parser.add_argument(
        "command",
        nargs=argparse.REMAINDER,
        help="Command to wrap (e.g. claude, claude --resume xyz)",
    )

    args = parser.parse_args()

    if not args.command:
        parser.error("No command specified. Usage: flow-bridge claude [claude-args...]")

    # Filter out leading '--' if present
    command = args.command
    if command and command[0] == "--":
        command = command[1:]

    if not command:
        parser.error("No command specified after '--'")

    # Log to file instead of stderr (stderr goes to the terminal in raw mode)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        filename=os.path.expanduser("~/.flow-bridge.log"),
    )

    bridge = FlowBridge(
        command=command,
        port=args.port,
        host=args.host,
        auto_continue=args.auto_continue,
    )

    async def run():
        loop = asyncio.get_event_loop()

        def _signal_handler():
            asyncio.ensure_future(bridge.stop())

        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _signal_handler)

        await bridge.start()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
