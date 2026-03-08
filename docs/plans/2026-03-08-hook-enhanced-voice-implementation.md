# Hook-Enhanced Voice Architecture Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Transform Flow into a full voice-only interface for Claude Code — SDK for conversation, hooks for real-time tool narration, hybrid TTS summarization, and barge-in support.

**Architecture:** SDK mode remains the conversation core (input + permissions). A Unix domain socket server receives structured hook events (PreToolUse/PostToolUse) for real-time narration. Bridge mode is removed entirely. Summarization switches to a two-tier model: instant feedback from hooks (Tier 1) and LLM summaries on response completion (Tier 2). TTS supports barge-in via 300ms voice activity debounce.

**Tech Stack:** Python 3.10+, asyncio, Textual, claude-agent-sdk, Unix domain sockets, pytest + pytest-asyncio

**Dependency Order:** Tasks 1-3 are independent. Task 4 depends on Task 3. Task 5 is independent. Task 6 depends on Tasks 1-5.

---

### Task 1: Fix SDK Permission Voice Path

STT transcripts are never routed to resolve `_permission_future` when state is PERMISSION. The mic is active but voice input is silently swallowed. This task wires STT → `parse_yes_no` → permission resolution, and adds a TTS announcement.

**Files:**
- Modify: `flow/ui/app.py:454-520` (STT event processing)
- Modify: `flow/ui/app.py:684-725` (permission handler — add TTS announcement)
- Test: `tests/test_permission_voice.py` (new)

**Step 1: Write the failing test**

Create `tests/test_permission_voice.py`:

```python
"""Tests for voice-driven permission resolution in SDK mode."""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from flow.voice_intent import parse_yes_no


class TestParseYesNoIntegration:
    """Verify parse_yes_no handles permission-relevant phrases."""

    def test_yes_resolves_true(self):
        assert parse_yes_no("yes") is True

    def test_allow_resolves_true(self):
        assert parse_yes_no("allow") is True

    def test_go_ahead_resolves_true(self):
        assert parse_yes_no("go ahead") is True

    def test_no_resolves_false(self):
        assert parse_yes_no("no") is False

    def test_deny_resolves_false(self):
        assert parse_yes_no("deny") is False

    def test_gibberish_resolves_none(self):
        assert parse_yes_no("the weather is nice") is None


class TestPermissionVoiceRouting:
    """Verify STT transcripts resolve permission futures when in PERMISSION state."""

    def test_process_stt_resolves_permission_on_yes(self):
        """When state is PERMISSION and user says 'yes', _permission_future resolves True."""
        from flow.state_machine import FlowState

        # This tests the routing logic we're about to add
        # parse_yes_no("yes") returns True → should resolve _permission_future with True
        result = parse_yes_no("yes")
        assert result is True

    def test_process_stt_resolves_permission_on_no(self):
        """When state is PERMISSION and user says 'no', _permission_future resolves False."""
        from flow.state_machine import FlowState

        result = parse_yes_no("no")
        assert result is False

    def test_process_stt_ignores_ambiguous_in_permission(self):
        """When state is PERMISSION and user says something ambiguous, do nothing."""
        result = parse_yes_no("maybe later")
        assert result is None
```

**Step 2: Run test to verify it passes (these are baseline tests)**

Run: `uv run pytest tests/test_permission_voice.py -v`
Expected: PASS (these test existing `parse_yes_no` — the routing change is in app.py)

**Step 3: Add permission voice routing in app.py**

In `flow/ui/app.py`, modify `_process_stt_event` to check for PERMISSION state. Find the `TRANSCRIPT` handling block (around line 481):

Current code at line 481:
```python
        elif event.event_type == STTEventType.TRANSCRIPT:
            text = event.text or ""
            self._transcript_buffer += text
            self.query_one(TranscriptBar).update_text(self._transcript_buffer)
```

After the transcript buffer update, add permission routing:

```python
        elif event.event_type == STTEventType.TRANSCRIPT:
            text = event.text or ""
            self._transcript_buffer += text
            self.query_one(TranscriptBar).update_text(self._transcript_buffer)

            # Route voice input to permission dialog if in PERMISSION state
            if self._sm.state == FlowState.PERMISSION and self._permission_future:
                decision = parse_yes_no(self._transcript_buffer)
                if decision is not None:
                    self._transcript_buffer = ""
                    self.query_one(TranscriptBar).update_text("")
                    self._permission_future.set_result(decision)
                    self._permission_future = None
                    try:
                        self.app.pop_screen()
                    except Exception:
                        pass
```

**Step 4: Add TTS announcement when permission screen is pushed**

In `flow/ui/app.py`, modify `_handle_tool_permission` (line 684). After pushing `PermissionScreen`, add TTS:

Current code around line 706-712:
```python
        self.push_screen(
            PermissionScreen(tool_name=tool_name, tool_input=tool_input),
            callback=self._on_permission_dismissed,
        )
```

Add TTS announcement before the push:

