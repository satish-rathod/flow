# Voice Command UX Improvements — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Fix the always-first-option bug, reduce TUI noise, and add visual indicators for permission/question prompts in bridge mode.

**Architecture:** Four independent fixes: (1) add delays between keystrokes in bridge pty writes, (2) extend ordinal vocabulary, (3) debounce ResponsePanel flush + expand noise filter, (4) detect `❯` patterns in bridge output and show styled prompt indicators.

**Tech Stack:** Python, asyncio, Textual (TUI framework), WebSocket bridge protocol, regex

---

### Task 1: Extend ordinals in voice_intent.py

**Files:**
- Modify: `flow/voice_intent.py:30-38`
- Modify: `tests/test_voice_intent.py:144-176`

**Step 1: Write failing tests for 5th–10th ordinals**

Add to `tests/test_voice_intent.py` after `TestParseOptionByOrdinal`:

```python
class TestParseOptionByExtendedOrdinal:
    """Option selection by extended ordinal words (5th–10th)."""

    OPTIONS = [
        {"label": "Opt1"}, {"label": "Opt2"}, {"label": "Opt3"},
        {"label": "Opt4"}, {"label": "Opt5"}, {"label": "Opt6"},
        {"label": "Opt7"}, {"label": "Opt8"}, {"label": "Opt9"},
        {"label": "Opt10"},
    ]

    def test_fifth(self):
        assert parse_option_choice("fifth", self.OPTIONS) == "Opt5"

    def test_sixth(self):
        assert parse_option_choice("sixth", self.OPTIONS) == "Opt6"

    def test_seventh(self):
        assert parse_option_choice("seventh", self.OPTIONS) == "Opt7"

    def test_eighth(self):
        assert parse_option_choice("eighth", self.OPTIONS) == "Opt8"

    def test_ninth(self):
        assert parse_option_choice("ninth", self.OPTIONS) == "Opt9"

    def test_tenth(self):
        assert parse_option_choice("tenth", self.OPTIONS) == "Opt10"

    def test_5th(self):
        assert parse_option_choice("5th", self.OPTIONS) == "Opt5"

    def test_6th(self):
        assert parse_option_choice("6th", self.OPTIONS) == "Opt6"

    def test_7th(self):
        assert parse_option_choice("7th", self.OPTIONS) == "Opt7"

    def test_8th(self):
        assert parse_option_choice("8th", self.OPTIONS) == "Opt8"

    def test_9th(self):
        assert parse_option_choice("9th", self.OPTIONS) == "Opt9"

    def test_10th(self):
        assert parse_option_choice("10th", self.OPTIONS) == "Opt10"
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_voice_intent.py::TestParseOptionByExtendedOrdinal -v`
Expected: FAIL — "fifth" etc. not in `_ORDINALS`

**Step 3: Extend `_ORDINALS` and rebuild regex**

In `flow/voice_intent.py`, replace lines 30-38:

```python
_ORDINALS: dict[str, int] = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "1st": 1,
    "2nd": 2,
    "3rd": 3,
    "4th": 4,
    "5th": 5,
    "6th": 6,
    "7th": 7,
    "8th": 8,
    "9th": 9,
    "10th": 10,
}
```

