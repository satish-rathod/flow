# Curated Post-Completion Summary

**Date**: 2026-02-23
**Status**: Approved

## Problem

Flow's TUI currently streams raw output from Claude (text deltas, tool use notifications, filtered bridge chunks) in real time. Since the user watches the Claude terminal directly, this is redundant noise. The user wants Flow to stay quiet while Claude works and then deliver a conversational summary of what happened when the request completes.

## Design

### User Experience

1. **During work**: ResponsePanel shows a minimal "Working..." indicator. No streaming text, no tool notifications.
2. **After completion**: A 2-3 sentence conversational summary appears in the ResponsePanel and is spoken aloud via TTS.

Example:
```
Working...

→ Fixed the login bug by adding a null check in the auth middleware. Tests are passing.
```

### Architecture

#### Event Collection

Both SDK and bridge modes silently collect events during a session into a `_session_events: list[str]` buffer on `FlowApp`:

- **SDK mode**: On `ASSISTANT_MESSAGE`, append the text. On `TOOL_USE`, append `"Used {tool_name}"`. On `TEXT_DELTA`, skip (don't display or collect — too granular).
- **Bridge mode**: Continue existing filtering pipeline but append cleaned text to `_session_events` instead of displaying it. Don't flush to ResponsePanel.

#### Summary Generation

New module `flow/session_summary.py`:

```python
async def generate_summary(events: list[str]) -> str:
    """Call Anthropic Haiku to summarize session events into 2-3 conversational sentences."""
```

- Uses `anthropic` Python SDK directly (already a transitive dependency via claude-agent-sdk)
- Model: `claude-haiku-4-5-20251001` (fast, cheap)
- System prompt: "Summarize what happened in this coding session in 2-3 natural sentences. Focus on what was accomplished, not the process. Be conversational, like telling a friend what you did."
- Input: joined session events text
- Falls back to the last `ASSISTANT_MESSAGE` text if the API call fails

#### Display & TTS

When `RESULT` arrives (SDK) or session ends (bridge):

1. Call `generate_summary(_session_events)`
2. Display summary in ResponsePanel via `add_response(summary, summary)`
3. Speak summary via TTS (same path as current response speaking)
4. Clear `_session_events` for next request

### Changes by File

| File | Change |
|------|--------|
| `flow/session_summary.py` | **New** — `generate_summary()` function |
| `flow/ui/app.py` | Add `_session_events` buffer; suppress real-time display; call summarizer on RESULT; show "Working..." indicator |
| `flow/config.py` | Add `summary_model` config field (default: haiku) |

### What Gets Removed

- Real-time `TEXT_DELTA` streaming to ResponsePanel
- Real-time `"Using tool: X"` display
- Bridge output flushing to ResponsePanel (still collects, just doesn't display)

### What Stays the Same

- Permission screens (still shown immediately — these need user action)
- Question/option screens (still shown immediately)
- TTS summarizer in `summarizer.py` (still used for its original purpose within SDK mode)
- Status bar, voice indicator, transcript bar, audio meter
- All bridge filtering logic (used for event collection, just not displayed)

### Error Handling

- If Haiku API call fails, fall back to the last `ASSISTANT_MESSAGE` text run through the existing `summarizer.summarize()` heuristic
- If no events were collected, show "Done." as a minimal completion message
- API timeout: 10 seconds max, then fall back
