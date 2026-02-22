# Flow Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a voice interface for Claude Code that enables hands-free conversational coding via Sarvam AI's streaming STT/TTS APIs.

**Architecture:** Single Python asyncio process. Mic audio streams to Sarvam STT WebSocket, transcribed text pipes to Claude Code subprocess (stream-json mode), Claude's response is summarized and spoken back via Sarvam TTS WebSocket. A state machine orchestrates all transitions including permission prompts and option selection.

**Tech Stack:** Python 3.9+, sarvamai SDK, sounddevice, numpy, asyncio, python-dotenv, uv (package manager)

---

### Task 1: Project Scaffolding

**Files:**
- Create: `pyproject.toml`
- Create: `flow/__init__.py`
- Create: `flow/config.py`
- Create: `.env.example`
- Create: `.gitignore`
- Create: `tests/__init__.py`

**Step 1: Initialize uv project**

```bash
cd /Users/satish/flow
uv init --lib --name flow --python 3.12
```

**Step 2: Replace pyproject.toml with our config**

```toml
[project]
name = "flow"
version = "0.1.0"
description = "Voice interface for Claude Code"
requires-python = ">=3.10"
dependencies = [
    "sarvamai>=1.0.0",
    "sounddevice>=0.5.0",
    "numpy>=1.24.0",
    "python-dotenv>=1.0.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0.0",
    "pytest-asyncio>=0.23.0",
]

[project.scripts]
flow = "flow.main:cli"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
```

**Step 3: Create config module**

```python
# flow/config.py
import os
from dataclasses import dataclass
from dotenv import load_dotenv


@dataclass
class Config:
    sarvam_api_key: str
    stt_model: str = "saaras:v3"
    stt_mode: str = "transcribe"
    tts_model: str = "bulbul:v3"
    tts_speaker: str = "shubh"
    language_code: str = "en-IN"
    sample_rate: int = 16000
    vad_sensitivity: bool = True
    tts_codec: str = "pcm"
    feedback_delay_ms: int = 200

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv()
        api_key = os.environ.get("SARVAM_API_KEY", "")
        if not api_key:
            raise ValueError("SARVAM_API_KEY environment variable is required")
        return cls(sarvam_api_key=api_key)
```

**Step 4: Create .env.example and .gitignore**

`.env.example`:
```
SARVAM_API_KEY=your_api_key_here
```

`.gitignore`:
```
.env
__pycache__/
*.pyc
.venv/
dist/
*.egg-info/
.firecrawl/
```

**Step 5: Create empty init files**

```python
# flow/__init__.py
"""Flow: Voice interface for Claude Code."""
```

```python
# tests/__init__.py
```

**Step 6: Install dependencies**

```bash
uv sync
uv pip install -e ".[dev]"
```

**Step 7: Commit**

```bash
git add pyproject.toml flow/__init__.py flow/config.py .env.example .gitignore tests/__init__.py
git commit -m "feat: project scaffolding with config and dependencies"
```

---

### Task 2: State Machine

**Files:**
- Create: `tests/test_state_machine.py`
- Create: `flow/state_machine.py`

**Step 1: Write the failing tests**

```python
# tests/test_state_machine.py
import pytest
from flow.state_machine import FlowState, StateMachine


class TestStateMachine:
    def test_initial_state_is_idle(self):
        sm = StateMachine()
        assert sm.state == FlowState.IDLE

    def test_idle_to_listening_on_speech_start(self):
        sm = StateMachine()
        sm.on_speech_start()
        assert sm.state == FlowState.LISTENING

    def test_listening_to_sending_on_speech_end(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        assert sm.state == FlowState.SENDING

    def test_sending_to_processing_on_sent(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        assert sm.state == FlowState.PROCESSING

    def test_processing_to_permission_on_permission_request(self):
        sm = StateMachine()
        sm._state = FlowState.PROCESSING
        sm.on_permission_request()
        assert sm.state == FlowState.PERMISSION

    def test_permission_to_processing_on_answer(self):
        sm = StateMachine()
        sm._state = FlowState.PERMISSION
        sm.on_user_answered()
        assert sm.state == FlowState.PROCESSING

    def test_processing_to_question_on_question(self):
        sm = StateMachine()
        sm._state = FlowState.PROCESSING
        sm.on_question()
        assert sm.state == FlowState.QUESTION

    def test_question_to_processing_on_answer(self):
        sm = StateMachine()
        sm._state = FlowState.QUESTION
        sm.on_user_answered()
        assert sm.state == FlowState.PROCESSING

    def test_processing_to_speaking_on_response(self):
        sm = StateMachine()
        sm._state = FlowState.PROCESSING
        sm.on_response_ready()
        assert sm.state == FlowState.SPEAKING

    def test_speaking_to_idle_on_done(self):
        sm = StateMachine()
        sm._state = FlowState.SPEAKING
        sm.on_speaking_done()
        assert sm.state == FlowState.IDLE

    def test_invalid_transition_raises(self):
        sm = StateMachine()
        with pytest.raises(ValueError):
            sm.on_speech_end()  # can't end speech from IDLE

    def test_is_mic_active(self):
        sm = StateMachine()
        assert sm.is_mic_active is True  # IDLE
        sm.on_speech_start()
        assert sm.is_mic_active is True  # LISTENING
        sm.on_speech_end()
        assert sm.is_mic_active is False  # SENDING

    def test_callback_on_transition(self):
        sm = StateMachine()
        transitions = []
        sm.on_transition = lambda old, new: transitions.append((old, new))
        sm.on_speech_start()
        assert transitions == [(FlowState.IDLE, FlowState.LISTENING)]
```

