# Flow Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a voice interface for Claude Code using Sarvam AI for real-time STT/TTS streaming.

**Architecture:** Single Python asyncio process. Mic audio streams to Sarvam STT WebSocket, transcribed text pipes to Claude Code subprocess (stream-json mode), Claude's responses are summarized and spoken back via Sarvam TTS WebSocket. A state machine orchestrates turn-taking, permission prompts, and option selection.

**Tech Stack:** Python 3.11+, uv, sarvamai SDK, sounddevice, numpy, python-dotenv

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

Run: `uv init --lib --name flow --python 3.11`

**Step 2: Replace pyproject.toml with our config**

```toml
[project]
name = "flow"
version = "0.1.0"
description = "Voice interface for Claude Code"
requires-python = ">=3.11"
dependencies = [
    "sarvamai>=0.1.0",
    "sounddevice>=0.5.0",
    "numpy>=1.26.0",
    "python-dotenv>=1.0.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0.0",
    "pytest-asyncio>=0.24.0",
]

[project.scripts]
flow = "flow.main:cli"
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
    language_code: str = "en-IN"
    stt_model: str = "saaras:v3"
    stt_mode: str = "transcribe"
    tts_model: str = "bulbul:v3"
    tts_speaker: str = "shubh"
    tts_codec: str = "pcm"
    sample_rate: int = 16000
    vad_sensitivity: bool = True

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv()
        api_key = os.environ.get("SARVAM_API_KEY", "")
        if not api_key:
            raise RuntimeError("SARVAM_API_KEY not set in environment or .env")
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

**Step 5: Create empty __init__.py files**

```python
# flow/__init__.py
```

```python
# tests/__init__.py
```

**Step 6: Install dependencies**

Run: `uv sync --all-extras`

**Step 7: Run quick sanity check**

Run: `uv run python -c "from flow.config import Config; print('ok')"`
Expected: `ok`

**Step 8: Commit**

```bash
git add pyproject.toml flow/ tests/ .env.example .gitignore
git commit -m "feat: project scaffolding with config module"
```

---

### Task 2: State Machine

**Files:**
- Create: `flow/state_machine.py`
- Create: `tests/test_state_machine.py`

**Step 1: Write the failing tests**

```python
# tests/test_state_machine.py
import pytest
from flow.state_machine import FlowState, StateMachine


def test_initial_state_is_idle():
    sm = StateMachine()
    assert sm.state == FlowState.IDLE


def test_speech_start_transitions_to_listening():
    sm = StateMachine()
    sm.on_speech_start()
    assert sm.state == FlowState.LISTENING


def test_speech_end_transitions_to_sending():
    sm = StateMachine()
    sm.on_speech_start()
    sm.on_speech_end()
    assert sm.state == FlowState.SENDING


def test_claude_stream_transitions_to_processing():
    sm = StateMachine()
    sm.on_speech_start()
    sm.on_speech_end()
    sm.on_claude_stream_start()
    assert sm.state == FlowState.PROCESSING


def test_permission_request_transitions_to_permission():
    sm = StateMachine()
    sm.on_speech_start()
    sm.on_speech_end()
    sm.on_claude_stream_start()
    sm.on_permission_request()
    assert sm.state == FlowState.PERMISSION


def test_question_transitions_to_question():
    sm = StateMachine()
    sm.on_speech_start()
    sm.on_speech_end()
    sm.on_claude_stream_start()
    sm.on_question()
    assert sm.state == FlowState.QUESTION


def test_voice_answer_returns_to_processing():
    sm = StateMachine()
    sm.on_speech_start()
    sm.on_speech_end()
    sm.on_claude_stream_start()
    sm.on_permission_request()
    sm.on_voice_answer()
    assert sm.state == FlowState.PROCESSING


def test_response_ready_transitions_to_speaking():
    sm = StateMachine()
    sm.on_speech_start()
    sm.on_speech_end()
    sm.on_claude_stream_start()
    sm.on_response_ready()
    assert sm.state == FlowState.SPEAKING


