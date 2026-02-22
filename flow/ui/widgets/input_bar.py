"""InputBar widget — text input for keyboard messages."""

from textual.widgets import Input
from textual.message import Message


class InputBar(Input):
    """Text input bar for sending messages to Claude."""

    class Submitted(Message):
        """Posted when user submits a message."""

        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    def __init__(self, **kwargs):
        super().__init__(
            placeholder="Type a message or speak...",
            **kwargs,
        )

    def action_submit(self) -> None:
        """Handle Enter key — emit Submitted message and clear."""
        text = self.value.strip()
        if text:
            self.post_message(self.Submitted(text))
            self.value = ""

    def set_placeholder(self, text: str) -> None:
        """Update placeholder text."""
        self.placeholder = text
