# Flow: Voice Interface for Claude Code

## Overview

Flow is a single Python asyncio process that provides a hands-free voice interface to Claude Code. You speak, Sarvam AI transcribes in real-time, flow sends your words to Claude Code via its stream-json API, Claude works and responds, flow summarizes the response and speaks it back via Sarvam TTS. When Claude needs a decision — permission to run a tool, choosing between options — flow speaks the question and you answer by voice. Full conversational loop, no typing needed.

## Architecture

```
┌─────────────────────────────────────────────────┐
│                   flow (Python)                  │
│                                                  │
│  ┌──────────┐    ┌───────────┐    ┌──────────┐  │
│  │  Mic      │───>│ Sarvam    │───>│ Conver-  │  │
│  │  Capture  │    │ STT WS    │    │ sation   │  │
│  │(sounddev) │    │(streaming)│    │ Manager  │  │
│  └──────────┘    └───────────┘    └────┬─────┘  │
│                                        │         │
│                                        v         │
│  ┌──────────┐    ┌───────────┐    ┌──────────┐  │
│  │  Speaker  │<───│ Sarvam    │<───│ Claude   │  │
│  │  Playback │    │ TTS WS    │    │ Code     │  │
│  │(sounddev) │    │(streaming)│    │ Subprocess│ │
│  └──────────┘    └───────────┘    └──────────┘  │
│                                                  │
│  ┌──────────────────────────────────────────┐   │
│  │         Response Summarizer               │   │
│  │  (strips code blocks, extracts key info)  │   │
│  └──────────────────────────────────────────┘   │
└─────────────────────────────────────────────────┘
```

Five core components in a single asyncio event loop:

1. **Mic Capture** — Captures audio from default mic using `sounddevice`
2. **Sarvam STT WebSocket** — Streams raw PCM audio to Sarvam, receives transcribed text with VAD signals
3. **Conversation Manager** — State machine orchestrating the dialog loop
4. **Claude Code Subprocess** — Runs `claude` CLI in stream-json mode via subprocess
5. **Sarvam TTS WebSocket** — Streams summarized response text, receives audio chunks for playback

## Claude Code Integration

Claude Code is launched as a subprocess:

```
claude -p --input-format stream-json --output-format stream-json --include-partial-messages
```

### Input messages (flow -> Claude Code stdin)

| Type | Purpose | Example |
|------|---------|---------|
| `user` | Send transcribed voice text | `{"type":"user","content":"create an auth module"}` |
| `tool_approval` | Approve/deny tool use | `{"type":"tool_approval","tool_use_id":"...","approved":true}` |
| `option_selection` | Select from options | `{"type":"option_selection","question_id":"...","selected_options":["Option 1"]}` |
| `interrupt` | Cancel current operation | `{"type":"interrupt"}` |

### Output messages (Claude Code stdout -> flow)

| Type | Purpose |
|------|---------|
| `stream_event` | Real-time token streaming (text deltas, tool call progress) |
| `permission_request` | Claude needs tool approval (Bash, Edit, etc.) |
| `elicitation_dialog` | Clarifying question with multiple-choice options |
| `assistant_message` | Complete response |
| `result` | Final result |

## Sarvam AI Integration

### Speech-to-Text (STT)

- Model: `saaras:v3`
- Mode: `transcribe`
- WebSocket streaming with VAD signals (`speech_start`, `speech_end`, `transcript`)
- Audio format: Raw PCM 16kHz via `sounddevice`
- `high_vad_sensitivity=True` for responsive turn detection

### Text-to-Speech (TTS)

- Model: `bulbul:v3`
- WebSocket streaming with completion events
- Output codec: PCM (zero decode latency, direct playback)
- Configurable speaker voice and language

## Conversation State Machine

```
                    ┌─────────────┐
                    │   IDLE      │ <──────────────────┐
                    │ (listening) │                     │
                    └──────┬──────┘                     │
                           │ speech_start               │
                           v                            │
                    ┌─────────────┐                     │
                    │  LISTENING  │                     │
                    │ (capturing) │                     │
                    └──────┬──────┘                     │
                           │ speech_end                 │
                           v                            │
                    ┌─────────────┐                     │
                    │  SENDING    │                     │
                    │ (to claude) │                     │
                    └──────┬──────┘                     │
                           │ stream begins              │
                           v                            │
               ┌───────────────────────┐                │
               │   PROCESSING          │                │
               │ (claude is working)   │                │
               └───┬───────┬───────┬───┘                │
                   │       │       │                    │
          ┌────────┘       │       └────────┐           │
          v                v                v           │
   ┌────────────┐  ┌─────────────┐  ┌───────────┐     │
   │ PERMISSION │  │  QUESTION   │  │ SPEAKING  │     │
   │ (approval) │  │ (selection) │  │ (TTS out) │     │
   └─────┬──────┘  └──────┬──────┘  └─────┬─────┘     │
         │ voice answer    │ voice answer  │ done      │
         └────────┬────────┘               │           │
                  v                        │           │
           back to PROCESSING              └───────────┘
```

