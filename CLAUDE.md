# Flow

Voice interface for Claude Code. Talk to Claude instead of typing — handles STT, intent parsing, and TTS for hands-free coding.

## Architecture

- **SDK mode**: Launches Claude Code via claude-agent-sdk, manages full conversation lifecycle
- **Bridge mode**: Attaches to running Claude Code via WebSocket bridge (`flow-bridge`)
- **State machine**: IDLE → LISTENING → SENDING → PROCESSING → SPEAKING
- **TUI**: Built with Textual (app.py, widgets/, screens/)

## Key Files

| File | Purpose |
|------|---------|
| `flow/main.py` | CLI entry point, argument parsing |
| `flow/config.py` | Config dataclass, .env loading (source dir → ~/.config/flow/ → cwd) |
| `flow/state_machine.py` | Conversation state machine |
| `flow/claude_client.py` | Claude Agent SDK integration |
| `flow/bridge.py` | WebSocket bridge (pty + ws server) |
| `flow/ws_client.py` | WebSocket client for bridge mode |
| `flow/voice_intent.py` | Yes/no and option selection parser |
| `flow/session_summary.py` | Post-completion session summaries via OpenAI GPT-4o-mini |
| `flow/audio.py` | Audio device management |
| `flow/providers/sarvam.py` | Sarvam AI STT/TTS provider |
| `flow/ui/app.py` | Main Textual application |

## Commands

```bash
# Run from source
uv run flow

# Run tests
uv run pytest

# Run specific test
uv run pytest tests/test_specific.py -v

# Install globally
uv tool install .
```

## Environment

Config loaded from `.env` (see `.env.example`). Required: `SARVAM_API_KEY`. User-level config at `~/.config/flow/.env`.

## Conventions

- Python 3.10+, async/await throughout
- Textual for TUI (widgets in `flow/ui/widgets/`, screens in `flow/ui/screens/`)
- Tests mirror source structure: `flow/foo.py` → `tests/test_foo.py`
- pytest + pytest-asyncio for testing
- No type stubs — use inline type hints
- Commits: no co-author attribution
