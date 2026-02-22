# Flow v2 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace Flow's headless subprocess approach with claude-agent-sdk + Textual TUI, with pluggable STT/TTS providers.

**Architecture:** FlowApp (Textual) orchestrates voice I/O via pluggable STT/TTS providers and Claude communication via claude-agent-sdk. Modals handle permissions and questions. State machine extended with TYPING state.

**Tech Stack:** Python 3.10+, claude-agent-sdk 0.1.39, Textual 8.0, Sarvam AI (default provider), sounddevice, numpy

---

### Task 1: Provider Interfaces and Sarvam Implementations

Extract STT/TTS into pluggable provider interfaces. Move Sarvam-specific code behind these interfaces.

**Files:**
- Create: `flow/providers/__init__.py`
- Create: `flow/providers/base.py`
- Create: `flow/providers/sarvam.py`
- Test: `tests/test_providers.py`
- Existing reference: `flow/stt.py`, `flow/tts.py`, `flow/audio.py`

**Step 1: Write the failing tests**

```python
# tests/test_providers.py
"""Tests for provider interfaces and Sarvam implementations."""

from flow.providers.base import STTProvider, TTSProvider


class TestSTTProviderProtocol:
    """Verify the STTProvider protocol exists and has required methods."""

    def test_protocol_has_start(self):
        assert hasattr(STTProvider, "start")

    def test_protocol_has_stop(self):
        assert hasattr(STTProvider, "stop")


class TestTTSProviderProtocol:
    """Verify the TTSProvider protocol exists and has required methods."""

    def test_protocol_has_speak(self):
        assert hasattr(TTSProvider, "speak")

    def test_protocol_has_stop(self):
        assert hasattr(TTSProvider, "stop")
```

**Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_providers.py -v`
Expected: FAIL — module not found

**Step 3: Create provider interfaces**

```python
# flow/providers/__init__.py
"""Pluggable STT/TTS provider interfaces."""

from flow.providers.base import STTProvider, TTSProvider

__all__ = ["STTProvider", "TTSProvider"]
```

```python
# flow/providers/base.py
"""Protocol definitions for speech providers."""

from typing import Callable, Protocol, runtime_checkable

from flow.stt import STTEvent


@runtime_checkable
class STTProvider(Protocol):
    """Speech-to-text provider interface."""

    async def start(self, on_event: Callable[[STTEvent], None]) -> None:
        """Start streaming speech recognition."""
        ...

    def stop(self) -> None:
        """Stop streaming."""
        ...


@runtime_checkable
class TTSProvider(Protocol):
    """Text-to-speech provider interface."""

    async def speak(self, text: str) -> None:
        """Convert text to speech and play it."""
        ...

    async def stop(self) -> None:
        """Stop any active speech."""
        ...
```

**Step 4: Create Sarvam provider implementations**

```python
# flow/providers/sarvam.py
"""Sarvam AI STT and TTS provider implementations."""

import base64
from typing import Callable

from sarvamai import AsyncSarvamAI, AudioOutput, EventResponse

from flow.audio import MicCapture, Speaker
from flow.config import Config
from flow.stt import STTEvent, parse_stt_event

import asyncio


class SarvamSTTProvider:
    """Sarvam AI speech-to-text streaming provider."""

    def __init__(self, config: Config, mic: MicCapture) -> None:
        self._config = config
        self._mic = mic
        self._running = False

    async def start(self, on_event: Callable[[STTEvent], None]) -> None:
        self._running = True
        client = AsyncSarvamAI(api_subscription_key=self._config.sarvam_api_key)

        async with client.speech_to_text_streaming.connect(
            model=self._config.stt_model,
            mode=self._config.stt_mode,
            language_code=self._config.language_code,
            sample_rate=self._config.sample_rate,
            high_vad_sensitivity=self._config.vad_sensitivity,
            vad_signals=True,
        ) as ws:
            send_task = asyncio.create_task(self._send_audio(ws))
            try:
                async for message in ws:
                    if not self._running:
                        break
                    event = parse_stt_event(message)
                    on_event(event)
            finally:
                self._running = False
                send_task.cancel()
                try:
                    await send_task
                except asyncio.CancelledError:
                    pass

    async def _send_audio(self, ws) -> None:
        while self._running:
            chunk = await self._mic.read_chunk()
            encoded = base64.b64encode(chunk).decode("ascii")
            await ws.transcribe(
                audio=encoded,
                encoding="audio/wav",
                sample_rate=self._config.sample_rate,
            )

    def stop(self) -> None:
        self._running = False


