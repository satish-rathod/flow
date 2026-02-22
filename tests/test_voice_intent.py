"""Tests for the voice intent parser."""

from flow.voice_intent import parse_yes_no, parse_option_choice


class TestParseYesNoAffirmative:
    """Affirmative phrases return True."""

    def test_yes(self):
        assert parse_yes_no("yes") is True

    def test_yeah(self):
        assert parse_yes_no("yeah") is True

    def test_yep(self):
        assert parse_yes_no("yep") is True

    def test_yup(self):
        assert parse_yes_no("yup") is True

    def test_sure(self):
        assert parse_yes_no("sure") is True

    def test_allow(self):
        assert parse_yes_no("allow") is True

    def test_approve(self):
        assert parse_yes_no("approve") is True

    def test_go_ahead(self):
        assert parse_yes_no("go ahead") is True

    def test_do_it(self):
        assert parse_yes_no("do it") is True

    def test_okay(self):
        assert parse_yes_no("okay") is True

    def test_ok(self):
        assert parse_yes_no("ok") is True

    def test_proceed(self):
        assert parse_yes_no("proceed") is True

    def test_confirm(self):
        assert parse_yes_no("confirm") is True

    def test_affirmative(self):
        assert parse_yes_no("affirmative") is True

    def test_case_insensitive_yes(self):
        assert parse_yes_no("YES") is True
        assert parse_yes_no("Yeah") is True
        assert parse_yes_no("Go Ahead") is True

    def test_yes_in_sentence(self):
        assert parse_yes_no("yes please do it") is True
        assert parse_yes_no("sure go ahead") is True


class TestParseYesNoNegative:
    """Negative phrases return False."""

    def test_no(self):
        assert parse_yes_no("no") is False

    def test_nope(self):
        assert parse_yes_no("nope") is False

    def test_deny(self):
        assert parse_yes_no("deny") is False

    def test_dont(self):
        assert parse_yes_no("don't") is False

    def test_reject(self):
        assert parse_yes_no("reject") is False

    def test_cancel(self):
        assert parse_yes_no("cancel") is False

    def test_stop(self):
        assert parse_yes_no("stop") is False

    def test_refuse(self):
        assert parse_yes_no("refuse") is False

    def test_decline(self):
        assert parse_yes_no("decline") is False

    def test_negative(self):
        assert parse_yes_no("negative") is False

    def test_case_insensitive_no(self):
        assert parse_yes_no("NO") is False
        assert parse_yes_no("Nope") is False
        assert parse_yes_no("CANCEL") is False


class TestParseYesNoAmbiguous:
    """Ambiguous or unrecognized input returns None."""

    def test_empty_string(self):
        assert parse_yes_no("") is None

    def test_unrelated_text(self):
        assert parse_yes_no("I like pizza") is None

    def test_both_yes_and_no(self):
        assert parse_yes_no("yes and no") is None

    def test_whitespace_only(self):
        assert parse_yes_no("   ") is None


class TestParseOptionByNumber:
    """Option selection by numeric reference."""

    OPTIONS = [
        {"label": "PostgreSQL"},
        {"label": "SQLite"},
        {"label": "MySQL"},
    ]

    def test_bare_number(self):
        assert parse_option_choice("2", self.OPTIONS) == "SQLite"

    def test_option_number(self):
        assert parse_option_choice("option 2", self.OPTIONS) == "SQLite"

    def test_go_with_number(self):
        assert parse_option_choice("go with 3", self.OPTIONS) == "MySQL"

    def test_number_one(self):
        assert parse_option_choice("1", self.OPTIONS) == "PostgreSQL"

    def test_out_of_range_number(self):
        assert parse_option_choice("5", self.OPTIONS) is None

    def test_zero_is_invalid(self):
        assert parse_option_choice("0", self.OPTIONS) is None


