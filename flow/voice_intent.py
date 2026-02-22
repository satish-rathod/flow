"""Voice intent parser for yes/no answers and option selections."""

import re
from typing import Optional


# Word-boundary patterns for affirmative and negative responses
_YES_PATTERNS: list[str] = [
    r"yes", r"yeah", r"yep", r"yup", r"sure",
    r"allow", r"approve", r"go\s+ahead", r"do\s+it",
    r"okay", r"ok", r"proceed", r"confirm", r"affirmative",
]

_NO_PATTERNS: list[str] = [
    r"no", r"nope", r"deny", r"don'?t", r"reject",
    r"cancel", r"stop", r"refuse", r"decline", r"negative",
]

# Compile into single regexes with word boundaries
_YES_RE = re.compile(
    r"\b(?:" + "|".join(_YES_PATTERNS) + r")\b",
    re.IGNORECASE,
)
_NO_RE = re.compile(
    r"\b(?:" + "|".join(_NO_PATTERNS) + r")\b",
    re.IGNORECASE,
)

# Ordinal word to 1-based index mapping
_ORDINALS: dict[str, int] = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "1st": 1,
    "2nd": 2,
    "3rd": 3,
    "4th": 4,
    "5th": 5,
    "6th": 6,
    "7th": 7,
    "8th": 8,
    "9th": 9,
    "10th": 10,
}

_ORDINAL_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(o) for o in _ORDINALS) + r")\b",
    re.IGNORECASE,
)

# Numeric patterns: bare number, "option N", "go with N"
_NUMBER_RE = re.compile(
    r"(?:\boption\s+|go\s+with\s+)?(\d+)\b",
    re.IGNORECASE,
)


def parse_yes_no(text: str) -> Optional[bool]:
    """Parse a voice transcription into a yes/no intent.

    Returns True for affirmative, False for negative, None if ambiguous
    (both matched, neither matched, or empty input).
    """
    text = text.strip()
    if not text:
        return None

    has_yes = bool(_YES_RE.search(text))
    has_no = bool(_NO_RE.search(text))

    if has_yes and has_no:
        return None
    if has_yes:
        return True
    if has_no:
        return False
    return None


def parse_option_choice(text: str, options: list[dict]) -> Optional[str]:
    """Parse a voice transcription into an option selection.

    Matches by ordinal ("first", "2nd"), by number ("3", "option 2"),
    or by name (significant words from the option label).

    Returns the matched option's label string, or None if no match.
    """
    text = text.strip()
    if not text or not options:
        return None

    text_lower = text.lower()

    # Try ordinal match first
    ordinal_match = _ORDINAL_RE.search(text_lower)
    if ordinal_match:
        index = _ORDINALS[ordinal_match.group(0).lower()] - 1
        if 0 <= index < len(options):
            return options[index]["label"]

    # Try numeric match
    number_match = _NUMBER_RE.search(text)
    if number_match:
        index = int(number_match.group(1)) - 1
        if 0 <= index < len(options):
            return options[index]["label"]

    # Try name match: bidirectional check with significant words (>2 chars)
    for option in options:
        label = option["label"]
        label_lower = label.lower()

        # Check if any significant word from the label appears in the text
        label_words = [
            word for word in re.findall(r"\w+", label)
            if len(word) > 2
        ]
        for word in label_words:
            pattern = re.compile(r"\b" + re.escape(word) + r"\b", re.IGNORECASE)
            if pattern.search(text):
                return label

        # Check if any significant word from the text appears in the label
        text_words = [
            word for word in re.findall(r"\w+", text)
            if len(word) > 2
        ]
        for word in text_words:
            if word.lower() in label_lower:
                return label

    return None