class SarvamTTSProvider:
    """Sarvam AI text-to-speech streaming provider."""

    def __init__(self, config: Config, speaker: Speaker) -> None:
        self._config = config
        self._speaker = speaker

    async def speak(self, text: str) -> None:
        if not text or not text.strip():
            return

        client = AsyncSarvamAI(api_subscription_key=self._config.sarvam_api_key)

        async with client.text_to_speech_streaming.connect(
            model=self._config.tts_model,
            send_completion_event=True,
        ) as ws:
            await ws.configure(
                target_language_code=self._config.language_code,
                speaker=self._config.tts_speaker,
                output_audio_codec=self._config.tts_codec,
            )
            await ws.convert(text)
            await ws.flush()

            async for message in ws:
                if isinstance(message, AudioOutput):
                    pcm_data = base64.b64decode(message.data.audio)
                    await self._speaker.play_chunk(pcm_data)
                elif isinstance(message, EventResponse):
                    if message.data.event_type == "final":
                        break

    async def stop(self) -> None:
        pass  # Sarvam WebSocket handles cleanup via context manager
```

**Step 5: Add protocol conformance tests**

```python
# Add to tests/test_providers.py

from flow.providers.sarvam import SarvamSTTProvider, SarvamTTSProvider
from flow.providers.base import STTProvider, TTSProvider


class TestSarvamProviderConformance:
    """Verify Sarvam implementations satisfy the provider protocols."""

    def test_stt_is_provider(self):
        assert issubclass(SarvamSTTProvider, STTProvider)

    def test_tts_is_provider(self):
        assert issubclass(SarvamTTSProvider, TTSProvider)
```

**Step 6: Run tests to verify pass**

Run: `uv run pytest tests/test_providers.py -v`
Expected: PASS

**Step 7: Commit**

```bash
git add flow/providers/ tests/test_providers.py
git commit -m "feat: add pluggable STT/TTS provider interfaces with Sarvam implementations"
```

---

### Task 2: Extend Config for Provider Selection

Add provider selection and Claude settings to Config.

**Files:**
- Modify: `flow/config.py`
- Modify: `tests/test_config.py` (create if needed)

**Step 1: Write the failing test**

```python
# tests/test_config.py
"""Tests for Config provider selection."""

import os
from flow.config import Config


class TestConfigProviderDefaults:
    def test_default_stt_provider(self):
        config = Config(sarvam_api_key="test")
        assert config.stt_provider == "sarvam"

    def test_default_tts_provider(self):
        config = Config(sarvam_api_key="test")
        assert config.tts_provider == "sarvam"

    def test_default_permission_mode(self):
        config = Config(sarvam_api_key="test")
        assert config.claude_permission_mode == "default"
```

**Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL — missing attributes

**Step 3: Extend Config**

Add these fields to `flow/config.py`:

```python
@dataclass
class Config:
    sarvam_api_key: str
    # Provider selection
    stt_provider: str = "sarvam"
    tts_provider: str = "sarvam"
    # Claude settings
    claude_model: str | None = None
    claude_permission_mode: str = "default"
    # Existing fields...
    stt_model: str = "saaras:v3"
    stt_mode: str = "transcribe"
    tts_model: str = "bulbul:v3"
    tts_speaker: str = "shubh"
    language_code: str = "en-IN"
    sample_rate: int = 16000
    vad_sensitivity: bool = True
    tts_codec: str = "pcm"
    feedback_delay_ms: int = 200
```

**Step 4: Run tests**

Run: `uv run pytest tests/test_config.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add flow/config.py tests/test_config.py
git commit -m "feat: extend config with provider selection and Claude settings"
```

---

### Task 3: Extend State Machine with TYPING State

Add TYPING state for keyboard input.

**Files:**
- Modify: `flow/state_machine.py`
- Modify: `tests/test_state_machine.py`

**Step 1: Write the failing tests**

```python
# Add to tests/test_state_machine.py

