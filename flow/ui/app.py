"""Flow TUI application — main entry point."""

from pathlib import Path
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer, Header, RichLog, Static


class FlowApp(App):
    """Flow voice interface for Claude Code."""

    TITLE = "Flow"
    SUB_TITLE = "Voice Interface for Claude Code"
    CSS_PATH = "styles.tcss"

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("m", "toggle_mute", "Mute"),
        Binding("s", "show_sessions", "Sessions"),
        Binding("e", "expand_response", "Expand"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(id="flow-header")
        yield RichLog(id="response-panel", wrap=True, highlight=True)
        yield Static("Ready. Speak or type a message.", id="transcript-bar")
        yield Static("", id="status-bar")
        yield Footer()

    def action_toggle_mute(self) -> None:
        """Toggle microphone mute."""
        pass  # Will be wired in Task 10

    def action_show_sessions(self) -> None:
        """Show session picker."""
        pass  # Will be wired in Task 10

    def action_expand_response(self) -> None:
        """Expand/collapse last response."""
        pass  # Will be wired in Task 10