**Step 2: Run tests to verify they fail**

```bash
cd /Users/satish/flow && uv run pytest tests/test_state_machine.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'flow.state_machine'`

**Step 3: Implement state machine**

```python
# flow/state_machine.py
from enum import Enum, auto
from typing import Callable, Optional


class FlowState(Enum):
    IDLE = auto()
    LISTENING = auto()
    SENDING = auto()
    PROCESSING = auto()
    PERMISSION = auto()
    QUESTION = auto()
    SPEAKING = auto()


# Valid transitions: {(from_state, event): to_state}
_TRANSITIONS: dict[tuple[FlowState, str], FlowState] = {
    (FlowState.IDLE, "speech_start"): FlowState.LISTENING,
    (FlowState.LISTENING, "speech_end"): FlowState.SENDING,
    (FlowState.SENDING, "sent_to_claude"): FlowState.PROCESSING,
    (FlowState.PROCESSING, "permission_request"): FlowState.PERMISSION,
    (FlowState.PROCESSING, "question"): FlowState.QUESTION,
    (FlowState.PROCESSING, "response_ready"): FlowState.SPEAKING,
    (FlowState.PERMISSION, "user_answered"): FlowState.PROCESSING,
    (FlowState.QUESTION, "user_answered"): FlowState.PROCESSING,
    (FlowState.SPEAKING, "speaking_done"): FlowState.IDLE,
}

# States where the mic should be capturing audio
_MIC_ACTIVE_STATES = {FlowState.IDLE, FlowState.LISTENING, FlowState.PERMISSION, FlowState.QUESTION}


class StateMachine:
    def __init__(self) -> None:
        self._state = FlowState.IDLE
        self.on_transition: Optional[Callable[[FlowState, FlowState], None]] = None

    @property
    def state(self) -> FlowState:
        return self._state

    @property
    def is_mic_active(self) -> bool:
        return self._state in _MIC_ACTIVE_STATES

    def _transition(self, event: str) -> None:
        key = (self._state, event)
        if key not in _TRANSITIONS:
            raise ValueError(f"Invalid transition: {event} from {self._state.name}")
        old = self._state
        self._state = _TRANSITIONS[key]
        if self.on_transition:
            self.on_transition(old, self._state)

    def on_speech_start(self) -> None:
        self._transition("speech_start")

    def on_speech_end(self) -> None:
        self._transition("speech_end")

    def on_sent_to_claude(self) -> None:
        self._transition("sent_to_claude")

    def on_permission_request(self) -> None:
        self._transition("permission_request")

    def on_question(self) -> None:
        self._transition("question")

    def on_response_ready(self) -> None:
        self._transition("response_ready")

    def on_user_answered(self) -> None:
        self._transition("user_answered")

    def on_speaking_done(self) -> None:
        self._transition("speaking_done")
```

**Step 4: Run tests to verify they pass**

```bash
cd /Users/satish/flow && uv run pytest tests/test_state_machine.py -v
```

Expected: All 13 tests PASS

**Step 5: Commit**

```bash
git add flow/state_machine.py tests/test_state_machine.py
git commit -m "feat: conversation state machine with transitions and mic control"
```

---

### Task 3: Response Summarizer

**Files:**
- Create: `tests/test_summarizer.py`
- Create: `flow/summarizer.py`

**Step 1: Write failing tests**

```python
# tests/test_summarizer.py
import pytest
from flow.summarizer import summarize


class TestSummarizer:
    def test_strips_code_blocks(self):
        text = "I created the file.\n```python\ndef foo():\n    pass\n```\nIt works now."
        result = summarize(text)
        assert "def foo" not in result
        assert "I created the file" in result
        assert "It works now" in result

    def test_strips_inline_code_paths(self):
        text = "I modified `src/auth/login.py` to add validation."
        result = summarize(text)
        assert "src/auth/login.py" not in result
        assert "modified" in result.lower()

    def test_keeps_conversational_text(self):
        text = "I've added three new endpoints for user management."
        result = summarize(text)
        assert result == text

    def test_caps_length(self):
        long_text = "Sentence one. " * 50
        result = summarize(long_text)
        # Should be capped to roughly 3 sentences
        assert result.count(". ") <= 3

    def test_handles_empty_string(self):
        assert summarize("") == ""

    def test_handles_only_code_block(self):
        text = "```python\nprint('hello')\n```"
        result = summarize(text)
        assert result == ""

    def test_extracts_action_summary(self):
        text = "I've created the authentication module with login and logout. Here's the full implementation:\n```python\nclass Auth:\n    pass\n```\nI also added tests."
        result = summarize(text)
        assert "created" in result.lower()
        assert "added tests" in result.lower()

    def test_strips_file_listings(self):
        text = "Done. Modified files:\n- `src/a.py`\n- `src/b.py`\n- `tests/test_a.py`\nAll tests pass."
        result = summarize(text)
        assert "All tests pass" in result
```