def test_speaking_done_transitions_to_idle():
    sm = StateMachine()
    sm.on_speech_start()
    sm.on_speech_end()
    sm.on_claude_stream_start()
    sm.on_response_ready()
    sm.on_speaking_done()
    assert sm.state == FlowState.IDLE


def test_invalid_transition_raises():
    sm = StateMachine()
    with pytest.raises(ValueError):
        sm.on_speech_end()  # can't end speech from IDLE


def test_on_state_change_callback():
    changes = []
    sm = StateMachine(on_change=lambda old, new: changes.append((old, new)))
    sm.on_speech_start()
    assert changes == [(FlowState.IDLE, FlowState.LISTENING)]
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_state_machine.py -v`
Expected: FAIL — `ModuleNotFoundError`

**Step 3: Implement the state machine**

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


# Maps (current_state, event) -> next_state
_TRANSITIONS: dict[tuple[FlowState, str], FlowState] = {
    (FlowState.IDLE, "speech_start"): FlowState.LISTENING,
    (FlowState.LISTENING, "speech_end"): FlowState.SENDING,
    (FlowState.SENDING, "claude_stream_start"): FlowState.PROCESSING,
    (FlowState.PROCESSING, "permission_request"): FlowState.PERMISSION,
    (FlowState.PROCESSING, "question"): FlowState.QUESTION,
    (FlowState.PROCESSING, "response_ready"): FlowState.SPEAKING,
    (FlowState.PERMISSION, "voice_answer"): FlowState.PROCESSING,
    (FlowState.QUESTION, "voice_answer"): FlowState.PROCESSING,
    (FlowState.SPEAKING, "speaking_done"): FlowState.IDLE,
}


class StateMachine:
    def __init__(
        self,
        on_change: Optional[Callable[[FlowState, FlowState], None]] = None,
    ):
        self.state = FlowState.IDLE
        self._on_change = on_change

    def _transition(self, event: str) -> None:
        key = (self.state, event)
        next_state = _TRANSITIONS.get(key)
        if next_state is None:
            raise ValueError(
                f"Invalid transition: {event!r} from {self.state.name}"
            )
        old = self.state
        self.state = next_state
        if self._on_change:
            self._on_change(old, next_state)

    def on_speech_start(self) -> None:
        self._transition("speech_start")

    def on_speech_end(self) -> None:
        self._transition("speech_end")

    def on_claude_stream_start(self) -> None:
        self._transition("claude_stream_start")

    def on_permission_request(self) -> None:
        self._transition("permission_request")

    def on_question(self) -> None:
        self._transition("question")

    def on_voice_answer(self) -> None:
        self._transition("voice_answer")

    def on_response_ready(self) -> None:
        self._transition("response_ready")

    def on_speaking_done(self) -> None:
        self._transition("speaking_done")
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_state_machine.py -v`
Expected: All 11 tests PASS

**Step 5: Commit**

```bash
git add flow/state_machine.py tests/test_state_machine.py
git commit -m "feat: conversation state machine with transitions and callbacks"
```

---

### Task 3: Response Summarizer

**Files:**
- Create: `flow/summarizer.py`
- Create: `tests/test_summarizer.py`

**Step 1: Write the failing tests**

```python
# tests/test_summarizer.py
from flow.summarizer import summarize


def test_strips_code_blocks():
    text = "I created a function.\n```python\ndef foo():\n    pass\n```\nIt works now."
    result = summarize(text)
    assert "```" not in result
    assert "def foo" not in result
    assert "I created a function" in result
    assert "It works now" in result


def test_strips_inline_code_paths():
    text = "I modified `src/auth/login.py` to add the endpoint."
    result = summarize(text)
    assert "src/auth/login.py" not in result
    assert "modified" in result
    assert "endpoint" in result


