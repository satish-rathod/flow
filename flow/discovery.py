"""Discover running Flow bridge instances."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

DISCOVERY_DIR = Path("/tmp/flow-bridges")


@dataclass
class RunningBridge:
    """Info about a running Flow bridge instance."""

    pid: int
    socket: str
    claude_pid: int
    cwd: str


def discover_bridges() -> list[RunningBridge]:
    """Find all running Flow bridge instances.

    Scans ``/tmp/flow-bridges/`` for discovery files and verifies each
    bridge process is still alive.  Stale entries are cleaned up automatically.
    """
    if not DISCOVERY_DIR.exists():
        return []

    bridges: list[RunningBridge] = []
    for info_file in DISCOVERY_DIR.glob("*.json"):
        try:
            info = json.loads(info_file.read_text())
            pid = info["pid"]
            socket_path = info["socket"]

            # Check if the bridge process is still alive
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                # Dead — clean up
                info_file.unlink(missing_ok=True)
                sock = Path(socket_path)
                if sock.exists():
                    sock.unlink(missing_ok=True)
                continue
            except PermissionError:
                pass  # Process exists but owned by another user

            # Check socket file exists
            if not Path(socket_path).exists():
                info_file.unlink(missing_ok=True)
                continue

            bridges.append(
                RunningBridge(
                    pid=pid,
                    socket=socket_path,
                    claude_pid=info.get("claude_pid", 0),
                    cwd=info.get("cwd", ""),
                )
            )
        except (json.JSONDecodeError, KeyError, OSError):
            # Corrupt file — remove
            try:
                info_file.unlink(missing_ok=True)
            except OSError:
                pass

    return bridges
