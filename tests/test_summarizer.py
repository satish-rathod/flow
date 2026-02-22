"""Tests for the response summarizer."""

from flow.summarizer import summarize


class TestStripCodeBlocks:
    """Fenced code blocks (```...```) are removed entirely."""

    def test_strips_fenced_code_block(self):
        text = (
            "I created the file.\n"
            "```python\n"
            "def hello():\n"
            "    print('hi')\n"
            "```\n"
            "Let me know if you need changes."
        )
        result = summarize(text)
        assert "def hello" not in result
        assert "print" not in result
        assert "```" not in result
        assert "I created the file." in result
        assert "Let me know if you need changes." in result

    def test_strips_multiple_code_blocks(self):
        text = (
            "Here is the first change.\n"
            "```js\nconsole.log('a');\n```\n"
            "And the second change.\n"
            "```js\nconsole.log('b');\n```\n"
            "Done."
        )
        result = summarize(text)
        assert "console.log" not in result
        assert "Here is the first change." in result
        assert "And the second change." in result
        assert "Done." in result


class TestStripInlineCodePaths:
    """Inline code containing file paths is removed."""

    def test_strips_inline_code_with_path(self):
        text = "I updated `src/utils/helpers.py` with the fix."
        result = summarize(text)
        assert "`src/utils/helpers.py`" not in result
        assert "I updated" in result
        assert "with the fix." in result

    def test_keeps_inline_code_without_path(self):
        text = "Use the `--verbose` flag for more output."
        result = summarize(text)
        assert "`--verbose`" in result


class TestKeepsConversationalText:
    """Plain conversational text passes through unchanged."""

    def test_plain_sentence(self):
        text = "I have made the requested changes to your project."
        assert summarize(text) == text

    def test_multi_sentence(self):
        text = "The bug was in the loop condition. I fixed it by changing the operator."
        assert summarize(text) == text


class TestCapsLength:
    """Output is capped at max_sentences."""

    def test_caps_at_default_three(self):
        text = "First. Second. Third. Fourth. Fifth."
        result = summarize(text)
        sentences = [s.strip() for s in result.split(".") if s.strip()]
        assert len(sentences) <= 3

    def test_caps_at_custom_limit(self):
        text = "One. Two. Three. Four. Five."
        result = summarize(text, max_sentences=2)
        sentences = [s.strip() for s in result.split(".") if s.strip()]
        assert len(sentences) <= 2

    def test_short_text_unchanged(self):
        text = "Just one sentence."
        assert summarize(text) == text


class TestEmptyInput:
    """Empty or whitespace-only input returns empty string."""

    def test_empty_string(self):
        assert summarize("") == ""

    def test_whitespace_only(self):
        assert summarize("   \n\n  ") == ""


class TestCodeOnlyInput:
    """Input that is only code blocks returns empty string."""

    def test_only_code_block(self):
        text = "```python\nprint('hello')\n```"
        assert summarize(text) == ""

    def test_only_code_block_with_whitespace(self):
        text = "\n\n```bash\nls -la\n```\n\n"
        assert summarize(text) == ""


class TestActionSummaries:
    """Extracts action summary sentences from mixed content."""

    def test_action_with_code(self):
        text = (
            "I've updated the configuration to use the new API endpoint.\n"
            "```yaml\n"
            "api_url: https://new.endpoint.com\n"
            "```\n"
            "The change should resolve the timeout issues."
        )
        result = summarize(text)
        assert "updated the configuration" in result
        assert "resolve the timeout issues" in result
        assert "api_url" not in result


class TestStripFileListings:
    """File listing lines (- `path/to/file`) are stripped."""

    def test_strips_file_listing(self):
        text = (
            "I modified the following files:\n"
            "- `src/main.py`\n"
            "- `src/utils/helpers.py`\n"
            "- `tests/test_main.py`\n"
            "All tests pass now."
        )
        result = summarize(text)
        assert "`src/main.py`" not in result
        assert "`src/utils/helpers.py`" not in result
        assert "`tests/test_main.py`" not in result
        assert "All tests pass now." in result

    def test_strips_file_listing_with_stars(self):
        text = (
            "Changed files:\n"
            "* `config/settings.json`\n"
            "* `lib/core.ts`\n"
            "Everything looks good."
        )
        result = summarize(text)
        assert "`config/settings.json`" not in result
        assert "`lib/core.ts`" not in result
        assert "Everything looks good." in result