**Step 2: Run tests to verify they fail**

```bash
cd /Users/satish/flow && uv run pytest tests/test_summarizer.py -v
```

Expected: FAIL with `ModuleNotFoundError`

**Step 3: Implement summarizer**

```python
# flow/summarizer.py
import re

_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
_INLINE_CODE_PATH_RE = re.compile(r"`[^\s`]*[/\\][^\s`]*`")
_FILE_LISTING_RE = re.compile(r"^[-*]\s*`[^`]+`\s*$", re.MULTILINE)
_MAX_SENTENCES = 3


def summarize(text: str) -> str:
    if not text.strip():
        return ""

    # Strip fenced code blocks
    result = _CODE_BLOCK_RE.sub("", text)

    # Strip file path listings (- `path/to/file`)
    result = _FILE_LISTING_RE.sub("", result)

    # Strip inline code containing paths
    result = _INLINE_CODE_PATH_RE.sub("", result)

    # Clean up leftover whitespace and empty lines
    lines = [line.strip() for line in result.split("\n") if line.strip()]
    result = " ".join(lines)

    # Clean up double spaces
    result = re.sub(r"\s{2,}", " ", result).strip()

    if not result:
        return ""

    # Cap to MAX_SENTENCES
    sentences = re.split(r"(?<=[.!?])\s+", result)
    sentences = [s for s in sentences if s.strip()]
    if len(sentences) > _MAX_SENTENCES:
        sentences = sentences[:_MAX_SENTENCES]

    return " ".join(sentences).strip()
```

**Step 4: Run tests to verify they pass**

```bash
cd /Users/satish/flow && uv run pytest tests/test_summarizer.py -v
```

Expected: All 8 tests PASS

**Step 5: Commit**

```bash
git add flow/summarizer.py tests/test_summarizer.py
git commit -m "feat: response summarizer strips code blocks and caps output"
```

---

### Task 4: Claude Code Bridge

**Files:**
- Create: `tests/test_claude_bridge.py`
- Create: `flow/claude_bridge.py`

**Step 1: Write failing tests**

```python
# tests/test_claude_bridge.py
import json
import pytest
from flow.claude_bridge import (
    build_user_message,
    build_tool_approval,
    build_option_selection,
    build_interrupt,
    parse_claude_message,
    ClaudeMessageType,
)


class TestMessageBuilders:
    def test_build_user_message(self):
        msg = build_user_message("create an auth module")
        parsed = json.loads(msg)
        assert parsed["type"] == "user"
        assert parsed["content"] == "create an auth module"

    def test_build_tool_approval_approved(self):
        msg = build_tool_approval("tool_123", approved=True)
        parsed = json.loads(msg)
        assert parsed["type"] == "tool_approval"
        assert parsed["tool_use_id"] == "tool_123"
        assert parsed["approved"] is True

    def test_build_tool_approval_denied(self):
        msg = build_tool_approval("tool_123", approved=False)
        parsed = json.loads(msg)
        assert parsed["approved"] is False

    def test_build_option_selection(self):
        msg = build_option_selection("q_1", ["Option A"])
        parsed = json.loads(msg)
        assert parsed["type"] == "option_selection"
        assert parsed["question_id"] == "q_1"
        assert parsed["selected_options"] == ["Option A"]

    def test_build_interrupt(self):
        msg = build_interrupt()
        parsed = json.loads(msg)
        assert parsed["type"] == "interrupt"


class TestMessageParser:
    def test_parse_stream_event_text_delta(self):
        raw = json.dumps({
            "type": "stream_event",
            "event": {
                "type": "content_block_delta",
                "delta": {"type": "text_delta", "text": "Hello"}
            }
        })
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.TEXT_DELTA
        assert msg.text == "Hello"

    def test_parse_permission_request(self):
        raw = json.dumps({
            "type": "permission_request",
            "tool_name": "Bash",
            "tool_use_id": "t_1",
            "input": {"command": "npm install"}
        })
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.PERMISSION_REQUEST
        assert msg.tool_name == "Bash"
        assert msg.tool_use_id == "t_1"

    def test_parse_elicitation_dialog(self):
        raw = json.dumps({
            "type": "elicitation_dialog",
            "question_id": "q_1",
            "questions": [
                {
                    "question": "Which database?",
                    "options": [
                        {"label": "PostgreSQL"},
                        {"label": "SQLite"},
                    ]
                }
            ]
        })
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.QUESTION
        assert msg.question_id == "q_1"
        assert len(msg.options) == 2

    def test_parse_assistant_message(self):
        raw = json.dumps({
            "type": "assistant_message",
            "content": [{"type": "text", "text": "Done!"}]
        })
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.ASSISTANT_MESSAGE
        assert msg.text == "Done!"

    def test_parse_result(self):
        raw = json.dumps({
            "type": "result",
            "result": "All done"
        })
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.RESULT

    def test_parse_unknown_type(self):
        raw = json.dumps({"type": "something_else"})
        msg = parse_claude_message(raw)
        assert msg.msg_type == ClaudeMessageType.UNKNOWN
```

**Step 2: Run tests to verify they fail**

```bash
cd /Users/satish/flow && uv run pytest tests/test_claude_bridge.py -v
```

Expected: FAIL with `ModuleNotFoundError`

**Step 3: Implement claude bridge**

```python
# flow/claude_bridge.py
import asyncio
import json
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import AsyncIterator, Optional


class ClaudeMessageType(Enum):
    TEXT_DELTA = auto()
    PERMISSION_REQUEST = auto()
    QUESTION = auto()
    ASSISTANT_MESSAGE = auto()
    RESULT = auto()
    UNKNOWN = auto()


@dataclass
class ClaudeMessage:
    msg_type: ClaudeMessageType
    raw: dict = field(default_factory=dict)
    text: str = ""
    tool_name: str = ""
    tool_use_id: str = ""
    tool_input: dict = field(default_factory=dict)
    question_id: str = ""
    question_text: str = ""
    options: list[dict] = field(default_factory=list)


def build_user_message(content: str) -> str:
    return json.dumps({"type": "user", "content": content})


def build_tool_approval(tool_use_id: str, approved: bool) -> str:
    return json.dumps({
        "type": "tool_approval",
        "tool_use_id": tool_use_id,
        "approved": approved,
    })


def build_option_selection(question_id: str, selected_options: list[str]) -> str:
    return json.dumps({
        "type": "option_selection",
        "question_id": question_id,
        "selected_options": selected_options,
    })


def build_interrupt() -> str:
    return json.dumps({"type": "interrupt"})


def parse_claude_message(raw_line: str) -> ClaudeMessage:
    data = json.loads(raw_line)
    msg_type_str = data.get("type", "")

    if msg_type_str == "stream_event":
        event = data.get("event", {})
        delta = event.get("delta", {})
        if delta.get("type") == "text_delta":
            return ClaudeMessage(
                msg_type=ClaudeMessageType.TEXT_DELTA,
                raw=data,
                text=delta.get("text", ""),
            )
        return ClaudeMessage(msg_type=ClaudeMessageType.UNKNOWN, raw=data)

    if msg_type_str == "permission_request":
        return ClaudeMessage(
            msg_type=ClaudeMessageType.PERMISSION_REQUEST,
            raw=data,
            tool_name=data.get("tool_name", ""),
            tool_use_id=data.get("tool_use_id", ""),
            tool_input=data.get("input", {}),
        )

    if msg_type_str == "elicitation_dialog":
        questions = data.get("questions", [])
        options = []
        question_text = ""
        if questions:
            q = questions[0]
            question_text = q.get("question", "")
            options = q.get("options", [])
        return ClaudeMessage(
            msg_type=ClaudeMessageType.QUESTION,
            raw=data,
            question_id=data.get("question_id", ""),
            question_text=question_text,
            options=options,
        )

    if msg_type_str == "assistant_message":
        content = data.get("content", [])
        text_parts = [c.get("text", "") for c in content if c.get("type") == "text"]
        return ClaudeMessage(
            msg_type=ClaudeMessageType.ASSISTANT_MESSAGE,
            raw=data,
            text="".join(text_parts),
        )

    if msg_type_str == "result":
        return ClaudeMessage(
            msg_type=ClaudeMessageType.RESULT,
            raw=data,
            text=str(data.get("result", "")),
        )

    return ClaudeMessage(msg_type=ClaudeMessageType.UNKNOWN, raw=data)


class ClaudeBridge:
    """Manages Claude Code as a subprocess with stream-json I/O."""

    def __init__(self) -> None:
        self._process: Optional[asyncio.subprocess.Process] = None

    async def start(self) -> None:
        self._process = await asyncio.create_subprocess_exec(
            "claude", "-p",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--include-partial-messages",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_clean_env(),
        )

    async def send(self, message: str) -> None:
        if self._process and self._process.stdin:
            self._process.stdin.write((message + "\n").encode())
            await self._process.stdin.drain()

    async def read_messages(self) -> AsyncIterator[ClaudeMessage]:
        if not self._process or not self._process.stdout:
            return
        async for line in self._process.stdout:
            decoded = line.decode().strip()
            if not decoded:
                continue
            try:
                yield parse_claude_message(decoded)
            except json.JSONDecodeError:
                continue

    async def stop(self) -> None:
        if self._process:
            self._process.terminate()
            await self._process.wait()
            self._process = None

    @property
    def is_running(self) -> bool:
        return self._process is not None and self._process.returncode is None


def _clean_env() -> dict[str, str]:
    """Return env without CLAUDECODE to avoid nested session error."""
    import os
    env = dict(os.environ)
    env.pop("CLAUDECODE", None)
    return env
```

**Step 4: Run tests to verify they pass**

```bash
cd /Users/satish/flow && uv run pytest tests/test_claude_bridge.py -v
```

Expected: All 11 tests PASS

**Step 5: Commit**

```bash
git add flow/claude_bridge.py tests/test_claude_bridge.py
git commit -m "feat: claude code bridge with stream-json message parsing and building"
```

---

### Task 5: Audio Device Management

**Files:**
- Create: `flow/audio.py`

**Step 1: Implement audio module**

```python
# flow/audio.py
import asyncio
import queue
from typing import Optional

import numpy as np
import sounddevice as sd


class MicCapture:
    """Captures audio from the default microphone into an asyncio queue."""

    def __init__(self, sample_rate: int = 16000, channels: int = 1, blocksize: int = 4096) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self.blocksize = blocksize
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._stream: Optional[sd.RawInputStream] = None
        self._paused = False

    def _callback(self, indata: bytes, frames: int, time_info: dict, status: sd.CallbackFlags) -> None:
        if not self._paused:
            self._queue.put(bytes(indata))

    def start(self) -> None:
        self._stream = sd.RawInputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="int16",
            blocksize=self.blocksize,
            callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> None:
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False
        # Drain stale audio from queue
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    async def read_chunk(self) -> bytes:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._queue.get)


