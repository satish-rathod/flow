"""Bridge discovery — find running FlowBridge instances.

Scans system processes for ``flow-bridge`` instances and returns
metadata about each running bridge, including its WebSocket URL.
"""

from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

DEFAULT_PORT = 9712


@dataclass
class RunningBridge:
    """A discovered running FlowBridge instance."""

    pid: int
    port: int
    command: str
    started_at: Optional[datetime]
    ws_url: str

    @property
    def age_display(self) -> str:
        """Human-readable age string (e.g. '5m', '2h')."""
        if self.started_at is None:
            return "?"
        delta = datetime.now() - self.started_at
        mins = int(delta.total_seconds() / 60)
        if mins < 60:
            return f"{mins}m"
        return f"{mins // 60}h"


def discover_bridges() -> list[RunningBridge]:
    """Find running FlowBridge instances by scanning processes.

    Returns a list of :class:`RunningBridge` sorted by start time
    (newest first).
    """
    try:
        result = subprocess.run(
            ["ps", "-eo", "pid,lstart,command"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        logger.warning("Failed to run ps command")
        return []

    if result.returncode != 0:
        return []

    bridges: list[RunningBridge] = []

    for line in result.stdout.splitlines()[1:]:  # Skip header
        line = line.strip()
        if not line:
            continue

        # Only match lines containing flow-bridge or flow.bridge
        if "flow-bridge" not in line and "flow.bridge" not in line:
            continue

        # Skip grep/ps processes that happen to match
        if line.endswith(("grep", "ps -eo")):
            continue

        try:
            bridge = _parse_ps_line(line)
            if bridge:
                bridges.append(bridge)
        except Exception:
            logger.debug("Failed to parse ps line: %s", line)

    # Deduplicate bridges on the same port (e.g. uv wrapper + python process)
    seen_ports: dict[int, RunningBridge] = {}
    for b in bridges:
        if b.port not in seen_ports:
            seen_ports[b.port] = b

    unique = list(seen_ports.values())

    # Sort by start time (newest first)
    unique.sort(
        key=lambda b: b.started_at or datetime.min,
        reverse=True,
    )

    return unique


def _parse_ps_line(line: str) -> Optional[RunningBridge]:
    """Parse a single ps output line into a RunningBridge.

    Expected format from ``ps -eo pid,lstart,command``:
        PID                          STARTED COMMAND
       1234 Sun Feb 22 15:30:00 2026 flow-bridge --port 9713 claude
    """
    # Split into: PID, LSTART (day month day time year = 5 fields), COMMAND (rest)
    parts = line.split()
    if len(parts) < 7:
        return None

    try:
        pid = int(parts[0])
    except ValueError:
        return None

    # lstart is 5 fields: "Sun Feb 22 15:30:00 2026"
    lstart_str = " ".join(parts[1:6])
    started_at = _parse_lstart(lstart_str)

    # Command is everything after lstart
    command_str = " ".join(parts[6:])

    # Extract port from command args
    port = _extract_port(command_str)

    ws_url = f"ws://localhost:{port}"

    return RunningBridge(
        pid=pid,
        port=port,
        command=command_str,
        started_at=started_at,
        ws_url=ws_url,
    )


def _parse_lstart(lstart: str) -> Optional[datetime]:
    """Parse the lstart field from ps output."""
    # Format: "Sun Feb 22 15:30:00 2026"
    try:
        return datetime.strptime(lstart, "%a %b %d %H:%M:%S %Y")
    except ValueError:
        try:
            # Alternative format on some systems
            return datetime.strptime(lstart, "%c")
        except ValueError:
            return None


def _extract_port(command: str) -> int:
    """Extract the --port value from a command string."""
    match = re.search(r"--port\s+(\d+)", command)
    if match:
        return int(match.group(1))
    return DEFAULT_PORT


async def probe_bridge(ws_url: str, timeout: float = 2.0) -> bool:
    """Check if a bridge WebSocket server is actually alive.

    Attempts a quick WebSocket connection to verify the bridge is
    responsive. Returns True if the connection succeeds.
    """
    try:
        import websockets
        async with websockets.connect(ws_url, open_timeout=timeout):
            return True
    except Exception:
        return False
