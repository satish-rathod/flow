# Flow v2: SDK + Custom TUI — Design Document

## Product Requirements Document

### Vision

Flow is a voice-first interface for Claude Code. Speak commands, hear responses, see everything in a rich terminal dashboard. Flow v2 replaces the headless subprocess approach with the official `claude-agent-sdk` and builds a beautiful TUI using Textual.

### Problem

Flow v1 spawned Claude Code as a headless subprocess using raw stream-json. This worked but:
- No visual feedback — users couldn't see what Claude was doing
- Required a separate Claude Code terminal for visibility
- Custom protocol parsing duplicated work the official SDK handles
- No way to resume existing sessions interactively

### Solution

Flow v2 **is** the TUI. It replaces Claude Code's native interface with a purpose-built voice-first dashboard that:
- Shows Claude's responses (summarized for voice, expandable for reading)
- Displays real-time voice activity, transcripts, and audio levels
- Handles permissions and questions via voice or keyboard
- Resumes any existing Claude Code session
- Uses the official `claude-agent-sdk` for reliable, structured communication

### Key Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Claude communication | `claude-agent-sdk` (PyPI) | Official Anthropic SDK. Handles subprocess, streaming, sessions, tool approval. v0.1.39. |
| TUI framework | Textual 8.0 | Native asyncio, CSS styling, 40+ widgets (Sparkline, RichLog, etc.), 34k+ GitHub stars |
| Response display | Summarized + expandable | Voice-first: TTS reads summary. Press Enter to see full markdown-rendered response. |
| Input modes | Voice + keyboard | Primary voice, keyboard fallback. InputBar for typing when voice isn't practical. |
| Permission UX | Voice + visual modal | Textual Screen overlay shows tool details. User says "yes/no" or presses y/n. |
| STT/TTS providers | Pluggable via Protocol | Abstract interface. Sarvam as default. Swap to Deepgram/Whisper/ElevenLabs via config. |
| Terminal support | Universal | Works in Ghostty, iTerm2, Terminal.app, any terminal supporting 256+ colors. |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                      Flow TUI (Textual App)                  │
│                                                              │
│  ┌────────────────────────────────────────────────────────┐  │
│  │ Header: Model | Session ID | Cost | Token Count        │  │
│  ├────────────────────────────────────────────────────────┤  │
│  │                                                        │  │
│  │  ResponsePanel (RichLog, scrollable)                   │  │
│  │    - Summarized responses by default                   │  │
│  │    - [Enter] expands to full markdown + code blocks    │  │
│  │    - Tool use indicators with status                   │  │
│  │                                                        │  │
│  ├────────────────────────────────────────────────────────┤  │
│  │  TranscriptBar: real-time speech-to-text display       │  │
│  ├────────────────────────────────────────────────────────┤  │
│  │  InputBar: type a message or speak (voice + keyboard)  │  │
│  ├────────────────────────────────────────────────────────┤  │
│  │  StatusBar: Audio ████░░░ | LISTENING | Latency: 45ms  │  │
│  ├────────────────────────────────────────────────────────┤  │
│  │  Footer: [q]Quit [m]Mute [s]Sessions [e]Expand         │  │
│  └────────────────────────────────────────────────────────┘  │
│                                                              │
│  Modals (pushed as Screen overlays):                         │
│    - PermissionScreen: tool approval with details            │
│    - QuestionScreen: option selection                         │
│    - SessionPicker: list and resume sessions                 │
└──────────────────────────┬───────────────────────────────────┘
                           │
              ┌────────────┴────────────┐
              │                         │
    ┌─────────▼──────────┐   ┌─────────▼──────────┐
    │  STT Provider       │   │  claude-agent-sdk   │
    │  (Protocol)         │   │  ClaudeSDKClient    │
    │                     │   │                     │
    │  ├─ SarvamSTT       │   │  - connect()        │
    │  ├─ DeepgramSTT     │   │  - query(prompt)    │
    │  └─ WhisperSTT      │   │  - receive_msgs()   │
    └─────────────────────┘   │  - interrupt()      │
              │               │  - disconnect()     │
    ┌─────────▼──────────┐   └─────────┬──────────┘
    │  TTS Provider       │             │
    │  (Protocol)         │   ┌─────────▼──────────┐
    │                     │   │  Claude Code CLI    │
    │  ├─ SarvamTTS       │   │  (headless -p)      │
    │  ├─ ElevenLabs      │   └────────────────────┘
    │  └─ OpenAITTS       │
    └─────────────────────┘
```

### Data Flow

1. **Voice → Claude**: Mic → STTProvider.on_event → transcript → FlowApp.send_message → ClaudeSDKClient.query → Claude
2. **Keyboard → Claude**: InputBar submit → FlowApp.send_message → ClaudeSDKClient.query → Claude
3. **Claude → TUI**: ClaudeSDKClient.receive_messages → StreamEvent/AssistantMessage → ResponsePanel (summarized) + full_text_buffer
4. **Claude → Voice**: AssistantMessage → summarize() → TTSProvider.speak → Speaker
5. **Permission**: SDK PermissionRequest hook → push PermissionScreen → voice "yes/no" or key y/n → hook returns Allow/Deny
6. **Session resume**: SessionPicker → ClaudeAgentOptions(resume=id) → new ClaudeSDKClient

---

## Component Design

### 1. Provider Interfaces (`flow/providers/base.py`)

```python
from typing import Protocol, Callable, Any

