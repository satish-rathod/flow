# Flow

Voice interface for Claude Code. Talk to Claude instead of typing — handles STT, intent parsing, and TTS for hands-free coding.

## Architecture

- **SDK mode**: Launches Claude Code via claude-agent-sdk, manages full conversation lifecycle
- **Bridge mode**: Wraps Claude Code in a PTY (`flow bridge`), Flow attaches via Unix socket for voice I/O. Hooks provide structured tool narration; bridge handles input injection and output capture.
- **Hooks**: PreToolUse/PostToolUse shell hooks send structured events to Flow's Unix socket server for real-time TTS narration
- **State machine**: IDLE → LISTENING → SENDING → PROCESSING → SPEAKING
- **TUI**: Built with Textual (app.py, widgets/, screens/)

## Key Files

| File | Purpose |
|------|---------|
| `flow/main.py` | CLI entry point, argument parsing, `bridge` subcommand |
| `flow/config.py` | Config dataclass, .env loading (source dir → ~/.config/flow/ → cwd) |
| `flow/state_machine.py` | Conversation state machine |
| `flow/claude_client.py` | Claude Agent SDK integration |
| `flow/bridge.py` | PTY bridge — wraps Claude Code, exposes Unix socket |
| `flow/bridge_client.py` | Async client for connecting to a bridge |
| `flow/discovery.py` | Discover running bridge instances via /tmp/flow-bridges/ |
| `flow/hook_server.py` | Unix domain socket server for hook events |
| `flow/hooks/pretooluse.sh` | PreToolUse hook script (sends events to Flow) |
| `flow/hooks/posttooluse.sh` | PostToolUse hook script (sends events to Flow) |
| `flow/voice_intent.py` | Yes/no and option selection parser |
| `flow/session_summary.py` | Post-completion session summaries via OpenAI GPT-4o-mini |
| `flow/audio.py` | Audio device management |
| `flow/providers/sarvam.py` | Sarvam AI STT/TTS provider |
| `flow/ui/app.py` | Main Textual application |

## Commands

```bash
# Run from source (TUI — SDK mode or auto-attach to bridge)
uv run flow

# Start bridge (Terminal A — wraps Claude Code in PTY)
uv run flow bridge

# Attach to bridge explicitly (Terminal B)
uv run flow --attach /tmp/flow-bridge-501-1234.sock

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
