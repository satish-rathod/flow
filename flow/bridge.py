"""Flow Bridge — wraps Claude Code in a PTY with a Unix socket control interface.

Terminal A runs this bridge, showing Claude Code's full terminal. Flow (Terminal B)
connects via the Unix socket to inject voice-transcribed text and receive output.

Protocol (JSON lines over Unix socket):
  Flow → Bridge:
    {"type": "input", "text": "..."}   — inject text + newline into Claude stdin
    {"type": "key", "data": "..."}     — inject raw bytes (e.g. "y" for permissions)
    {"type": "ping"}                   — heartbeat
  Bridge → Flow:
    {"type": "output", "data": "..."}  — raw PTY output (includes ANSI)
    {"type": "pong"}                   — heartbeat response
    {"type": "exit", "code": N}        — Claude process exited
"""

from __future__ import annotations

import asyncio
import atexit
import json
import os
import pty
import shutil
import signal
import struct
import sys
import termios
import tty
from pathlib import Path
from typing import IO


def default_bridge_socket() -> str:
    """Return default bridge socket path for this process."""
    return f"/tmp/flow-bridge-{os.getuid()}-{os.getpid()}.sock"


DISCOVERY_DIR = Path("/tmp/flow-bridges")


class FlowBridge:
    """PTY bridge for Claude Code with Unix socket control interface.

    Spawns ``claude`` in a pseudoterminal, proxies local keyboard I/O,
    and exposes a Unix socket so Flow can inject voice input and read
    terminal output.
    """

    def __init__(
        self,
        socket_path: str | None = None,
        claude_args: list[str] | None = None,
    ) -> None:
        self._socket_path = socket_path or default_bridge_socket()
        self._claude_args = claude_args or []
        self._master_fd: int | None = None
        self._child_pid: int | None = None
        self._server: asyncio.Server | None = None
        self._clients: list[asyncio.StreamWriter] = []
        self._old_settings: list | None = None
        self._running = False

    # ── Public ────────────────────────────────────────────────────

    async def run(self) -> int:
        """Start the bridge and block until Claude exits.  Returns exit code."""
        if not shutil.which("claude"):
            print("Error: 'claude' command not found in PATH", file=sys.stderr)
            return 1

        # Save terminal state and register atexit restore
        if sys.stdin.isatty():
            self._old_settings = termios.tcgetattr(sys.stdin)
            atexit.register(self._restore_terminal)

        try:
            return await self._run_inner()
        finally:
            self._running = False
            await self._cleanup()

    # ── Internals ─────────────────────────────────────────────────

    async def _run_inner(self) -> int:
        rows, cols = self._get_winsize()

        # Fork a PTY — child becomes Claude
        self._child_pid, self._master_fd = pty.fork()
        if self._child_pid == 0:
            # Child process
            os.environ.setdefault("TERM", "xterm-256color")
            cmd = ["claude"] + self._claude_args
            os.execvp("claude", cmd)
            # unreachable

        # Parent: set PTY window size
        self._set_pty_winsize(rows, cols)

        # Raw mode for keyboard passthrough
        if sys.stdin.isatty():
            tty.setraw(sys.stdin)

        # Socket server
        sock_path = Path(self._socket_path)
        if sock_path.exists():
            sock_path.unlink()
        self._server = await asyncio.start_unix_server(
            self._handle_client, path=self._socket_path
        )

        # Signal handling
        loop = asyncio.get_event_loop()
        if sys.stdout.isatty():
            loop.add_signal_handler(signal.SIGWINCH, self._on_sigwinch)

        self._running = True
        self._write_discovery_info()

        # I/O loops via add_reader
        exit_future: asyncio.Future[int] = loop.create_future()
        loop.add_reader(self._master_fd, self._on_pty_readable, exit_future)
        if sys.stdin.isatty():
            loop.add_reader(sys.stdin.fileno(), self._on_stdin_readable)

        try:
            await exit_future
        except asyncio.CancelledError:
            pass

        # Reap child
        try:
            _, status = os.waitpid(self._child_pid, 0)
            code = os.WEXITSTATUS(status) if os.WIFEXITED(status) else 1
        except ChildProcessError:
            code = 0

        # Notify clients
        await self._broadcast({"type": "exit", "code": code})
        return code

    # ── PTY I/O ───────────────────────────────────────────────────

    def _on_pty_readable(self, exit_future: asyncio.Future[int]) -> None:
        try:
            data = os.read(self._master_fd, 16384)
        except OSError:
            data = b""
        if not data:
            asyncio.get_event_loop().remove_reader(self._master_fd)
            if not exit_future.done():
                exit_future.set_result(0)
            return
        # Local terminal
        try:
            os.write(sys.stdout.fileno(), data)
        except OSError:
            pass
        # Broadcast to Flow clients
        self._broadcast_sync({"type": "output", "data": data.decode("utf-8", errors="replace")})

    def _on_stdin_readable(self) -> None:
        try:
            data = os.read(sys.stdin.fileno(), 4096)
        except OSError:
            return
        if data and self._master_fd is not None:
            try:
                os.write(self._master_fd, data)
            except OSError:
                pass

    # ── Socket server ─────────────────────────────────────────────

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self._clients.append(writer)
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode().strip())
                    await self._process_client_msg(msg, writer)
                except json.JSONDecodeError:
                    pass
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            if writer in self._clients:
                self._clients.remove(writer)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _process_client_msg(
        self, msg: dict, writer: asyncio.StreamWriter
    ) -> None:
        msg_type = msg.get("type")
        if msg_type == "input" and self._master_fd is not None:
            text = msg.get("text", "")
            # Use \r (carriage return) — Claude Code's Textual TUI expects
            # CR for Enter, not LF, since the PTY is in application mode.
            os.write(self._master_fd, (text + "\r").encode())
        elif msg_type == "key" and self._master_fd is not None:
            raw = msg.get("data", "")
            os.write(self._master_fd, raw.encode())
        elif msg_type == "ping":
            resp = json.dumps({"type": "pong"}) + "\n"
            writer.write(resp.encode())
            await writer.drain()

    # ── Broadcasting ──────────────────────────────────────────────

    def _broadcast_sync(self, payload: dict) -> None:
        """Non-async broadcast (called from add_reader callback)."""
        if not self._clients:
            return
        data = (json.dumps(payload) + "\n").encode()
        dead: list[asyncio.StreamWriter] = []
        for w in self._clients:
            try:
                w.write(data)
                # drain will happen naturally; don't block here
            except Exception:
                dead.append(w)
        for w in dead:
            self._clients.remove(w)

    async def _broadcast(self, payload: dict) -> None:
        data = (json.dumps(payload) + "\n").encode()
        dead: list[asyncio.StreamWriter] = []
        for w in self._clients:
            try:
                w.write(data)
                await w.drain()
            except Exception:
                dead.append(w)
        for w in dead:
            self._clients.remove(w)

    # ── Window size ───────────────────────────────────────────────

    def _get_winsize(self) -> tuple[int, int]:
        if sys.stdout.isatty():
            try:
                ws = struct.pack("HHHH", 0, 0, 0, 0)
                ws = _ioctl_gwinsz(sys.stdout.fileno(), ws)
                rows, cols = struct.unpack("HHHH", ws)[:2]
                if rows and cols:
                    return rows, cols
            except OSError:
                pass
        return 24, 80

    def _set_pty_winsize(self, rows: int, cols: int) -> None:
        if self._master_fd is not None:
            ws = struct.pack("HHHH", rows, cols, 0, 0)
            try:
                import fcntl
                fcntl.ioctl(self._master_fd, termios.TIOCSWINSZ, ws)
            except OSError:
                pass

    def _on_sigwinch(self) -> None:
        rows, cols = self._get_winsize()
        self._set_pty_winsize(rows, cols)
        if self._child_pid:
            try:
                os.kill(self._child_pid, signal.SIGWINCH)
            except ProcessLookupError:
                pass

    # ── Discovery ─────────────────────────────────────────────────

    def _write_discovery_info(self) -> None:
        DISCOVERY_DIR.mkdir(exist_ok=True)
        info = {
            "pid": os.getpid(),
            "socket": self._socket_path,
            "claude_pid": self._child_pid,
            "cwd": os.getcwd(),
        }
        path = DISCOVERY_DIR / f"{os.getpid()}.json"
        path.write_text(json.dumps(info))

    def _remove_discovery_info(self) -> None:
        path = DISCOVERY_DIR / f"{os.getpid()}.json"
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass

    # ── Cleanup ───────────────────────────────────────────────────

    def _restore_terminal(self) -> None:
        if self._old_settings and sys.stdin.isatty():
            try:
                termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self._old_settings)
            except Exception:
                pass

    async def _cleanup(self) -> None:
        self._restore_terminal()
        if self._server:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass
        sock = Path(self._socket_path)
        if sock.exists():
            try:
                sock.unlink()
            except OSError:
                pass
        self._remove_discovery_info()
        if sys.stdin.isatty():
            try:
                asyncio.get_event_loop().remove_reader(sys.stdin.fileno())
            except Exception:
                pass


def _ioctl_gwinsz(fd: int, ws: bytes) -> bytes:
    import fcntl
    return fcntl.ioctl(fd, termios.TIOCGWINSZ, ws)


# ── CLI entry point ───────────────────────────────────────────────


def main() -> None:
    """Entry point for ``flow bridge`` subcommand."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Flow Bridge — wraps Claude Code with a voice control socket"
    )
    parser.add_argument("--socket", help="Custom Unix socket path")
    args, claude_args = parser.parse_known_args()

    bridge = FlowBridge(socket_path=args.socket, claude_args=claude_args)
    try:
        code = asyncio.run(bridge.run())
    except KeyboardInterrupt:
        code = 0
    sys.exit(code)