def test_caps_length():
    sentences = ". ".join([f"Sentence {i}" for i in range(20)]) + "."
    result = summarize(sentences)
    # Should be at most 3 sentences
    assert result.count(". ") <= 2


def test_preserves_key_action_words():
    text = "I've created the auth module. Done."
    result = summarize(text)
    assert "created" in result


def test_empty_input():
    assert summarize("") == ""


def test_only_code_block():
    text = "```python\nprint('hello')\n```"
    result = summarize(text)
    assert result == ""


def test_multiline_code_blocks():
    text = (
        "Here is the result.\n"
        "```\nline1\nline2\nline3\n```\n"
        "```json\n{\"a\": 1}\n```\n"
        "All done."
    )
    result = summarize(text)
    assert "line1" not in result
    assert '{"a"' not in result
    assert "result" in result
    assert "done" in result.lower()
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_summarizer.py -v`
Expected: FAIL — `ModuleNotFoundError`

**Step 3: Implement the summarizer**

```python
# flow/summarizer.py
import re


def summarize(text: str, max_sentences: int = 3) -> str:
    if not text.strip():
        return ""

    # Strip fenced code blocks (```...```)
    cleaned = re.sub(r"```[^\n]*\n.*?```", "", text, flags=re.DOTALL)

    # Strip inline code that looks like file paths
    cleaned = re.sub(r"`[^`]*[/\\][^`]*`", "", cleaned)

    # Collapse whitespace
    cleaned = re.sub(r"\n+", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = cleaned.strip()

    if not cleaned:
        return ""

    # Split into sentences and take first N
    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    sentences = [s.strip() for s in sentences if s.strip()]
    kept = sentences[:max_sentences]

    return " ".join(kept)
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_summarizer.py -v`
Expected: All 7 tests PASS

**Step 5: Commit**

```bash
git add flow/summarizer.py tests/test_summarizer.py
git commit -m "feat: heuristic response summarizer for TTS output"
```

---

### Task 4: Claude Code Bridge

**Files:**
- Create: `flow/claude_bridge.py`
- Create: `tests/test_claude_bridge.py`

**Step 1: Write the failing tests**

```python
# tests/test_claude_bridge.py
import asyncio
import json
import pytest
from flow.claude_bridge import ClaudeBridge, MessageType


def test_build_user_message():
    msg = ClaudeBridge.build_user_message("hello world")
    parsed = json.loads(msg)
    assert parsed["type"] == "user"
    assert parsed["content"] == "hello world"


def test_build_tool_approval():
    msg = ClaudeBridge.build_tool_approval("tool_123", approved=True)
    parsed = json.loads(msg)
    assert parsed["type"] == "tool_approval"
    assert parsed["tool_use_id"] == "tool_123"
    assert parsed["approved"] is True


def test_build_tool_denial():
    msg = ClaudeBridge.build_tool_approval("tool_456", approved=False)
    parsed = json.loads(msg)
    assert parsed["approved"] is False


def test_build_option_selection():
    msg = ClaudeBridge.build_option_selection("q_1", ["Option A"])
    parsed = json.loads(msg)
    assert parsed["type"] == "option_selection"
    assert parsed["question_id"] == "q_1"
    assert parsed["selected_options"] == ["Option A"]


def test_build_interrupt():
    msg = ClaudeBridge.build_interrupt()
    parsed = json.loads(msg)
    assert parsed["type"] == "interrupt"


def test_classify_stream_event():
    line = json.dumps({"type": "stream_event", "event": {"type": "content_block_delta"}})
    assert ClaudeBridge.classify_message(line) == MessageType.STREAM_EVENT


def test_classify_permission_request():
    line = json.dumps({"type": "permission_request", "tool_name": "Bash"})
    assert ClaudeBridge.classify_message(line) == MessageType.PERMISSION_REQUEST


def test_classify_elicitation():
    line = json.dumps({"type": "elicitation_dialog", "questions": []})
    assert ClaudeBridge.classify_message(line) == MessageType.QUESTION


def test_classify_assistant_message():
    line = json.dumps({"type": "assistant_message", "content": "hello"})
    assert ClaudeBridge.classify_message(line) == MessageType.ASSISTANT_MESSAGE


def test_classify_result():
    line = json.dumps({"type": "result", "output": "done"})
    assert ClaudeBridge.classify_message(line) == MessageType.RESULT


def test_classify_unknown():
    line = json.dumps({"type": "something_else"})
    assert ClaudeBridge.classify_message(line) == MessageType.UNKNOWN


def test_extract_text_delta():
    event = {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "delta": {"type": "text_delta", "text": "Hello"},
        },
    }
    text = ClaudeBridge.extract_text_delta(event)
    assert text == "Hello"