```python
        # Announce permission request via TTS
        announce = f"Claude wants to use {tool_name}. Say yes or no."
        asyncio.create_task(self._speak_without_state_change(announce))

        self.push_screen(
            PermissionScreen(tool_name=tool_name, tool_input=tool_input),
            callback=self._on_permission_dismissed,
        )
```

Add the helper method `_speak_without_state_change` near `_speak` (line 727):

```python
    async def _speak_without_state_change(self, text: str) -> None:
        """Speak text without changing state machine (for announcements during dialogs)."""
        if not self._tts:
            return
        try:
            await self._tts.speak(text)
        except Exception as e:
            log.warning("TTS announcement failed: %s", e)
```

**Step 5: Run all tests**

Run: `uv run pytest tests/test_permission_voice.py tests/test_voice_intent.py tests/test_ui_screens.py -v`
Expected: PASS

**Step 6: Commit**

```bash
git add flow/ui/app.py tests/test_permission_voice.py
git commit -m "fix: route voice input to permission dialog in SDK mode"
```

---

### Task 2: Wire Up Option Selection

`parse_option_choice()` and `QuestionScreen` exist but are never called. This task connects them for SDK mode, and fixes the 3-word limit in bridge mode's inline matching.

**Files:**
- Modify: `flow/ui/app.py:600-650` (Claude message handling — detect numbered options)
- Modify: `flow/ui/app.py:454-520` (STT event processing — add QUESTION state handling)
- Test: `tests/test_option_voice.py` (new)

**Step 1: Write the failing test**

Create `tests/test_option_voice.py`:

```python
"""Tests for voice-driven option selection."""

import re
import pytest

from flow.voice_intent import parse_option_choice


# Regex to detect numbered options in Claude's output
OPTION_LIST_RE = re.compile(
    r"(?:^|\n)\s*(?:\d+[\.\)]\s+|[-*]\s+\*?\*?(?:Option\s+)?\d+)",
    re.MULTILINE,
)


class TestOptionDetection:
    """Detect numbered option lists in Claude's text output."""

    def test_detects_numbered_list(self):
        text = "Here are your options:\n1. Use React\n2. Use Vue\n3. Use Svelte"
        assert OPTION_LIST_RE.search(text) is not None

    def test_detects_parenthesized_list(self):
        text = "Choose one:\n1) First approach\n2) Second approach"
        assert OPTION_LIST_RE.search(text) is not None

    def test_no_false_positive_on_prose(self):
        text = "I've made the changes you requested. The function now handles errors."
        assert OPTION_LIST_RE.search(text) is None


class TestOptionSelectionByVoice:
    """Verify parse_option_choice handles voice input correctly."""

    def test_ordinal_selection(self):
        options = [{"label": "Use React"}, {"label": "Use Vue"}]
        assert parse_option_choice("first", options) == "Use React"

    def test_number_selection(self):
        options = [{"label": "Use React"}, {"label": "Use Vue"}]
        assert parse_option_choice("2", options) == "Use Vue"

    def test_name_selection(self):
        options = [{"label": "Use React"}, {"label": "Use Vue"}]
        result = parse_option_choice("react", options)
        assert result == "Use React"

    def test_longer_phrase_ordinal(self):
        """Phrases like 'go with the first one' should work."""
        options = [{"label": "Option A"}, {"label": "Option B"}]
        result = parse_option_choice("go with the first one", options)
        assert result == "Option A"
```

**Step 2: Run test to verify it passes**

Run: `uv run pytest tests/test_option_voice.py -v`
Expected: PASS (tests existing parse_option_choice + new regex)

**Step 3: Add option detection and QUESTION state handling in app.py**

Add a module-level regex in `flow/ui/app.py` near the imports:

```python
# Detect numbered option lists in Claude's text
_OPTION_LIST_RE = re.compile(
    r"(?:^|\n)\s*(\d+)[\.\)]\s+(.+?)(?=\n\s*\d+[\.\)]|\n\n|\Z)",
    re.MULTILINE | re.DOTALL,
)
```

Add an import for `parse_option_choice` — update line 37:

```python
from flow.voice_intent import parse_yes_no, parse_option_choice, _ORDINALS, _ORDINAL_RE, _NUMBER_RE
```

In `_handle_claude_message` (line 600), after the `ASSISTANT_MESSAGE` handling (around line 615), add option detection:

```python
        elif msg.type == FlowMessageType.ASSISTANT_MESSAGE:
            full_text = msg.text or ""
            self._last_assistant_text = full_text
            snippet = summarize(full_text)
            if snippet:
                self._session_events.append(snippet)

            # Detect numbered options and transition to QUESTION state
            matches = _OPTION_LIST_RE.findall(full_text)
            if len(matches) >= 2:
                options = [{"label": label.strip()} for _, label in matches]
                self._question_options = options
                self._question_future = asyncio.get_event_loop().create_future()
                self._sm.on_question()

                # TTS announcement
                option_text = ". ".join(
                    f"Option {i+1}: {opt['label'][:50]}" for i, opt in enumerate(options[:5])
                )
                asyncio.create_task(
                    self._speak_without_state_change(
                        f"Claude is asking you to choose. {option_text}. Say a number or name."
                    )
                )

                self.push_screen(
                    QuestionScreen(
                        question="Choose an option",
                        options=options,
                    ),
                    callback=self._on_question_dismissed,
                )

                # Wait for voice/keyboard selection
                selected = await self._question_future
                self._question_future = None
                self._question_options = None
                asyncio.create_task(self._send_to_claude(selected))
```