class Speaker:
    """Plays raw PCM audio chunks through the default speaker."""

    def __init__(self, sample_rate: int = 16000, channels: int = 1) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self._stream: Optional[sd.RawOutputStream] = None

    def start(self) -> None:
        self._stream = sd.RawOutputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="int16",
        )
        self._stream.start()

    def stop(self) -> None:
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    async def play_chunk(self, pcm_data: bytes) -> None:
        if self._stream:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, self._stream.write, np.frombuffer(pcm_data, dtype="int16"))
```

**Step 2: Manually test mic capture works**

```bash
cd /Users/satish/flow && uv run python -c "
import sounddevice as sd
print('Default input device:', sd.query_devices(kind='input'))
print('Default output device:', sd.query_devices(kind='output'))
"
```

Expected: Shows audio device info without errors

**Step 3: Commit**

```bash
git add flow/audio.py
git commit -m "feat: mic capture and speaker playback with sounddevice"
```

---

### Task 6: Sarvam STT Integration

**Files:**
- Create: `flow/stt.py`
- Create: `tests/test_stt.py`

**Step 1: Write failing test for STT event parsing**

```python
# tests/test_stt.py
import pytest
from flow.stt import parse_stt_event, STTEventType


class TestSTTEventParsing:
    def test_parse_speech_start(self):
        event = {"type": "speech_start"}
        result = parse_stt_event(event)
        assert result.event_type == STTEventType.SPEECH_START

    def test_parse_speech_end(self):
        event = {"type": "speech_end"}
        result = parse_stt_event(event)
        assert result.event_type == STTEventType.SPEECH_END

    def test_parse_transcript(self):
        event = {"type": "transcript", "text": "hello world"}
        result = parse_stt_event(event)
        assert result.event_type == STTEventType.TRANSCRIPT
        assert result.text == "hello world"

    def test_parse_unknown(self):
        event = {"type": "something_else"}
        result = parse_stt_event(event)
        assert result.event_type == STTEventType.UNKNOWN
