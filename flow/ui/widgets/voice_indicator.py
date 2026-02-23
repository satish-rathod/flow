"""VoiceIndicator widget — animated state display for voice state."""

from textual.widgets import Static


class VoiceIndicator(Static):
    """Visual indicator for voice state."""

    _STATE_LABELS = {
        "idle": "IDLE",
        "listening": "LISTENING ...",
        "speaking": "SPEAKING",
        "processing": "THINKING ...",
        "typing": "TYPING",
        "working": "WORKING ...",
    }

    def __init__(self, **kwargs):
        super().__init__("IDLE", **kwargs)
        self._voice_state = "idle"

    def set_state(self, state: str) -> None:
        """Update the voice state indicator."""
        self._voice_state = state.lower()
        label = self._STATE_LABELS.get(self._voice_state, state.upper())
        self.update(label)