class STTProvider(Protocol):
    """Speech-to-text provider interface."""
    async def start(self, on_event: Callable[[STTEvent], None]) -> None: ...
    def stop(self) -> None: ...

class TTSProvider(Protocol):
    """Text-to-speech provider interface."""
    async def speak(self, text: str) -> None: ...
    async def stop(self) -> None: ...
```

### 2. Sarvam Providers (`flow/providers/sarvam.py`)

Wraps existing `flow/stt.py` and `flow/tts.py` to implement the protocols. Minimal changes — extract the streaming logic into provider classes.

### 3. Claude Bridge (`flow/claude_client.py`)

Wraps `claude-agent-sdk` with Flow-specific handling:

```python
class FlowClaudeClient:
    """Manages Claude Code communication via the official SDK."""

    def __init__(self, options: ClaudeAgentOptions):
        self._client = ClaudeSDKClient(options)
        self._session_id: str | None = None

    async def connect(self, prompt: str | None = None) -> None:
        await self._client.connect(prompt)

    async def send(self, text: str) -> None:
        await self._client.query(text)

    async def read_messages(self) -> AsyncIterator[FlowMessage]:
        async for msg in self._client.receive_messages():
            yield self._convert(msg)

    async def interrupt(self) -> None:
        self._client.interrupt()

    async def disconnect(self) -> None:
        self._client.disconnect()
```

### 4. Textual TUI (`flow/ui/`)

```
flow/ui/
├── app.py           # FlowApp(App) — main entry point
├── styles.tcss      # CSS stylesheet
├── widgets/
│   ├── response_panel.py   # RichLog with expand/collapse
│   ├── transcript_bar.py   # Real-time transcript display
│   ├── input_bar.py        # Text input with voice indicator
│   ├── voice_indicator.py  # Animated state indicator
│   ├── audio_meter.py      # Sparkline audio levels
│   └── status_bar.py       # Session info, tokens, cost
└── screens/
    ├── permission.py       # Tool approval modal
    ├── question.py         # Option selection modal
    └── session_picker.py   # Session list and resume
```

### 5. State Machine (`flow/state_machine.py`)

Extended with TYPING state for keyboard input:

```
IDLE → LISTENING (speech_start)
IDLE → TYPING (keyboard_focus)
LISTENING → SENDING (speech_end)
TYPING → SENDING (submit)
SENDING → PROCESSING (sent_to_claude)
PROCESSING → SPEAKING (response_ready)
PROCESSING → PERMISSION (permission_request)
PROCESSING → QUESTION (question)
SPEAKING → IDLE (speaking_done)
PERMISSION → PROCESSING (user_answered)
QUESTION → PROCESSING (user_answered)
```

### 6. Config (`flow/config.py`)

Extended for provider selection and TUI settings:

```python
@dataclass
class Config:
    # Provider selection
    stt_provider: str = "sarvam"     # sarvam | deepgram | whisper
    tts_provider: str = "sarvam"     # sarvam | elevenlabs | openai

    # Sarvam settings (existing)
    sarvam_api_key: str = ""
    language_code: str = "en-IN"
    tts_speaker: str = "meera"

    # Claude settings
    claude_model: str | None = None
    claude_permission_mode: str = "default"

    # Audio settings (existing)
    sample_rate: int = 16000
    feedback_delay_ms: int = 300

    # TUI settings
    theme: str = "dark"
```

---

## Module Layout (Target)

```
flow/
├── __init__.py
├── __main__.py
├── config.py              # Extended config
├── state_machine.py       # Extended with TYPING
├── summarizer.py          # Keep as-is
├── voice_intent.py        # Keep as-is
├── audio.py               # Keep as-is
├── claude_client.py       # NEW: SDK wrapper
├── providers/
│   ├── __init__.py
│   ├── base.py            # STTProvider, TTSProvider protocols
│   └── sarvam.py          # SarvamSTT, SarvamTTS implementations
├── ui/
│   ├── __init__.py
│   ├── app.py             # FlowApp main application
│   ├── styles.tcss        # Textual CSS
│   ├── widgets/
│   │   ├── __init__.py
│   │   ├── response_panel.py
│   │   ├── transcript_bar.py
│   │   ├── input_bar.py
│   │   ├── voice_indicator.py
│   │   ├── audio_meter.py
│   │   └── status_bar.py
│   └── screens/
│       ├── __init__.py
│       ├── permission.py
│       ├── question.py
│       └── session_picker.py
└── main.py                # Updated CLI entry point
```

---

## Error Handling

| Scenario | Handling |
|----------|----------|
| Claude Code not installed | Check on startup, show installation instructions |
| SDK connection failure | Retry with backoff, show error in TUI |
| STT provider disconnects | Auto-reconnect, show "reconnecting" indicator |
| TTS provider fails | Fall back to text-only display |
| Session not found | Show error, offer to start new session |
| Permission timeout | Default deny after 30s, notify user |
| Audio device unavailable | Disable voice, keyboard-only mode |

---

## Migration Path

Flow v2 is a significant refactor. The migration preserves:
- **Keep**: audio.py, state_machine.py, summarizer.py, voice_intent.py, config.py (extended)
- **Refactor**: stt.py → providers/sarvam.py, tts.py → providers/sarvam.py
- **Replace**: claude_bridge.py → claude_client.py (SDK-based)
- **Replace**: main.py → ui/app.py + main.py (Textual-based)
- **New**: All ui/ components
- **Keep**: All existing tests (adapt imports)