class TestTypingState:
    """TYPING state transitions for keyboard input."""

    def test_idle_to_typing(self):
        sm = StateMachine()
        sm.on_keyboard_focus()
        assert sm.state == FlowState.TYPING

    def test_typing_to_sending(self):
        sm = StateMachine()
        sm.on_keyboard_focus()
        sm.on_keyboard_submit()
        assert sm.state == FlowState.SENDING

    def test_typing_not_in_mic_active(self):
        sm = StateMachine()
        sm.on_keyboard_focus()
        assert not sm.is_mic_active
```

**Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_state_machine.py::TestTypingState -v`
Expected: FAIL — no TYPING state

**Step 3: Implement**

Add to `flow/state_machine.py`:
- `TYPING = "typing"` to FlowState enum
- Add transitions: `(IDLE, "keyboard_focus") -> TYPING`, `(TYPING, "keyboard_submit") -> SENDING`
- Add event methods: `on_keyboard_focus()`, `on_keyboard_submit()`
- Ensure TYPING is NOT in `_MIC_ACTIVE_STATES`

**Step 4: Run tests**

Run: `uv run pytest tests/test_state_machine.py -v`
Expected: ALL PASS (existing + new)

**Step 5: Commit**

```bash
git add flow/state_machine.py tests/test_state_machine.py
git commit -m "feat: extend state machine with TYPING state for keyboard input"
```

---

### Task 4: Claude SDK Client Wrapper

Replace ClaudeBridge with a wrapper around claude-agent-sdk.

**Files:**
- Create: `flow/claude_client.py`
- Create: `tests/test_claude_client.py`
- Existing reference: `flow/claude_bridge.py` (to be replaced)

**Step 1: Write the failing tests**

```python
# tests/test_claude_client.py
"""Tests for FlowClaudeClient SDK wrapper."""

from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from flow.claude_client import FlowClaudeClient, FlowMessage, FlowMessageType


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
```

**Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_claude_client.py -v`
Expected: FAIL — module not found

**Step 3: Implement FlowClaudeClient**

```python
# flow/claude_client.py
"""Claude Code communication via the official Agent SDK."""

import asyncio
from dataclasses import dataclass, field
from enum import Enum
from typing import AsyncIterator, Optional

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolUseBlock,
    PermissionRequestHookInput,
    PermissionResultAllow,
    PermissionResultDeny,
)


class FlowMessageType(Enum):
    TEXT_DELTA = "text_delta"
    ASSISTANT_MESSAGE = "assistant_message"
    PERMISSION_REQUEST = "permission_request"
    TOOL_USE = "tool_use"
    RESULT = "result"
    SYSTEM = "system"
    UNKNOWN = "unknown"


@dataclass
class FlowMessage:
    msg_type: FlowMessageType
    text: Optional[str] = None
    tool_name: Optional[str] = None
    tool_use_id: Optional[str] = None
    tool_input: Optional[dict] = None
    session_id: Optional[str] = None
    cost_usd: Optional[float] = None
    duration_ms: Optional[int] = None


