"""Tests for the STT event parser."""

from flow.stt import parse_stt_event, STTEvent, STTEventType


class TestParseSpeechStart:
    """Events with type 'speech_start' produce SPEECH_START."""

    def test_speech_start(self):
        event = parse_stt_event({"type": "speech_start"})
        assert event.event_type is STTEventType.SPEECH_START
        assert event.text == ""

    def test_speech_start_ignores_extra_fields(self):
        event = parse_stt_event({"type": "speech_start", "foo": "bar"})
        assert event.event_type is STTEventType.SPEECH_START


class TestParseSpeechEnd:
    """Events with type 'speech_end' produce SPEECH_END."""

    def test_speech_end(self):
        event = parse_stt_event({"type": "speech_end"})
        assert event.event_type is STTEventType.SPEECH_END
        assert event.text == ""

    def test_speech_end_ignores_extra_fields(self):
        event = parse_stt_event({"type": "speech_end", "duration": 1.5})
        assert event.event_type is STTEventType.SPEECH_END


class TestParseTranscript:
    """Events with type 'transcript' produce TRANSCRIPT with text."""

    def test_transcript_with_text(self):
        event = parse_stt_event({"type": "transcript", "text": "hello world"})
        assert event.event_type is STTEventType.TRANSCRIPT
        assert event.text == "hello world"

    def test_transcript_empty_text(self):
        event = parse_stt_event({"type": "transcript", "text": ""})
        assert event.event_type is STTEventType.TRANSCRIPT
        assert event.text == ""

    def test_transcript_missing_text_key(self):
        event = parse_stt_event({"type": "transcript"})
        assert event.event_type is STTEventType.TRANSCRIPT
        assert event.text == ""

    def test_transcript_preserves_unicode(self):
        event = parse_stt_event({"type": "transcript", "text": "namaste"})
        assert event.event_type is STTEventType.TRANSCRIPT
        assert event.text == "namaste"


class TestParseUnknown:
    """Unrecognized event types produce UNKNOWN."""

    def test_empty_dict(self):
        event = parse_stt_event({})
        assert event.event_type is STTEventType.UNKNOWN

    def test_unknown_type_string(self):
        event = parse_stt_event({"type": "something_else"})
        assert event.event_type is STTEventType.UNKNOWN

    def test_missing_type_key(self):
        event = parse_stt_event({"data": "value"})
        assert event.event_type is STTEventType.UNKNOWN

    def test_none_type_value(self):
        event = parse_stt_event({"type": None})
        assert event.event_type is STTEventType.UNKNOWN
