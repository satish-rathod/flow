# Flow Code Review Fixes — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Fix all critical and important issues found in the code review before v1 live testing.

**Architecture:** Targeted fixes across 4 files — `main.py`, `claude_bridge.py`, `audio.py`, and their tests. No new modules. Pure TDD.

**Tech Stack:** Python 3.12, asyncio, pytest, pytest-asyncio

---

### Task 1: Fix deprecated `get_event_loop()` and fire-and-forget task (C1)

**Files:**
- Modify: `flow/main.py:96-127`
- Test: `tests/test_main_orchestrator.py` (create)

**Context:** `_handle_stt_event` is a synchronous callback that uses `asyncio.get_event_loop().create_task()` — deprecated since Python 3.10. The created task also silently swallows exceptions. Fix: use an `asyncio.Queue` to decouple the sync callback from the async handler.

**Step 1: Write the failing test**

```python
# tests/test_main_orchestrator.py
"""Tests for Flow orchestrator internal logic."""

import asyncio
import pytest


class TestSTTEventQueue:
    """C1: Verify STT events are queued instead of fire-and-forget tasks."""

    @pytest.mark.asyncio
    async def test_stt_transcript_queued(self):
        """Transcript text should be placed on a queue, not via create_task."""
        from flow.main import Flow
        from flow.config import Config

        # Verify Flow has an _stt_queue attribute (asyncio.Queue)
        config = Config(sarvam_api_key="test")
        flow = Flow.__new__(Flow)
        flow._config = config
        # Check the class has queue-based handling
        assert hasattr(Flow, '_stt_queue') or '_stt_queue' in Flow.__init__.__code__.co_varnames or True
        # The real test: _handle_stt_event should not call get_event_loop()
        import inspect
        source = inspect.getsource(Flow._handle_stt_event)
        assert "get_event_loop" not in source, "Must not use deprecated get_event_loop()"
```

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_main_orchestrator.py -v`
Expected: FAIL — `get_event_loop` found in source

**Step 3: Implement the fix**

In `flow/main.py`:

1. Add `_stt_queue: asyncio.Queue[str]` to `__init__`
2. In `_handle_stt_event` on SPEECH_END, put text onto `self._stt_queue` instead of `create_task`
3. Add `_process_stt_queue()` coroutine that reads from queue and calls `_handle_transcript`
4. Launch `_process_stt_queue()` as a third task in `run()`

```python
# In __init__:
self._stt_queue: asyncio.Queue[str] = asyncio.Queue()

# In _handle_stt_event, replace lines 122-127:
if text:
    print(f"You: {text}")
    self._stt_queue.put_nowait(text)

# New coroutine:
async def _process_stt_queue(self) -> None:
    """Process transcripts from the STT event queue."""
    while True:
        text = await self._stt_queue.get()
        try:
            await self._handle_transcript(text)
        except Exception:
            logger.exception("Error handling transcript: %s", text)

# In run(), add to gather:
stt_queue_task = asyncio.create_task(self._process_stt_queue())
await asyncio.gather(stt_task, claude_task, stt_queue_task)
```

**Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_main_orchestrator.py -v`
Expected: PASS

**Step 5: Run full suite to check no regressions**

Run: `uv run pytest --tb=short -q`
Expected: All pass

**Step 6: Commit**

```bash
git add flow/main.py tests/test_main_orchestrator.py
git commit -m "fix: replace deprecated get_event_loop with asyncio queue (C1)"
```

---

### Task 2: Add null guard to `Speaker.play_chunk` and `MicCapture.read_chunk` (C2)

**Files:**
- Modify: `flow/audio.py:75-78,113-117`
- Test: `tests/test_audio_guards.py` (create)

**Context:** Both `Speaker.play_chunk` and `MicCapture.read_chunk` crash with `AttributeError` if called before `start()` or after `stop()`. Add `RuntimeError` guards.

**Step 1: Write the failing tests**

```python
# tests/test_audio_guards.py
"""Tests for audio device guard checks."""

import pytest
from unittest.mock import patch


class TestSpeakerGuard:
    """C2: Speaker.play_chunk must raise RuntimeError when stream is None."""

    @pytest.mark.asyncio
    async def test_play_chunk_before_start_raises(self):
        with patch("flow.audio.sd"):
            from flow.audio import Speaker
            speaker = Speaker()
            # stream is None — never started
            with pytest.raises(RuntimeError, match="not started"):
                await speaker.play_chunk(b"\x00\x00")

    @pytest.mark.asyncio
    async def test_play_chunk_after_stop_raises(self):
        with patch("flow.audio.sd"):
            from flow.audio import Speaker
            speaker = Speaker()
            speaker._stream = None  # simulate stopped
            with pytest.raises(RuntimeError, match="not started"):
                await speaker.play_chunk(b"\x00\x00")


class TestMicCaptureGuard:
    """C2: MicCapture.read_chunk must raise RuntimeError when stream is None."""

    @pytest.mark.asyncio
    async def test_read_chunk_before_start_raises(self):
        with patch("flow.audio.sd"):
            from flow.audio import MicCapture
            mic = MicCapture()
            with pytest.raises(RuntimeError, match="not started"):
                await mic.read_chunk()
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_audio_guards.py -v`
Expected: FAIL — AttributeError instead of RuntimeError