```

**Step 2: Run tests to verify they fail**

```bash
cd /Users/satish/flow && uv run pytest tests/test_stt.py -v
```

Expected: FAIL with `ModuleNotFoundError`

**Step 3: Implement STT module**

```python
# flow/stt.py
import asyncio
import base64
from dataclasses import dataclass
from enum import Enum, auto
from typing import AsyncIterator, Callable, Optional

from sarvamai import AsyncSarvamAI

from flow.audio import MicCapture
from flow.config import Config


class STTEventType(Enum):
    SPEECH_START = auto()
    SPEECH_END = auto()
    TRANSCRIPT = auto()
    UNKNOWN = auto()


@dataclass
class STTEvent:
    event_type: STTEventType
    text: str = ""


def parse_stt_event(event: dict) -> STTEvent:
    event_type = event.get("type", "")
    if event_type == "speech_start":
        return STTEvent(event_type=STTEventType.SPEECH_START)
    if event_type == "speech_end":
        return STTEvent(event_type=STTEventType.SPEECH_END)
    if event_type == "transcript":
        return STTEvent(event_type=STTEventType.TRANSCRIPT, text=event.get("text", ""))
    return STTEvent(event_type=STTEventType.UNKNOWN)


class STTStream:
    """Manages the Sarvam STT WebSocket and mic capture."""

    def __init__(self, config: Config, mic: MicCapture) -> None:
        self._config = config
        self._mic = mic
        self._client: Optional[AsyncSarvamAI] = None
        self._running = False

    async def start(self, on_event: Callable[[STTEvent], None]) -> None:
        self._client = AsyncSarvamAI(api_subscription_key=self._config.sarvam_api_key)
        self._running = True

        async with self._client.speech_to_text_streaming.connect(
            model=self._config.stt_model,
            mode=self._config.stt_mode,
            language_code=self._config.language_code,
            sample_rate=self._config.sample_rate,
            high_vad_sensitivity=self._config.vad_sensitivity,
            vad_signals=True,
        ) as ws:
            # Start sending mic audio in background
            send_task = asyncio.create_task(self._send_audio(ws))

            # Receive transcription events
            async for message in ws:
                if not self._running:
                    break
                event = parse_stt_event(message if isinstance(message, dict) else {})
                on_event(event)

            send_task.cancel()

    async def _send_audio(self, ws) -> None:
        while self._running:
            chunk = await self._mic.read_chunk()
            encoded = base64.b64encode(chunk).decode("utf-8")
            await ws.transcribe(
                audio=encoded,
                encoding="audio/wav",
                sample_rate=self._config.sample_rate,
            )

    def stop(self) -> None:
        self._running = False