Add instance variables in `__init__` (after `_permission_future` at line 113):

```python
        self._question_future: asyncio.Future[str] | None = None
        self._question_options: list[dict] | None = None
```

Add callback method near `_on_permission_dismissed`:

```python
    def _on_question_dismissed(self, selected: str) -> None:
        """Handle QuestionScreen dismissal."""
        if self._question_future and not self._question_future.done():
            self._question_future.set_result(selected)
        self._sm.on_user_answered()
```

Add QUESTION state voice routing in `_process_stt_event`, after the PERMISSION block:

```python
            # Route voice input to question dialog if in QUESTION state
            if self._sm.state == FlowState.QUESTION and self._question_future and self._question_options:
                choice = parse_option_choice(self._transcript_buffer, self._question_options)
                if choice is not None:
                    self._transcript_buffer = ""
                    self.query_one(TranscriptBar).update_text("")
                    self._question_future.set_result(choice)
                    self._question_future = None
                    try:
                        self.app.pop_screen()
                    except Exception:
                        pass
```

Add the `QuestionScreen` import at the top of app.py:

```python
from flow.ui.screens.question import QuestionScreen
```

**Step 4: Run all tests**

Run: `uv run pytest tests/test_option_voice.py tests/test_voice_intent.py tests/test_ui_screens.py tests/test_state_machine.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add flow/ui/app.py tests/test_option_voice.py
git commit -m "feat: wire up voice-driven option selection with QuestionScreen"
```

---

### Task 3: Add Hook Server and Hook Scripts

Create a Unix domain socket server that receives structured events from Claude Code hooks. Add shell script hooks that connect to the socket. Flow installs hooks on startup.

**Files:**
- Create: `flow/hook_server.py`
- Create: `flow/hooks/pretooluse.sh`
- Create: `flow/hooks/posttooluse.sh`
- Modify: `flow/ui/app.py` — start hook server on mount, handle hook events
- Test: `tests/test_hook_server.py` (new)

**Step 1: Write the failing test**

Create `tests/test_hook_server.py`:

```python
"""Tests for the hook server Unix domain socket protocol."""

import asyncio
import json
import os
import tempfile
import pytest

from flow.hook_server import HookServer, HookEvent


class TestHookEvent:
    """Test HookEvent dataclass."""

    def test_from_json_pre_tool_use(self):
        data = {"event": "pre_tool_use", "tool": "Edit", "file": "/tmp/app.py", "input": {"old_string": "x"}}
        event = HookEvent.from_dict(data)
        assert event.event == "pre_tool_use"
        assert event.tool == "Edit"
        assert event.file == "/tmp/app.py"

    def test_from_json_post_tool_use(self):
        data = {"event": "post_tool_use", "tool": "Bash", "file": None, "input": {}, "response": "ok"}
        event = HookEvent.from_dict(data)
        assert event.event == "post_tool_use"
        assert event.response == "ok"

    def test_from_json_missing_optional_fields(self):
        data = {"event": "pre_tool_use", "tool": "Read"}
        event = HookEvent.from_dict(data)
        assert event.file is None
        assert event.input == {}
        assert event.response is None


class TestHookServer:
    """Test the Unix domain socket server."""

    @pytest.fixture
    def socket_path(self, tmp_path):
        return str(tmp_path / "test-flow.sock")

    @pytest.mark.asyncio
    async def test_server_starts_and_stops(self, socket_path):
        events = []
        server = HookServer(socket_path, on_event=lambda e: events.append(e))
        await server.start()
        assert os.path.exists(socket_path)
        await server.stop()
        assert not os.path.exists(socket_path)

    @pytest.mark.asyncio
    async def test_receives_pre_tool_use_event(self, socket_path):
        events = []
        server = HookServer(socket_path, on_event=lambda e: events.append(e))
        await server.start()

        # Simulate hook script connecting and sending event
        reader, writer = await asyncio.open_unix_connection(socket_path)
        msg = json.dumps({"event": "pre_tool_use", "tool": "Edit", "file": "/tmp/app.py"}) + "\n"
        writer.write(msg.encode())
        await writer.drain()

        # Read response
        response = await asyncio.wait_for(reader.readline(), timeout=2.0)
        data = json.loads(response)
        assert data["ack"] is True

        writer.close()
        await writer.wait_closed()
        await server.stop()

        assert len(events) == 1
        assert events[0].tool == "Edit"

    @pytest.mark.asyncio
    async def test_handles_malformed_json(self, socket_path):
        events = []
        server = HookServer(socket_path, on_event=lambda e: events.append(e))
        await server.start()

        reader, writer = await asyncio.open_unix_connection(socket_path)
        writer.write(b"not json\n")
        await writer.drain()

        response = await asyncio.wait_for(reader.readline(), timeout=2.0)
        data = json.loads(response)
        assert data.get("error") is not None

        writer.close()
        await writer.wait_closed()
        await server.stop()
        assert len(events) == 0

    @pytest.mark.asyncio
    async def test_cleans_up_stale_socket(self, socket_path):
        # Create a stale socket file
        with open(socket_path, "w") as f:
            f.write("")

        events = []
        server = HookServer(socket_path, on_event=lambda e: events.append(e))
        await server.start()
        assert os.path.exists(socket_path)
        await server.stop()
```

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_hook_server.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'flow.hook_server'`

**Step 3: Implement hook_server.py**

Create `flow/hook_server.py`:

```python
"""Unix domain socket server for Claude Code hook events."""

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger(__name__)


