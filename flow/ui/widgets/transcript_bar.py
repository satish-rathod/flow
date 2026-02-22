"""TranscriptBar widget — displays current speech-to-text transcript."""

from textual.widgets import Static


class TranscriptBar(Static):
    """Displays current speech-to-text transcript."""

    def __init__(self, **kwargs):
        super().__init__("Ready. Speak or type a message.", **kwargs)

    def update_transcript(self, text: str) -> None:
        """Update with new transcript text."""
        self.update(f"\U0001f3a4  {text}" if text else "Ready. Speak or type a message.")

    def clear_transcript(self) -> None:
        """Reset to default message."""
        self.update("Ready. Speak or type a message.")
