"""Tests for Claude Code bridge message builders and parsers."""

import json
import pytest

from flow.claude_bridge import (
    build_user_message,
    build_tool_approval,
    build_option_selection,
    build_interrupt,
    ClaudeMessageType,
    ClaudeMessage,
    parse_claude_message,
)


# ── Message builder tests ──────────────────────────────────────────


class TestBuildUserMessage:
    def test_basic_message(self):
        result = build_user_message("hello world")
        parsed = json.loads(result)
        assert parsed == {"type": "user", "content": "hello world"}

    def test_empty_content(self):
        result = build_user_message("")
        parsed = json.loads(result)
        assert parsed == {"type": "user", "content": ""}

    def test_special_characters(self):
        result = build_user_message('say "hi" & <bye>')
        parsed = json.loads(result)
        assert parsed["content"] == 'say "hi" & <bye>'

    def test_multiline_content(self):
        result = build_user_message("line1\nline2")
        parsed = json.loads(result)
        assert parsed["content"] == "line1\nline2"

    def test_returns_string(self):
        result = build_user_message("test")
        assert isinstance(result, str)


class TestBuildToolApproval:
    def test_approved(self):
        result = build_tool_approval("tool_123", approved=True)
        parsed = json.loads(result)
        assert parsed == {
            "type": "tool_approval",
            "tool_use_id": "tool_123",
            "approved": True,
        }

    def test_denied(self):
        result = build_tool_approval("tool_456", approved=False)
        parsed = json.loads(result)
        assert parsed == {
            "type": "tool_approval",
            "tool_use_id": "tool_456",
            "approved": False,
        }

    def test_returns_string(self):
        result = build_tool_approval("id", True)
        assert isinstance(result, str)


class TestBuildOptionSelection:
    def test_single_option(self):
        result = build_option_selection("q_1", ["option_a"])
        parsed = json.loads(result)
        assert parsed == {
            "type": "option_selection",
            "question_id": "q_1",
            "selected_options": ["option_a"],
        }

    def test_multiple_options(self):
        result = build_option_selection("q_2", ["a", "b", "c"])
        parsed = json.loads(result)
        assert parsed["selected_options"] == ["a", "b", "c"]

    def test_empty_options(self):
        result = build_option_selection("q_3", [])
        parsed = json.loads(result)
        assert parsed["selected_options"] == []

    def test_returns_string(self):
        result = build_option_selection("q", ["x"])
        assert isinstance(result, str)


class TestBuildInterrupt:
    def test_interrupt(self):
        result = build_interrupt()
        parsed = json.loads(result)
        assert parsed == {"type": "interrupt"}

    def test_returns_string(self):
        result = build_interrupt()
        assert isinstance(result, str)


# ── Parser tests ───────────────────────────────────────────────────


