"""Conversation state machine for Flow voice interface."""

from enum import Enum
from typing import Callable, Optional


class FlowState(Enum):
    """States of the Flow conversation."""

    IDLE = "idle"
    LISTENING = "listening"
    SENDING = "sending"
    PROCESSING = "processing"
    PERMISSION = "permission"
    QUESTION = "question"
    SPEAKING = "speaking"
    TYPING = "typing"
    OBSERVING = "observing"


# States where the microphone should be active.
_MIC_ACTIVE_STATES = frozenset({
    FlowState.IDLE,
    FlowState.LISTENING,
    FlowState.PERMISSION,
    FlowState.QUESTION,
    FlowState.OBSERVING,
})

# Transition table: (current_state, event) -> next_state
_TRANSITIONS: dict[tuple[FlowState, str], FlowState] = {
    (FlowState.IDLE, "speech_start"): FlowState.LISTENING,
    (FlowState.LISTENING, "speech_end"): FlowState.SENDING,
    (FlowState.SENDING, "sent_to_claude"): FlowState.PROCESSING,
    (FlowState.PROCESSING, "permission_request"): FlowState.PERMISSION,
    (FlowState.PROCESSING, "question"): FlowState.QUESTION,
    (FlowState.PROCESSING, "response_ready"): FlowState.SPEAKING,
    (FlowState.PERMISSION, "user_answered"): FlowState.PROCESSING,
    (FlowState.QUESTION, "user_answered"): FlowState.PROCESSING,
    (FlowState.SPEAKING, "speaking_done"): FlowState.IDLE,
    (FlowState.IDLE, "keyboard_focus"): FlowState.TYPING,
    (FlowState.TYPING, "keyboard_submit"): FlowState.SENDING,
    (FlowState.IDLE, "attach_session"): FlowState.OBSERVING,
    (FlowState.SENDING, "bridge_sent"): FlowState.OBSERVING,
    (FlowState.LISTENING, "bridge_sent"): FlowState.OBSERVING,
    (FlowState.OBSERVING, "speech_start"): FlowState.LISTENING,
    (FlowState.OBSERVING, "keyboard_focus"): FlowState.TYPING,
    (FlowState.OBSERVING, "response_ready"): FlowState.SPEAKING,
    (FlowState.OBSERVING, "permission_request"): FlowState.PERMISSION,
    (FlowState.OBSERVING, "question"): FlowState.QUESTION,
}


class StateMachine:
    """Tracks conversation state and enforces valid transitions.

    Args:
        on_transition: Optional callback invoked after each valid transition
            with (old_state, new_state).
    """

    def __init__(
        self,
        on_transition: Optional[Callable[[FlowState, FlowState], None]] = None,
    ) -> None:
        self._state = FlowState.IDLE
        self._on_transition = on_transition

    @property
    def state(self) -> FlowState:
        """Current state of the conversation."""
        return self._state

    @property
    def is_mic_active(self) -> bool:
        """Whether the microphone should be active in the current state."""
        return self._state in _MIC_ACTIVE_STATES

    # -- Event methods --------------------------------------------------------

    def on_speech_start(self) -> None:
        """User started speaking."""
        self._transition("speech_start")

    def on_speech_end(self) -> None:
        """User stopped speaking."""
        self._transition("speech_end")

    def on_sent_to_claude(self) -> None:
        """Audio has been transcribed and sent to Claude."""
        self._transition("sent_to_claude")

    def on_permission_request(self) -> None:
        """Claude is requesting permission for an action."""
        self._transition("permission_request")

    def on_question(self) -> None:
        """Claude is asking a clarifying question."""
        self._transition("question")

    def on_response_ready(self) -> None:
        """Claude's response is ready to speak."""
        self._transition("response_ready")

    def on_user_answered(self) -> None:
        """User answered a permission request or question."""
        self._transition("user_answered")

    def on_keyboard_focus(self) -> None:
        """User focused the keyboard input."""
        self._transition("keyboard_focus")

    def on_keyboard_submit(self) -> None:
        """User submitted keyboard input."""
        self._transition("keyboard_submit")

    def on_attach_session(self) -> None:
        """Attached to a running bridge session."""
        self._transition("attach_session")

    def on_bridge_sent(self) -> None:
        """Input sent to bridge — return to observing."""
        self._transition("bridge_sent")

    def on_speaking_done(self) -> None:
        """Finished speaking the response."""
        self._transition("speaking_done")

    # -- Internal -------------------------------------------------------------

    def _transition(self, event: str) -> None:
        """Apply a transition or raise ValueError if invalid."""
        key = (self._state, event)
        new_state = _TRANSITIONS.get(key)

        if new_state is None:
            raise ValueError(
                f"Invalid transition: state {self._state.name} "
                f"does not accept event '{event}'"
            )

        old_state = self._state
        self._state = new_state

        if self._on_transition is not None:
            self._on_transition(old_state, new_state)
