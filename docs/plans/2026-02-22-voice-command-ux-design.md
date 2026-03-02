# Voice Command UX Improvements — Design

**Date**: 2026-02-22
**Status**: Approved

## Problems

1. **Always-first-option bug**: Arrow key sequences written atomically to pty — ink TUI processes Enter before arrow key registers
2. **Missing ordinals**: `_ORDINALS` only covers 1st–4th; "fifth" and above fall through as plain text
3. **ResponsePanel flooding**: Flushes on every `\n` in bridge output, creating dozens of tiny fragments
4. **Debug noise in TUI**: Excessive `_dbg.debug()` calls on hot paths; possible log handler conflicts
5. **No prompt distinction**: Bridge mode treats permission prompts and option selections as regular text

## Design

### 1. Fix Keystroke Delivery Timing

**File**: `flow/bridge.py`

The `keys` message handler currently writes all bytes atomically:
```python
os.write(self._master_fd, keys.encode("utf-8"))
```

Change to split escape sequences and write with 100ms delays between each key event:
```python
parts = _split_key_sequence(keys)  # ["\x1b[B", "\x1b[B", "\r"]
for i, part in enumerate(parts):
    os.write(self._master_fd, part.encode("utf-8"))
    if i < len(parts) - 1:
        await asyncio.sleep(0.1)  # 100ms between keystrokes
```

Add `_split_key_sequence()` helper that splits on ESC-sequences vs plain characters.

**File**: `flow/voice_intent.py`

Extend `_ORDINALS` to cover 1st through 10th:
```python
_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4,
    "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
    "ninth": 9, "tenth": 10,
    "1st": 1, "2nd": 2, "3rd": 3, "4th": 4,
    "5th": 5, "6th": 6, "7th": 7, "8th": 8,
    "9th": 9, "10th": 10,
}
```

### 2. Reduce ResponsePanel Noise

**File**: `flow/ui/app.py`

Replace eager `\n`-based flush in `_handle_bridge_message` with time-based debounce:

- Accumulate bridge output in `_response_buffer` (unchanged)
- Set a 500ms debounce timer on each append (cancel previous timer on new data)
- Flush to `add_response()` only when timer fires OR buffer exceeds 1000 chars
- Add deduplication — skip if text matches last ResponsePanel entry

Expand noise filter:
- Add status keywords: `"Running"`, `"Writing"`, `"Reading"`, `"Searching"`, `"tokens"`, `"cost"`
- Strip leading box-drawing characters before checking meaningful content

### 3. Prompt Detection + Visual Indicators

**File**: `flow/ui/app.py`

Add two regex patterns for detecting Claude Code's interactive prompts in ANSI-stripped bridge output:

```python
_BRIDGE_PERMISSION_RE = re.compile(r"❯\s*(Yes|Allow)", re.IGNORECASE)
_BRIDGE_OPTION_RE = re.compile(r"❯.*\d+\.", re.IGNORECASE)
```

When detected in `_handle_bridge_message`:

**Permission prompt**:
- Show: `"⚠ Permission requested — say 'yes' or 'no'"` in ResponsePanel
- Suppress raw prompt text from panel
- Set `_bridge_prompt_type = "permission"` to avoid repeat indicators

**Option selection**:
- Parse option lines from cleaned text
- Show: `"❓ Choose an option — say 'first', 'second', or a number"` with options listed
- Suppress repeated TUI redraws of the same prompt
- Set `_bridge_prompt_type = "question"` to avoid repeat indicators

Clear `_bridge_prompt_type` when normal non-prompt text arrives (user responded or Claude moved on).

### 4. Debug Logging Cleanup

**Files**: `flow/ui/app.py`, `flow/ws_client.py`

- Remove per-message `_dbg.debug()` calls from hot paths:
  - Bridge reader loop (every TEXT_DELTA)
  - STT transcript events (every partial word)
  - "Bridge meaningful" log (every filtered message)
- Keep startup, error, lifecycle, and command-related debug logs
- Align file handler modes (both use `mode="a"`)
- Verify no stdout/stderr leakage that would corrupt Textual TUI

## Files to Modify

| File | Changes |
|------|---------|
| `flow/bridge.py` | Async keystroke splitting with 100ms delays in `keys` handler |
| `flow/voice_intent.py` | Extend `_ORDINALS` to 10th |
| `flow/ui/app.py` | Debounce ResponsePanel flush, prompt detection regex, visual indicators, debug log cleanup |
| `flow/ws_client.py` | Fix debug handler mode, remove per-message logs |

## Verification

1. `uv run pytest tests/ -x` — all tests pass
2. Say "second" at option prompt → selects second option (not first)
3. Say "yes"/"no" at permission prompt → correctly responds
4. ResponsePanel shows coalesced responses (not tiny fragments)
5. Styled indicators appear for permission and question prompts
6. `~/.flow-debug.log` is minimal during normal usage