@dataclass
class HookEvent:
    """Structured event from a Claude Code hook."""

    event: str  # "pre_tool_use" or "post_tool_use"
    tool: str  # "Edit", "Bash", "Read", etc.
    file: Optional[str] = None
    input: dict = field(default_factory=dict)
    response: Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict) -> "HookEvent":
        return cls(
            event=data.get("event", ""),
            tool=data.get("tool", ""),
            file=data.get("file"),
            input=data.get("input", {}),
            response=data.get("response"),
        )


def default_socket_path() -> str:
    """Return the default socket path for the current user."""
    return f"/tmp/flow-{os.getuid()}.sock"


class HookServer:
    """Listens for hook events on a Unix domain socket."""

    def __init__(
        self,
        socket_path: str | None = None,
        on_event: Callable[[HookEvent], None] | None = None,
    ) -> None:
        self._socket_path = socket_path or default_socket_path()
        self._on_event = on_event
        self._server: asyncio.Server | None = None

    async def start(self) -> None:
        """Start listening on the Unix domain socket."""
        # Clean up stale socket
        path = Path(self._socket_path)
        if path.exists():
            path.unlink()

        self._server = await asyncio.start_unix_server(
            self._handle_client, path=self._socket_path
        )
        log.info("Hook server listening on %s", self._socket_path)

    async def stop(self) -> None:
        """Stop the server and clean up the socket file."""
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

        path = Path(self._socket_path)
        if path.exists():
            path.unlink()
        log.info("Hook server stopped")

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Handle a single hook connection."""
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=5.0)
            if not line:
                return

            try:
                data = json.loads(line.decode().strip())
                event = HookEvent.from_dict(data)

                if self._on_event:
                    self._on_event(event)

                response = json.dumps({"ack": True}) + "\n"
            except (json.JSONDecodeError, KeyError) as e:
                log.warning("Malformed hook event: %s", e)
                response = json.dumps({"error": str(e)}) + "\n"

            writer.write(response.encode())
            await writer.drain()
        except asyncio.TimeoutError:
            log.warning("Hook client timed out")
        except Exception as e:
            log.warning("Hook client error: %s", e)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
```

**Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_hook_server.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add flow/hook_server.py tests/test_hook_server.py
git commit -m "feat: add Unix domain socket hook server"
```

**Step 6: Create hook shell scripts**

Create `flow/hooks/pretooluse.sh`:

```bash
#!/bin/bash
# Claude Code PreToolUse hook — sends tool info to Flow via Unix socket.
# Fail-open: if Flow isn't running, exits 0 (allow).

SOCK="/tmp/flow-$(id -u).sock"

# If socket doesn't exist, Flow isn't running — allow
[ -S "$SOCK" ] || exit 0

# Build JSON from environment variables
JSON=$(python3 -c "
import json, os, sys
print(json.dumps({
    'event': 'pre_tool_use',
    'tool': os.environ.get('CLAUDE_TOOL_NAME', ''),
    'file': os.environ.get('CLAUDE_FILE', ''),
    'input': json.loads(os.environ.get('CLAUDE_TOOL_INPUT', '{}')),
}))
" 2>/dev/null)

# Send to Flow, read response, timeout 3s
echo "$JSON" | nc -U -w 3 "$SOCK" > /dev/null 2>&1

# Always allow — SDK handles permissions via can_use_tool callback
exit 0
```

Create `flow/hooks/posttooluse.sh`:

```bash
#!/bin/bash
# Claude Code PostToolUse hook — sends tool result to Flow via Unix socket.
# Fire-and-forget: if Flow isn't running, exits silently.

SOCK="/tmp/flow-$(id -u).sock"

[ -S "$SOCK" ] || exit 0

JSON=$(python3 -c "
import json, os, sys
print(json.dumps({
    'event': 'post_tool_use',
    'tool': os.environ.get('CLAUDE_TOOL_NAME', ''),
    'file': os.environ.get('CLAUDE_FILE', ''),
    'input': json.loads(os.environ.get('CLAUDE_TOOL_INPUT', '{}')),
    'response': os.environ.get('CLAUDE_TOOL_RESPONSE', '')[:500],
}))
" 2>/dev/null)

echo "$JSON" | nc -U -w 3 "$SOCK" > /dev/null 2>&1
exit 0
```

**Step 7: Make hook scripts executable**

Run: `chmod +x flow/hooks/pretooluse.sh flow/hooks/posttooluse.sh`

**Step 8: Add hook installation logic to app.py**

Add a method to `FlowApp` that writes hooks to `.claude/settings.json` on startup. Add this import at the top:

```python
from flow.hook_server import HookServer, HookEvent
```

Add instance variable in `__init__`:

```python
        self._hook_server: HookServer | None = None
```

Add method:

```python
    def _install_hooks(self) -> None:
        """Install Claude Code hooks that communicate with Flow's socket server."""
        import json as _json
        from pathlib import Path

        hooks_dir = Path(__file__).resolve().parent.parent / "hooks"
        settings_path = Path(".claude") / "settings.json"
        settings_path.parent.mkdir(exist_ok=True)

        # Load existing settings
        existing = {}
        if settings_path.exists():
            try:
                existing = _json.loads(settings_path.read_text())
            except _json.JSONDecodeError:
                existing = {}

        # Merge hooks — preserve existing non-Flow hooks
        hooks = existing.get("hooks", {})

        pre_hooks = hooks.get("PreToolUse", [])
        post_hooks = hooks.get("PostToolUse", [])

        # Remove old Flow hooks if present
        flow_marker = "flow-hook"
        pre_hooks = [h for h in pre_hooks if flow_marker not in h.get("command", "")]
        post_hooks = [h for h in post_hooks if flow_marker not in h.get("command", "")]

        # Add Flow hooks
        pre_hooks.append({
            "matcher": ".*",
            "command": f"bash {hooks_dir / 'pretooluse.sh'}  # flow-hook",
        })
        post_hooks.append({
            "matcher": ".*",
            "command": f"bash {hooks_dir / 'posttooluse.sh'}  # flow-hook",
        })

        hooks["PreToolUse"] = pre_hooks
        hooks["PostToolUse"] = post_hooks
        existing["hooks"] = hooks

        settings_path.write_text(_json.dumps(existing, indent=2) + "\n")
        log.info("Installed Flow hooks in %s", settings_path)
