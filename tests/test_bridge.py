"""Tests for flow.bridge — FlowBridge helper methods and protocol handling."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from flow.bridge import FlowBridge, default_bridge_socket


# ── default_bridge_socket ──────────────────────────────────────────


def test_default_bridge_socket_format():
    """Socket path follows /tmp/flow-bridge-{uid}-{pid}.sock pattern."""
    result = default_bridge_socket()
    assert result == f"/tmp/flow-bridge-{os.getuid()}-{os.getpid()}.sock"


def test_default_bridge_socket_is_string():
    assert isinstance(default_bridge_socket(), str)


# ── FlowBridge.__init__ ───────────────────────────────────────────


def test_init_defaults():
    bridge = FlowBridge()
    assert bridge._socket_path == default_bridge_socket()
    assert bridge._claude_args == []
    assert bridge._master_fd is None
    assert bridge._child_pid is None
    assert bridge._server is None
    assert bridge._clients == []
    assert bridge._old_settings is None
    assert bridge._running is False


def test_init_custom_socket():
    bridge = FlowBridge(socket_path="/tmp/custom.sock")
    assert bridge._socket_path == "/tmp/custom.sock"


def test_init_custom_claude_args():
    bridge = FlowBridge(claude_args=["--model", "opus"])
    assert bridge._claude_args == ["--model", "opus"]


# ── _write_discovery_info / _remove_discovery_info ─────────────────


def test_write_discovery_info(tmp_path, monkeypatch):
    """_write_discovery_info creates a JSON file in the discovery dir."""
    monkeypatch.setattr("flow.bridge.DISCOVERY_DIR", tmp_path)

    bridge = FlowBridge(socket_path="/tmp/test.sock")
    bridge._child_pid = 9999
    bridge._write_discovery_info()

    info_file = tmp_path / f"{os.getpid()}.json"
    assert info_file.exists()

    info = json.loads(info_file.read_text())
    assert info["pid"] == os.getpid()
    assert info["socket"] == "/tmp/test.sock"
    assert info["claude_pid"] == 9999
    assert info["cwd"] == os.getcwd()


def test_remove_discovery_info(tmp_path, monkeypatch):
    """_remove_discovery_info cleans up the discovery file."""
    monkeypatch.setattr("flow.bridge.DISCOVERY_DIR", tmp_path)

    info_file = tmp_path / f"{os.getpid()}.json"
    info_file.write_text("{}")

    bridge = FlowBridge()
    bridge._remove_discovery_info()

    assert not info_file.exists()


def test_remove_discovery_info_missing_file(tmp_path, monkeypatch):
    """_remove_discovery_info does not raise when file is already gone."""
    monkeypatch.setattr("flow.bridge.DISCOVERY_DIR", tmp_path)

    bridge = FlowBridge()
    # Should not raise
    bridge._remove_discovery_info()


# ── _get_winsize ───────────────────────────────────────────────────


def test_get_winsize_fallback(monkeypatch):
    """Falls back to (24, 80) when stdout is not a tty."""
    monkeypatch.setattr("sys.stdout", MagicMock(isatty=lambda: False))
    bridge = FlowBridge()
    assert bridge._get_winsize() == (24, 80)


def test_get_winsize_returns_tuple():
    bridge = FlowBridge()
    result = bridge._get_winsize()
    assert isinstance(result, tuple)
    assert len(result) == 2
    rows, cols = result
    assert isinstance(rows, int)
    assert isinstance(cols, int)
    assert rows > 0
    assert cols > 0


# ── _process_client_msg ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_process_client_msg_input():
    """'input' message writes text + CR to master fd."""
    bridge = FlowBridge()
    bridge._master_fd = 999
    writer = AsyncMock()

    with patch("os.write") as mock_write:
        await bridge._process_client_msg({"type": "input", "text": "hello"}, writer)
        mock_write.assert_called_once_with(999, b"hello\r")


@pytest.mark.asyncio
async def test_process_client_msg_key():
    """'key' message writes raw bytes to master fd."""
    bridge = FlowBridge()
    bridge._master_fd = 999
    writer = AsyncMock()

    with patch("os.write") as mock_write:
        await bridge._process_client_msg({"type": "key", "data": "y"}, writer)
        mock_write.assert_called_once_with(999, b"y")


@pytest.mark.asyncio
async def test_process_client_msg_ping():
    """'ping' message sends a pong response."""
    bridge = FlowBridge()
    writer = AsyncMock()

    await bridge._process_client_msg({"type": "ping"}, writer)

    writer.write.assert_called_once()
    written = writer.write.call_args[0][0]
    msg = json.loads(written.decode())
    assert msg == {"type": "pong"}
    writer.drain.assert_awaited_once()


@pytest.mark.asyncio
async def test_process_client_msg_input_no_master_fd():
    """'input' is a no-op when master_fd is None (not yet spawned)."""
    bridge = FlowBridge()
    bridge._master_fd = None
    writer = AsyncMock()

    with patch("os.write") as mock_write:
        await bridge._process_client_msg({"type": "input", "text": "hello"}, writer)
        mock_write.assert_not_called()


@pytest.mark.asyncio
async def test_process_client_msg_unknown_type():
    """Unknown message types are silently ignored."""
    bridge = FlowBridge()
    writer = AsyncMock()

    # Should not raise
    await bridge._process_client_msg({"type": "unknown"}, writer)
    writer.write.assert_not_called()


# ── _broadcast_sync ────────────────────────────────────────────────


def test_broadcast_sync_sends_to_all_clients():
    """_broadcast_sync sends JSON to all connected clients."""
    bridge = FlowBridge()
    w1 = MagicMock()
    w2 = MagicMock()
    bridge._clients = [w1, w2]

    bridge._broadcast_sync({"type": "output", "data": "hello"})

    expected = (json.dumps({"type": "output", "data": "hello"}) + "\n").encode()
    w1.write.assert_called_once_with(expected)
    w2.write.assert_called_once_with(expected)


def test_broadcast_sync_removes_dead_clients():
    """_broadcast_sync removes clients that raise on write."""
    bridge = FlowBridge()
    alive = MagicMock()
    dead = MagicMock()
    dead.write.side_effect = ConnectionError("broken")
    bridge._clients = [alive, dead]

    bridge._broadcast_sync({"type": "output", "data": "test"})

    assert alive in bridge._clients
    assert dead not in bridge._clients


def test_broadcast_sync_no_clients():
    """_broadcast_sync is a no-op with no clients."""
    bridge = FlowBridge()
    bridge._clients = []
    # Should not raise
    bridge._broadcast_sync({"type": "output", "data": "test"})