class FlowClaudeClient:
    """Manages Claude Code via the official SDK."""

    def __init__(
        self,
        resume_session: Optional[str] = None,
        continue_session: bool = False,
        model: Optional[str] = None,
        permission_mode: Optional[str] = None,
        cwd: Optional[str] = None,
    ) -> None:
        self._resume_session = resume_session
        self._continue_session = continue_session
        self._model = model
        self._permission_mode = permission_mode
        self._cwd = cwd
        self._client: Optional[ClaudeSDKClient] = None
        self._session_id: Optional[str] = None
        self._permission_callback = None

    def set_permission_callback(self, callback):
        """Set callback for permission requests: async fn(tool_name, tool_input) -> bool."""
        self._permission_callback = callback

    async def connect(self, initial_prompt: Optional[str] = None) -> None:
        options = ClaudeAgentOptions(
            resume=self._resume_session,
            continue_conversation=self._continue_session,
            model=self._model,
            permission_mode=self._permission_mode,
            cwd=self._cwd,
            include_partial_messages=True,
        )
        self._client = ClaudeSDKClient(options)
        await self._client.connect(initial_prompt)

    async def send(self, text: str) -> None:
        if self._client is None:
            raise RuntimeError("Client not connected")
        await self._client.query(text)

    async def read_messages(self) -> AsyncIterator[FlowMessage]:
        if self._client is None:
            raise RuntimeError("Client not connected")
        async for msg in self._client.receive_messages():
            for flow_msg in self._convert(msg):
                yield flow_msg

    def _convert(self, msg) -> list[FlowMessage]:
        messages = []
        if isinstance(msg, SystemMessage):
            self._session_id = getattr(msg, "session_id", None)
            messages.append(FlowMessage(
                msg_type=FlowMessageType.SYSTEM,
                session_id=self._session_id,
            ))

        elif isinstance(msg, AssistantMessage):
            content = getattr(msg, "content", [])
            for block in content:
                if isinstance(block, TextBlock):
                    messages.append(FlowMessage(
                        msg_type=FlowMessageType.ASSISTANT_MESSAGE,
                        text=block.text,
                    ))
                elif isinstance(block, ToolUseBlock):
                    messages.append(FlowMessage(
                        msg_type=FlowMessageType.TOOL_USE,
                        tool_name=block.name,
                        tool_use_id=block.id,
                        tool_input=block.input,
                    ))

        elif isinstance(msg, StreamEvent):
            event = msg.event or {}
            delta = event.get("delta", {})
            if delta.get("type") == "text_delta":
                messages.append(FlowMessage(
                    msg_type=FlowMessageType.TEXT_DELTA,
                    text=delta.get("text", ""),
                ))

        elif isinstance(msg, ResultMessage):
            messages.append(FlowMessage(
                msg_type=FlowMessageType.RESULT,
                session_id=getattr(msg, "session_id", None),
                cost_usd=getattr(msg, "total_cost_usd", None),
                duration_ms=getattr(msg, "duration_ms", None),
            ))

        return messages

    async def interrupt(self) -> None:
        if self._client:
            self._client.interrupt()

    async def disconnect(self) -> None:
        if self._client:
            self._client.disconnect()
            self._client = None

    @property
    def session_id(self) -> Optional[str]:
        return self._session_id
```

**Step 4: Run tests**

Run: `uv run pytest tests/test_claude_client.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add flow/claude_client.py tests/test_claude_client.py
git commit -m "feat: add FlowClaudeClient wrapping claude-agent-sdk"
```

---

### Task 5: Textual TUI — Core App Shell and Styles

Build the FlowApp skeleton with layout, header, footer, and CSS.

**Files:**
- Create: `flow/ui/__init__.py`
- Create: `flow/ui/app.py`
- Create: `flow/ui/styles.tcss`
- Create: `flow/ui/widgets/__init__.py`
- Create: `flow/ui/screens/__init__.py`
- Test: `tests/test_ui_app.py`

**Step 1: Write the failing test**

```python
# tests/test_ui_app.py
"""Tests for Flow TUI application."""

import pytest
from textual.testing import AppTest

from flow.ui.app import FlowApp


class TestFlowAppStructure:
    @pytest.mark.asyncio
    async def test_app_starts(self):
        async with FlowApp().run_test() as pilot:
            assert pilot.app is not None

    @pytest.mark.asyncio
    async def test_has_header(self):
        async with FlowApp().run_test() as pilot:
            header = pilot.app.query_one("#flow-header")
            assert header is not None

    @pytest.mark.asyncio
    async def test_has_response_panel(self):
        async with FlowApp().run_test() as pilot:
            panel = pilot.app.query_one("#response-panel")
            assert panel is not None

    @pytest.mark.asyncio
    async def test_has_footer(self):
        async with FlowApp().run_test() as pilot:
            footer = pilot.app.query_one("Footer")
            assert footer is not None
```

**Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_ui_app.py -v`
Expected: FAIL

**Step 3: Implement FlowApp skeleton**

```python
# flow/ui/__init__.py
"""Flow TUI components."""

# flow/ui/widgets/__init__.py
"""Flow TUI widgets."""

# flow/ui/screens/__init__.py
"""Flow TUI modal screens."""
```

```python
# flow/ui/app.py
"""Flow TUI application — main entry point."""

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, RichLog, Static


class FlowApp(App):
    """Flow voice interface for Claude Code."""

    TITLE = "Flow"
    SUB_TITLE = "Voice Interface for Claude Code"
    CSS_PATH = "styles.tcss"

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("m", "toggle_mute", "Mute"),
        Binding("s", "show_sessions", "Sessions"),
        Binding("e", "expand_response", "Expand"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(id="flow-header")
        yield RichLog(id="response-panel", wrap=True, highlight=True)
        yield Static("Ready. Speak or type a message.", id="transcript-bar")
        yield Static("", id="status-bar")
        yield Footer()

    def action_toggle_mute(self) -> None:
        pass  # Will be wired later

    def action_show_sessions(self) -> None:
        pass  # Will be wired later

    def action_expand_response(self) -> None:
        pass  # Will be wired later
```