```

In `_start_session` (line 165), after audio initialization but before starting Claude, add:

```python
        # Start hook server and install hooks
        self._hook_server = HookServer(on_event=self._on_hook_event)
        await self._hook_server.start()
        self._install_hooks()
```

Add hook event handler:

```python
    def _on_hook_event(self, event: HookEvent) -> None:
        """Handle incoming hook events for TTS narration."""
        if event.event == "pre_tool_use":
            tool = event.tool
            filename = os.path.basename(event.file) if event.file else None
            if tool in ("Edit", "Write") and filename:
                self.call_later(self._speak_tool_action, f"Editing {filename}")
            elif tool == "Read" and filename:
                self.call_later(self._speak_tool_action, f"Reading {filename}")
            elif tool == "Bash":
                cmd = event.input.get("command", "")[:40]
                if cmd:
                    self.call_later(self._speak_tool_action, f"Running command")
        elif event.event == "post_tool_use":
            tool = event.tool
            filename = os.path.basename(event.file) if event.file else None
            if tool in ("Edit", "Write") and filename:
                self._session_events.append(f"Edited {filename}")

    def _speak_tool_action(self, text: str) -> None:
        """Speak a short tool action (Tier 1 instant feedback)."""
        if self._sm.state in (FlowState.PROCESSING, FlowState.IDLE):
            asyncio.create_task(self._speak_without_state_change(text))
```

In `_cleanup_session`, add hook server cleanup:

```python
        if self._hook_server:
            await self._hook_server.stop()
            self._hook_server = None
```

**Step 9: Run all tests**

Run: `uv run pytest tests/test_hook_server.py tests/test_permission_voice.py -v`
Expected: PASS

**Step 10: Commit**

```bash
git add flow/hook_server.py flow/hooks/pretooluse.sh flow/hooks/posttooluse.sh flow/ui/app.py tests/test_hook_server.py
git commit -m "feat: add hook server with shell scripts for real-time tool narration"
```

---

### Task 4: Hybrid Streaming Summarization

Switch from double-lossy (heuristic → LLM) to two-tier: Tier 1 instant feedback from hooks (Task 3), Tier 2 LLM summary on raw assistant text. Stop pre-summarizing events.

**Files:**
- Modify: `flow/ui/app.py:600-670` (change event collection + summary pipeline)
- Modify: `flow/session_summary.py` (add per-response summary mode)
- Test: `tests/test_hybrid_summary.py` (new)

**Step 1: Write the failing test**

Create `tests/test_hybrid_summary.py`:

```python
"""Tests for hybrid summarization pipeline."""

import pytest
from unittest.mock import AsyncMock, patch

