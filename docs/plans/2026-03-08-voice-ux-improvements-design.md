# Voice UX Improvements Design

**Goal:** Make Flow feel like a real voice conversation with Claude — fix broken voice paths, wire up dead code, improve summarization, and add TTS streaming with barge-in.

**Priority Order:**
1. Fix SDK permission voice (bug)
2. Wire up option selection (dead code)
3. Hybrid streaming summarization (architecture)
4. TTS barge-in with debounce (UX)

---

## 1. Fix SDK Permission Voice

**Problem:** In SDK mode, when Claude requests permission (e.g., "Allow editing file.py?"), the mic is active but STT transcripts are never routed to resolve `_permission_future`. Only keyboard y/n works. Voice is silently swallowed.

**Fix:**

In `app.py`, when state is `PERMISSION` and an STT transcript arrives:
1. Call `parse_yes_no(transcript)` from `voice_intent.py`
2. If result is `True` → resolve `_permission_future` with `True`, dismiss `PermissionScreen`
3. If result is `False` → resolve `_permission_future` with `False`, dismiss `PermissionScreen`
4. If result is `None` → ignore (ambiguous input), optionally re-prompt via TTS

**Add TTS announcement:** When `PermissionScreen` is pushed, speak: "Claude wants to use {tool_name}. Say yes or no."

**Files:**
- Modify: `flow/ui/app.py` — add PERMISSION state handling in STT event path
- Modify: `flow/ui/screens/permission.py` — add method to dismiss programmatically

**No new files needed.** `parse_yes_no` already exists and works.

---

## 2. Wire Up Option Selection

**Problem:** `parse_option_choice()` in `voice_intent.py` has rich ordinal + label matching but is never called. `QuestionScreen` modal exists but is never instantiated. The `QUESTION` state in the state machine is dead code.

**Fix (SDK mode):**

Detect when Claude's response contains numbered options. In `_handle_claude_message`, scan assistant messages for numbered list patterns (e.g., `1.`, `2.`, `(1)`, `- Option 1`). When detected:
1. Transition to `QUESTION` state
2. Push `QuestionScreen` with extracted options
3. TTS: "Claude is asking you to choose. Option 1: X. Option 2: Y. Say first, second, or the number."
4. On STT transcript: call `parse_option_choice(transcript, options)` → resolve with selected option text
5. Send selected option as next user message to Claude

**Fix (Bridge mode):**

Replace inline ordinal matching in `_parse_bridge_command` with a call to `parse_option_choice()`. Remove the 3-word limit that rejects "go with option three".

**Files:**
- Modify: `flow/ui/app.py` — add option detection, QUESTION state handling, wire `parse_option_choice`
- Modify: `flow/ui/screens/question.py` — add programmatic dismiss method
- Modify: `flow/voice_intent.py` — no changes needed, existing code is sufficient

---

## 3. Hybrid Streaming Summarization

**Problem:** Double-lossy compression — heuristic strips context from each response, then GPT-4o-mini summarizes the already-stripped fragments. The LLM never sees the original. No streaming — full round-trip before any speech.

**Design: Two-tier TTS pipeline**

### Tier 1: Instant Feedback (heuristic, <100ms)

During Claude's processing, speak short status updates:
- Tool use detected → "Editing {filename}" / "Running tests" / "Reading {filename}"
- Long processing → "Still working on it..."

These come from `_session_events` tool-use entries that already exist. Just add TTS calls when they arrive rather than buffering silently.

### Tier 2: Response Summary (LLM, ~1-2s)

When Claude finishes a complete response:
1. Collect raw assistant message text (NOT pre-summarized fragments)
2. Truncate to 4000 chars if needed
3. Send to GPT-4o-mini with prompt: "Summarize this Claude Code response for speech in 2-3 conversational sentences. Focus on what was done and the outcome."
4. Speak the result

**Key change:** Store raw assistant text in `_session_events` instead of heuristic-summarized fragments. The heuristic summarizer (`summarizer.py`) is retired for TTS — only used for display truncation if needed.

### Session End Summary

Same as current — GPT-4o-mini over `_session_events` — but now the events contain richer raw content, producing better summaries.

**Files:**
- Modify: `flow/ui/app.py` — change event collection to store raw text, add tier-1 TTS calls
- Modify: `flow/session_summary.py` — update prompt for per-response summaries (not just session-end)
- Keep: `flow/summarizer.py` — may still be useful for display, but no longer in TTS path

---

## 4. TTS Barge-In with Debounce

**Problem:** TTS cannot be interrupted. Mic is fully paused during playback. User must wait for entire TTS to finish before speaking again.

**Design: Immediate cut with 300ms debounce**

1. **Keep mic open during TTS** — remove the mic pause in `_speak()`. Instead, set a flag `_tts_playing = True`.
2. **Monitor STT during playback** — when VAD detects voice activity, start a 300ms debounce timer.
3. **On sustained voice (>300ms)** — call `self._tts.stop()` to cancel playback, process the STT transcript normally.
4. **On brief noise (<300ms)** — ignore, continue TTS playback.

**Requires:** Implementing `SarvamTTSProvider.stop()` — currently a no-op. Need to:
- Close the WebSocket mid-stream
- Stop `Speaker.play_chunk()` — clear any buffered audio
- Set `_tts_playing = False`

**Echo cancellation concern:** With mic open during TTS, the mic will pick up speaker output. Sarvam's VAD should filter this (it's designed for it), but may need:
- A simple energy threshold — ignore STT events where audio energy is below the TTS playback level
- Or rely on Sarvam's built-in VAD sensitivity setting (`vad_sensitivity: True` already configured)

**Files:**
- Modify: `flow/ui/app.py` — remove mic pause during TTS, add barge-in logic
- Modify: `flow/providers/sarvam.py` — implement real `stop()` method
- Modify: `flow/audio.py` — add method to clear playback buffer

---

## Architecture Summary

```
Voice In → STT → Intent Parser ─┬─ Permission? → parse_yes_no → resolve future
                                 ├─ Option?     → parse_option_choice → send selection
                                 └─ Command?    → send to Claude

Claude Out ─┬─ Tool use → Tier 1 TTS ("Editing file.py")
            ├─ Response → Tier 2 TTS (LLM summary, spoken)
            └─ Permission → TTS announcement + PERMISSION state

TTS Playing + Voice In → 300ms debounce → barge-in (stop TTS, process voice)
```

## Testing Strategy

- Unit tests for each new path (STT→permission, STT→option, barge-in timer)
- Integration tests with mock STT events flowing through the state machine
- Manual testing with real voice for conversational feel
