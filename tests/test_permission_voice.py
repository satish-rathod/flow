"""Tests for voice-driven permission resolution in SDK mode."""

import pytest
from flow.voice_intent import parse_yes_no


class TestParseYesNoForPermissions:
    """Verify parse_yes_no handles permission-relevant phrases."""

    def test_yes_resolves_true(self):
        assert parse_yes_no("yes") is True

    def test_allow_resolves_true(self):
        assert parse_yes_no("allow") is True

    def test_go_ahead_resolves_true(self):
        assert parse_yes_no("go ahead") is True

    def test_sure_resolves_true(self):
        assert parse_yes_no("sure") is True

    def test_no_resolves_false(self):
        assert parse_yes_no("no") is False

    def test_deny_resolves_false(self):
        assert parse_yes_no("deny") is False

    def test_dont_resolves_false(self):
        assert parse_yes_no("don't") is False

    def test_gibberish_resolves_none(self):
        assert parse_yes_no("the weather is nice") is None

    def test_empty_resolves_none(self):
        assert parse_yes_no("") is None
