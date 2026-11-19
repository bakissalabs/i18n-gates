from __future__ import annotations

import pytest

from i18n_gates.placeholders import Parsed, Placeholder, SyntaxIssue, icu, lookup
from i18n_gates.placeholders.flutter_icu import PluralBlock, parse, plural_blocks


def test_registered_as_a_dialect() -> None:
    assert lookup("flutter-icu").load() is parse


@pytest.mark.parametrize(
    ("text", "placeholders"),
    [
        # Standard ICU quotes the argument out of these; gen_l10n shows it.
        ("l'{app}", [("app", "{app}", 2)]),
        ("dell'{app} e {n}", [("app", "{app}", 5), ("n", "{n}", 13)]),
        ("'{literal}'", [("literal", "{literal}", 1)]),
        ("''{name}", [("name", "{name}", 2)]),
        ("It's {name}'s", [("name", "{name}", 5)]),
        ("'", []),
        ("'''", []),
        ("Don't", []),
    ],
)
def test_every_apostrophe_is_literal_text(
    text: str, placeholders: list[tuple[str, str, int]]
) -> None:
    assert parse(text) == Parsed(tuple(Placeholder(*p) for p in placeholders))


def test_apostrophes_before_a_brace_are_never_i106() -> None:
    text = "Ouvrir l'{app} d'{user}"
    assert any(issue.rule == "I106" for issue in icu.parse(text).issues)
    assert parse(text).issues == ()
    assert [p.offset for p in parse(text).placeholders] == [9, 17]


def test_apostrophe_in_a_plural_branch_is_text() -> None:
    text = "C'est {n, plural, one {'#' l'{item}} other {# l'{item}s}}"
    parsed = parse(text)
    assert parsed.issues == ()
    assert parsed.placeholders == (
        Placeholder("n", "{n}", 6),
        Placeholder("item", "{item}", 29),
        Placeholder("item", "{item}", 48),
    )
    assert plural_blocks(text) == [PluralBlock("n", "plural", ("one", "other"), 6)]


def test_reads_like_icu_without_apostrophes() -> None:
    for text in (
        "Hello {name}",
        "{count, plural, =0{none} one{# item} other{{count} items}}",
        "{gender, select, male{he} female{she} other{they}}",
        "{when, date, ::yMd}",
        "{a, select, x {{n, plural, one {1} other {#}}} other {}}",
    ):
        assert parse(text) == icu.parse(text)
        assert plural_blocks(text) == icu.plural_blocks(text)


def test_invalid_message_is_i103_at_its_offset_after_apostrophes() -> None:
    assert parse("l'{app").issues == (
        SyntaxIssue("I103", "ICU: unclosed brace opened at column 3", 2),
    )
    assert parse("C'est }").issues == (
        SyntaxIssue("I103", "ICU: closing brace at column 7 has no opening brace", 6),
    )
    assert parse("it's\nl'{").issues == (
        SyntaxIssue("I103", "ICU: unclosed brace opened at line 2, column 3", 7),
    )


def test_block_without_other_is_i202() -> None:
    text = "L'{n, plural, one {x}}"
    assert parse(text).issues == (
        SyntaxIssue("I202", 'ICU: {n, plural} has no "other" branch, which ICU requires', 2),
    )
    assert plural_blocks(text) == [PluralBlock("n", "plural", ("one",), 2)]


def test_nested_blocks_come_in_written_order() -> None:
    text = "'{g, select, a {{n, plural, one {x} other {y}}} other {z}}"
    assert plural_blocks(text) == [
        PluralBlock("g", "select", ("a", "other"), 1),
        PluralBlock("n", "plural", ("one", "other"), 16),
    ]


def test_invalid_message_has_no_plural_block() -> None:
    assert plural_blocks("l'{n, plural, one {x} other {y}") == []
