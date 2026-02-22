"""SessionPicker — modal for selecting a Claude Code session."""

import json
import os
from datetime import datetime
from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static

from flow.discovery import RunningBridge, discover_bridges


def find_sessions() -> list[dict]:
    """Find recent Claude Code sessions for the current directory."""
    cwd = os.getcwd().replace("/", "-")
    sessions_dir = Path.home() / ".claude" / "projects" / cwd
    if not sessions_dir.exists():
        return []

    sessions = []
    for f in sorted(
        sessions_dir.glob("*.jsonl"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    ):
        session_id = f.stem
        mtime = datetime.fromtimestamp(f.stat().st_mtime)
        age_mins = int((datetime.now() - mtime).total_seconds() / 60)

        summary = ""
        try:
            with open(f) as fh:
                for line in fh:
                    try:
                        entry = json.loads(line)
                        if entry.get("type") == "human":
                            msg = entry.get("message", {})
                            if isinstance(msg, dict):
                                content = msg.get("content", "")
                                if isinstance(content, list):
                                    for block in content:
                                        if isinstance(block, dict) and block.get("type") == "text":
                                            summary = block.get("text", "")[:60]
                                            break
                                elif isinstance(content, str):
                                    summary = content[:60]
                            if summary:
                                break
                    except json.JSONDecodeError:
                        continue
        except OSError:
            pass

        sessions.append({
            "id": session_id,
            "summary": summary or "(no summary)",
            "age_mins": age_mins,
        })

    return sessions[:10]


class SessionPicker(ModalScreen[tuple]):
    """Modal screen for selecting a Claude Code session or running bridge."""

    DEFAULT_CSS = """
    SessionPicker {
        align: center middle;
    }

    #session-dialog {
        width: 70;
        height: auto;
        max-height: 32;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }

    #session-title {
        text-style: bold;
        width: 100%;
        content-align: center middle;
        margin-bottom: 1;
    }

    .session-btn {
        width: 100%;
        margin-bottom: 1;
    }

    #new-session-btn {
        width: 100%;
        margin-bottom: 1;
    }

    #new-bridge-btn {
        width: 100%;
        margin-bottom: 1;
    }

    #continue-btn {
        width: 100%;
        margin-bottom: 1;
    }

    .section-label {
        width: 100%;
        text-style: bold;
        color: $text-muted;
        margin-top: 1;
        margin-bottom: 0;
    }

    .bridge-btn {
        width: 100%;
        margin-bottom: 1;
    }
    """

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self,
        sessions: list[dict] | None = None,
        bridges: list[RunningBridge] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.sessions = sessions if sessions is not None else find_sessions()
        self.bridges = bridges if bridges is not None else discover_bridges()

    def compose(self) -> ComposeResult:
        with Vertical(id="session-dialog"):
            yield Label("Select a Session", id="session-title")
            yield Button(
                "New Session (SDK mode)",
                variant="success",
                id="new-session-btn",
            )
            yield Button(
                "New Bridge Session",
                variant="warning",
                id="new-bridge-btn",
            )

            # Running bridges section
            if self.bridges:
                yield Static("RUNNING BRIDGES", classes="section-label")
                for i, bridge in enumerate(self.bridges):
                    yield Button(
                        f"{bridge.ws_url} | {bridge.command[:30]} | {bridge.age_display}",
                        variant="primary",
                        id=f"bridge-{i}",
                        classes="bridge-btn",
                    )

            # Recent sessions section
            if self.sessions:
                yield Static("RECENT SESSIONS", classes="section-label")
                yield Button(
                    "Continue Most Recent",
                    variant="primary",
                    id="continue-btn",
                )
                for i, session in enumerate(self.sessions):
                    age = session.get("age_mins", 0)
                    if age < 60:
                        age_str = f"{age}m ago"
                    else:
                        age_str = f"{age // 60}h ago"
                    session_id = session.get("id", "")
                    summary = session.get("summary", "(no summary)")
                    yield Button(
                        f"{session_id[:8]}.. - {summary} ({age_str})",
                        id=f"session-{i}",
                        classes="session-btn",
                    )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id == "new-session-btn":
            self.dismiss((None, False, None))
        elif btn_id == "new-bridge-btn":
            self.dismiss((None, False, "new_bridge"))
        elif btn_id == "continue-btn":
            self.dismiss((None, True, None))
        elif btn_id.startswith("bridge-"):
            idx = int(btn_id.split("-")[1])
            if 0 <= idx < len(self.bridges):
                self.dismiss((None, False, self.bridges[idx]))
        elif btn_id.startswith("session-"):
            idx = int(btn_id.split("-")[1])
            if 0 <= idx < len(self.sessions):
                self.dismiss((self.sessions[idx]["id"], False, None))

    def action_cancel(self) -> None:
        self.dismiss((None, False, None))