class TestParseTextDelta:
    def test_text_delta_event(self):
        raw = json.dumps(
            {
                "type": "stream_event",
                "event": {
                    "type": "text_delta",
                    "delta": {"text": "Hello "},
                },
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.TEXT_DELTA
        assert msg.text == "Hello "
        assert msg.raw == raw

    def test_text_delta_empty_text(self):
        raw = json.dumps(
            {
                "type": "stream_event",
                "event": {
                    "type": "text_delta",
                    "delta": {"text": ""},
                },
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.TEXT_DELTA
        assert msg.text == ""

    def test_content_block_delta_wrapping_text_delta(self):
        """C3: Handle content_block_delta wrapper around text_delta."""
        raw = json.dumps(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": "Hello "},
                },
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.TEXT_DELTA
        assert msg.text == "Hello "

    def test_content_block_delta_empty_text(self):
        raw = json.dumps(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": ""},
                },
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.TEXT_DELTA
        assert msg.text == ""

    def test_content_block_delta_non_text_is_unknown(self):
        """content_block_delta with non-text delta type should be UNKNOWN."""
        raw = json.dumps(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": "input_json_delta", "partial_json": "{}"},
                },
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.UNKNOWN


class TestParsePermissionRequest:
    def test_permission_request(self):
        raw = json.dumps(
            {
                "type": "permission_request",
                "tool_name": "Write",
                "tool_use_id": "tu_abc",
                "input": {"file_path": "/tmp/test.py", "content": "print('hi')"},
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.PERMISSION_REQUEST
        assert msg.tool_name == "Write"
        assert msg.tool_use_id == "tu_abc"
        assert msg.tool_input == {
            "file_path": "/tmp/test.py",
            "content": "print('hi')",
        }

    def test_permission_request_missing_input(self):
        raw = json.dumps(
            {
                "type": "permission_request",
                "tool_name": "Bash",
                "tool_use_id": "tu_xyz",
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.PERMISSION_REQUEST
        assert msg.tool_name == "Bash"
        assert msg.tool_input is None


class TestParseQuestion:
    def test_elicitation_dialog(self):
        raw = json.dumps(
            {
                "type": "elicitation_dialog",
                "question_id": "q_100",
                "questions": [
                    {
                        "text": "Which option?",
                        "options": ["A", "B", "C"],
                    }
                ],
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.QUESTION
        assert msg.question_id == "q_100"
        assert msg.question_text == "Which option?"
        assert msg.options == ["A", "B", "C"]

    def test_elicitation_dialog_no_options(self):
        raw = json.dumps(
            {
                "type": "elicitation_dialog",
                "question_id": "q_200",
                "questions": [
                    {
                        "text": "Enter your name",
                    }
                ],
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.QUESTION
        assert msg.question_text == "Enter your name"
        assert msg.options is None

    def test_elicitation_dialog_empty_questions(self):
        raw = json.dumps(
            {
                "type": "elicitation_dialog",
                "question_id": "q_300",
                "questions": [],
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.QUESTION
        assert msg.question_id == "q_300"
        assert msg.question_text is None
        assert msg.options is None

    def test_elicitation_dialog_question_key(self):
        """I1: Handle 'question' key as alternative to 'text'."""
        raw = json.dumps(
            {
                "type": "elicitation_dialog",
                "question_id": "q_400",
                "questions": [
                    {
                        "question": "Which database?",
                        "options": [
                            {"label": "PostgreSQL"},
                            {"label": "SQLite"},
                        ],
                    }
                ],
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.QUESTION
        assert msg.question_text == "Which database?"
        assert msg.options == [{"label": "PostgreSQL"}, {"label": "SQLite"}]

    def test_elicitation_dialog_prefers_question_over_text(self):
        """When both 'question' and 'text' exist, prefer 'question'."""
        raw = json.dumps(
            {
                "type": "elicitation_dialog",
                "question_id": "q_500",
                "questions": [
                    {
                        "question": "From question key",
                        "text": "From text key",
                        "options": ["A"],
                    }
                ],
            }
        )
        msg = parse_claude_message(raw)
        assert msg.question_text == "From question key"


class TestParseAssistantMessage:
    def test_single_text_block(self):
        raw = json.dumps(
            {
                "type": "assistant_message",
                "content": [
                    {"type": "text", "text": "Hello world"},
                ],
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.ASSISTANT_MESSAGE
        assert msg.text == "Hello world"

    def test_multiple_text_blocks(self):
        raw = json.dumps(
            {
                "type": "assistant_message",
                "content": [
                    {"type": "text", "text": "Part 1. "},
                    {"type": "tool_use", "id": "tu_1"},
                    {"type": "text", "text": "Part 2."},
                ],
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.ASSISTANT_MESSAGE
        assert msg.text == "Part 1. Part 2."

    def test_no_text_blocks(self):
        raw = json.dumps(
            {
                "type": "assistant_message",
                "content": [
                    {"type": "tool_use", "id": "tu_1"},
                ],
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.ASSISTANT_MESSAGE
        assert msg.text == ""

    def test_empty_content(self):
        raw = json.dumps(
            {
                "type": "assistant_message",
                "content": [],
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.ASSISTANT_MESSAGE
        assert msg.text == ""


class TestParseResult:
    def test_result(self):
        raw = json.dumps(
            {
                "type": "result",
                "result": "Task completed successfully.",
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.RESULT
        assert msg.raw == raw

    def test_result_with_text(self):
        raw = json.dumps(
            {
                "type": "result",
                "result": "Done.",
                "text": "Summary here",
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.RESULT


class TestParseUnknown:
    def test_unknown_type(self):
        raw = json.dumps({"type": "some_future_type", "data": 42})
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.UNKNOWN
        assert msg.raw == raw

    def test_invalid_json(self):
        raw = "this is not json"
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.UNKNOWN
        assert msg.raw == raw

    def test_empty_line(self):
        msg = parse_claude_message("")
        assert msg.msg_type == ClaudeMessageType.UNKNOWN

    def test_stream_event_non_text_delta(self):
        raw = json.dumps(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_start",
                },
            }
        )
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.UNKNOWN


# ── ClaudeMessage dataclass defaults ───────────────────────────────


class TestClaudeMessageDefaults:
    def test_defaults(self):
        msg = ClaudeMessage(msg_type=ClaudeMessageType.UNKNOWN, raw="{}")
        assert msg.text is None
        assert msg.tool_name is None
        assert msg.tool_use_id is None
        assert msg.tool_input is None
        assert msg.question_id is None
        assert msg.question_text is None
        assert msg.options is None


# ── ClaudeMessageType enum ─────────────────────────────────────────


class TestClaudeMessageType:
    def test_all_variants_exist(self):
        assert ClaudeMessageType.TEXT_DELTA
        assert ClaudeMessageType.PERMISSION_REQUEST
        assert ClaudeMessageType.QUESTION
        assert ClaudeMessageType.ASSISTANT_MESSAGE
        assert ClaudeMessageType.RESULT
        assert ClaudeMessageType.UNKNOWN


# ── ClaudeBridge.stop() tests ──────────────────────────────────────


class TestClaudeBridgeStop:
    """I2: stop() must not hang indefinitely."""

    @pytest.mark.asyncio
    async def test_stop_escalates_to_kill_on_timeout(self):
        """If SIGTERM doesn't work within timeout, use SIGKILL."""
        import asyncio
        from flow.claude_bridge import ClaudeBridge
        from unittest.mock import AsyncMock, MagicMock, patch

        bridge = ClaudeBridge()
        mock_proc = AsyncMock()
        mock_proc.returncode = None
        # wait() after kill() should succeed normally
        mock_proc.wait = AsyncMock(return_value=None)
        mock_proc.terminate = MagicMock()
        mock_proc.kill = MagicMock()
        bridge._process = mock_proc

        with patch("asyncio.wait_for", side_effect=asyncio.TimeoutError):
            await bridge.stop()

        mock_proc.terminate.assert_called_once()
        mock_proc.kill.assert_called_once()
        assert bridge._process is None

    @pytest.mark.asyncio
    async def test_stop_normal_termination(self):
        """Normal termination should not escalate to kill."""
        import asyncio
        from flow.claude_bridge import ClaudeBridge
        from unittest.mock import AsyncMock, MagicMock

        bridge = ClaudeBridge()
        mock_proc = AsyncMock()
        mock_proc.returncode = None
        mock_proc.wait = AsyncMock(return_value=0)
        mock_proc.terminate = MagicMock()
        mock_proc.kill = MagicMock()
        bridge._process = mock_proc

        await bridge.stop()

        mock_proc.terminate.assert_called_once()
        mock_proc.kill.assert_not_called()
        assert bridge._process is None