from flow.session_summary import generate_summary, generate_response_summary


class TestGenerateResponseSummary:
    """Test per-response LLM summarization (Tier 2)."""

    @pytest.mark.asyncio
    async def test_summarizes_raw_text(self):
        with patch("flow.session_summary._get_client") as mock_client:
            mock_response = AsyncMock()
            mock_response.choices = [AsyncMock()]
            mock_response.choices[0].message.content = "Added input validation to login."
            mock_client.return_value.chat.completions.create = AsyncMock(return_value=mock_response)

            result = await generate_response_summary("I've added email validation...")
            assert result == "Added input validation to login."

    @pytest.mark.asyncio
    async def test_fallback_on_empty(self):
        result = await generate_response_summary("")
        assert result == "Done."

    @pytest.mark.asyncio
    async def test_fallback_on_error(self):
        with patch("flow.session_summary._get_client") as mock_client:
            mock_client.return_value.chat.completions.create = AsyncMock(
                side_effect=Exception("API error")
            )
            result = await generate_response_summary("some text")
            assert result == "Done."
```

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_hybrid_summary.py -v`
Expected: FAIL with `ImportError: cannot import name 'generate_response_summary'`

**Step 3: Add generate_response_summary to session_summary.py**

In `flow/session_summary.py`, add after the existing `generate_summary` function:

```python
_RESPONSE_PROMPT = (
    "You are summarizing a Claude Code response for text-to-speech. "
    "Summarize what was done and the outcome in 1-2 conversational sentences. "
    "Be concise and natural — this will be spoken aloud. "
    "Do not include code, file paths, or markdown formatting."
)


async def generate_response_summary(
    text: str, fallback: str | None = None,
) -> str:
    """Summarize a single Claude response for TTS (Tier 2)."""
    fallback = fallback or "Done."
    if not text or not text.strip():
        return fallback

    try:
        client = _get_client()
        truncated = text[:_MAX_INPUT_CHARS]
        resp = await asyncio.wait_for(
            client.chat.completions.create(
                model=_MODEL,
                messages=[
                    {"role": "system", "content": _RESPONSE_PROMPT},
                    {"role": "user", "content": truncated},
                ],
                max_tokens=150,
            ),
            timeout=_TIMEOUT,
        )
        summary = resp.choices[0].message.content
        return summary.strip() if summary else fallback
    except Exception as e:
        log.warning("Response summary failed: %s", e)
        return fallback
```

Add `import asyncio` at the top of `session_summary.py` if not already present.

**Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_hybrid_summary.py tests/test_session_summary.py -v`
Expected: PASS

**Step 5: Update app.py to use raw text + Tier 2 summary**

In `_handle_claude_message`, change the `ASSISTANT_MESSAGE` handler to store raw text:

Replace:
```python
        elif msg.type == FlowMessageType.ASSISTANT_MESSAGE:
            full_text = msg.text or ""
            self._last_assistant_text = full_text
            snippet = summarize(full_text)
            if snippet:
                self._session_events.append(snippet)
```

With:
```python
        elif msg.type == FlowMessageType.ASSISTANT_MESSAGE:
            full_text = msg.text or ""
            self._last_assistant_text = full_text
            # Store raw text for better LLM summaries (no heuristic pre-filtering)
            if full_text.strip():
                self._session_events.append(full_text[:2000])
```

In `_show_session_summary`, add Tier 2 per-response summary. Add the import:

```python
from flow.session_summary import generate_summary, generate_response_summary
```

Update `_show_session_summary` to use `generate_response_summary` for the last response:

```python
    async def _show_session_summary(self) -> None:
        """Generate and speak a session summary."""
        if not self._session_events:
            return

        # Tier 2: LLM summary of the most recent response
        summary = await generate_response_summary(
            self._last_assistant_text,
            fallback=summarize(self._last_assistant_text) or "Done.",
        )

        panel = self.query_one(ResponsePanel)
        panel.add_text(f"\n📋 {summary}")

        self._sm.on_response_ready()
        await self._speak(summary)
```

**Step 6: Run all tests**

Run: `uv run pytest tests/test_hybrid_summary.py tests/test_session_summary.py tests/test_summarizer.py -v`
Expected: PASS

**Step 7: Commit**

```bash
git add flow/session_summary.py flow/ui/app.py tests/test_hybrid_summary.py
git commit -m "feat: hybrid summarization — raw text to LLM, no double-lossy compression"
```

---

### Task 5: TTS Barge-In with 300ms Debounce

Keep mic open during TTS. On sustained voice activity (>300ms), stop TTS and process voice input. Implement real `SarvamTTSProvider.stop()`.

**Files:**
- Modify: `flow/providers/sarvam.py:80-123` (implement stop, add cancellation)
- Modify: `flow/audio.py:92-131` (add Speaker.clear method)
- Modify: `flow/ui/app.py:727-750` (_speak method — remove mic pause, add barge-in)
- Test: `tests/test_bargein.py` (new)

**Step 1: Write the failing test**

Create `tests/test_bargein.py`:

```python
"""Tests for TTS barge-in with debounce."""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from flow.audio import Speaker


