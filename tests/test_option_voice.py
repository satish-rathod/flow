"""Tests for voice-driven option selection."""

import re
import pytest

from flow.voice_intent import parse_option_choice


# Regex to detect numbered option lists in Claude's output
OPTION_LIST_RE = re.compile(
    r"(?:^|\n)\s*(\d+)[\.\)]\s+(.+?)(?=\n\s*\d+[\.\)]|\n\n|\Z)",
    re.MULTILINE | re.DOTALL,
)


class TestOptionDetection:
    """Detect numbered option lists in Claude's text output."""

    def test_detects_numbered_list(self):
        text = "Here are your options:\n1. Use React\n2. Use Vue\n3. Use Svelte"
        matches = OPTION_LIST_RE.findall(text)
        assert len(matches) == 3
        assert matches[0][1].strip() == "Use React"

    def test_detects_parenthesized_list(self):
        text = "Choose one:\n1) First approach\n2) Second approach"
        matches = OPTION_LIST_RE.findall(text)
        assert len(matches) == 2

    def test_no_false_positive_on_prose(self):
        text = "I've made the changes you requested. The function now handles errors."
        matches = OPTION_LIST_RE.findall(text)
        assert len(matches) == 0

    def test_extracts_option_labels(self):
        text = "Pick a framework:\n1. React with TypeScript\n2. Vue 3\n3. Angular"
        matches = OPTION_LIST_RE.findall(text)
        options = [{"label": label.strip()} for _, label in matches]
        assert options[0]["label"] == "React with TypeScript"
        assert options[1]["label"] == "Vue 3"
        assert options[2]["label"] == "Angular"


class TestOptionSelectionByVoice:
    """Verify parse_option_choice handles voice input correctly."""

    def test_ordinal_first(self):
        options = [{"label": "Use React"}, {"label": "Use Vue"}]
        assert parse_option_choice("first", options) == "Use React"

    def test_ordinal_second(self):
        options = [{"label": "Use React"}, {"label": "Use Vue"}]
        assert parse_option_choice("second", options) == "Use Vue"

    def test_number_selection(self):
        options = [{"label": "Use React"}, {"label": "Use Vue"}]
        assert parse_option_choice("2", options) == "Use Vue"

    def test_name_selection(self):
        options = [{"label": "Use React"}, {"label": "Use Vue"}]
        result = parse_option_choice("react", options)
        assert result == "Use React"

    def test_no_match_returns_none(self):
        options = [{"label": "Use React"}, {"label": "Use Vue"}]
        result = parse_option_choice("banana", options)
        assert result is None

    def test_longer_phrase_with_ordinal(self):
        options = [{"label": "Option A"}, {"label": "Option B"}]
        result = parse_option_choice("go with the first one", options)
        assert result == "Option A"