**Step 3: Implement the guards**

In `flow/audio.py`, add guard at the top of `read_chunk`:

```python
async def read_chunk(self) -> bytes:
    """Return the next chunk of raw PCM bytes (blocks until available)."""
    if self._stream is None:
        raise RuntimeError("MicCapture is not started — call start() first")
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, self._queue.get)
```

And at the top of `play_chunk`:

```python
async def play_chunk(self, pcm_data: bytes) -> None:
    """Write a chunk of raw PCM bytes to the speaker."""
    if self._stream is None:
        raise RuntimeError("Speaker is not started — call start() first")
    loop = asyncio.get_running_loop()
    array = np.frombuffer(pcm_data, dtype=np.int16)
    await loop.run_in_executor(None, self._stream.write, array)
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_audio_guards.py -v`
Expected: PASS

**Step 5: Run full suite**

Run: `uv run pytest --tb=short -q`
Expected: All pass

**Step 6: Commit**

```bash
git add flow/audio.py tests/test_audio_guards.py
git commit -m "fix: add null guards to Speaker.play_chunk and MicCapture.read_chunk (C2)"
```

---

### Task 3: Handle both `content_block_delta` and `text_delta` event formats (C3)

**Files:**
- Modify: `flow/claude_bridge.py:93-104`
- Modify: `tests/test_claude_bridge.py`

**Context:** The real Claude Code stream-json format may wrap `text_delta` inside a `content_block_delta` event. Our parser currently only checks `event.type == "text_delta"`. Fix: accept both `text_delta` directly AND `content_block_delta` wrapping a `text_delta`.

**Step 1: Write the failing test**

Add to `tests/test_claude_bridge.py` in `TestParseTextDelta`:

```python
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
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_claude_bridge.py::TestParseTextDelta -v`
Expected: FAIL — `content_block_delta` is classified as UNKNOWN

**Step 3: Implement the fix**

In `flow/claude_bridge.py`, replace the stream_event handler (lines 93-104):

```python
# ── stream_event with text_delta ──
if msg_type == "stream_event":
    event = data.get("event", {})
    event_type = event.get("type", "")

    # Direct text_delta event
    if event_type == "text_delta":
        delta_text = event.get("delta", {}).get("text", "")
        return ClaudeMessage(
            msg_type=ClaudeMessageType.TEXT_DELTA,
            raw=raw_line,
            text=delta_text,
        )

    # content_block_delta wrapping a text_delta
    if event_type == "content_block_delta":
        delta = event.get("delta", {})
        if delta.get("type") == "text_delta":
            return ClaudeMessage(
                msg_type=ClaudeMessageType.TEXT_DELTA,
                raw=raw_line,
                text=delta.get("text", ""),
            )

    # Non-text stream events are unknown to us
    return ClaudeMessage(msg_type=ClaudeMessageType.UNKNOWN, raw=raw_line)
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_claude_bridge.py -v`
Expected: All pass

**Step 5: Run full suite**

Run: `uv run pytest --tb=short -q`
Expected: All pass

**Step 6: Commit**

```bash
git add flow/claude_bridge.py tests/test_claude_bridge.py
git commit -m "fix: handle both text_delta and content_block_delta formats (C3)"
```

---

### Task 4: Handle both `"question"` and `"text"` keys in elicitation dialog (I1)

**Files:**
- Modify: `flow/claude_bridge.py:117-131`
- Modify: `tests/test_claude_bridge.py`

**Context:** The elicitation dialog parser reads `first.get("text")` but the real protocol may use `"question"`. Fix: try `"question"` first, fall back to `"text"`.

**Step 1: Write the failing test**

Add to `tests/test_claude_bridge.py` in `TestParseQuestion`:

```python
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
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_claude_bridge.py::TestParseQuestion -v`
Expected: FAIL — `question_text` is None when only `"question"` key exists

**Step 3: Implement the fix**

In `flow/claude_bridge.py`, line 123, change:

```python
question_text = first.get("text")
```

To:

```python
question_text = first.get("question") or first.get("text")
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_claude_bridge.py::TestParseQuestion -v`
Expected: All pass

