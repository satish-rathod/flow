"""Tests for the Flow Claude SDK client wrapper."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from flow.claude_client import FlowClaudeClient, FlowMessage, FlowMessageType


# ── FlowMessageType enum ─────────────────────────────────────────


class TestFlowMessageTypes:
    def test_text_delta_type_exists(self):
        assert FlowMessageType.TEXT_DELTA

    def test_assistant_message_type_exists(self):
        assert FlowMessageType.ASSISTANT_MESSAGE

    def test_permission_request_type_exists(self):
        assert FlowMessageType.PERMISSION_REQUEST

    def test_result_type_exists(self):
        assert FlowMessageType.RESULT

    def test_tool_use_type_exists(self):
        assert FlowMessageType.TOOL_USE

    def test_system_type_exists(self):
        assert FlowMessageType.SYSTEM

    def test_unknown_type_exists(self):
        assert FlowMessageType.UNKNOWN

    def test_type_count(self):
        assert len(FlowMessageType) == 7

    def test_values_are_strings(self):
        for member in FlowMessageType:
            assert isinstance(member.value, str)


# ── FlowMessage dataclass ────────────────────────────────────────


class TestFlowMessage:
    def test_text_message(self):
        msg = FlowMessage(msg_type=FlowMessageType.TEXT_DELTA, text="hello")
        assert msg.text == "hello"
        assert msg.msg_type == FlowMessageType.TEXT_DELTA

    def test_permission_message(self):
        msg = FlowMessage(
            msg_type=FlowMessageType.PERMISSION_REQUEST,
            tool_name="Bash",
            tool_input={"command": "ls"},
        )
        assert msg.tool_name == "Bash"
        assert msg.tool_input == {"command": "ls"}

    def test_result_message(self):
        msg = FlowMessage(
            msg_type=FlowMessageType.RESULT,
            session_id="abc-123",
            cost_usd=0.05,
            duration_ms=12345,
        )
        assert msg.session_id == "abc-123"
        assert msg.cost_usd == 0.05
        assert msg.duration_ms == 12345

    def test_tool_use_message(self):
        msg = FlowMessage(
            msg_type=FlowMessageType.TOOL_USE,
            tool_name="Read",
            tool_use_id="tu_001",
            tool_input={"file_path": "/tmp/x"},
        )
        assert msg.tool_name == "Read"
        assert msg.tool_use_id == "tu_001"
        assert msg.tool_input == {"file_path": "/tmp/x"}

    def test_defaults_are_none(self):
        msg = FlowMessage(msg_type=FlowMessageType.UNKNOWN)
        assert msg.text is None
        assert msg.tool_name is None
        assert msg.tool_use_id is None
        assert msg.tool_input is None
        assert msg.session_id is None
        assert msg.cost_usd is None
        assert msg.duration_ms is None

    def test_system_message(self):
        msg = FlowMessage(
            msg_type=FlowMessageType.SYSTEM,
            session_id="sess-42",
            text="init",
        )
        assert msg.msg_type == FlowMessageType.SYSTEM
        assert msg.session_id == "sess-42"
        assert msg.text == "init"


# ── FlowClaudeClient init ────────────────────────────────────────


class TestFlowClaudeClientInit:
    def test_creates_without_error(self):
        client = FlowClaudeClient()
        assert client is not None

    def test_creates_with_resume(self):
        client = FlowClaudeClient(resume_session="abc-123")
        assert client._resume_session == "abc-123"

    def test_creates_with_continue(self):
        client = FlowClaudeClient(continue_session=True)
        assert client._continue_session is True

    def test_session_id_initially_none(self):
        client = FlowClaudeClient()
        assert client.session_id is None

    def test_creates_with_model(self):
        client = FlowClaudeClient(model="claude-sonnet-4-5")
        assert client._model == "claude-sonnet-4-5"

    def test_creates_with_permission_mode(self):
        client = FlowClaudeClient(permission_mode="bypassPermissions")
        assert client._permission_mode == "bypassPermissions"

    def test_creates_with_cwd(self):
        client = FlowClaudeClient(cwd="/tmp/workdir")
        assert client._cwd == "/tmp/workdir"

    def test_sdk_client_initially_none(self):
        client = FlowClaudeClient()
        assert client._sdk_client is None


# ── Message conversion ────────────────────────────────────────────


class TestConvertSystemMessage:
    @pytest.mark.asyncio
    async def test_system_message_yields_system(self):
        from claude_agent_sdk import SystemMessage

        client = FlowClaudeClient()
        sdk_msg = SystemMessage(subtype="init", data={"session_id": "sess-1"})

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 1
        assert results[0].msg_type == FlowMessageType.SYSTEM
        assert results[0].session_id == "sess-1"
        assert results[0].text == "init"

    @pytest.mark.asyncio
    async def test_system_message_stores_session_id(self):
        from claude_agent_sdk import SystemMessage

        client = FlowClaudeClient()
        sdk_msg = SystemMessage(subtype="init", data={"session_id": "sess-2"})

        _ = [msg async for msg in client._convert(sdk_msg)]

        assert client.session_id == "sess-2"

    @pytest.mark.asyncio
    async def test_system_message_without_session_id(self):
        from claude_agent_sdk import SystemMessage

        client = FlowClaudeClient()
        sdk_msg = SystemMessage(subtype="info", data={})

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 1
        assert results[0].session_id is None
        assert client.session_id is None


class TestConvertAssistantMessage:
    @pytest.mark.asyncio
    async def test_text_block_yields_assistant_message(self):
        from claude_agent_sdk import AssistantMessage, TextBlock

        client = FlowClaudeClient()
        sdk_msg = AssistantMessage(
            content=[TextBlock(text="Hello, world!")],
            model="claude-sonnet-4-5",
        )

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 1
        assert results[0].msg_type == FlowMessageType.ASSISTANT_MESSAGE
        assert results[0].text == "Hello, world!"

    @pytest.mark.asyncio
    async def test_tool_use_block_yields_tool_use(self):
        from claude_agent_sdk import AssistantMessage, ToolUseBlock

        client = FlowClaudeClient()
        sdk_msg = AssistantMessage(
            content=[
                ToolUseBlock(id="tu_abc", name="Bash", input={"command": "ls -la"}),
            ],
            model="claude-sonnet-4-5",
        )

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 1
        assert results[0].msg_type == FlowMessageType.TOOL_USE
        assert results[0].tool_name == "Bash"
        assert results[0].tool_use_id == "tu_abc"
        assert results[0].tool_input == {"command": "ls -la"}

    @pytest.mark.asyncio
    async def test_mixed_content_yields_multiple(self):
        from claude_agent_sdk import AssistantMessage, TextBlock, ToolUseBlock

        client = FlowClaudeClient()
        sdk_msg = AssistantMessage(
            content=[
                TextBlock(text="Let me check that."),
                ToolUseBlock(id="tu_1", name="Read", input={"file_path": "/a"}),
                TextBlock(text="Done."),
            ],
            model="claude-sonnet-4-5",
        )

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 3
        assert results[0].msg_type == FlowMessageType.ASSISTANT_MESSAGE
        assert results[0].text == "Let me check that."
        assert results[1].msg_type == FlowMessageType.TOOL_USE
        assert results[1].tool_name == "Read"
        assert results[2].msg_type == FlowMessageType.ASSISTANT_MESSAGE
        assert results[2].text == "Done."

    @pytest.mark.asyncio
    async def test_empty_content_yields_nothing(self):
        from claude_agent_sdk import AssistantMessage

        client = FlowClaudeClient()
        sdk_msg = AssistantMessage(content=[], model="claude-sonnet-4-5")

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 0


class TestConvertStreamEvent:
    @pytest.mark.asyncio
    async def test_text_delta_yields_text_delta(self):
        from claude_agent_sdk.types import StreamEvent

        client = FlowClaudeClient()
        sdk_msg = StreamEvent(
            uuid="ev-1",
            session_id="sess-1",
            event={"delta": {"type": "text_delta", "text": "Hi"}},
        )

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 1
        assert results[0].msg_type == FlowMessageType.TEXT_DELTA
        assert results[0].text == "Hi"

    @pytest.mark.asyncio
    async def test_non_text_delta_yields_unknown(self):
        from claude_agent_sdk.types import StreamEvent

        client = FlowClaudeClient()
        sdk_msg = StreamEvent(
            uuid="ev-2",
            session_id="sess-1",
            event={"delta": {"type": "input_json_delta", "partial_json": "{}"}},
        )

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 1
        assert results[0].msg_type == FlowMessageType.UNKNOWN

    @pytest.mark.asyncio
    async def test_empty_event_yields_unknown(self):
        from claude_agent_sdk.types import StreamEvent

        client = FlowClaudeClient()
        sdk_msg = StreamEvent(
            uuid="ev-3",
            session_id="sess-1",
            event={},
        )

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 1
        assert results[0].msg_type == FlowMessageType.UNKNOWN


class TestConvertResultMessage:
    @pytest.mark.asyncio
    async def test_result_message_fields(self):
        from claude_agent_sdk import ResultMessage

        client = FlowClaudeClient()
        sdk_msg = ResultMessage(
            subtype="success",
            duration_ms=5000,
            duration_api_ms=4500,
            is_error=False,
            num_turns=3,
            session_id="sess-final",
            total_cost_usd=0.12,
        )

        results = [msg async for msg in client._convert(sdk_msg)]

        assert len(results) == 1
        assert results[0].msg_type == FlowMessageType.RESULT
        assert results[0].session_id == "sess-final"
        assert results[0].cost_usd == 0.12
        assert results[0].duration_ms == 5000

    @pytest.mark.asyncio
    async def test_result_stores_session_id(self):
        from claude_agent_sdk import ResultMessage

        client = FlowClaudeClient()
        sdk_msg = ResultMessage(
            subtype="success",
            duration_ms=100,
            duration_api_ms=80,
            is_error=False,
            num_turns=1,
            session_id="sess-result",
            total_cost_usd=0.01,
        )

        _ = [msg async for msg in client._convert(sdk_msg)]

        assert client.session_id == "sess-result"

    @pytest.mark.asyncio
    async def test_result_with_none_cost(self):
        from claude_agent_sdk import ResultMessage

        client = FlowClaudeClient()
        sdk_msg = ResultMessage(
            subtype="success",
            duration_ms=100,
            duration_api_ms=80,
            is_error=False,
            num_turns=1,
            session_id="sess-nocost",
            total_cost_usd=None,
        )

        results = [msg async for msg in client._convert(sdk_msg)]

        assert results[0].cost_usd is None


class TestConvertUnknown:
    @pytest.mark.asyncio
    async def test_unknown_object_yields_unknown(self):
        client = FlowClaudeClient()

        results = [msg async for msg in client._convert("something unexpected")]

        assert len(results) == 1
        assert results[0].msg_type == FlowMessageType.UNKNOWN


# ── Error guards ──────────────────────────────────────────────────


class TestClientGuards:
    @pytest.mark.asyncio
    async def test_send_before_connect_raises(self):
        client = FlowClaudeClient()
        with pytest.raises(RuntimeError, match="not connected"):
            await client.send("hello")

    @pytest.mark.asyncio
    async def test_read_messages_before_connect_raises(self):
        client = FlowClaudeClient()
        with pytest.raises(RuntimeError, match="not connected"):
            async for _ in client.read_messages():
                pass  # pragma: no cover

    @pytest.mark.asyncio
    async def test_interrupt_before_connect_raises(self):
        client = FlowClaudeClient()
        with pytest.raises(RuntimeError, match="not connected"):
            await client.interrupt()

    @pytest.mark.asyncio
    async def test_disconnect_when_not_connected(self):
        """disconnect() should be safe to call even when not connected."""
        client = FlowClaudeClient()
        await client.disconnect()  # should not raise