The `_ORDINAL_RE` on lines 41-44 is dynamically built from `_ORDINALS` keys, so it automatically picks up the new entries.

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_voice_intent.py -v`
Expected: ALL PASS

**Step 5: Commit**

```bash
git add flow/voice_intent.py tests/test_voice_intent.py
git commit -m "feat: extend ordinals to 10th for voice option selection"
```

---

### Task 2: Fix keystroke delivery timing in bridge.py

**Files:**
- Modify: `flow/bridge.py:442-450`
- Test: `tests/test_bridge.py`

**Step 1: Write tests for key sequence splitting and the keys message type**

Add to `tests/test_bridge.py`:

```python
from flow.bridge import _split_key_sequence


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
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_bridge.py::TestSplitKeySequence -v`
Expected: FAIL — `_split_key_sequence` not defined

**Step 3: Implement `_split_key_sequence` and update keys handler**

In `flow/bridge.py`, add the helper function after the imports (after line 44):

```python
def _split_key_sequence(keys: str) -> list[str]:
    """Split a keystroke string into individual key events.

    Escape sequences (ESC [ ...) are kept as single units.
    Plain characters are split individually.
    """
    parts: list[str] = []
    i = 0
    while i < len(keys):
        if keys[i] == "\x1b" and i + 1 < len(keys) and keys[i + 1] == "[":
            # CSI escape sequence: ESC [ (params) final_byte
            j = i + 2
            while j < len(keys) and keys[j] not in "ABCDEFGHJKSTfmnsulh~":
                j += 1
            if j < len(keys):
                j += 1  # include the final byte
            parts.append(keys[i:j])
            i = j
        else:
            parts.append(keys[i])
            i += 1
    return parts
```

Replace the `keys` handler in `_handle_client_message` (lines 442-450) with:

```python
        elif msg.type == "keys":
            # Raw keystrokes — split into individual events with delays
            # so ink TUI processes each before the next arrives
            keys = msg.data.get("text", "")
            if keys and self._master_fd is not None:
                parts = _split_key_sequence(keys)
                try:
                    for i, part in enumerate(parts):
                        os.write(self._master_fd, part.encode("utf-8"))
                        if i < len(parts) - 1:
                            await asyncio.sleep(0.1)
                except OSError as e:
                    logger.warning("Failed to write keys to pty: %s", e)
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_bridge.py -v`
Expected: ALL PASS

**Step 5: Commit**

```bash
git add flow/bridge.py tests/test_bridge.py
git commit -m "fix: add delays between keystrokes so ink TUI processes arrow keys before Enter"
```

---

### Task 3: Reduce ResponsePanel noise — debounce bridge output

**Files:**
- Modify: `flow/ui/app.py:101-112` (add new fields in `__init__`)
- Modify: `flow/ui/app.py:321-378` (`_handle_bridge_message`)
- Modify: `flow/ui/app.py:350-358` (expand noise filter)
- Modify: `flow/ui/app.py:776-786` (`_cleanup_session`)

**Step 1: Add bridge output debounce fields**

In `flow/ui/app.py`, in `__init__`, after line 112 (`self._permission_future`), add:

```python
        # Bridge output debounce — coalesces small fragments into larger chunks
        self._bridge_flush_handle: asyncio.TimerHandle | None = None
        self._BRIDGE_FLUSH_SECS: float = 0.5
        self._last_response_text: str = ""
```

**Step 2: Add debounce timer cleanup to `_cleanup_session`**

In `_cleanup_session`, after the speech debounce cleanup (after line 786), add:

```python
        if self._bridge_flush_handle is not None:
            self._bridge_flush_handle.cancel()
            self._bridge_flush_handle = None
```

**Step 3: Expand noise filter keywords**

In `_handle_bridge_message`, replace the noise keyword list (lines 350-358) with:

```python
                if any(noise in s for noise in (
                    "ctrl+g to edit",
                    "esc to interrupt",
                    "? for shortcuts",
                    "MCP server needs auth",
                    "for shortcuts",
                    "Tempering",
                    "Thinking",
                    "Running",
                    "Writing",
                    "Reading",
                    "Searching",
                    "Compiling",
                    "Installing",
                )):
                    continue
```

Also add box-drawing stripping before the meaningful check — after line 341 (`s = line.strip()`), add:

```python
                # Strip leading box-drawing characters
                s = s.lstrip("\u2502\u251c\u2524\u250c\u2510\u2514\u2518\u2500\u2501\u2550\u2551|")
                s = s.strip()
