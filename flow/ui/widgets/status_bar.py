"""FlowStatusBar widget — shows session info and metrics."""

from textual.widgets import Static


class FlowStatusBar(Static):
    """Status bar showing session info and metrics."""

    def __init__(self, **kwargs):
        super().__init__("State: IDLE", **kwargs)
        self._state = "IDLE"
        self._session_id = ""
        self._tokens = 0
        self._cost = 0.0

    def update_state(self, state: str) -> None:
        self._state = state
        self._refresh_content()

    def update_session(self, session_id: str, tokens: int = 0, cost: float = 0.0) -> None:
        self._session_id = session_id[:8] if session_id else ""
        self._tokens = tokens
        self._cost = cost
        self._refresh_content()

    def _refresh_content(self) -> None:
        parts = [f"State: {self._state}"]
        if self._session_id:
            parts.append(f"Session: {self._session_id}")
        if self._tokens:
            parts.append(f"Tokens: {self._tokens:,}")
        if self._cost > 0:
            parts.append(f"Cost: ${self._cost:.4f}")
        self.update(" | ".join(parts))