```

**Step 4: Run tests to verify they pass**

```bash
cd /Users/satish/flow && uv run pytest tests/test_stt.py -v
```

Expected: All 4 tests PASS

**Step 5: Commit**

```bash
git add flow/stt.py tests/test_stt.py
git commit -m "feat: sarvam STT streaming with event parsing and mic integration"
```

---

### Task 7: Sarvam TTS Integration

**Files:**
- Create: `flow/tts.py`

**Step 1: Implement TTS module**

```python
# flow/tts.py
import asyncio
import base64
from typing import Optional

from sarvamai import AsyncSarvamAI, AudioOutput, EventResponse

from flow.audio import Speaker
from flow.config import Config


class TTSStream:
    """Manages the Sarvam TTS WebSocket and speaker playback."""

    def __init__(self, config: Config, speaker: Speaker) -> None:
        self._config = config
        self._speaker = speaker
        self._client: Optional[AsyncSarvamAI] = None

    async def speak(self, text: str) -> None:
        """Stream text through TTS and play audio. Blocks until speech completes."""
        if not text.strip():
            return

        self._client = AsyncSarvamAI(api_subscription_key=self._config.sarvam_api_key)

        async with self._client.text_to_speech_streaming.connect(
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
                    audio_chunk = base64.b64decode(message.data.audio)
                    await self._speaker.play_chunk(audio_chunk)
                elif isinstance(message, EventResponse):
                    if message.data.event_type == "final":
                        break
```

**Step 2: Commit**

```bash
git add flow/tts.py
git commit -m "feat: sarvam TTS streaming with speaker playback"
```

---

### Task 8: Voice Intent Parser (for permissions & option selection)

**Files:**
- Create: `tests/test_voice_intent.py`
- Create: `flow/voice_intent.py`

**Step 1: Write failing tests**

```python
# tests/test_voice_intent.py
import pytest
from flow.voice_intent import parse_yes_no, parse_option_choice


class TestYesNo:
    def test_yes_variants(self):
        for phrase in ["yes", "yeah", "yep", "sure", "allow", "go ahead", "approve", "do it"]:
            assert parse_yes_no(phrase) is True, f"Expected True for '{phrase}'"

    def test_no_variants(self):
        for phrase in ["no", "nope", "deny", "don't", "reject", "cancel", "stop"]:
            assert parse_yes_no(phrase) is False, f"Expected False for '{phrase}'"

    def test_ambiguous_returns_none(self):
        assert parse_yes_no("I'm not sure about that") is None


class TestOptionChoice:
    def test_by_number(self):
        options = [{"label": "PostgreSQL"}, {"label": "SQLite"}, {"label": "MySQL"}]
        assert parse_option_choice("go with option 2", options) == "SQLite"
        assert parse_option_choice("the second one", options) == "SQLite"
        assert parse_option_choice("3", options) == "MySQL"
        assert parse_option_choice("first", options) == "PostgreSQL"

    def test_by_name(self):
        options = [{"label": "PostgreSQL"}, {"label": "SQLite"}]
        assert parse_option_choice("use postgres", options) == "PostgreSQL"
        assert parse_option_choice("sqlite", options) == "SQLite"

    def test_no_match_returns_none(self):
        options = [{"label": "PostgreSQL"}, {"label": "SQLite"}]
        assert parse_option_choice("something unrelated", options) is None
```

**Step 2: Run tests to verify they fail**

```bash
cd /Users/satish/flow && uv run pytest tests/test_voice_intent.py -v
```

Expected: FAIL

**Step 3: Implement voice intent parser**

```python
# flow/voice_intent.py
import re
from typing import Optional

_YES_PATTERNS = re.compile(
    r"\b(yes|yeah|yep|yup|sure|allow|approve|go ahead|do it|okay|ok|proceed|confirm|affirmative)\b",
    re.IGNORECASE,
)
_NO_PATTERNS = re.compile(
    r"\b(no|nope|deny|don't|reject|cancel|stop|refuse|decline|negative)\b",
    re.IGNORECASE,
)

_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4,
    "1st": 1, "2nd": 2, "3rd": 3, "4th": 4,
}
_NUMBER_RE = re.compile(r"\b(\d+)\b")
_ORDINAL_RE = re.compile(r"\b(first|second|third|fourth|1st|2nd|3rd|4th)\b", re.IGNORECASE)