def test_extract_text_delta_not_text():
    event = {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "delta": {"type": "input_json_delta", "partial_json": "{}"},
        },
    }
    text = ClaudeBridge.extract_text_delta(event)
    assert text is None
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_claude_bridge.py -v`
Expected: FAIL — `ModuleNotFoundError`

**Step 3: Implement the Claude bridge**

```python
# flow/claude_bridge.py
import asyncio
import json
from enum import Enum, auto
from typing import AsyncIterator, Optional


class MessageType(Enum):
    STREAM_EVENT = auto()
    PERMISSION_REQUEST = auto()
    QUESTION = auto()
    ASSISTANT_MESSAGE = auto()
    RESULT = auto()
    UNKNOWN = auto()


_TYPE_MAP = {
    "stream_event": MessageType.STREAM_EVENT,
    "permission_request": MessageType.PERMISSION_REQUEST,
    "elicitation_dialog": MessageType.QUESTION,
    "assistant_message": MessageType.ASSISTANT_MESSAGE,
    "result": MessageType.RESULT,
}


class ClaudeBridge:
    def __init__(self) -> None:
        self._process: Optional[asyncio.subprocess.Process] = None

    async def start(self) -> None:
        self._process = await asyncio.create_subprocess_exec(
            "claude",
            "-p",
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

    async def read_messages(self) -> AsyncIterator[tuple[MessageType, dict]]:
        if not self._process or not self._process.stdout:
            return
        async for line in self._process.stdout:
            text = line.decode().strip()
            if not text:
                continue
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                continue
            msg_type = self.classify_message(text)
            yield msg_type, data

    async def stop(self) -> None:
        if self._process:
            self._process.terminate()
            await self._process.wait()

    @staticmethod
    def build_user_message(content: str) -> str:
        return json.dumps({"type": "user", "content": content})

    @staticmethod
    def build_tool_approval(tool_use_id: str, approved: bool) -> str:
        return json.dumps({
            "type": "tool_approval",
            "tool_use_id": tool_use_id,
            "approved": approved,
        })

    @staticmethod
    def build_option_selection(question_id: str, options: list[str]) -> str:
        return json.dumps({
            "type": "option_selection",
            "question_id": question_id,
            "selected_options": options,
        })

    @staticmethod
    def build_interrupt() -> str:
        return json.dumps({"type": "interrupt"})

    @staticmethod
    def classify_message(line: str) -> MessageType:
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            return MessageType.UNKNOWN
        return _TYPE_MAP.get(data.get("type", ""), MessageType.UNKNOWN)

    @staticmethod
    def extract_text_delta(event: dict) -> Optional[str]:
        inner = event.get("event", {})
        if inner.get("type") != "content_block_delta":
            return None
        delta = inner.get("delta", {})
        if delta.get("type") != "text_delta":
            return None
        return delta.get("text")


def _clean_env() -> dict[str, str]:
    import os
    env = os.environ.copy()
    env.pop("CLAUDECODE", None)
    return env
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_claude_bridge.py -v`
Expected: All 13 tests PASS

**Step 5: Commit**

```bash
git add flow/claude_bridge.py tests/test_claude_bridge.py
git commit -m "feat: Claude Code subprocess bridge with stream-json protocol"
```

---

### Task 5: Audio Device Manager

**Files:**
- Create: `flow/audio.py`

**Step 1: Implement audio device manager**

```python
# flow/audio.py
import asyncio
import queue
import numpy as np
import sounddevice as sd
from typing import Optional


class AudioCapture:
    """Captures mic audio into an asyncio queue as PCM chunks."""

    def __init__(self, sample_rate: int = 16000, channels: int = 1, chunk_ms: int = 100):
        self.sample_rate = sample_rate
        self.channels = channels
        self.chunk_size = int(sample_rate * chunk_ms / 1000)
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._stream: Optional[sd.InputStream] = None
        self._paused = False

    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        if not self._paused:
            self._queue.put(bytes(indata))

    def start(self) -> None:
        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="int16",
            blocksize=self.chunk_size,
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

    async def read_chunk(self) -> bytes:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._queue.get)


