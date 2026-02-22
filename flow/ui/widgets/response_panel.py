"""ResponsePanel widget — scrollable response panel with expand/collapse."""

from textual.widgets import RichLog


class ResponsePanel(RichLog):
    """Scrollable response panel with expand/collapse."""

    def __init__(self, **kwargs):
        super().__init__(wrap=True, highlight=True, **kwargs)
        self._responses: list[tuple[str, str]] = []  # (summary, full_text)
        self._expanded = False

    def add_response(self, summary: str, full_text: str = "") -> None:
        """Add a response. Shows summary by default."""
        self._responses.append((summary, full_text or summary))
        self.write(summary)

    def toggle_expand(self) -> None:
        """Toggle between summary and full text for last response."""
        if not self._responses:
            return
        self._expanded = not self._expanded
        summary, full_text = self._responses[-1]
        self.clear()
        # Re-render all responses
        for i, (s, f) in enumerate(self._responses):
            if i == len(self._responses) - 1 and self._expanded:
                self.write(f)
            else:
                self.write(s)