def parse_yes_no(text: str) -> Optional[bool]:
    text = text.strip().lower()
    has_yes = bool(_YES_PATTERNS.search(text))
    has_no = bool(_NO_PATTERNS.search(text))
    if has_yes and not has_no:
        return True
    if has_no and not has_yes:
        return False
    return None


def parse_option_choice(text: str, options: list[dict]) -> Optional[str]:
    text_lower = text.strip().lower()

    # Try ordinal match: "the second one", "first"
    ordinal_match = _ORDINAL_RE.search(text_lower)
    if ordinal_match:
        idx = _ORDINALS[ordinal_match.group(1).lower()] - 1
        if 0 <= idx < len(options):
            return options[idx]["label"]

    # Try number match: "option 2", "3", "go with 1"
    number_match = _NUMBER_RE.search(text_lower)
    if number_match:
        idx = int(number_match.group(1)) - 1
        if 0 <= idx < len(options):
            return options[idx]["label"]

    # Try name match: fuzzy label matching
    for option in options:
        label = option["label"].lower()
        # Check if any significant word from the label appears in the text
        words = [w for w in label.split() if len(w) > 2]
        for word in words:
            if word in text_lower:
                return option["label"]

    return None
```

**Step 4: Run tests to verify they pass**

```bash
cd /Users/satish/flow && uv run pytest tests/test_voice_intent.py -v
```

Expected: All tests PASS

**Step 5: Commit**

```bash
git add flow/voice_intent.py tests/test_voice_intent.py
git commit -m "feat: voice intent parser for yes/no and option selection"
```

---

### Task 9: Main Conversation Loop

**Files:**
- Create: `flow/main.py`

**Step 1: Implement the main orchestrator**

```python
# flow/main.py
import asyncio
import sys

from flow.audio import MicCapture, Speaker
from flow.claude_bridge import (
    ClaudeBridge,
    ClaudeMessageType,
    build_option_selection,
    build_tool_approval,
    build_user_message,
)
from flow.config import Config
from flow.state_machine import FlowState, StateMachine
from flow.stt import STTEventType, STTStream
from flow.summarizer import summarize
from flow.tts import TTSStream
from flow.voice_intent import parse_option_choice, parse_yes_no