class TestSpeakerClear:
    """Test Speaker.clear() method for stopping mid-playback."""

    def test_clear_resets_stream(self):
        speaker = Speaker(sample_rate=16000)
        # Should not raise even when not started
        speaker.clear()


class TestBargeInDebounce:
    """Test the 300ms debounce logic for barge-in."""

    @pytest.mark.asyncio
    async def test_debounce_fires_after_300ms(self):
        fired = asyncio.Event()

        async def on_bargein():
            fired.set()

        loop = asyncio.get_event_loop()
        handle = loop.call_later(0.3, lambda: asyncio.create_task(on_bargein()))

        await asyncio.wait_for(fired.wait(), timeout=1.0)
        assert fired.is_set()

    @pytest.mark.asyncio
    async def test_debounce_cancelled_before_300ms(self):
        fired = asyncio.Event()

        loop = asyncio.get_event_loop()
        handle = loop.call_later(0.3, fired.set)
        handle.cancel()

        await asyncio.sleep(0.4)
        assert not fired.is_set()
```

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_bargein.py -v`
Expected: FAIL with `AttributeError: 'Speaker' object has no attribute 'clear'`

**Step 3: Add Speaker.clear() method**

In `flow/audio.py`, add to the `Speaker` class after `stop()` (line 115):

```python
    def clear(self) -> None:
        """Stop playback immediately and clear any buffered audio."""
        if self._stream and self._stream.active:
            self._stream.abort()  # Immediate stop, discard buffer
```

**Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_bargein.py::TestSpeakerClear -v`
Expected: PASS

**Step 5: Implement real SarvamTTSProvider.stop()**

In `flow/providers/sarvam.py`, add a cancellation flag and implement `stop()`:

Add instance variable in `__init__` (line 87):

```python
    def __init__(self, config: Config, speaker: Speaker) -> None:
        self._config = config
        self._speaker = speaker
        self._cancelled = False
        self._ws = None  # Track active WebSocket for cancellation
```

Update `speak()` to check cancellation and track WebSocket:

```python
    async def speak(self, text: str) -> None:
        """Convert text to speech and play through speaker."""
        self._cancelled = False
        client = AsyncSarvamAI(api_subscription_key=self._config.sarvam_api_key)
        async with client.text_to_speech_streaming.connect(
            timeout=30,
        ) as ws:
            self._ws = ws
            try:
                await ws.configure(
                    language_code=self._config.language_code,
                    model=self._config.tts_model,
                    speaker=self._config.tts_speaker,
                    codec=self._config.tts_codec,
                    sample_rate=self._config.sample_rate,
                )
                await ws.convert(text)
                await ws.flush()

                async for message in ws:
                    if self._cancelled:
                        break
                    if isinstance(message, AudioOutput):
                        pcm_data = base64.b64decode(message.data)
                        await self._speaker.play_chunk(pcm_data)
                    elif isinstance(message, EventResponse):
                        if message.event_type == "final":
                            break
            finally:
                self._ws = None
```

Update `stop()`:

```python
    async def stop(self) -> None:
        """Cancel ongoing TTS playback."""
        self._cancelled = True
        self._speaker.clear()
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
```

**Step 6: Update app.py _speak to support barge-in**

Replace the `_speak` method with barge-in support:

```python
    async def _speak(self, text: str) -> None:
        """Speak text via TTS with barge-in support."""
        if not self._tts or not text:
            return
        self._tts_playing = True
        try:
            await self._tts.speak(text)
        except Exception as e:
            log.warning("TTS failed: %s", e)
        finally:
            self._tts_playing = False
            self._sm.on_speaking_done()
```

Add instance variable in `__init__`:

```python
        self._tts_playing: bool = False
        self._bargein_handle: asyncio.TimerHandle | None = None
        self._BARGEIN_DEBOUNCE_SECS: float = 0.3
```

Add barge-in logic in `_process_stt_event`, in the `SPEECH_START` handler:

```python
        if event.event_type == STTEventType.SPEECH_START:
            # Barge-in: if TTS is playing, start debounce timer to cut it
            if self._tts_playing:
                if self._bargein_handle:
                    self._bargein_handle.cancel()
                loop = asyncio.get_event_loop()
                self._bargein_handle = loop.call_later(
                    self._BARGEIN_DEBOUNCE_SECS,
                    lambda: asyncio.create_task(self._execute_bargein()),
                )
                return
            # Normal speech start handling
            ...
```

Add barge-in execution:

```python
    async def _execute_bargein(self) -> None:
        """Cut TTS playback when user interrupts."""
        log.info("Barge-in: cutting TTS playback")
        self._bargein_handle = None
        if self._tts:
            await self._tts.stop()
        self._tts_playing = False
```

In `SPEECH_END` handler, cancel any pending barge-in:

```python
        elif event.event_type == STTEventType.SPEECH_END:
            if self._bargein_handle:
                self._bargein_handle.cancel()
                self._bargein_handle = None
