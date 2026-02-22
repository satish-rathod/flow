"""Tests for the WebSocket client module."""

import json
import pytest

from flow.ws_client import FlowBridgeClient
from flow.claude_client import FlowMessage, FlowMessageType


class TestFlowBridgeClientInit:
    """Tests for FlowBridgeClient initialization."""

    def test_default_url(self):
        client = FlowBridgeClient()
        assert client.url == "ws://localhost:9712"

    def test_custom_url(self):
        client = FlowBridgeClient("ws://localhost:9999")
        assert client.url == "ws://localhost:9999"

    def test_not_connected_initially(self):
        client = FlowBridgeClient()
        assert client.is_connected is False

    def test_session_id_initially_none(self):
        client = FlowBridgeClient()
        assert client.session_id is None


class TestFlowBridgeClientGuards:
    """Tests for client guard checks."""

    @pytest.mark.asyncio
    async def test_read_messages_before_connect_raises(self):
        client = FlowBridgeClient()
        with pytest.raises(RuntimeError, match="not connected"):
            async for _ in client.read_messages():
                pass

    @pytest.mark.asyncio
    async def test_send_before_connect_raises(self):
        client = FlowBridgeClient()
        with pytest.raises(RuntimeError, match="not connected"):
            await client.send("hello")

    @pytest.mark.asyncio
    async def test_interrupt_before_connect_raises(self):
        client = FlowBridgeClient()
        with pytest.raises(RuntimeError, match="not connected"):
            await client.interrupt()

    @pytest.mark.asyncio
    async def test_disconnect_when_not_connected(self):
        client = FlowBridgeClient()
        await client.disconnect()  # Should not raise
        assert client.is_connected is False


class TestMessageConversion:
    """Tests for bridge message to FlowMessage conversion."""

    def test_convert_assistant_message(self):
        client = FlowBridgeClient()
        parsed = {"type": "message", "msg_type": "assistant_message", "text": "Hello!"}
        result = client._convert_message(parsed)
        assert result.msg_type == FlowMessageType.ASSISTANT_MESSAGE
        assert result.text == "Hello!"

    def test_convert_tool_use(self):
        client = FlowBridgeClient()
        parsed = {
            "type": "message",
            "msg_type": "tool_use",
            "tool_name": "Read",
            "tool_use_id": "123",
            "tool_input": {"path": "/tmp/test"},
        }
        result = client._convert_message(parsed)
        assert result.msg_type == FlowMessageType.TOOL_USE
        assert result.tool_name == "Read"
        assert result.tool_use_id == "123"
        assert result.tool_input == {"path": "/tmp/test"}

    def test_convert_permission_request(self):
        client = FlowBridgeClient()
        parsed = {
            "type": "message",
            "msg_type": "permission_request",
            "tool_name": "Bash",
            "tool_input": {"command": "ls"},
        }
        result = client._convert_message(parsed)
        assert result.msg_type == FlowMessageType.PERMISSION_REQUEST
        assert result.tool_name == "Bash"

    def test_convert_unknown_msg_type(self):
        client = FlowBridgeClient()
        parsed = {"type": "message", "msg_type": "something_else"}
        result = client._convert_message(parsed)
        assert result.msg_type == FlowMessageType.UNKNOWN
