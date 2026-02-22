"""Tests for the bridge discovery module."""

from datetime import datetime

import pytest

from flow.discovery import (
    DEFAULT_PORT,
    RunningBridge,
    _extract_port,
    _parse_lstart,
    _parse_ps_line,
)


class TestRunningBridge:
    """Tests for the RunningBridge dataclass."""

    def test_basic_creation(self):
        bridge = RunningBridge(
            pid=1234,
            port=9712,
            command="flow-bridge claude",
            started_at=datetime(2026, 2, 22, 15, 30, 0),
            ws_url="ws://localhost:9712",
        )
        assert bridge.pid == 1234
        assert bridge.port == 9712
        assert bridge.ws_url == "ws://localhost:9712"

    def test_age_display_minutes(self):
        now = datetime.now()
        bridge = RunningBridge(
            pid=1,
            port=9712,
            command="",
            started_at=now,
            ws_url="ws://localhost:9712",
        )
        assert bridge.age_display in ("0m", "1m")

    def test_age_display_hours(self):
        from datetime import timedelta
        two_hours_ago = datetime.now() - timedelta(hours=2)
        bridge = RunningBridge(
            pid=1,
            port=9712,
            command="",
            started_at=two_hours_ago,
            ws_url="ws://localhost:9712",
        )
        assert bridge.age_display == "2h"

    def test_age_display_none_started_at(self):
        bridge = RunningBridge(
            pid=1,
            port=9712,
            command="",
            started_at=None,
            ws_url="ws://localhost:9712",
        )
        assert bridge.age_display == "?"


class TestExtractPort:
    """Tests for _extract_port helper."""

    def test_default_port(self):
        assert _extract_port("flow-bridge claude") == DEFAULT_PORT

    def test_custom_port(self):
        assert _extract_port("flow-bridge --port 9713 claude") == 9713

    def test_port_at_end(self):
        assert _extract_port("flow-bridge --port 8080") == 8080

    def test_no_port_flag(self):
        assert _extract_port("flow-bridge --auto-continue claude") == DEFAULT_PORT


class TestParseLstart:
    """Tests for _parse_lstart helper."""

    def test_standard_format(self):
        result = _parse_lstart("Sat Feb 22 15:30:00 2026")
        assert result is not None
        assert result.year == 2026
        assert result.month == 2
        assert result.day == 22

    def test_invalid_format(self):
        result = _parse_lstart("not a date")
        assert result is None


class TestParsePsLine:
    """Tests for _parse_ps_line helper."""

    def test_valid_line(self):
        line = " 1234 Sat Feb 22 15:30:00 2026 flow-bridge claude"
        result = _parse_ps_line(line)
        assert result is not None
        assert result.pid == 1234
        assert result.port == DEFAULT_PORT
        assert "flow-bridge" in result.command

    def test_line_with_custom_port(self):
        line = " 5678 Sat Feb 22 15:30:00 2026 flow-bridge --port 9713 claude"
        result = _parse_ps_line(line)
        assert result is not None
        assert result.pid == 5678
        assert result.port == 9713

    def test_too_short_line(self):
        result = _parse_ps_line("1234 short")
        assert result is None

    def test_non_numeric_pid(self):
        result = _parse_ps_line("abc Sat Feb 22 15:30:00 2026 flow-bridge claude")
        assert result is None

    def test_ws_url_constructed(self):
        line = " 1234 Sat Feb 22 15:30:00 2026 flow-bridge --port 9999 claude"
        result = _parse_ps_line(line)
        assert result is not None
        assert result.ws_url == "ws://localhost:9999"


class TestConstants:
    """Tests for module constants."""

    def test_default_port(self):
        assert DEFAULT_PORT == 9712