```tcss
/* flow/ui/styles.tcss */

Screen {
    background: $surface;
}

#response-panel {
    height: 1fr;
    border: solid $primary;
    padding: 1 2;
    scrollbar-size: 1 1;
}

#transcript-bar {
    height: 3;
    padding: 1 2;
    background: $boost;
    color: $text;
    text-style: italic;
}

#status-bar {
    height: 1;
    padding: 0 2;
    background: $primary-background;
    color: $text-muted;
}
```

**Step 4: Run tests**

Run: `uv run pytest tests/test_ui_app.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add flow/ui/ tests/test_ui_app.py
git commit -m "feat: add Textual TUI app shell with layout and styles"
```

---

### Task 6: TUI Widgets — ResponsePanel, TranscriptBar, StatusBar, AudioMeter

Build the custom widgets for the TUI.

**Files:**
- Create: `flow/ui/widgets/response_panel.py`
- Create: `flow/ui/widgets/transcript_bar.py`
- Create: `flow/ui/widgets/status_bar.py`
- Create: `flow/ui/widgets/audio_meter.py`
- Create: `flow/ui/widgets/voice_indicator.py`
- Test: `tests/test_ui_widgets.py`

**Step 1: Write the failing tests**

```python
# tests/test_ui_widgets.py
"""Tests for Flow TUI widgets."""

import pytest
from textual.testing import AppTest
from textual.app import App, ComposeResult

from flow.ui.widgets.response_panel import ResponsePanel
from flow.ui.widgets.transcript_bar import TranscriptBar
from flow.ui.widgets.status_bar import FlowStatusBar
from flow.ui.widgets.audio_meter import AudioMeter
from flow.ui.widgets.voice_indicator import VoiceIndicator


class _TestApp(App):
    """Minimal app for testing widgets."""
    def compose(self) -> ComposeResult:
        yield ResponsePanel(id="rp")
        yield TranscriptBar(id="tb")
        yield FlowStatusBar(id="sb")
        yield AudioMeter(id="am")
        yield VoiceIndicator(id="vi")


class TestResponsePanel:
    @pytest.mark.asyncio
    async def test_add_summary(self):
        async with _TestApp().run_test() as pilot:
            panel = pilot.app.query_one("#rp", ResponsePanel)
            panel.add_response("Hello from Claude", full_text="Full response here")
            # Should display without error

    @pytest.mark.asyncio
    async def test_expand_collapse(self):
        async with _TestApp().run_test() as pilot:
            panel = pilot.app.query_one("#rp", ResponsePanel)
            panel.add_response("Summary", full_text="Full detailed text")
            panel.toggle_expand()


class TestTranscriptBar:
    @pytest.mark.asyncio
    async def test_update_transcript(self):
        async with _TestApp().run_test() as pilot:
            bar = pilot.app.query_one("#tb", TranscriptBar)
            bar.update_transcript("Hello world")

    @pytest.mark.asyncio
    async def test_clear(self):
        async with _TestApp().run_test() as pilot:
            bar = pilot.app.query_one("#tb", TranscriptBar)
            bar.clear_transcript()


class TestFlowStatusBar:
    @pytest.mark.asyncio
    async def test_update_state(self):
        async with _TestApp().run_test() as pilot:
            sb = pilot.app.query_one("#sb", FlowStatusBar)
            sb.update_state("LISTENING")

    @pytest.mark.asyncio
    async def test_update_session(self):
        async with _TestApp().run_test() as pilot:
            sb = pilot.app.query_one("#sb", FlowStatusBar)
            sb.update_session("abc-123", 5200, 0.05)


class TestVoiceIndicator:
    @pytest.mark.asyncio
    async def test_set_state(self):
        async with _TestApp().run_test() as pilot:
            vi = pilot.app.query_one("#vi", VoiceIndicator)
            vi.set_state("listening")
            vi.set_state("speaking")
            vi.set_state("idle")
```