```

**Step 4: Replace eager flush with debounced flush**

Replace the accumulate-and-flush block (lines 368-378) with:

```python
            # Accumulate into buffer — flush via debounce timer
            self._response_buffer += text + "\n"
            if len(self._response_buffer) > 1000:
                # Large buffer — flush immediately
                self._flush_bridge_buffer()
            else:
                # Reset debounce timer
                if self._bridge_flush_handle is not None:
                    self._bridge_flush_handle.cancel()
                loop = asyncio.get_event_loop()
                self._bridge_flush_handle = loop.call_later(
                    self._BRIDGE_FLUSH_SECS,
                    self._flush_bridge_buffer,
                )
```

**Step 5: Add `_flush_bridge_buffer` method**

Add after `_handle_bridge_message`:

```python
    def _flush_bridge_buffer(self) -> None:
        """Flush accumulated bridge output to the ResponsePanel."""
        self._bridge_flush_handle = None
        buffered = self._response_buffer.strip()
        self._response_buffer = ""
        if not buffered:
            return
        # Deduplicate — skip if identical to last entry
        if buffered == self._last_response_text:
            return
        self._last_response_text = buffered
        panel = self.query_one("#response-panel", ResponsePanel)
        panel.add_response(
            buffered[:200] + ("..." if len(buffered) > 200 else ""),
            full_text=buffered,
        )
```

**Step 6: Run full test suite**

Run: `uv run pytest tests/ -x`
Expected: ALL PASS

**Step 7: Commit**

```bash
git add flow/ui/app.py
git commit -m "fix: debounce bridge output flush to reduce ResponsePanel noise"
```

---

### Task 4: Add prompt detection and visual indicators

**Files:**
- Modify: `flow/ui/app.py:303-319` (add regex patterns)
- Modify: `flow/ui/app.py:76-112` (add `_bridge_prompt_type` field)
- Modify: `flow/ui/app.py:321-378` (detect prompts in `_handle_bridge_message`)

**Step 1: Add prompt detection regex patterns**

In `flow/ui/app.py`, after `_NOISE_RE` (line 319), add:

```python
    # Bridge prompt detection patterns (applied to ANSI-stripped text)
    _BRIDGE_PERMISSION_RE = __import__("re").compile(
        r"\u276f\s*(Yes|Allow)", __import__("re").IGNORECASE,
    )
    _BRIDGE_OPTION_RE = __import__("re").compile(
        r"\u276f\s*\S+",  # ❯ followed by option text
    )
```

**Step 2: Add prompt tracking field**

In `__init__`, after the bridge output debounce fields, add:

```python
        # Bridge prompt detection state
        self._bridge_prompt_type: str | None = None  # "permission", "question", or None
```

**Step 3: Add prompt detection in `_handle_bridge_message`**

Inside `_handle_bridge_message`, after the `text = "\n".join(meaningful)` line (line 365) and before the accumulate-into-buffer block, add:

```python
            # Detect interactive prompts and show styled indicators
            if self._BRIDGE_PERMISSION_RE.search(text):
                if self._bridge_prompt_type != "permission":
                    self._bridge_prompt_type = "permission"
                    panel = self.query_one("#response-panel", ResponsePanel)
                    panel.add_response(
                        "Permission requested — say 'yes' or 'no'",
                        full_text=text,
                    )
                return  # Suppress raw prompt text

            if self._BRIDGE_OPTION_RE.search(text) and any(
                c.isdigit() for c in text
            ):
                if self._bridge_prompt_type != "question":
                    self._bridge_prompt_type = "question"
                    # Extract option lines for display
                    option_lines = [
                        l for l in meaningful if any(c.isdigit() for c in l)
                    ]
                    display = "Choose an option — say 'first', 'second', or a number"
                    if option_lines:
                        display += "\n" + "\n".join(
                            f"  {l.replace(chr(0x276f), '>').strip()}"
                            for l in option_lines[:10]
                        )
                    panel = self.query_one("#response-panel", ResponsePanel)
                    panel.add_response(display, full_text=text)
                return  # Suppress raw prompt text

            # Clear prompt state when normal text arrives
            if self._bridge_prompt_type is not None:
                self._bridge_prompt_type = None