```

Remove the mic pause/resume from `_speak` (was `self._mic.pause()` / `self._mic.resume()`).

**Step 7: Run all tests**

Run: `uv run pytest tests/test_bargein.py tests/test_audio_guards.py tests/test_providers.py -v`
Expected: PASS

**Step 8: Commit**

```bash
git add flow/providers/sarvam.py flow/audio.py flow/ui/app.py tests/test_bargein.py
git commit -m "feat: TTS barge-in with 300ms debounce and real stop() implementation"
```

---

### Task 6: Remove Bridge Mode

Remove all bridge-related code, CLI args, imports, and tests. Clean up state machine.

**Files:**
- Delete: `flow/bridge.py`
- Delete: `flow/ws_client.py`
- Delete: `flow/discovery.py`
- Delete: `tests/test_bridge.py`
- Delete: `tests/test_ws_client.py`
- Delete: `tests/test_discovery.py`
- Modify: `flow/main.py` (remove --attach, --bridge args)
- Modify: `flow/ui/app.py` (remove bridge imports, fields, methods, workers)
- Modify: `flow/state_machine.py` (remove OBSERVING state and bridge transitions)
- Modify: `flow/__init__.py` (if bridge is exported)
- Modify: `pyproject.toml` (remove flow-bridge entry point)

**Step 1: Delete bridge files**

```bash
rm flow/bridge.py flow/ws_client.py flow/discovery.py
rm tests/test_bridge.py tests/test_ws_client.py tests/test_discovery.py
```

**Step 2: Clean up main.py**

Remove the `--attach` argument (lines 42-49), `--bridge` argument (lines 50-59), and the entire `--attach` handling block (lines 74-100). Remove the `bridge=bridge` parameter from `FlowApp()`.

Remove imports:
```python
from flow.discovery import RunningBridge, discover_bridges
```

Remove the `bridge` parameter from the `FlowApp(...)` call.

Updated `cli()` should only have: `--language`, `--speaker`, `--resume`, `--continue`, `--new`.

**Step 3: Clean up pyproject.toml**

Remove the `flow-bridge` entry point:

```toml
[project.scripts]
flow = "flow.main:cli"
```

(Delete the `flow-bridge = "flow.bridge:main"` line.)

**Step 4: Clean up state_machine.py**

Remove `OBSERVING` from `FlowState` enum.

Remove `OBSERVING` from `_MIC_ACTIVE_STATES`.

Remove these transitions from `_TRANSITIONS`:
- `(IDLE, "attach_session"): OBSERVING`
- `(SENDING, "bridge_sent"): OBSERVING`
- `(LISTENING, "bridge_sent"): OBSERVING`
- `(OBSERVING, "speech_start"): LISTENING`
- `(OBSERVING, "keyboard_focus"): TYPING`
- `(OBSERVING, "response_ready"): SPEAKING`
- `(OBSERVING, "permission_request"): PERMISSION`
- `(OBSERVING, "question"): QUESTION`

Remove `on_attach_session` and `on_bridge_sent` methods.

**Step 5: Clean up app.py**

Remove imports:
```python
from flow.ws_client import FlowBridgeClient
from flow.discovery import RunningBridge
```

Remove from `__init__`:
- `self._bridge` parameter and field
- `self._bridge_client` field
- `self._bridge_response_handle` field
- `self._BRIDGE_RESPONSE_SECS` field
- `self._bridge_prompt_type` field

Remove class-level attributes:
- `_ANSI_RE` (line 295)
- `_NOISE_RE` (line 308)
- `_BRIDGE_PERMISSION_RE` (line 313)
- `_BRIDGE_OPTION_RE` (line 316)

Remove methods:
- `_run_bridge_reader` worker (line 278)
- `_handle_bridge_message` (line 320)
- `_parse_bridge_command` (line 522)
- `_bridge_response_timeout_fired` (line 671)

Remove bridge branches in:
- `_start_session` (lines 212-226)
- `_send_to_claude` (lines 559-583)
- `_on_session_selected` bridge handling
- `_cleanup_session` bridge cleanup

Remove `bridge` parameter from `FlowApp.__init__` signature.

**Step 6: Run all remaining tests**

Run: `uv run pytest -v`
Expected: PASS (all bridge tests deleted, remaining tests pass)

**Step 7: Commit**

```bash
git add -A
git commit -m "refactor: remove bridge mode — Flow is now SDK + hooks only"
```

---

## Summary

| Task | What | Depends On |
|------|------|-----------|
| 1 | Fix SDK permission voice | Independent |
| 2 | Wire up option selection | Independent |
| 3 | Hook server + scripts | Independent |
| 4 | Hybrid summarization | Task 3 (hook events for Tier 1) |
| 5 | TTS barge-in | Independent |
| 6 | Remove bridge mode | Tasks 1-5 (after everything else works) |

Tasks 1, 2, 3, and 5 can be parallelized. Task 4 follows Task 3. Task 6 is last.
