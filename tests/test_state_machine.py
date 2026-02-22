"""Tests for the conversation state machine."""

import pytest

from flow.state_machine import FlowState, StateMachine


class TestFlowState:
    """Tests for the FlowState enum."""

    def test_all_states_exist(self):
        assert FlowState.IDLE is not None
        assert FlowState.LISTENING is not None
        assert FlowState.SENDING is not None
        assert FlowState.PROCESSING is not None
        assert FlowState.PERMISSION is not None
        assert FlowState.QUESTION is not None
        assert FlowState.SPEAKING is not None
        assert FlowState.TYPING is not None

    def test_state_count(self):
        assert len(FlowState) == 9

    def test_observing_state_exists(self):
        assert FlowState.OBSERVING is not None


class TestStateMachineInit:
    """Tests for StateMachine initialization."""

    def test_initial_state_is_idle(self):
        sm = StateMachine()
        assert sm.state == FlowState.IDLE

    def test_accepts_on_transition_callback(self):
        called = []
        sm = StateMachine(on_transition=lambda old, new: called.append((old, new)))
        sm.on_speech_start()
        assert len(called) == 1
        assert called[0] == (FlowState.IDLE, FlowState.LISTENING)


class TestHappyPathTransitions:
    """Tests for all valid state transitions."""

    def test_idle_to_listening(self):
        sm = StateMachine()
        sm.on_speech_start()
        assert sm.state == FlowState.LISTENING

    def test_listening_to_sending(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        assert sm.state == FlowState.SENDING

    def test_sending_to_processing(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        assert sm.state == FlowState.PROCESSING

    def test_processing_to_permission(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_permission_request()
        assert sm.state == FlowState.PERMISSION

    def test_processing_to_question(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_question()
        assert sm.state == FlowState.QUESTION

    def test_processing_to_speaking(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_response_ready()
        assert sm.state == FlowState.SPEAKING

    def test_permission_to_processing(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_permission_request()
        sm.on_user_answered()
        assert sm.state == FlowState.PROCESSING

    def test_question_to_processing(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_question()
        sm.on_user_answered()
        assert sm.state == FlowState.PROCESSING

    def test_speaking_to_idle(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_response_ready()
        sm.on_speaking_done()
        assert sm.state == FlowState.IDLE


class TestFullConversationCycle:
    """Test a complete conversation cycle end-to-end."""

    def test_full_cycle_with_response(self):
        sm = StateMachine()
        assert sm.state == FlowState.IDLE

        sm.on_speech_start()
        assert sm.state == FlowState.LISTENING

        sm.on_speech_end()
        assert sm.state == FlowState.SENDING

        sm.on_sent_to_claude()
        assert sm.state == FlowState.PROCESSING

        sm.on_response_ready()
        assert sm.state == FlowState.SPEAKING

        sm.on_speaking_done()
        assert sm.state == FlowState.IDLE

    def test_full_cycle_with_permission(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_permission_request()
        assert sm.state == FlowState.PERMISSION

        sm.on_user_answered()
        assert sm.state == FlowState.PROCESSING

        sm.on_response_ready()
        sm.on_speaking_done()
        assert sm.state == FlowState.IDLE

    def test_full_cycle_with_question(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_question()
        assert sm.state == FlowState.QUESTION

        sm.on_user_answered()
        assert sm.state == FlowState.PROCESSING

        sm.on_response_ready()
        sm.on_speaking_done()
        assert sm.state == FlowState.IDLE


class TestInvalidTransitions:
    """Tests that invalid transitions raise ValueError."""

    def test_idle_cannot_speech_end(self):
        sm = StateMachine()
        with pytest.raises(ValueError):
            sm.on_speech_end()

    def test_idle_cannot_sent_to_claude(self):
        sm = StateMachine()
        with pytest.raises(ValueError):
            sm.on_sent_to_claude()

    def test_idle_cannot_response_ready(self):
        sm = StateMachine()
        with pytest.raises(ValueError):
            sm.on_response_ready()

    def test_idle_cannot_speaking_done(self):
        sm = StateMachine()
        with pytest.raises(ValueError):
            sm.on_speaking_done()

    def test_idle_cannot_permission_request(self):
        sm = StateMachine()
        with pytest.raises(ValueError):
            sm.on_permission_request()

    def test_idle_cannot_question(self):
        sm = StateMachine()
        with pytest.raises(ValueError):
            sm.on_question()

    def test_idle_cannot_user_answered(self):
        sm = StateMachine()
        with pytest.raises(ValueError):
            sm.on_user_answered()

    def test_listening_cannot_speech_start(self):
        sm = StateMachine()
        sm.on_speech_start()
        with pytest.raises(ValueError):
            sm.on_speech_start()

    def test_listening_cannot_sent_to_claude(self):
        sm = StateMachine()
        sm.on_speech_start()
        with pytest.raises(ValueError):
            sm.on_sent_to_claude()

    def test_sending_cannot_speech_start(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        with pytest.raises(ValueError):
            sm.on_speech_start()

    def test_processing_cannot_speech_start(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        with pytest.raises(ValueError):
            sm.on_speech_start()

    def test_speaking_cannot_speech_start(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_response_ready()
        with pytest.raises(ValueError):
            sm.on_speech_start()

    def test_permission_cannot_speech_start(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_permission_request()
        with pytest.raises(ValueError):
            sm.on_speech_start()

    def test_error_message_includes_details(self):
        sm = StateMachine()
        with pytest.raises(ValueError, match="IDLE.*speech_end"):
            sm.on_speech_end()


class TestIsMicActive:
    """Tests for the is_mic_active property."""

    def test_mic_active_in_idle(self):
        sm = StateMachine()
        assert sm.is_mic_active is True

    def test_mic_active_in_listening(self):
        sm = StateMachine()
        sm.on_speech_start()
        assert sm.is_mic_active is True

    def test_mic_inactive_in_sending(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        assert sm.is_mic_active is False

    def test_mic_inactive_in_processing(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        assert sm.is_mic_active is False

    def test_mic_active_in_permission(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_permission_request()
        assert sm.is_mic_active is True

    def test_mic_active_in_question(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_question()
        assert sm.is_mic_active is True

    def test_mic_inactive_in_speaking(self):
        sm = StateMachine()
        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_response_ready()
        assert sm.is_mic_active is False


class TestOnTransitionCallback:
    """Tests for the on_transition callback."""

    def test_callback_called_on_each_transition(self):
        transitions = []
        sm = StateMachine(on_transition=lambda old, new: transitions.append((old, new)))

        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_sent_to_claude()
        sm.on_response_ready()
        sm.on_speaking_done()

        assert transitions == [
            (FlowState.IDLE, FlowState.LISTENING),
            (FlowState.LISTENING, FlowState.SENDING),
            (FlowState.SENDING, FlowState.PROCESSING),
            (FlowState.PROCESSING, FlowState.SPEAKING),
            (FlowState.SPEAKING, FlowState.IDLE),
        ]

    def test_callback_not_called_on_invalid_transition(self):
        called = []
        sm = StateMachine(on_transition=lambda old, new: called.append((old, new)))

        with pytest.raises(ValueError):
            sm.on_speech_end()

        assert len(called) == 0

    def test_no_callback_is_fine(self):
        sm = StateMachine()
        sm.on_speech_start()  # should not raise even without callback
        assert sm.state == FlowState.LISTENING


class TestTypingState:
    """TYPING state transitions for keyboard input."""

    def test_idle_to_typing(self):
        sm = StateMachine()
        sm.on_keyboard_focus()
        assert sm.state == FlowState.TYPING

    def test_typing_to_sending(self):
        sm = StateMachine()
        sm.on_keyboard_focus()
        sm.on_keyboard_submit()
        assert sm.state == FlowState.SENDING

    def test_typing_not_in_mic_active(self):
        sm = StateMachine()
        sm.on_keyboard_focus()
        assert not sm.is_mic_active

    def test_typing_invalid_speech_start(self):
        sm = StateMachine()
        sm.on_keyboard_focus()
        with pytest.raises(ValueError):
            sm.on_speech_start()

    def test_typing_invalid_speech_end(self):
        sm = StateMachine()
        sm.on_keyboard_focus()
        with pytest.raises(ValueError):
            sm.on_speech_end()


class TestObservingState:
    """OBSERVING state transitions for bridge mode."""

    def test_idle_to_observing(self):
        sm = StateMachine()
        sm.on_attach_session()
        assert sm.state == FlowState.OBSERVING

    def test_observing_to_listening(self):
        sm = StateMachine()
        sm.on_attach_session()
        sm.on_speech_start()
        assert sm.state == FlowState.LISTENING

    def test_observing_to_typing(self):
        sm = StateMachine()
        sm.on_attach_session()
        sm.on_keyboard_focus()
        assert sm.state == FlowState.TYPING

    def test_observing_to_speaking(self):
        sm = StateMachine()
        sm.on_attach_session()
        sm.on_response_ready()
        assert sm.state == FlowState.SPEAKING

    def test_observing_to_permission(self):
        sm = StateMachine()
        sm.on_attach_session()
        sm.on_permission_request()
        assert sm.state == FlowState.PERMISSION

    def test_observing_to_question(self):
        sm = StateMachine()
        sm.on_attach_session()
        sm.on_question()
        assert sm.state == FlowState.QUESTION

    def test_observing_mic_is_active(self):
        sm = StateMachine()
        sm.on_attach_session()
        assert sm.is_mic_active is True

    def test_observing_invalid_speech_end(self):
        sm = StateMachine()
        sm.on_attach_session()
        with pytest.raises(ValueError):
            sm.on_speech_end()

    def test_observing_invalid_sent_to_claude(self):
        sm = StateMachine()
        sm.on_attach_session()
        with pytest.raises(ValueError):
            sm.on_sent_to_claude()

    def test_observing_full_cycle(self):
        """Test a full cycle: attach -> speak -> process -> respond -> idle."""
        sm = StateMachine()
        sm.on_attach_session()
        assert sm.state == FlowState.OBSERVING

        sm.on_speech_start()
        assert sm.state == FlowState.LISTENING

        sm.on_speech_end()
        assert sm.state == FlowState.SENDING

        sm.on_sent_to_claude()
        assert sm.state == FlowState.PROCESSING

        sm.on_response_ready()
        assert sm.state == FlowState.SPEAKING

        sm.on_speaking_done()
        assert sm.state == FlowState.IDLE

    def test_bridge_sent_from_sending(self):
        """Bridge mode: SENDING -> OBSERVING via bridge_sent."""
        sm = StateMachine()
        sm.on_attach_session()
        sm.on_speech_start()
        sm.on_speech_end()
        assert sm.state == FlowState.SENDING
        sm.on_bridge_sent()
        assert sm.state == FlowState.OBSERVING

    def test_bridge_sent_from_listening(self):
        """Bridge mode: LISTENING -> OBSERVING via bridge_sent."""
        sm = StateMachine()
        sm.on_attach_session()
        sm.on_speech_start()
        assert sm.state == FlowState.LISTENING
        sm.on_bridge_sent()
        assert sm.state == FlowState.OBSERVING

    def test_bridge_voice_cycle(self):
        """Bridge mode: attach -> speak -> send -> back to observing."""
        sm = StateMachine()
        sm.on_attach_session()
        assert sm.state == FlowState.OBSERVING

        sm.on_speech_start()
        sm.on_speech_end()
        sm.on_bridge_sent()
        assert sm.state == FlowState.OBSERVING

        # Can speak again immediately
        sm.on_speech_start()
        assert sm.state == FlowState.LISTENING
