"""Tests for flow.bridge_client — BridgeClient unit and integration tests."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from unittest.mock import MagicMock

import pytest

from flow.bridge_client import BridgeClient


# ── strip_ansi ─────────────────────────────────────────────────────


def test_strip_ansi_csi_color():
    """Strips CSI color sequences like \\e[31m."""
    assert BridgeClient.strip_ansi("\x1b[31mhello\x1b[0m") == "hello"


def test_strip_ansi_csi_cursor():
    """Strips CSI cursor movement like \\e[2J."""
    assert BridgeClient.strip_ansi("\x1b[2Jclear screen") == "clear screen"


def test_strip_ansi_osc():
    """Strips OSC sequences (e.g. window title setting)."""
    assert BridgeClient.strip_ansi("\x1b]0;my title\x07text") == "text"


def test_strip_ansi_charset():
    """Strips charset selection sequences."""
    assert BridgeClient.strip_ansi("\x1b(0line\x1b(B") == "line"


def test_strip_ansi_carriage_return():
    """Strips carriage returns."""
    assert BridgeClient.strip_ansi("hello\rworld") == "helloworld"


def test_strip_ansi_mode_set():
    """Strips mode set/reset sequences."""
    assert BridgeClient.strip_ansi("\x1b=text\x1b>more") == "textmore"


def test_strip_ansi_complex():
    """Strips a mix of ANSI sequences."""
    raw = "\x1b[1;32m$ \x1b[0mls\r\n\x1b]0;title\x07output"
    result = BridgeClient.strip_ansi(raw)
    assert "$ " in result
    assert "ls" in result
    assert "output" in result
    assert "\x1b" not in result


def test_strip_ansi_plain_text():
    """Plain text passes through unchanged."""
    assert BridgeClient.strip_ansi("hello world") == "hello world"


# ── __init__ ───────────────────────────────────────────────────────


def test_init_stores_callbacks():
    on_output = MagicMock()
    on_exit = MagicMock()
    client = BridgeClient("/tmp/test.sock", on_output=on_output, on_exit=on_exit)
    assert client._socket_path == "/tmp/test.sock"
    assert client._on_output is on_output
    assert client._on_exit is on_exit


def test_init_defaults():
    client = BridgeClient("/tmp/test.sock")
    assert client._on_output is None
    assert client._on_exit is None
    assert client._reader is None
    assert client._writer is None
    assert client._read_task is None


# ── connected property ─────────────────────────────────────────────


def test_connected_false_when_not_connected():
    client = BridgeClient("/tmp/test.sock")
    assert client.connected is False


def test_connected_false_when_writer_closing():
    client = BridgeClient("/tmp/test.sock")
    mock_writer = MagicMock()
    mock_writer.is_closing.return_value = True
    client._writer = mock_writer
    assert client.connected is False


def test_connected_true_when_writer_active():
    client = BridgeClient("/tmp/test.sock")
    mock_writer = MagicMock()
    mock_writer.is_closing.return_value = False
    client._writer = mock_writer
    assert client.connected is True


# ── _dispatch ──────────────────────────────────────────────────────


def test_dispatch_output():
    """'output' messages are routed to on_output callback."""
    on_output = MagicMock()
    client = BridgeClient("/tmp/test.sock", on_output=on_output)
    client._dispatch({"type": "output", "data": "hello world"})
    on_output.assert_called_once_with("hello world")


def test_dispatch_output_empty_data():
    """'output' with missing data passes empty string."""
    on_output = MagicMock()
    client = BridgeClient("/tmp/test.sock", on_output=on_output)
    client._dispatch({"type": "output"})
    on_output.assert_called_once_with("")


def test_dispatch_exit():
    """'exit' messages are routed to on_exit callback."""
    on_exit = MagicMock()
    client = BridgeClient("/tmp/test.sock", on_exit=on_exit)
    client._dispatch({"type": "exit", "code": 0})
    on_exit.assert_called_once_with(0)


def test_dispatch_exit_default_code():
    """'exit' with missing code defaults to 1."""
    on_exit = MagicMock()
    client = BridgeClient("/tmp/test.sock", on_exit=on_exit)
    client._dispatch({"type": "exit"})
    on_exit.assert_called_once_with(1)


def test_dispatch_pong_silently_consumed():
    """'pong' messages are silently consumed, no callbacks invoked."""
    on_output = MagicMock()
    on_exit = MagicMock()
    client = BridgeClient("/tmp/test.sock", on_output=on_output, on_exit=on_exit)
    client._dispatch({"type": "pong"})
    on_output.assert_not_called()
    on_exit.assert_not_called()


def test_dispatch_output_no_callback():
    """'output' without a callback does not raise."""
    client = BridgeClient("/tmp/test.sock")
    # Should not raise
    client._dispatch({"type": "output", "data": "hello"})


def test_dispatch_exit_no_callback():
    """'exit' without a callback does not raise."""
    client = BridgeClient("/tmp/test.sock")
    # Should not raise
    client._dispatch({"type": "exit", "code": 0})


# ── Integration: real Unix socket ──────────────────────────────────


@pytest.mark.asyncio
async def test_integration_send_and_receive():
    """BridgeClient connects to a real Unix socket, sends input, server receives it."""
    # Use a short path to stay within macOS 104-char AF_UNIX limit
    sock_path = tempfile.mktemp(prefix="/tmp/fb-", suffix=".sock")

    received: list[dict] = []

    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        while True:
            line = await reader.readline()
            if not line:
                break
            try:
                msg = json.loads(line.decode().strip())
                received.append(msg)
                # If it's a ping, respond with pong
                if msg.get("type") == "ping":
                    resp = json.dumps({"type": "pong"}) + "\n"
                    writer.write(resp.encode())
                    await writer.drain()
            except json.JSONDecodeError:
                pass
        writer.close()

    server = await asyncio.start_unix_server(handle_client, path=sock_path)

    try:
        output_data: list[str] = []
        client = BridgeClient(
            sock_path,
            on_output=lambda d: output_data.append(d),
        )
        await client.connect()
        assert client.connected

        # Send input
        await client.send_input("list files")
        # Small delay to let the server process
        await asyncio.sleep(0.05)
        assert len(received) == 1
        assert received[0] == {"type": "input", "text": "list files"}

        # Send key
        await client.send_key("y")
        await asyncio.sleep(0.05)
        assert len(received) == 2
        assert received[1] == {"type": "key", "data": "y"}

        # Send ping
        result = await client.ping()
        assert result is True
        await asyncio.sleep(0.05)
        assert len(received) == 3
        assert received[2] == {"type": "ping"}

        await client.disconnect()
        assert not client.connected
    finally:
        server.close()
        await server.wait_closed()
        if os.path.exists(sock_path):
            os.unlink(sock_path)


@pytest.mark.asyncio
async def test_integration_server_sends_output():
    """Server sends output messages and BridgeClient dispatches them."""
    sock_path = tempfile.mktemp(prefix="/tmp/fb-", suffix=".sock")

    server_writers: list[asyncio.StreamWriter] = []

    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        server_writers.append(writer)
        # Keep connection alive until cancelled
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
        except asyncio.CancelledError:
            pass
        writer.close()

    server = await asyncio.start_unix_server(handle_client, path=sock_path)

    try:
        output_data: list[str] = []
        client = BridgeClient(
            sock_path,
            on_output=lambda d: output_data.append(d),
        )
        await client.connect()
        await asyncio.sleep(0.05)  # Let server accept

        # Server sends output to client
        assert len(server_writers) == 1
        msg = json.dumps({"type": "output", "data": "hello from bridge"}) + "\n"
        server_writers[0].write(msg.encode())
        await server_writers[0].drain()

        await asyncio.sleep(0.05)
        assert output_data == ["hello from bridge"]

        await client.disconnect()
    finally:
        server.close()
        await server.wait_closed()
        if os.path.exists(sock_path):
            os.unlink(sock_path)