**Step 2: Run tests to verify failure**

Run: `uv run pytest tests/test_ui_widgets.py -v`
Expected: FAIL

**Step 3: Implement widgets**

Each widget is a Textual widget with reactive properties for live updates. Key implementations:

- **ResponsePanel**: extends RichLog, stores (summary, full_text) pairs, toggle_expand shows full or summary
- **TranscriptBar**: Static with reactive `transcript` text, shows microphone icon
- **FlowStatusBar**: Static showing state, session ID, token count, cost
- **AudioMeter**: Sparkline widget fed with audio RMS values
- **VoiceIndicator**: Static with animated text (pulsing dots for listening, waveform for speaking)

**Step 4: Run tests**

Run: `uv run pytest tests/test_ui_widgets.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add flow/ui/widgets/ tests/test_ui_widgets.py
git commit -m "feat: add TUI widgets — ResponsePanel, TranscriptBar, StatusBar, AudioMeter, VoiceIndicator"
```

---

### Task 7: TUI Widgets — InputBar for Keyboard Input

Build the text input widget for keyboard messages.

**Files:**
- Create: `flow/ui/widgets/input_bar.py`
- Test: `tests/test_ui_input.py`

**Step 1: Write the failing test**

```python
# tests/test_ui_input.py
"""Tests for InputBar keyboard widget."""

import pytest
from textual.testing import AppTest
from textual.app import App, ComposeResult

from flow.ui.widgets.input_bar import InputBar


class _InputTestApp(App):
    def compose(self) -> ComposeResult:
        yield InputBar(id="input")


class TestInputBar:
    @pytest.mark.asyncio
    async def test_exists(self):
        async with _InputTestApp().run_test() as pilot:
            bar = pilot.app.query_one("#input", InputBar)
            assert bar is not None

    @pytest.mark.asyncio
    async def test_submit_posts_message(self):
        async with _InputTestApp().run_test() as pilot:
            bar = pilot.app.query_one("#input", InputBar)
            messages = []
            bar.on_submit = lambda text: messages.append(text)
            # Simulate typing and submitting
```

**Step 2-5: Implement, test, commit**

InputBar wraps Textual's `Input` widget. On submit (Enter), it emits a custom message that FlowApp catches to send to Claude. The bar also shows placeholder text indicating voice/keyboard modes.

```bash
git add flow/ui/widgets/input_bar.py tests/test_ui_input.py
git commit -m "feat: add InputBar widget for keyboard message input"
```

---

### Task 8: TUI Screens — Permission and Question Modals

Build modal screens for tool approval and question/option selection.

**Files:**
- Create: `flow/ui/screens/permission.py`
- Create: `flow/ui/screens/question.py`
- Test: `tests/test_ui_screens.py`

**Step 1: Write the failing tests**

```python
# tests/test_ui_screens.py
"""Tests for TUI modal screens."""

import pytest
from flow.ui.screens.permission import PermissionScreen
from flow.ui.screens.question import QuestionScreen


class TestPermissionScreen:
    def test_creates_with_tool_info(self):
        screen = PermissionScreen(
            tool_name="Bash",
            tool_input={"command": "ls -la"},
        )
        assert screen.tool_name == "Bash"


class TestQuestionScreen:
    def test_creates_with_options(self):
        screen = QuestionScreen(
            question="Which approach?",
            options=[{"label": "Option A"}, {"label": "Option B"}],
        )
        assert len(screen.options) == 2
```

**Step 2-5: Implement, test, commit**

- **PermissionScreen**: Modal showing tool name, input preview. Buttons: Allow (y) / Deny (n). Also accepts voice "yes"/"no".
- **QuestionScreen**: Modal showing question text and numbered options. Click or voice to select.

Both screens push onto the Textual screen stack and pop when answered, returning the result.

```bash
git add flow/ui/screens/ tests/test_ui_screens.py
git commit -m "feat: add Permission and Question modal screens"
```

---

### Task 9: TUI Screen — Session Picker

Build the session list and selection screen.

**Files:**
- Create: `flow/ui/screens/session_picker.py`
- Test: `tests/test_session_picker.py`

**Step 1: Write the failing tests**

Tests that SessionPicker:
- Renders a list of sessions from `~/.claude/projects/`
- Has "New Session" option
- Returns selected session ID or None for new session

