# Claude Code Automations Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Set up all Claude Code extensibility points for Flow — CLAUDE.md, hooks, MCP server, skill, and subagent.

**Architecture:** Five independent automations, each a simple file creation. No code changes to the Flow source. All config lives under `.claude/` (hooks, skills, agents, settings) or project root (CLAUDE.md). The context7 MCP server is installed via CLI.

**Tech Stack:** Markdown, JSON, shell, `claude mcp` CLI

---

### Task 1: Create CLAUDE.md

**Files:**
- Create: `CLAUDE.md`

**Step 1: Write the CLAUDE.md file**

```markdown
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
```

**Step 2: Verify the file renders correctly**

Run: `head -5 CLAUDE.md`
Expected: Shows the `# Flow` header and description.

**Step 3: Commit**

```bash
git add CLAUDE.md
git commit -m "add CLAUDE.md with project context for Claude Code"
```

---

### Task 2: Add hooks to settings.json

**Files:**
- Create: `.claude/settings.json`

**Step 1: Write the settings.json with both hooks**

The file needs to merge with any existing settings. Currently `.claude/settings.local.json` has `prefersReducedMotion` — that's a separate file, so we create `settings.json` fresh.

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "command": "bash -c 'FILE=\"$CLAUDE_FILE\"; if [[ \"$FILE\" == *.py ]] && [[ \"$FILE\" != tests/* ]]; then TEST=\"tests/test_$(basename \"$FILE\")\"; if [ -f \"$TEST\" ]; then uv run pytest \"$TEST\" -x -q 2>&1 | tail -5; fi; fi'"
      }
    ],
    "PreToolUse": [
      {
        "matcher": "Edit|Write",
        "command": "bash -c 'if [[ \"$CLAUDE_FILE\" == *.env ]] || [[ \"$CLAUDE_FILE\" == */.env ]]; then echo \"BLOCKED: Do not edit .env files directly. Use .env.example as reference.\"; exit 1; fi'"
      }
    ]
  }
}
```

**Step 2: Validate JSON is well-formed**

Run: `python3 -c "import json; json.load(open('.claude/settings.json')); print('valid')"`
Expected: `valid`

**Step 3: Commit**

```bash
git add .claude/settings.json
git commit -m "add hooks: auto-test on edit, block .env modifications"
```

---

### Task 3: Install context7 MCP server

**Files:**
- None created manually — `claude mcp add` writes to config

**Step 1: Install context7**

Run: `claude mcp add context7 -- npx -y @upwind-media/context7-mcp`
Expected: Confirmation that the MCP server was added.

**Step 2: Verify installation**

Run: `claude mcp list`
Expected: Shows `context7` in the list.

**Step 3: Commit any generated config**

Check if `.mcp.json` was created or if it went to user-level config:

```bash
ls -la .mcp.json 2>/dev/null && git add .mcp.json && git commit -m "add context7 MCP server for library documentation"
```

If no `.mcp.json` was created (user-level config), no commit needed.

---

### Task 4: Create run-tests skill

**Files:**
- Create: `.claude/skills/run-tests/SKILL.md`

**Step 1: Create the skill directory and file**

```markdown
---
name: run-tests
description: Run the Flow test suite. Optional args to filter by test name pattern.
---

# Run Tests

Run the Flow test suite using pytest.

## Default (no args)

```bash
uv run pytest tests/ -x -q
```

## With filter (args provided)

If the user provides arguments, use them as a `-k` filter:

```bash
uv run pytest tests/ -x -q -k "{args}"
```

## With specific file

If the user provides a filename like `test_config` or `test_config.py`:

```bash
uv run pytest tests/test_config.py -v
```

## Rules

- Always use `uv run pytest` (not bare `pytest`)
- Use `-x` to stop on first failure
- Show the full traceback for failures
- If all tests pass, report the count
```

**Step 2: Verify the skill file exists and is valid YAML frontmatter**

Run: `head -4 .claude/skills/run-tests/SKILL.md`
Expected: Shows the YAML frontmatter with name and description.

**Step 3: Commit**

```bash
git add .claude/skills/run-tests/SKILL.md
git commit -m "add /run-tests skill for quick test suite execution"
```

---

### Task 5: Create code-reviewer subagent

**Files:**
- Create: `.claude/agents/code-reviewer.md`

**Step 1: Write the subagent definition**

```markdown
You are a code reviewer for **Flow**, a Python voice interface for Claude Code.

## What to Review

Review the changed files (use `git diff` to find them) and focus on:

1. **Async correctness** — missing `await`, unclosed resources, race conditions in WebSocket/audio code
2. **State machine integrity** — invalid transitions, missing edge cases in `state_machine.py`
3. **Error handling** — especially in audio paths (`audio.py`), network code (`ws_client.py`, `bridge.py`), and API calls (`claude_client.py`)
4. **Textual thread safety** — calling widget methods from wrong threads, missing `call_from_thread`
5. **Config safety** — secrets not leaking, `.env` loading order respected

## What NOT to Review

- Style/formatting (no linter configured — don't nitpick)
- Test coverage gaps (separate concern)
- Documentation

## Output Format

For each issue found:

```
**[SEVERITY]** file.py:LINE — Short description

Why: Explanation of the problem
Fix: Suggested fix (code or description)
```

Severity levels: CRITICAL (will crash/lose data), WARNING (subtle bug), INFO (improvement).

Only report CRITICAL and WARNING issues. Skip INFO unless specifically asked.
```

**Step 2: Verify the file exists**

Run: `cat .claude/agents/code-reviewer.md | head -3`
Expected: Shows "You are a code reviewer for **Flow**"

**Step 3: Commit**

```bash
git add .claude/agents/code-reviewer.md
git commit -m "add code-reviewer subagent for async and state machine review"
```

---

## Summary

| Task | Creates | Purpose |
|------|---------|---------|
| 1 | `CLAUDE.md` | Persistent project context every session |
| 2 | `.claude/settings.json` | Auto-test on edit + block .env edits |
| 3 | context7 MCP (via CLI) | Live library documentation |
| 4 | `.claude/skills/run-tests/SKILL.md` | Quick `/run-tests` command |
| 5 | `.claude/agents/code-reviewer.md` | Parallel code review subagent |

All tasks are independent and can be executed in parallel.
