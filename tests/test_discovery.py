"""Tests for flow.discovery — bridge discovery and cleanup."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from flow.discovery import RunningBridge, discover_bridges


# ── Empty / missing directory ──────────────────────────────────────


def test_returns_empty_when_dir_missing(tmp_path, monkeypatch):
    """Returns empty list when discovery dir does not exist."""
    nonexistent = tmp_path / "no-such-dir"
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", nonexistent)
    assert discover_bridges() == []


def test_returns_empty_when_dir_empty(tmp_path, monkeypatch):
    """Returns empty list when discovery dir exists but has no JSON files."""
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", tmp_path)
    assert discover_bridges() == []


# ── Live bridge ────────────────────────────────────────────────────


def test_finds_live_bridge(tmp_path, monkeypatch):
    """Finds a bridge whose process is still alive and socket exists."""
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", tmp_path)

    # Create a socket file
    sock_file = tmp_path / "fake.sock"
    sock_file.touch()

    # Write discovery info
    info = {
        "pid": 12345,
        "socket": str(sock_file),
        "claude_pid": 12346,
        "cwd": "/home/user/project",
    }
    (tmp_path / "12345.json").write_text(json.dumps(info))

    # Mock os.kill to not raise (process is alive)
    with patch("os.kill") as mock_kill:
        mock_kill.return_value = None
        bridges = discover_bridges()

    assert len(bridges) == 1
    assert bridges[0].pid == 12345
    assert bridges[0].socket == str(sock_file)
    assert bridges[0].claude_pid == 12346
    assert bridges[0].cwd == "/home/user/project"
    mock_kill.assert_called_once_with(12345, 0)


def test_finds_multiple_live_bridges(tmp_path, monkeypatch):
    """Discovers multiple live bridges."""
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", tmp_path)

    for pid in (100, 200):
        sock = tmp_path / f"sock-{pid}.sock"
        sock.touch()
        info = {"pid": pid, "socket": str(sock), "claude_pid": pid + 1, "cwd": "/tmp"}
        (tmp_path / f"{pid}.json").write_text(json.dumps(info))

    with patch("os.kill"):
        bridges = discover_bridges()

    assert len(bridges) == 2
    pids = {b.pid for b in bridges}
    assert pids == {100, 200}


# ── Stale entries (dead process) ───────────────────────────────────


def test_cleans_up_dead_process(tmp_path, monkeypatch):
    """Removes discovery file and socket for dead processes."""
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", tmp_path)

    sock_file = tmp_path / "stale.sock"
    sock_file.touch()

    info = {"pid": 99999, "socket": str(sock_file), "claude_pid": 99998, "cwd": "/tmp"}
    info_file = tmp_path / "99999.json"
    info_file.write_text(json.dumps(info))

    # os.kill raises ProcessLookupError for dead process
    with patch("os.kill", side_effect=ProcessLookupError):
        bridges = discover_bridges()

    assert bridges == []
    assert not info_file.exists()
    assert not sock_file.exists()


def test_dead_process_without_socket(tmp_path, monkeypatch):
    """Dead process cleanup works even when socket file is already gone."""
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", tmp_path)

    info = {"pid": 99999, "socket": "/tmp/nonexistent.sock", "claude_pid": 99998, "cwd": "/tmp"}
    info_file = tmp_path / "99999.json"
    info_file.write_text(json.dumps(info))

    with patch("os.kill", side_effect=ProcessLookupError):
        bridges = discover_bridges()

    assert bridges == []
    assert not info_file.exists()


# ── Missing socket file ───────────────────────────────────────────


def test_skips_entry_with_missing_socket(tmp_path, monkeypatch):
    """Skips entries where process is alive but socket file is missing."""
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", tmp_path)

    info = {
        "pid": 12345,
        "socket": "/tmp/no-such-socket.sock",
        "claude_pid": 12346,
        "cwd": "/tmp",
    }
    info_file = tmp_path / "12345.json"
    info_file.write_text(json.dumps(info))

    # Process is alive, but socket doesn't exist
    with patch("os.kill"):
        bridges = discover_bridges()

    assert bridges == []
    # Discovery file should be cleaned up
    assert not info_file.exists()


# ── Corrupt JSON ───────────────────────────────────────────────────


def test_handles_corrupt_json(tmp_path, monkeypatch):
    """Gracefully handles corrupt JSON discovery files."""
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", tmp_path)

    corrupt_file = tmp_path / "bad.json"
    corrupt_file.write_text("this is not json{{{")

    bridges = discover_bridges()

    assert bridges == []
    # Corrupt file should be removed
    assert not corrupt_file.exists()


def test_handles_incomplete_json(tmp_path, monkeypatch):
    """Handles JSON missing required keys."""
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", tmp_path)

    # Missing 'socket' key
    incomplete = tmp_path / "incomplete.json"
    incomplete.write_text(json.dumps({"pid": 123}))

    bridges = discover_bridges()

    assert bridges == []
    assert not incomplete.exists()


# ── PermissionError on kill (process owned by another user) ────────


def test_permission_error_keeps_entry(tmp_path, monkeypatch):
    """PermissionError from os.kill means process exists; entry is kept if socket exists."""
    monkeypatch.setattr("flow.discovery.DISCOVERY_DIR", tmp_path)

    sock_file = tmp_path / "other-user.sock"
    sock_file.touch()

    info = {"pid": 1, "socket": str(sock_file), "claude_pid": 2, "cwd": "/"}
    (tmp_path / "1.json").write_text(json.dumps(info))

    with patch("os.kill", side_effect=PermissionError):
        bridges = discover_bridges()

    assert len(bridges) == 1
    assert bridges[0].pid == 1


# ── RunningBridge dataclass ────────────────────────────────────────


def test_running_bridge_dataclass():
    """RunningBridge stores bridge metadata."""
    b = RunningBridge(pid=1, socket="/tmp/s.sock", claude_pid=2, cwd="/home")
    assert b.pid == 1
    assert b.socket == "/tmp/s.sock"
    assert b.claude_pid == 2
    assert b.cwd == "/home"