**Step 2-5: Implement, test, commit**

Reuse the `_find_sessions()` logic from current `main.py` but render it as a Textual DataTable/ListView modal.

```bash
git add flow/ui/screens/session_picker.py tests/test_session_picker.py
git commit -m "feat: add session picker modal screen"
```

---

### Task 10: Wire Everything Together — FlowApp Orchestration

Connect all components in FlowApp: providers, Claude client, TUI updates, state machine.

**Files:**
- Modify: `flow/ui/app.py`
- Create: `tests/test_flow_integration.py`

**Step 1: Write integration tests**

Test the wiring:
- FlowApp creates providers and Claude client
- STT events update TranscriptBar
- Claude messages update ResponsePanel
- Permission requests push PermissionScreen
- Keyboard submit sends to Claude
- State machine transitions update StatusBar

**Step 2: Implement orchestration in FlowApp**

Key workers:
- `@work(thread=True)` for audio I/O (mic capture, speaker playback)
- `@work(exclusive=True)` for STT streaming
- `@work(exclusive=True)` for Claude message reading
- `call_from_thread()` to safely update UI from audio threads
- `set_interval()` for audio meter updates

The FlowApp becomes the central orchestrator (replacing current `main.py` Flow class), using Textual's event loop as the main asyncio loop.

**Step 3: Test, commit**

```bash
git add flow/ui/app.py tests/test_flow_integration.py
git commit -m "feat: wire TUI orchestration — providers, Claude client, state machine"
```

---

### Task 11: Update CLI Entry Point

Update `main.py` CLI to launch FlowApp instead of the old Flow class.

**Files:**
- Modify: `flow/main.py`
- Modify: `flow/__main__.py`

**Step 1: Update main.py**

Replace the old `Flow` class instantiation with `FlowApp`. Keep CLI args (--language, --speaker, --resume, --continue, --new). The session picker becomes a TUI screen shown on startup rather than a terminal input prompt.

```python
# Simplified main.py
def cli() -> None:
    parser = argparse.ArgumentParser(...)
    # ... same args ...
    args = parser.parse_args()
    config = Config.from_env()
    # ... apply args to config ...

    app = FlowApp(
        config=config,
        resume_session=args.resume,
        continue_session=args.continue_session,
        show_session_picker=not args.new and not args.resume and not args.continue_session,
    )
    app.run()
```

**Step 2: Test, commit**

```bash
git add flow/main.py flow/__main__.py
git commit -m "feat: update CLI to launch Textual TUI"
```

---

### Task 12: Clean Up Old Modules

Remove or deprecate modules replaced by the new architecture.

**Files:**
- Remove or archive: `flow/claude_bridge.py` (replaced by `flow/claude_client.py`)
- Remove or archive: `flow/stt.py` STTStream class (moved to `flow/providers/sarvam.py`; keep `parse_stt_event` and types)
- Remove or archive: `flow/tts.py` TTSStream class (moved to `flow/providers/sarvam.py`)
- Update: `tests/test_claude_bridge.py` → adapt or archive
- Verify: all existing tests still pass

**Step 1: Run full test suite before changes**

Run: `uv run pytest -v`
Expected: All pass

**Step 2: Remove old bridge, update imports**

Keep `flow/stt.py` with just `STTEvent`, `STTEventType`, `parse_stt_event` (used by providers and tests).
Keep `flow/tts.py` empty or remove (all logic in providers/sarvam.py).
Remove `flow/claude_bridge.py`.

**Step 3: Run full test suite after changes**

Run: `uv run pytest -v`
Expected: All pass (with adapted tests)

**Step 4: Commit**

```bash
git add -A
git commit -m "refactor: remove old bridge modules, clean up imports"
```

---

### Task 13: Final Integration Test and Polish

Run the full application, test all flows, fix any issues.

**Steps:**
1. Run `uv run flow --new` in a terminal
2. Verify TUI renders correctly
3. Test voice input → Claude response → TTS output
4. Test keyboard input → Claude response
5. Test permission modal (voice and keyboard approval)
6. Test session picker
7. Test session resume
8. Test mute/unmute
9. Run full test suite: `uv run pytest -v`
10. Fix any issues found

**Commit:**

```bash
git add -A
git commit -m "feat: Flow v2 complete — SDK + Textual TUI with pluggable providers"
```