class Flow:
    def __init__(self, config: Config) -> None:
        self._config = config
        self._sm = StateMachine()
        self._mic = MicCapture(sample_rate=config.sample_rate)
        self._speaker = Speaker(sample_rate=config.sample_rate)
        self._claude = ClaudeBridge()
        self._stt = STTStream(config, self._mic)
        self._tts = TTSStream(config, self._speaker)

        # Accumulated text from current utterance
        self._current_transcript = ""
        # Accumulated assistant response for summarization
        self._response_buffer = ""
        # Pending interactive state
        self._pending_tool_use_id: str = ""
        self._pending_question_id: str = ""
        self._pending_options: list[dict] = []

    async def run(self) -> None:
        print("Flow: Starting voice interface for Claude Code...")

        self._mic.start()
        self._speaker.start()
        await self._claude.start()

        print("Flow: Listening. Speak to begin.")

        try:
            await asyncio.gather(
                self._run_stt_loop(),
                self._run_claude_reader(),
            )
        except KeyboardInterrupt:
            print("\nFlow: Shutting down...")
        finally:
            await self._shutdown()

    async def _run_stt_loop(self) -> None:
        """Continuously stream mic audio to STT and handle events."""
        await self._stt.start(self._handle_stt_event)

    def _handle_stt_event(self, event) -> None:
        """Called by STT stream for each event. Schedules async work."""
        asyncio.get_event_loop().create_task(self._process_stt_event(event))

    async def _process_stt_event(self, event) -> None:
        if event.event_type == STTEventType.SPEECH_START:
            if self._sm.state == FlowState.IDLE:
                self._sm.on_speech_start()
                self._current_transcript = ""

        elif event.event_type == STTEventType.SPEECH_END:
            if self._sm.state == FlowState.LISTENING:
                self._sm.on_speech_end()

        elif event.event_type == STTEventType.TRANSCRIPT:
            self._current_transcript = event.text
            if self._current_transcript.strip():
                await self._handle_transcript(self._current_transcript)

    async def _handle_transcript(self, text: str) -> None:
        """Route transcribed text based on current state."""
        print(f"You: {text}")

        state = self._sm.state

        if state == FlowState.SENDING:
            # Normal user input -> send to Claude
            self._sm.on_sent_to_claude()
            self._response_buffer = ""
            await self._claude.send(build_user_message(text))

        elif state == FlowState.PERMISSION:
            # Answer to permission prompt
            answer = parse_yes_no(text)
            if answer is not None:
                await self._claude.send(
                    build_tool_approval(self._pending_tool_use_id, approved=answer)
                )
                self._sm.on_user_answered()
            else:
                await self._speak("Sorry, I didn't understand. Say yes or no.")

        elif state == FlowState.QUESTION:
            # Answer to option selection
            choice = parse_option_choice(text, self._pending_options)
            if choice is not None:
                await self._claude.send(
                    build_option_selection(self._pending_question_id, [choice])
                )
                self._sm.on_user_answered()
            else:
                await self._speak("Sorry, I didn't catch which option. Try again.")

    async def _run_claude_reader(self) -> None:
        """Read Claude Code's stream-json output and handle messages."""
        async for msg in self._claude.read_messages():
            if msg.msg_type == ClaudeMessageType.TEXT_DELTA:
                self._response_buffer += msg.text

            elif msg.msg_type == ClaudeMessageType.PERMISSION_REQUEST:
                self._sm.on_permission_request()
                self._pending_tool_use_id = msg.tool_use_id
                tool_desc = f"{msg.tool_name}"
                if msg.tool_input.get("command"):
                    tool_desc += f": {msg.tool_input['command']}"
                await self._speak(f"Claude wants to use {tool_desc}. Should I allow it?")

            elif msg.msg_type == ClaudeMessageType.QUESTION:
                self._sm.on_question()
                self._pending_question_id = msg.question_id
                self._pending_options = msg.options
                options_text = ", ".join(
                    f"option {i+1}: {opt['label']}"
                    for i, opt in enumerate(msg.options)
                )
                await self._speak(f"{msg.question_text}. {options_text}")

            elif msg.msg_type == ClaudeMessageType.ASSISTANT_MESSAGE:
                if self._response_buffer:
                    summary = summarize(self._response_buffer)
                    if summary:
                        self._sm.on_response_ready()
                        await self._speak(summary)
                    else:
                        # Nothing to speak, go back to idle
                        self._sm._state = FlowState.IDLE
                    self._response_buffer = ""

            elif msg.msg_type == ClaudeMessageType.RESULT:
                if self._response_buffer:
                    summary = summarize(self._response_buffer)
                    if summary:
                        self._sm.on_response_ready()
                        await self._speak(summary)
                    self._response_buffer = ""
                if self._sm.state != FlowState.IDLE:
                    self._sm._state = FlowState.IDLE

    async def _speak(self, text: str) -> None:
        """Speak text via TTS, handling mic muting."""
        print(f"Flow: {text}")
        self._mic.pause()
        await self._tts.speak(text)
        await asyncio.sleep(self._config.feedback_delay_ms / 1000)
        self._mic.resume()
        if self._sm.state == FlowState.SPEAKING:
            self._sm.on_speaking_done()

    async def _shutdown(self) -> None:
        self._stt.stop()
        self._mic.stop()
        self._speaker.stop()
        await self._claude.stop()


def cli() -> None:
    try:
        config = Config.from_env()
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    flow = Flow(config)
    asyncio.run(flow.run())


if __name__ == "__main__":
    cli()
```

**Step 2: Verify the module loads**

```bash
cd /Users/satish/flow && uv run python -c "from flow.main import Flow; print('OK')"
```

Expected: `OK`

**Step 3: Commit**

```bash
git add flow/main.py
git commit -m "feat: main conversation loop orchestrating STT, Claude, TTS, and state machine"
```

---

### Task 10: End-to-End Integration Test

**Files:**
- Modify: `flow/main.py` (add `__main__.py` support)
- Create: `flow/__main__.py`

**Step 1: Create __main__.py for `python -m flow`**

```python
# flow/__main__.py
from flow.main import cli

cli()
```

**Step 2: Create .env with real API key**

```bash
# User must do this manually:
# echo "SARVAM_API_KEY=your_key_here" > /Users/satish/flow/.env
```

**Step 3: Run the full app**

```bash
cd /Users/satish/flow && uv run python -m flow
```

Expected: "Flow: Starting voice interface for Claude Code..." then "Flow: Listening. Speak to begin." — the app captures mic audio, sends to Sarvam STT, and waits for speech.

**Step 4: Test the conversation loop**

1. Say something like "hello, what can you do?"
2. Verify: text appears as "You: hello what can you do"
3. Verify: Claude responds and flow speaks a summary
4. Verify: mic re-enables after TTS finishes

**Step 5: Commit**

```bash
git add flow/__main__.py
git commit -m "feat: add __main__.py for python -m flow entry point"
```

---

### Task 11: Run All Tests

**Step 1: Run the full test suite**

```bash
cd /Users/satish/flow && uv run pytest tests/ -v
```

Expected: All tests pass (state machine, summarizer, claude bridge, STT events, voice intent)

**Step 2: Final commit if any fixes needed**

```bash
git add -A && git commit -m "fix: test suite cleanup"
```

---
