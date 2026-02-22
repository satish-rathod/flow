"""PermissionScreen — modal for tool approval."""

import json
from textual.app import ComposeResult
from textual.containers import Vertical, Horizontal
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static


class PermissionScreen(ModalScreen[bool]):
    """Modal screen for tool permission approval."""

    DEFAULT_CSS = """
    PermissionScreen {
        align: center middle;
    }

    #permission-dialog {
        width: 60;
        height: auto;
        max-height: 20;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }

    #permission-title {
        text-style: bold;
        width: 100%;
        content-align: center middle;
        margin-bottom: 1;
    }

    #permission-tool-name {
        margin-bottom: 1;
    }

    #permission-tool-input {
        max-height: 8;
        overflow-y: auto;
        margin-bottom: 1;
        padding: 1;
        background: $boost;
    }

    #permission-buttons {
        align: center middle;
        height: 3;
    }

    #permission-buttons Button {
        margin: 0 2;
    }
    """

    BINDINGS = [
        ("y", "allow", "Allow"),
        ("n", "deny", "Deny"),
    ]

    def __init__(
        self,
        tool_name: str,
        tool_input: dict | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.tool_name = tool_name
        self.tool_input = tool_input or {}

    def compose(self) -> ComposeResult:
        with Vertical(id="permission-dialog"):
            yield Label("Tool Permission Request", id="permission-title")
            yield Static(f"Tool: {self.tool_name}", id="permission-tool-name")
            input_text = json.dumps(self.tool_input, indent=2)[:500]
            yield Static(input_text, id="permission-tool-input")
            with Horizontal(id="permission-buttons"):
                yield Button("Allow (y)", variant="success", id="allow-btn")
                yield Button("Deny (n)", variant="error", id="deny-btn")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "allow-btn":
            self.dismiss(True)
        elif event.button.id == "deny-btn":
            self.dismiss(False)

    def action_allow(self) -> None:
        self.dismiss(True)

    def action_deny(self) -> None:
        self.dismiss(False)