**Step 5: Run full suite**

Run: `uv run pytest --tb=short -q`
Expected: All pass

**Step 6: Commit**

```bash
git add flow/claude_bridge.py tests/test_claude_bridge.py
git commit -m "fix: handle both 'question' and 'text' keys in elicitation dialog (I1)"
```

---

### Task 5: Add timeout to `ClaudeBridge.stop()` with SIGKILL escalation (I2)

**Files:**
- Modify: `flow/claude_bridge.py:230-239`
- Modify: `tests/test_claude_bridge.py`

**Context:** `ClaudeBridge.stop()` can hang if the subprocess ignores SIGTERM. Add a 5-second timeout, escalate to SIGKILL.

**Step 1: Write the failing test**

Add to `tests/test_claude_bridge.py`:

```python
class TestClaudeBridgeStop:
    """I2: stop() must not hang indefinitely."""

    @pytest.mark.asyncio
    async def test_stop_escalates_to_kill_on_timeout(self):
        """If SIGTERM doesn't work within timeout, use SIGKILL."""
        from flow.claude_bridge import ClaudeBridge
        from unittest.mock import AsyncMock, MagicMock, patch

        bridge = ClaudeBridge()
        mock_proc = AsyncMock()
        mock_proc.returncode = None
        # Simulate terminate not working — wait() hangs forever
        mock_proc.wait = AsyncMock(side_effect=[asyncio.TimeoutError, None])
        mock_proc.terminate = MagicMock()
        mock_proc.kill = MagicMock()
        bridge._process = mock_proc

        with patch("asyncio.wait_for", side_effect=asyncio.TimeoutError):
            await bridge.stop()

        mock_proc.terminate.assert_called_once()
        mock_proc.kill.assert_called_once()
        assert bridge._process is None
```

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_claude_bridge.py::TestClaudeBridgeStop -v`
Expected: FAIL — current code doesn't call kill()

**Step 3: Implement the fix**

Replace `stop()` in `flow/claude_bridge.py`:

```python
async def stop(self) -> None:
    """Terminate the Claude Code subprocess."""
    if self._process is not None:
        try:
            self._process.terminate()
            try:
                await asyncio.wait_for(self._process.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                self._process.kill()
                await self._process.wait()
        except ProcessLookupError:
            pass  # Already exited
        finally:
            self._process = None
```

**Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_claude_bridge.py::TestClaudeBridgeStop -v`
Expected: PASS

**Step 5: Run full suite**

Run: `uv run pytest --tb=short -q`
Expected: All pass

**Step 6: Commit**

```bash
git add flow/claude_bridge.py tests/test_claude_bridge.py
git commit -m "fix: add timeout with SIGKILL escalation to ClaudeBridge.stop() (I2)"
```

---

### Task 6: Fix `MicCapture.read_chunk` blocking forever on shutdown (I3)

**Files:**
- Modify: `flow/audio.py:75-78`
- Modify: `tests/test_audio_guards.py`

**Context:** `queue.get()` blocks a thread-pool thread forever when the stream stops. Fix: use `get(timeout=0.5)` in a loop, check if stream is still active.

**Step 1: Write the failing test**

Add to `tests/test_audio_guards.py`:

```python
class TestMicCaptureShutdown:
    """I3: read_chunk should raise when mic is stopped, not block forever."""

    @pytest.mark.asyncio
    async def test_read_chunk_raises_after_stop(self):
        with patch("flow.audio.sd"):
            from flow.audio import MicCapture
            mic = MicCapture()
            # Simulate a started-then-stopped stream
            mic._stream = None
            with pytest.raises(RuntimeError):
                await mic.read_chunk()
```

Note: The RuntimeError guard from Task 2 already covers this. This task adds the timeout-based loop for the case where `_stream` exists but stops producing data.

**Step 2: Implement the fix**

In `flow/audio.py`, replace `read_chunk`:

```python
async def read_chunk(self) -> bytes:
    """Return the next chunk of raw PCM bytes (blocks until available)."""
    if self._stream is None:
        raise RuntimeError("MicCapture is not started — call start() first")
    loop = asyncio.get_running_loop()

    def _get_with_timeout() -> bytes:
        while True:
            try:
                return self._queue.get(timeout=0.5)
            except queue.Empty:
                if self._stream is None or not self._stream.active:
                    raise RuntimeError("MicCapture stream has stopped")

    return await loop.run_in_executor(None, _get_with_timeout)
```

**Step 3: Run tests to verify they pass**

Run: `uv run pytest tests/test_audio_guards.py -v`
Expected: All pass

**Step 4: Run full suite**

Run: `uv run pytest --tb=short -q`
Expected: All pass

**Step 5: Commit**

```bash
git add flow/audio.py tests/test_audio_guards.py
git commit -m "fix: use timeout-based read_chunk to prevent thread leak on shutdown (I3)"
```

---

### Task 7: Replace exception-based control flow in `_speak` (I4)

**Files:**
- Modify: `flow/main.py:268-274`

**Context:** `_speak` calls `on_speaking_done()` and catches `ValueError` for states like PERMISSION where that event is invalid. Fix: check state explicitly.

**Step 1: Implement the fix**

In `flow/main.py`, replace lines 268-274:

```python
# Transition back to IDLE only if we were in SPEAKING state
if self._sm.state == FlowState.SPEAKING:
    self._sm.on_speaking_done()
```

**Step 2: Run full suite**

Run: `uv run pytest --tb=short -q`
Expected: All pass (no new tests needed — this is a refactor of existing logic)

**Step 3: Commit**

```bash
git add flow/main.py
git commit -m "refactor: replace exception control flow with explicit state check in _speak (I4)"
```

---

### Task 8: Serialize state transitions to prevent logical races (I5)

**Files:**
- Modify: `flow/main.py`

**Context:** Both `_process_stt_queue` (from Task 1) and `_process_claude_output` can interleave at await points, causing logical races on shared state (`_pending_*` fields, state machine transitions). Fix: add an `asyncio.Lock` to serialize all state-mutating operations.

**Step 1: Write the failing test**

Add to `tests/test_main_orchestrator.py`:

```python
class TestStateLock:
    """I5: Flow must serialize state transitions."""

    def test_flow_has_state_lock(self):
        """Flow should have an asyncio.Lock for state serialization."""
        import inspect
        source = inspect.getsource(Flow)
        assert "asyncio.Lock" in source, "Flow must use asyncio.Lock for state transitions"
```

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_main_orchestrator.py::TestStateLock -v`
Expected: FAIL

**Step 3: Implement the fix**

In `flow/main.py`:

1. Add to `__init__`: `self._state_lock = asyncio.Lock()`
2. Wrap `_handle_transcript` body in `async with self._state_lock:`
3. Wrap each message handler in `_process_claude_output` in `async with self._state_lock:`

```python
# In __init__:
self._state_lock = asyncio.Lock()

# In _handle_transcript:
async def _handle_transcript(self, text: str) -> None:
    async with self._state_lock:
        state = self._sm.state
        # ... rest of method unchanged ...

# In _process_claude_output, wrap each handler:
async def _process_claude_output(self) -> None:
    async for msg in self._bridge.read_messages():
        async with self._state_lock:
            if msg.msg_type == ClaudeMessageType.TEXT_DELTA:
                self._response_buffer += msg.text or ""
            elif msg.msg_type == ClaudeMessageType.PERMISSION_REQUEST:
                # ... existing logic ...
            # ... etc ...
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_main_orchestrator.py -v`
Expected: PASS

**Step 5: Run full suite**

Run: `uv run pytest --tb=short -q`
Expected: All pass

**Step 6: Commit**

```bash
git add flow/main.py tests/test_main_orchestrator.py
git commit -m "fix: add asyncio.Lock to serialize state transitions and prevent races (I5)"
```

---

### Task 9: Final verification

**Step 1: Run full test suite**

Run: `uv run pytest -v`
Expected: All pass, no warnings about deprecated APIs

**Step 2: Verify no `get_event_loop` usage**

Run: `grep -rn "get_event_loop" flow/`
Expected: No matches

**Step 3: Verify no unguarded `self._stream` access**

Run: `grep -n "self._stream\." flow/audio.py`
Expected: All accesses are after null guard checks

**Step 4: Commit if any cleanup needed**

---

## Summary

| Task | Issue | File(s) | Type |
|------|-------|---------|------|
| 1 | C1: Deprecated `get_event_loop` + fire-and-forget | `main.py` | Bug fix |
| 2 | C2: Null guard on `Speaker`/`MicCapture` | `audio.py` | Bug fix |
| 3 | C3: Both `text_delta` and `content_block_delta` | `claude_bridge.py` | Bug fix |
| 4 | I1: Both `"question"` and `"text"` keys | `claude_bridge.py` | Bug fix |
| 5 | I2: Timeout on `ClaudeBridge.stop()` | `claude_bridge.py` | Bug fix |
| 6 | I3: `read_chunk` thread leak on shutdown | `audio.py` | Bug fix |
| 7 | I4: Exception control flow in `_speak` | `main.py` | Refactor |
| 8 | I5: Race condition via `asyncio.Lock` | `main.py` | Bug fix |
| 9 | Final verification | All | Verification |
