"""Tests for the WebSocket bridge module."""

import json
import pytest
from flow.bridge import BridgeMessage, FlowBridge, DEFAULT_PORT, OUTPUT_BUFFER_LINES, _split_key_sequence


class TestBridgeMessage:
    """Tests for BridgeMessage serialization."""

    def test_to_json_basic(self):
        msg = BridgeMessage(type="output", data={"data": "hello"})
        result = json.loads(msg.to_json())
        assert result["type"] == "output"
        assert result["data"] == "hello"

    def test_to_json_empty_data(self):
        msg = BridgeMessage(type="session")
        result = json.loads(msg.to_json())
        assert result["type"] == "session"

    def test_from_json_basic(self):
        raw = json.dumps({"type": "input", "text": "hello\n"})
        msg = BridgeMessage.from_json(raw)
        assert msg.type == "input"
        assert msg.data["text"] == "hello\n"

    def test_from_json_missing_type(self):
        raw = json.dumps({"data": "test"})
        msg = BridgeMessage.from_json(raw)
        assert msg.type == "unknown"

    def test_from_json_invalid_json(self):
        with pytest.raises(json.JSONDecodeError):
            BridgeMessage.from_json("not json")

    def test_roundtrip(self):
        original = BridgeMessage(type="output", data={"data": "test", "buffered": True})
        restored = BridgeMessage.from_json(original.to_json())
        assert restored.type == original.type
        assert restored.data["data"] == "test"
        assert restored.data["buffered"] is True


class TestFlowBridgeInit:
    """Tests for FlowBridge initialization."""

    def test_default_port(self):
        bridge = FlowBridge(command=["claude"])
        assert bridge.port == DEFAULT_PORT

    def test_custom_port(self):
        bridge = FlowBridge(command=["claude"], port=9999)
        assert bridge.port == 9999

    def test_not_running_initially(self):
        bridge = FlowBridge(command=["claude"])
        assert bridge.is_running is False

    def test_command_stored(self):
        bridge = FlowBridge(command=["claude", "--resume", "abc"])
        assert bridge._command == ["claude", "--resume", "abc"]

    def test_auto_continue_default_false(self):
        bridge = FlowBridge(command=["claude"])
        assert bridge._auto_continue is False

    def test_auto_continue_true(self):
        bridge = FlowBridge(command=["claude"], auto_continue=True)
        assert bridge._auto_continue is True

    def test_output_buffer_empty(self):
        bridge = FlowBridge(command=["claude"])
        assert len(bridge._output_buffer) == 0

    def test_no_clients_initially(self):
        bridge = FlowBridge(command=["claude"])
        assert len(bridge._clients) == 0


class TestBridgeProtocol:
    """Tests for WebSocket protocol message formats."""

    def test_output_message_format(self):
        msg = BridgeMessage(type="output", data={"data": "Hello world"})
        parsed = json.loads(msg.to_json())
        assert parsed["type"] == "output"
        assert parsed["data"] == "Hello world"

    def test_session_started_format(self):
        msg = BridgeMessage(type="session", data={"event": "started", "command": "claude"})
        parsed = json.loads(msg.to_json())
        assert parsed["type"] == "session"
        assert parsed["event"] == "started"

    def test_session_ended_format(self):
        msg = BridgeMessage(type="session", data={"event": "ended", "exit_code": 0})
        parsed = json.loads(msg.to_json())
        assert parsed["type"] == "session"
        assert parsed["event"] == "ended"
        assert parsed["exit_code"] == 0

    def test_session_successor_format(self):
        msg = BridgeMessage(type="session", data={"event": "successor", "command": "claude --continue"})
        parsed = json.loads(msg.to_json())
        assert parsed["event"] == "successor"

    def test_input_message_format(self):
        msg = BridgeMessage(type="input", data={"text": "hello\n"})
        parsed = json.loads(msg.to_json())
        assert parsed["type"] == "input"
        assert parsed["text"] == "hello\n"

    def test_control_interrupt_format(self):
        msg = BridgeMessage(type="control", data={"action": "interrupt"})
        parsed = json.loads(msg.to_json())
        assert parsed["type"] == "control"
        assert parsed["action"] == "interrupt"


class TestSplitKeySequence:
    """Tests for splitting raw keystroke strings into individual events."""

    def test_single_char(self):
        assert _split_key_sequence("y") == ["y"]

    def test_single_escape_sequence(self):
        assert _split_key_sequence("\x1b[B") == ["\x1b[B"]

    def test_arrow_then_enter(self):
        assert _split_key_sequence("\x1b[B\r") == ["\x1b[B", "\r"]

    def test_two_arrows_then_enter(self):
        assert _split_key_sequence("\x1b[B\x1b[B\r") == ["\x1b[B", "\x1b[B", "\r"]

    def test_plain_text_chars(self):
        assert _split_key_sequence("abc") == ["a", "b", "c"]

    def test_empty_string(self):
        assert _split_key_sequence("") == []

    def test_just_enter(self):
        assert _split_key_sequence("\r") == ["\r"]

    def test_mixed_escape_and_plain(self):
        assert _split_key_sequence("y\x1b[B\r") == ["y", "\x1b[B", "\r"]


class TestKeysMessageFormat:
    """Tests for the 'keys' WebSocket message type."""

    def test_keys_message_format(self):
        msg = BridgeMessage(type="keys", data={"text": "\x1b[B\r"})
        parsed = json.loads(msg.to_json())
        assert parsed["type"] == "keys"
        assert parsed["text"] == "\x1b[B\r"


class TestConstants:
    """Tests for module constants."""

    def test_default_port(self):
        assert DEFAULT_PORT == 9712

    def test_output_buffer_lines(self):
        assert OUTPUT_BUFFER_LINES == 200
