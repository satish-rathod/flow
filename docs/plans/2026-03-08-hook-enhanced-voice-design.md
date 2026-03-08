# Hook-Enhanced Voice Architecture Design

**Goal:** Make Flow a full voice-only interface for Claude Code — zero terminal interaction. SDK mode as the conversation core, hooks as an enhancement layer for real-time tool narration.

## Architecture

```
┌─────────────────── Flow TUI ───────────────────┐
│                                                 │
│   Mic → STT → Intent Parser                    │
│          │                                      │
│          ├─ Command → SDK query()               │
│          ├─ "yes"/"no" → resolve permission     │
│          └─ "first"/"second" → resolve option   │
│                                                 │
│   SDK Events ─┬─ assistant_message → TTS        │
│               ├─ tool_use → permission dialog   │
│               └─ result → session summary TTS   │
│                                                 │
│   Hook Socket ─┬─ PreToolUse → "Editing X..."   │
│                └─ PostToolUse → "Done with X"   │
│                                                 │
│   TTS ← LLM summary (Tier 2)                   │
│   TTS ← instant feedback (Tier 1 from hooks)   │
│   TTS ← barge-in: 300ms debounce, immediate cut│
│                                                 │
│   [🎤 Listening...]  [🔊 Speaking...]           │
└─────────────────────────────────────────────────┘
         │ SDK                    ▲ Unix Socket
         ▼                        │
┌─── Claude Code ────────────────────────────────┐
│   Running via claude-agent-sdk                  │
│   Hooks installed in .claude/settings.json      │
│   PreToolUse → /tmp/flow-{user}.sock            │
│   PostToolUse → /tmp/flow-{user}.sock           │
└─────────────────────────────────────────────────┘
```

## What Changes

### Remove
- `flow/bridge.py` — pty wrapper (replaced by hooks)
- `flow/ws_client.py` — WebSocket bridge client
- `flow/discovery.py` — bridge auto-discovery
- Bridge CLI args (`--attach`, `--bridge`)
- `flow-bridge` entry point
- All regex-based permission/option detection

### Add
- `flow/hook_server.py` — Unix domain socket server for hook events
- `flow/hooks/pretooluse.sh` — connects to socket, sends tool info, auto-allows
- `flow/hooks/posttooluse.sh` — connects to socket, sends tool result (fire-and-forget)
- Hook installation logic — Flow writes hooks to `.claude/settings.json` on startup

### Fix (from voice UX design)
- SDK permission voice path — route STT → `parse_yes_no` → resolve `_permission_future`
- Wire `parse_option_choice()` + `QuestionScreen` (currently dead code)
- Hybrid summarization — Tier 1 instant (from hooks), Tier 2 LLM summary (on response)
- TTS barge-in — keep mic open, 300ms debounce, implement `stop()`

## Hook Protocol

Socket: `/tmp/flow-{uid}.sock` (Unix domain socket)

### PreToolUse (informational in SDK mode)

Hook sends:
```json
{"event": "pre_tool_use", "tool": "Edit", "file": "/path/to/app.py", "input": {...}}
```

Flow responds:
```json
{"ack": true}
```

Flow speaks (Tier 1): "Editing app.py..."

Note: In SDK mode, permission decisions happen via `can_use_tool` callback, not hooks. Hooks provide real-time narration only. Hook always exits 0.

### PostToolUse (richer feedback)

Hook sends:
```json
{"event": "post_tool_use", "tool": "Edit", "file": "/path/to/app.py", "response": "File edited successfully"}
```

Flow responds:
```json
{"ack": true}
```

Flow speaks: "Done editing app.py" or batches multiple edits: "Edited app.py, config.py, and test.py"

### Fail-Open

If Flow isn't running (socket doesn't exist), hooks exit 0 immediately. Claude Code works normally.

## Modes: Before → After

| Before | After |
|--------|-------|
| SDK mode | **SDK + hooks mode** (default) |
| Bridge mode | **Removed** |
| — | Companion mode (future: hooks-only, no SDK) |

## Voice Flow Examples

### Full conversation cycle
1. User speaks: "add input validation to the login function"
2. STT transcribes → SDK sends as prompt
3. Claude starts working
4. PreToolUse hook fires → Flow TTS: "Reading login.py"
5. PostToolUse fires → (silent, just reading)
6. PreToolUse fires → Flow TTS: "Editing login.py"
7. SDK `can_use_tool` callback → Flow TTS: "Claude wants to edit login.py. Allow?"
8. User says "yes" → permission granted
9. PostToolUse fires → Flow TTS: "Done editing login.py"
10. PreToolUse fires → Flow TTS: "Running tests"
11. PostToolUse fires → Flow collects result
12. SDK result event → Tier 2 LLM summary → Flow TTS: "Added email and password validation to the login function. All 12 tests pass."
13. Flow returns to listening state

### Permission denied
1. PreToolUse → Flow TTS: "Claude wants to delete database.py. Allow?"
2. User says "no"
3. SDK `can_use_tool` returns deny
4. Claude adjusts approach
5. Flow TTS: "Got it, skipping that."

## Testing Strategy

- Unit tests for hook_server.py (socket protocol, JSON parsing, timeout handling)
- Unit tests for STT→permission and STT→option paths
- Integration tests with mock SDK events + hook events interleaved
- Manual voice testing for conversational feel