class TestParseOptionByOrdinal:
    """Option selection by ordinal word."""

    OPTIONS = [
        {"label": "PostgreSQL"},
        {"label": "SQLite"},
        {"label": "MySQL"},
        {"label": "Redis"},
    ]

    def test_first(self):
        assert parse_option_choice("the first one", self.OPTIONS) == "PostgreSQL"

    def test_second(self):
        assert parse_option_choice("the second one", self.OPTIONS) == "SQLite"

    def test_third(self):
        assert parse_option_choice("third", self.OPTIONS) == "MySQL"

    def test_fourth(self):
        assert parse_option_choice("fourth", self.OPTIONS) == "Redis"

    def test_1st(self):
        assert parse_option_choice("1st", self.OPTIONS) == "PostgreSQL"

    def test_2nd(self):
        assert parse_option_choice("2nd", self.OPTIONS) == "SQLite"

    def test_3rd(self):
        assert parse_option_choice("3rd", self.OPTIONS) == "MySQL"

    def test_4th(self):
        assert parse_option_choice("4th", self.OPTIONS) == "Redis"


class TestParseOptionByExtendedOrdinal:
    """Option selection by extended ordinal words (5th-10th)."""

    OPTIONS = [
        {"label": "Opt1"}, {"label": "Opt2"}, {"label": "Opt3"},
        {"label": "Opt4"}, {"label": "Opt5"}, {"label": "Opt6"},
        {"label": "Opt7"}, {"label": "Opt8"}, {"label": "Opt9"},
        {"label": "Opt10"},
    ]

    def test_fifth(self):
        assert parse_option_choice("fifth", self.OPTIONS) == "Opt5"

    def test_sixth(self):
        assert parse_option_choice("sixth", self.OPTIONS) == "Opt6"

    def test_seventh(self):
        assert parse_option_choice("seventh", self.OPTIONS) == "Opt7"

    def test_eighth(self):
        assert parse_option_choice("eighth", self.OPTIONS) == "Opt8"

    def test_ninth(self):
        assert parse_option_choice("ninth", self.OPTIONS) == "Opt9"

    def test_tenth(self):
        assert parse_option_choice("tenth", self.OPTIONS) == "Opt10"

    def test_5th(self):
        assert parse_option_choice("5th", self.OPTIONS) == "Opt5"

    def test_6th(self):
        assert parse_option_choice("6th", self.OPTIONS) == "Opt6"

    def test_7th(self):
        assert parse_option_choice("7th", self.OPTIONS) == "Opt7"

    def test_8th(self):
        assert parse_option_choice("8th", self.OPTIONS) == "Opt8"

    def test_9th(self):
        assert parse_option_choice("9th", self.OPTIONS) == "Opt9"

    def test_10th(self):
        assert parse_option_choice("10th", self.OPTIONS) == "Opt10"


class TestParseOptionByName:
    """Option selection by name match."""

    OPTIONS = [
        {"label": "PostgreSQL"},
        {"label": "SQLite"},
        {"label": "MySQL"},
    ]

    def test_exact_label(self):
        assert parse_option_choice("PostgreSQL", self.OPTIONS) == "PostgreSQL"

    def test_use_keyword(self):
        assert parse_option_choice("use postgres", self.OPTIONS) == "PostgreSQL"

    def test_partial_name(self):
        assert parse_option_choice("sqlite", self.OPTIONS) == "SQLite"

    def test_case_insensitive_name(self):
        assert parse_option_choice("MYSQL", self.OPTIONS) == "MySQL"

    def test_short_words_ignored(self):
        """Words with 2 or fewer characters from label should not match."""
        options = [{"label": "Go framework"}, {"label": "Python web"}]
        # "go" is only 2 chars, shouldn't match on that alone
        assert parse_option_choice("go", options) is None


class TestParseOptionNoMatch:
    """No match returns None."""

    OPTIONS = [
        {"label": "PostgreSQL"},
        {"label": "SQLite"},
        {"label": "MySQL"},
    ]

    def test_unrelated_text(self):
        assert parse_option_choice("I like pizza", self.OPTIONS) is None

    def test_empty_string(self):
        assert parse_option_choice("", self.OPTIONS) is None

    def test_empty_options(self):
        assert parse_option_choice("first", []) is None
