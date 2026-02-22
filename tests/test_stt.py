"""Tests for the STT event parser."""

from types import SimpleNamespace

from flow.stt import parse_stt_event, STTEvent, STTEventType


def _make_msg(type: str, **data_fields):
    """Build a mock SpeechToTextStreamingResponse-like object."""
    data = SimpleNamespace(**data_fields) if data_fields else None
    return SimpleNamespace(type=type, data=data)


class TestParseSpeechStart:
    """VAD events with signal_type START_SPEECH produce SPEECH_START."""

    def test_speech_start(self):
        msg = _make_msg("events", signal_type="START_SPEECH")
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.SPEECH_START
        assert event.text == ""

    def test_speech_start_ignores_extra_fields(self):
        msg = _make_msg("events", signal_type="START_SPEECH", timestamp="2026-01-01")
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.SPEECH_START


class TestParseSpeechEnd:
    """VAD events with signal_type END_SPEECH produce SPEECH_END."""

    def test_speech_end(self):
        msg = _make_msg("events", signal_type="END_SPEECH")
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.SPEECH_END
        assert event.text == ""

    def test_speech_end_ignores_extra_fields(self):
        msg = _make_msg("events", signal_type="END_SPEECH", occured_at=1.5)
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.SPEECH_END


class TestParseTranscript:
    """Data messages with transcript produce TRANSCRIPT."""

    def test_transcript_with_text(self):
        msg = _make_msg("data", transcript="hello world")
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.TRANSCRIPT
        assert event.text == "hello world"

    def test_transcript_empty_text(self):
        msg = _make_msg("data", transcript="")
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.TRANSCRIPT
        assert event.text == ""

    def test_transcript_none_text(self):
        msg = _make_msg("data", transcript=None)
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.TRANSCRIPT
        assert event.text == ""

    def test_transcript_preserves_unicode(self):
        msg = _make_msg("data", transcript="namaste")
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.TRANSCRIPT
        assert event.text == "namaste"


class TestParseUnknown:
    """Unrecognized messages produce UNKNOWN."""

    def test_none_message(self):
        event = parse_stt_event(None)
        assert event.event_type is STTEventType.UNKNOWN

    def test_error_type(self):
        msg = _make_msg("error", error="timeout", code="ERR_TIMEOUT")
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.UNKNOWN

    def test_unknown_event_signal(self):
        msg = _make_msg("events", signal_type="UNKNOWN_SIGNAL")
        event = parse_stt_event(msg)
        assert event.event_type is STTEventType.UNKNOWN

    def test_no_data_field(self):
        event = parse_stt_event(SimpleNamespace(type="events"))
        assert event.event_type is STTEventType.UNKNOWN

    def test_plain_string(self):
        event = parse_stt_event("not a message")
        assert event.event_type is STTEventType.UNKNOWN