| State | What's happening | Voice I/O |
|-------|-----------------|-----------|
| **IDLE** | Mic hot, STT connected, waiting for speech | Listening silently |
| **LISTENING** | VAD detected speech, accumulating transcription | User speaking |
| **SENDING** | Transcription complete, sending to Claude Code | Brief pause |
| **PROCESSING** | Claude working (streaming output) | Optional status tone |
| **PERMISSION** | Claude needs tool approval | "Claude wants to run X. Allow?" -> yes/no |
| **QUESTION** | Claude asked clarifying question with options | Speaks options, user picks by number/name |
| **SPEAKING** | Summarized response being spoken via TTS | Audio playing, mic muted |

## Response Summarizer

Heuristic-based (no extra LLM call, zero latency cost):

1. Strip code blocks (``` fenced blocks)
2. Strip file paths and technical artifacts
3. Keep first conversational paragraph and status/result lines
4. For tool outputs: extract "done" / "created" / "modified" summary lines
5. Cap at ~2-3 sentences

Example:
- Input: "I've created the authentication module in `src/auth.py` with three endpoints: `/login`, `/logout`, and `/refresh`. Here's the implementation: ```python ... 50 lines ... ``` I've also added tests in `tests/test_auth.py`."
- Output: "I've created the authentication module with three endpoints: login, logout, and refresh. I've also added tests."

## Audio Feedback Loop Prevention

When flow is speaking (TTS playing), it must not listen to its own output:

- Pause STT streaming during TTS playback
- Resume listening after TTS completion event
- Small buffer delay (~200ms) after TTS ends before re-enabling mic

## Project Structure

```
flow/
├── pyproject.toml              # Project config, dependencies
├── flow/
│   ├── __init__.py
│   ├── main.py                 # Entry point, asyncio event loop setup
│   ├── config.py               # Config loading (API keys, preferences)
│   ├── state_machine.py        # Conversation state machine
│   ├── claude_bridge.py        # Claude Code subprocess management
│   ├── stt.py                  # Sarvam STT WebSocket + mic capture
│   ├── tts.py                  # Sarvam TTS WebSocket + speaker playback
│   ├── summarizer.py           # Response summarization logic
│   └── audio.py                # Audio device management (sounddevice)
├── tests/
│   ├── test_state_machine.py
│   ├── test_claude_bridge.py
│   ├── test_summarizer.py
│   └── test_stt.py
├── docs/
│   └── plans/
└── .env                        # SARVAM_API_KEY
```

## Dependencies

| Package | Purpose |
|---------|---------|
| `sarvamai` | Sarvam Python SDK (STT/TTS WebSocket) |
| `sounddevice` | Cross-platform mic capture & audio playback |
| `numpy` | Audio buffer manipulation |
| `asyncio` | Core event loop (stdlib) |
| `python-dotenv` | Environment config |

## Key Technical Decisions

1. **`sounddevice` over `pyaudio`** — Cleaner async-compatible callback API, better macOS support, no manual PortAudio install.
2. **PCM for TTS output** — Eliminates decode step. `sounddevice` plays raw PCM directly for zero-latency audio.
3. **Heuristic summarizer over LLM** — Extra LLM call adds 1-2s latency per response. Regex/parsing is fast and sufficient.
4. **`--include-partial-messages`** — Start TTS as soon as Claude begins responding, not after full response.
5. **Single Python process** — No IPC overhead, asyncio handles all concurrent WebSocket + subprocess coordination.

## CLI Usage

```bash
# Start flow (begins listening immediately)
python -m flow

# With config overrides
python -m flow --language hi-IN --speaker meera
```

## Scope (v1)

**In scope:**
- Voice-in via Sarvam STT streaming with VAD
- Voice-out via Sarvam TTS streaming with smart summarization
- Full Claude Code integration via stream-json (text input, permissions, option selection)
- Conversation state machine with all interactive states
- Audio feedback loop prevention
- English (en-IN) as default language

**Not in scope for v1:**
- Multi-language voice switching mid-conversation
- Wake word detection ("Hey Flow")
- GUI / visual indicators beyond terminal text
- Custom voice training
- Recording/playback of past sessions
- Multiple simultaneous Claude Code sessions