class AudioPlayer:
    """Plays PCM audio chunks through speakers."""

    def __init__(self, sample_rate: int = 16000, channels: int = 1):
        self.sample_rate = sample_rate
        self.channels = channels
        self._stream: Optional[sd.OutputStream] = None

    def start(self) -> None:
        self._stream = sd.OutputStream(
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

    def play(self, pcm_data: bytes) -> None:
        if self._stream:
            audio = np.frombuffer(pcm_data, dtype=np.int16)
            self._stream.write(audio.reshape(-1, self.channels))
```

**Step 2: Smoke test (manual — requires mic/speakers)**

Run: `uv run python -c "from flow.audio import AudioCapture, AudioPlayer; print('imports ok')"`
Expected: `imports ok`

**Step 3: Commit**

```bash
git add flow/audio.py
git commit -m "feat: audio capture and playback using sounddevice"
```

---

### Task 6: Sarvam STT Client

**Files:**
- Create: `flow/stt.py`
- Create: `tests/test_stt.py`

**Step 1: Write the failing test**

```python
# tests/test_stt.py
import pytest
from flow.stt import SttEvent, SttEventType, parse_stt_message


def test_parse_speech_start():
    msg = {"type": "speech_start"}
    event = parse_stt_message(msg)
    assert event.event_type == SttEventType.SPEECH_START
    assert event.text is None


def test_parse_speech_end():
    msg = {"type": "speech_end"}
    event = parse_stt_message(msg)
    assert event.event_type == SttEventType.SPEECH_END


def test_parse_transcript():
    msg = {"type": "transcript", "text": "hello world"}
    event = parse_stt_message(msg)
    assert event.event_type == SttEventType.TRANSCRIPT
    assert event.text == "hello world"


def test_parse_unknown():
    msg = {"type": "something_else"}
    event = parse_stt_message(msg)
    assert event.event_type == SttEventType.UNKNOWN
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_stt.py -v`
Expected: FAIL — `ModuleNotFoundError`

**Step 3: Implement STT client**

```python
# flow/stt.py
import asyncio
import base64
from dataclasses import dataclass
from enum import Enum, auto
from typing import AsyncIterator, Callable, Optional

from sarvamai import AsyncSarvamAI

from flow.audio import AudioCapture
from flow.config import Config


class SttEventType(Enum):
    SPEECH_START = auto()
    SPEECH_END = auto()
    TRANSCRIPT = auto()
    UNKNOWN = auto()


@dataclass
class SttEvent:
    event_type: SttEventType
    text: Optional[str] = None


_EVENT_MAP = {
    "speech_start": SttEventType.SPEECH_START,
    "speech_end": SttEventType.SPEECH_END,
    "transcript": SttEventType.TRANSCRIPT,
}


def parse_stt_message(msg: dict) -> SttEvent:
    event_type = _EVENT_MAP.get(msg.get("type", ""), SttEventType.UNKNOWN)
    text = msg.get("text") if event_type == SttEventType.TRANSCRIPT else None
    return SttEvent(event_type=event_type, text=text)


class SttClient:
    def __init__(self, config: Config, audio: AudioCapture):
        self._config = config
        self._audio = audio
        self._client = AsyncSarvamAI(api_subscription_key=config.sarvam_api_key)

    async def stream(self, on_event: Callable[[SttEvent], None]) -> None:
        async with self._client.speech_to_text_streaming.connect(
            model=self._config.stt_model,
            mode=self._config.stt_mode,
            language_code=self._config.language_code,
            high_vad_sensitivity=self._config.vad_sensitivity,
            vad_signals=True,
            sample_rate=self._config.sample_rate,
            input_audio_codec="pcm_s16le",
        ) as ws:
            # Start a task to continuously send audio
            send_task = asyncio.create_task(self._send_audio(ws))

            try:
                async for message in ws:
                    if isinstance(message, dict):
                        event = parse_stt_message(message)
                        on_event(event)
            finally:
                send_task.cancel()

    async def _send_audio(self, ws) -> None:
        while True:
            chunk = await self._audio.read_chunk()
            encoded = base64.b64encode(chunk).decode("utf-8")
            await ws.transcribe(
                audio=encoded,
                encoding="pcm_s16le",
                sample_rate=self._config.sample_rate,
            )
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_stt.py -v`
Expected: All 4 tests PASS

**Step 5: Commit**

```bash
git add flow/stt.py tests/test_stt.py
git commit -m "feat: Sarvam STT streaming client with event parsing"
```

---

### Task 7: Sarvam TTS Client

**Files:**
- Create: `flow/tts.py`

**Step 1: Implement TTS client**

```python
# flow/tts.py
import asyncio
import base64
from typing import Callable

from sarvamai import AsyncSarvamAI, AudioOutput, EventResponse

from flow.audio import AudioPlayer
from flow.config import Config


class TtsClient:
    def __init__(self, config: Config, player: AudioPlayer):
        self._config = config
        self._player = player
        self._client = AsyncSarvamAI(api_subscription_key=config.sarvam_api_key)

    async def speak(self, text: str, on_done: Callable[[], None]) -> None:
        if not text.strip():
            on_done()
            return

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
                    self._player.play(audio_chunk)
                elif isinstance(message, EventResponse):
                    if message.data.event_type == "final":
                        break

        on_done()
```

**Step 2: Smoke test imports**

Run: `uv run python -c "from flow.tts import TtsClient; print('ok')"`
Expected: `ok`

**Step 3: Commit**

```bash
git add flow/tts.py
git commit -m "feat: Sarvam TTS streaming client with PCM playback"
```

---

### Task 8: Conversation Manager (Main Loop)

**Files:**
- Create: `flow/main.py`

**Step 1: Implement the main conversation loop**

```python
# flow/main.py
import argparse
import asyncio
import sys

from flow.audio import AudioCapture, AudioPlayer
from flow.claude_bridge import ClaudeBridge, MessageType
from flow.config import Config
from flow.state_machine import FlowState, StateMachine
from flow.stt import SttClient, SttEvent, SttEventType
from flow.summarizer import summarize
from flow.tts import TtsClient


class Flow:
    def __init__(self, config: Config):
        self._config = config
        self._sm = StateMachine(on_change=self._on_state_change)
        self._audio_capture = AudioCapture(sample_rate=config.sample_rate)
        self._audio_player = AudioPlayer(sample_rate=config.sample_rate)
        self._claude = ClaudeBridge()
        self._stt = SttClient(config, self._audio_capture)
        self._tts = TtsClient(config, self._audio_player)
        self._accumulated_text = ""
        self._response_buffer = ""
        self._pending_permission: dict | None = None
        self._pending_question: dict | None = None

    async def run(self) -> None:
        print("flow: starting...")
        self._audio_capture.start()
        self._audio_player.start()
        await self._claude.start()
        print("flow: listening (speak to begin)")

        stt_task = asyncio.create_task(self._stt.stream(self._on_stt_event))
        claude_task = asyncio.create_task(self._process_claude_output())

        try:
            await asyncio.gather(stt_task, claude_task)
        except KeyboardInterrupt:
            pass
        finally:
            await self._shutdown()

    def _on_state_change(self, old: FlowState, new: FlowState) -> None:
        print(f"flow: [{old.name}] -> [{new.name}]")

    def _on_stt_event(self, event: SttEvent) -> None:
        if event.event_type == SttEventType.SPEECH_START:
            if self._sm.state == FlowState.IDLE:
                self._sm.on_speech_start()
                self._accumulated_text = ""

        elif event.event_type == SttEventType.TRANSCRIPT:
            if event.text:
                self._accumulated_text += event.text + " "

        elif event.event_type == SttEventType.SPEECH_END:
            if self._sm.state == FlowState.LISTENING:
                self._sm.on_speech_end()
                asyncio.create_task(self._handle_user_input())

    async def _handle_user_input(self) -> None:
        text = self._accumulated_text.strip()
        if not text:
            self._sm.state = FlowState.IDLE
            return

        print(f"flow: you said: {text}")

        if self._sm.state == FlowState.SENDING:
            if self._pending_permission:
                await self._handle_permission_answer(text)
                return
            if self._pending_question:
                await self._handle_question_answer(text)
                return

            msg = ClaudeBridge.build_user_message(text)
            await self._claude.send(msg)
            self._sm.on_claude_stream_start()
            self._response_buffer = ""

    async def _handle_permission_answer(self, text: str) -> None:
        lower = text.lower().strip()
        approved = lower in ("yes", "yeah", "yep", "sure", "allow", "go ahead", "do it")
        tool_id = self._pending_permission.get("tool_use_id", "")
        msg = ClaudeBridge.build_tool_approval(tool_id, approved)
        await self._claude.send(msg)
        self._pending_permission = None
        self._sm.on_voice_answer()
        print(f"flow: {'approved' if approved else 'denied'} tool use")

    async def _handle_question_answer(self, text: str) -> None:
        question_data = self._pending_question
        question_id = question_data.get("question_id", "")
        options = question_data.get("options", [])

        selected = self._match_option(text, options)
        msg = ClaudeBridge.build_option_selection(question_id, [selected])
        await self._claude.send(msg)
        self._pending_question = None
        self._sm.on_voice_answer()
        print(f"flow: selected: {selected}")

    def _match_option(self, text: str, options: list[dict]) -> str:
        lower = text.lower().strip()

        # Try numeric match ("option 1", "go with 2", "3", "third")
        ordinals = {"first": 0, "second": 1, "third": 2, "fourth": 3}
        for word, idx in ordinals.items():
            if word in lower and idx < len(options):
                return options[idx].get("label", "")

        for i in range(len(options)):
            if str(i + 1) in lower:
                return options[i].get("label", "")

        # Try label name match
        for opt in options:
            label = opt.get("label", "")
            if label.lower() in lower:
                return label

        # Default to first option
        return options[0].get("label", "") if options else text

    async def _process_claude_output(self) -> None:
        async for msg_type, data in self._claude.read_messages():
            if msg_type == MessageType.STREAM_EVENT:
                text = ClaudeBridge.extract_text_delta(data)
                if text:
                    self._response_buffer += text

            elif msg_type == MessageType.PERMISSION_REQUEST:
                self._pending_permission = data
                self._sm.on_permission_request()
                tool = data.get("tool_name", "a tool")
                prompt = f"Claude wants to use {tool}. Should I allow it?"
                self._audio_capture.pause()
                self._sm.on_response_ready()
                await self._tts.speak(prompt, self._on_tts_done)

            elif msg_type == MessageType.QUESTION:
                self._pending_question = data
                self._sm.on_question()
                prompt = self._format_question(data)
                self._audio_capture.pause()
                self._sm.on_response_ready()
                await self._tts.speak(prompt, self._on_tts_done)

            elif msg_type in (MessageType.ASSISTANT_MESSAGE, MessageType.RESULT):
                if self._response_buffer and self._sm.state == FlowState.PROCESSING:
                    summary = summarize(self._response_buffer)
                    if summary:
                        self._audio_capture.pause()
                        self._sm.on_response_ready()
                        await self._tts.speak(summary, self._on_tts_done)
                    else:
                        self._sm.on_response_ready()
                        self._sm.on_speaking_done()
                    self._response_buffer = ""

    def _format_question(self, data: dict) -> str:
        questions = data.get("questions", [])
        if not questions:
            return "Claude has a question but I couldn't parse it."
        q = questions[0]
        text = q.get("question", "Claude asks:")
        options = q.get("options", [])
        if options:
            labels = [f"Option {i+1}: {o.get('label', '')}" for i, o in enumerate(options)]
            text += " " + ". ".join(labels) + "."
        return text

    def _on_tts_done(self) -> None:
        self._sm.on_speaking_done()
        # Small delay before resuming mic
        asyncio.get_event_loop().call_later(0.2, self._audio_capture.resume)

    async def _shutdown(self) -> None:
        print("\nflow: shutting down...")
        self._audio_capture.stop()
        self._audio_player.stop()
        await self._claude.stop()


def cli() -> None:
    parser = argparse.ArgumentParser(description="Flow - Voice interface for Claude Code")
    parser.add_argument("--language", default="en-IN", help="Language code (default: en-IN)")
    parser.add_argument("--speaker", default="shubh", help="TTS speaker voice (default: shubh)")
    args = parser.parse_args()

    config = Config.from_env()
    config.language_code = args.language
    config.tts_speaker = args.speaker

    flow = Flow(config)

    try:
        asyncio.run(flow.run())
    except KeyboardInterrupt:
        print("\nflow: goodbye!")
        sys.exit(0)


if __name__ == "__main__":
    cli()
```

**Step 2: Verify imports**

Run: `uv run python -c "from flow.main import Flow; print('ok')"`
Expected: `ok`

**Step 3: Commit**

```bash
git add flow/main.py
git commit -m "feat: main conversation loop with full voice dialog"
```

---

### Task 9: Integration Test & Polish

**Files:**
- Modify: `flow/__init__.py`
- Create: `.env` (manually, not committed)

**Step 1: Update flow/__init__.py with version**

```python
# flow/__init__.py
__version__ = "0.1.0"
```

**Step 2: Create your .env file (manual)**

Run: `cp .env.example .env` then edit to add your actual Sarvam API key.

**Step 3: Run full test suite**

Run: `uv run pytest tests/ -v`
Expected: All tests PASS (state machine: 11, summarizer: 7, claude bridge: 13, stt: 4 = 35 total)

**Step 4: Smoke test the full app (requires mic + speakers + API key)**

Run: `uv run flow`
Expected: Prints "flow: listening (speak to begin)" and responds to voice

**Step 5: Commit**

```bash
git add flow/__init__.py
git commit -m "feat: flow v0.1.0 — voice interface for Claude Code"
```

---

## Task Summary

| Task | Component | Tests |
|------|-----------|-------|
| 1 | Project scaffolding | Sanity check |
| 2 | State machine | 11 tests |
| 3 | Response summarizer | 7 tests |
| 4 | Claude Code bridge | 13 tests |
| 5 | Audio device manager | Import check |
| 6 | Sarvam STT client | 4 tests |
| 7 | Sarvam TTS client | Import check |
| 8 | Main conversation loop | Import check |
| 9 | Integration test & polish | Full suite (35 tests) |