```

**Step 4: Run full test suite**

Run: `uv run pytest tests/ -x`
Expected: ALL PASS

**Step 5: Commit**

```bash
git add flow/ui/app.py
git commit -m "feat: detect bridge permission/question prompts and show styled indicators"
```

---

### Task 5: Clean up debug logging

**Files:**
- Modify: `flow/ui/app.py:47-54` (debug handler)
- Modify: `flow/ws_client.py:22-29` (debug handler)
- Modify: `flow/ui/app.py` (remove hot-path `_dbg.debug` calls)

**Step 1: Align debug handler modes**

In `flow/ws_client.py` line 24, change `mode="a"` to `mode="a"` (keep append — app.py truncates on start, ws_client appends after).

Actually: In `flow/ui/app.py` line 49, change `mode="w"` to `mode="a"` so both use append mode and the file is not truncated on every startup:

```python
_debug_handler = logging.FileHandler(_os.path.expanduser("~/.flow-debug.log"), mode="a")
```

**Step 2: Remove high-frequency `_dbg.debug` calls**

Remove or downgrade these `_dbg.debug` calls in `flow/ui/app.py`:

| Line | Current | Action |
|------|---------|--------|
| 262-268 | Claude msg per-message log | Remove |
| 292-297 | Bridge msg per-message log (even sampled) | Remove |
| 366 | "Bridge meaningful" per-message | Remove |
| 422-426 | STT event per-event | Remove |
| 433-436 | Debounce cancelled per-event | Remove |
| 442 | speech_start per-event | Remove |
| 444 | speech_start rejected | Keep (errors are useful) |
| 451 | Transcript buffer per-word | Remove |
| 458 | Late transcript flush | Remove |
| 471-474 | Debounce started per-event | Remove |
| 479-481 | Debounce expired | Remove |
| 485 | speech_end OK | Remove |
| 487 | speech_end rejected | Keep |
| 498-501 | flush_transcript | Remove |
| 506 | Created send task | Remove |
| 545-548 | _send_to_claude entry | Remove |
| 555 | send_keys completed | Remove |
| 565 | Bridge send completed | Remove |
| 574 | bridge_sent OK | Remove |
| 576 | bridge_sent rejected | Keep |
| 580 | Claude SDK send completed | Remove |
| 586 | sent_to_claude OK | Remove |
| 588 | sent_to_claude rejected | Keep |
| 711 | InputBar submitted | Keep (user action) |
| 717 | Keyboard transitions OK | Remove |
| 719 | Keyboard rejected | Keep |
| 763 | STATE TRANSITION | Remove |

Also remove per-message logs in `flow/ws_client.py`:

| Line | Current | Action |
|------|---------|--------|
| 181 | WS send text log | Remove |
| 184 | WS send completed | Remove |
| 195 | WS send_keys log | Remove |
| 198 | WS send_keys completed | Remove |

Keep startup/lifecycle logs: lines 159, 171, 182, 198, 202, 205, 210, 223, 226, 232, 238, 257, 270, 285.

**Step 3: Run full test suite**

Run: `uv run pytest tests/ -x`
Expected: ALL PASS

**Step 4: Commit**

```bash
git add flow/ui/app.py flow/ws_client.py
git commit -m "chore: remove high-frequency debug logging from hot paths"
```

---

### Task 6: Final verification

**Step 1: Run full test suite**

Run: `uv run pytest tests/ -x -v`
Expected: ALL PASS (311+ tests)

**Step 2: Manual testing checklist**

If audio hardware is available:
1. Terminal A: `uv run flow-bridge claude`
2. Terminal B: `uv run flow --attach`
3. Trigger a tool use → say "yes" → should send `y` keystroke
4. Trigger a tool use → say "no" → should send `n` keystroke
5. Trigger AskUserQuestion → say "second" → should navigate down + Enter
6. Say a normal sentence → should send as regular text
7. Verify ResponsePanel shows coalesced output (not many tiny fragments)
8. Verify `~/.flow-debug.log` is minimal
9. Verify styled indicators appear: "Permission requested" / "Choose an option"
