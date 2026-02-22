"""AudioMeter widget — real-time audio level meter using Sparkline."""

from textual.widgets import Sparkline


class AudioMeter(Sparkline):
    """Real-time audio level meter using Sparkline."""

    def __init__(self, **kwargs):
        super().__init__(data=[0.0] * 40, **kwargs)

    def push_level(self, level: float) -> None:
        """Push a new audio level value (0.0 - 1.0)."""
        current = list(self.data or [0.0] * 40)
        current.append(max(0.0, min(1.0, level)))
        self.data = current[-40:]  # Keep last 40 samples
