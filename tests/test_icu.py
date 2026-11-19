from __future__ import annotations

from typing import Any

import pytest

from i18n_gates.placeholders import Parsed, Placeholder, SyntaxIssue
from i18n_gates.placeholders.icu import (
    MAX_DEPTH,
    PluralBlock,
    parse,
    plural_blocks,
)

APOSTROPHE_FIX = "; write \u2019 (U+2019) or ''"


@pytest.mark.parametrize(
    ("text", "placeholders"),
    [
        ("", []),
        ("Hello, world", []),
        ("{name}", [("name", "{name}", 0)]),
        ("Hi {name}!", [("name", "{name}", 3)]),
        ("{ name }", [("name", "{ name }", 0)]),
        ("{0} of {1}", [("0", "{0}", 0), ("1", "{1}", 7)]),
        ("{full_name}", [("full_name", "{full_name}", 0)]),
        ("é {größe}", [("größe", "{größe}", 2)]),
        ("{a}{a}", [("a", "{a}", 0), ("a", "{a}", 3)]),
        ("<b>{name}</b>", [("name", "{name}", 3)]),
        ("{price, number}", [("price", "{price, number}", 0)]),
        ("{price,number}", [("price", "{price,number}", 0)]),
        ("{price, number, ::currency/EUR}", [("price", "{price, number, ::currency/EUR}", 0)]),
        ("{when, date, short}", [("when", "{when, date, short}", 0)]),
        ("{when, time}", [("when", "{when, time}", 0)]),
        ("{n, spellout}", [("n", "{n, spellout}", 0)]),
        ("{n, ordinal}", [("n", "{n, ordinal}", 0)]),
        ("{s, duration}", [("s", "{s, duration}", 0)]),
        ("{n, number, '{'#'}'} {x}", [("n", "{n, number, '{'#'}'}", 0), ("x", "{x}", 21)]),
        ("{n, number, ''#''}", [("n", "{n, number, ''#''}", 0)]),
        ("{n, custom, a {b {c}} d}", [("n", "{n, custom, a {b {c}} d}", 0)]),
        ("{a}" * 10_000, [("a", "{a}", 3 * index) for index in range(10_000)]),
    ],
)
def test_reads_arguments(text: str, placeholders: list[tuple[str, str, int]]) -> None:
    assert parse(text) == Parsed(tuple(Placeholder(*p) for p in placeholders))


def test_plural_branch_starting_with_a_word_is_not_an_argument() -> None:
    text = "{n, plural, one {Lukuaika # min} other {Lukuaika # min}}"
    assert parse(text) == Parsed((Placeholder("n", "{n}", 0),))
    assert plural_blocks(text) == [PluralBlock("n", "plural", ("one", "other"), 0)]


@pytest.mark.parametrize(
    ("text", "placeholders"),
    [
        ("{count, plural, one {# file} other {# files}}", [("count", "{count}", 0)]),
        ("{ count , plural , other {#} }", [("count", "{count}", 0)]),
        ("{n,plural,one{a}other{b}}", [("n", "{n}", 0)]),
        ("{n, plural, =0 {none} =-1 {less} other {#}}", [("n", "{n}", 0)]),
        (
            "{n, plural, offset:1 =0 {nobody} one {{name}} other {{name} and # others}}",
            [("n", "{n}", 0), ("name", "{name}", 38), ("name", "{name}", 53)],
        ),
        ("{n, plural, offset: -1 other {#}}", [("n", "{n}", 0)]),
        ("{n, selectordinal, offset:1 other {#}}", [("n", "{n}", 0)]),
        ("{n, selectordinal, one {#st} two {#nd} few {#rd} other {#th}}", [("n", "{n}", 0)]),
        ("{g, select, male {He} female {She} other {They}}", [("g", "{g}", 0)]),
        ("{g, select, offset {a} other {b}}", [("g", "{g}", 0)]),
        (
            "{n, plural, one {{g, select, male {his} other {their}} file} other {{owner}}}",
            [("n", "{n}", 0), ("g", "{g}", 17), ("owner", "{owner}", 68)],
        ),
        (
            "{n, plural, other {{m, plural, other {{k}}}}}",
            [("n", "{n}", 0), ("m", "{m}", 19), ("k", "{k}", 38)],
        ),
    ],
)
def test_reads_blocks(text: str, placeholders: list[tuple[str, str, int]]) -> None:
    assert parse(text) == Parsed(tuple(Placeholder(*p) for p in placeholders))


@pytest.mark.parametrize(
    ("text", "tokens"),
    [
        ("'}' {x}", ["x"]),
        ("''", []),
        ("It''s {name}", ["name"]),
        ("it's {name}", ["name"]),
        ("l''{app}", ["app"]),
        ("rock 'n' roll {x}", ["x"]),
        ("trailing '", []),
        ("'#' {x}", ["x"]),
        ("{n, plural, other {'#' is #, {x}}}", ["n", "x"]),
        ("{n, plural, other {it''s {x}}}", ["n", "x"]),
        ("{n, plural, other {'#{x}'}}", ["n"]),
        ("{n, plural, other {{g, select, other {'#{x}}}}}", ["n", "g", "x"]),
        # Not glued to a word, a quote before a brace is the deliberate ICU escape.
        ("'{literal}'", []),
        ("'{literal}' {x}", ["x"]),
        ("'{a''b}' {x}", ["x"]),
        ("'{'{name}'}'", ["name"]),
        ("{n, plural, other {'{x}'}}", ["n"]),
    ],
)
def test_apostrophe_quoting(text: str, tokens: list[str]) -> None:
    parsed = parse(text)
    assert parsed.issues == ()
    assert [placeholder.token for placeholder in parsed.placeholders] == tokens


@pytest.mark.parametrize(
    ("text", "shown", "offset", "tokens"),
    [
        ("l'{app}", "{app}", 1, []),
        ("d'{ name } et {x}", "{name}", 1, []),
        ("l'{app} n'a pas {count}", "{app}", 1, ["count"]),
        ("l'{-}", "{", 1, []),
        ("l'{app}'' {x}", "{app}", 1, []),
        ("{n, plural, one {l'{app}'} other {#}}", "{app}", 18, ["n"]),
    ],
)
def test_apostrophe_before_a_brace_quotes_the_argument_out(
    text: str, shown: str, offset: int, tokens: list[str]
) -> None:
    message = f"ICU: the apostrophe before {shown} quotes it out of the message{APOSTROPHE_FIX}"
    parsed = parse(text)
    assert parsed.issues == (SyntaxIssue("I106", message, offset),)
    assert [placeholder.token for placeholder in parsed.placeholders] == tokens


def test_unclosed_deliberate_quote_is_invalid() -> None:
    assert [issue.rule for issue in parse("'{unclosed").issues] == ["I103"]


def _deep(levels: int) -> str:
    return "{a, select, other {" * levels + "x" + "}}" * levels


def test_nesting_up_to_the_cap_is_read() -> None:
    parsed = parse(_deep(MAX_DEPTH))
    assert parsed.issues == ()
    assert len(parsed.placeholders) == MAX_DEPTH
    assert len(plural_blocks(_deep(MAX_DEPTH))) == MAX_DEPTH


def test_nesting_beyond_the_cap_is_invalid() -> None:
    prefix = "{a, select, other {"
    parsed = parse(_deep(MAX_DEPTH + 1))
    assert parsed.issues == (
        SyntaxIssue(
            "I103", "ICU: messages nest deeper than 64 levels", len(prefix) * (MAX_DEPTH + 1) - 1
        ),
    )
    assert len(parsed.placeholders) == MAX_DEPTH + 1
    assert plural_blocks(_deep(MAX_DEPTH + 1)) == []


def test_nesting_far_beyond_the_cap_reads_as_invalid() -> None:
    assert parse(_deep(100_000)).issues[0].rule == "I103"


@pytest.mark.parametrize(
    ("text", "message", "offset", "tokens"),
    [
        ("{name", "unclosed brace opened at column 1", 0, []),
        ("{", "unclosed brace opened at column 1", 0, []),
        ("{a} {name,", "unclosed brace opened at column 5", 4, ["a"]),
        ("{name, number", "unclosed brace opened at column 1", 0, []),
        ("{n, number, {a}", "unclosed brace opened at column 1", 0, []),
        ("{n, plural,", "unclosed brace opened at column 1", 0, ["n"]),
        ("{n, plural, one", "unclosed brace opened at column 1", 0, ["n"]),
        ("{n, plural, one {a} other {b}", "unclosed brace opened at column 1", 0, ["n"]),
        ("{n, plural, one {a {x}", "unclosed brace opened at column 17", 16, ["n", "x"]),
        ("Hi }", "closing brace at column 4 has no opening brace", 3, []),
        ("{name}}", "closing brace at column 7 has no opening brace", 6, ["name"]),
        (
            "a '} {x}",
            "unclosed quote at column 3 swallows the rest of the message; "
            "write '' for a literal apostrophe",
            2,
            [],
        ),
        ("line 1\n{name", "unclosed brace opened at line 2, column 1", 7, []),
        (
            "{n, number, 'abc}",
            "unclosed quote at column 13 swallows the rest of the message; "
            "write '' for a literal apostrophe",
            12,
            [],
        ),
        ("{}", "empty argument name at column 1", 0, []),
        ("{ , number}", "empty argument name at column 1", 0, []),
        ("{-x}", "invalid argument name at column 2", 1, []),
        ("{user-name}", "unexpected '-' after argument name \"user\" at column 6", 5, []),
        ("{user name}", "unexpected 'n' after argument name \"user\" at column 7", 6, []),
        ("{name, }", "missing argument type at column 8", 7, []),
        ("{name, number x}", "unexpected 'x' after argument type \"number\" at column 15", 14, []),
        ("{name, number, }", "empty argument style after the comma at column 14", 13, []),
        ("{n, plural}", "{n, plural} has no branch", 0, []),
        ("{n, select }", "{n, select} has no branch", 0, []),
        ("{n, plural, }", "{n, plural} has no branch", 0, ["n"]),
        ("{n, plural, offset:1 }", "{n, plural} has no branch", 0, ["n"]),
        ("{n, plural, offset:x other {a}}", "invalid plural offset at column 13", 12, ["n"]),
        ("{n, plural, {a} other {b}}", "missing selector before {message} at column 13", 12, ["n"]),
        (
            "{n, plural, single {a} other {b}}",
            'plural selector "single" is none of zero, one, two, few, many, other or =n',
            12,
            ["n"],
        ),
        (
            "{n, selectordinal, =1.5 {a} other {b}}",
            'selectordinal selector "=1.5" is none of zero, one, two, few, many, other or =n',
            19,
            ["n"],
        ),
        (
            "{n, plural, offset:1 one {a} offset:2 other {b}}",
            'plural selector "offset:2" is none of zero, one, two, few, many, other or =n',
            29,
            ["n"],
        ),
        ("{g, select, a-b {x} other {y}}", 'select selector "a-b" is not an identifier', 12, ["g"]),
        ("{g, select, =0 {x} other {y}}", 'select selector "=0" is not an identifier', 12, ["g"]),
        (
            "{n, plural, one {a} one {b} other {c}}",
            'duplicate selector "one" in {n, plural}',
            20,
            ["n"],
        ),
        ("{n, plural, one x}", 'selector "one" is not followed by {message}', 16, ["n"]),
        (
            "{g, select, other {a} extra}",
            'selector "extra" is not followed by {message}',
            27,
            ["g"],
        ),
    ],
)
def test_invalid_syntax_stops_the_reading(
    text: str, message: str, offset: int, tokens: list[str]
) -> None:
    parsed = parse(text)
    assert parsed.issues == (SyntaxIssue("I103", f"ICU: {message}", offset),)
    assert [placeholder.token for placeholder in parsed.placeholders] == tokens
    assert plural_blocks(text) == []


@pytest.mark.parametrize(
    ("text", "issues", "tokens"),
    [
        (
            "{n, plural, one {# file}} {x}",
            [("I202", 'ICU: {n, plural} has no "other" branch, which ICU requires', 0)],
            ["n", "x"],
        ),
        (
            "{n, plural, =0 {none}}",
            [("I202", 'ICU: {n, plural} has no "other" branch, which ICU requires', 0)],
            ["n"],
        ),
        (
            "{g, select, male {a}}",
            [("I202", 'ICU: {g, select} has no "other" branch, which ICU requires', 0)],
            ["g"],
        ),
        (
            "{n, plural, other {{p, selectordinal, one {#st}}}}",
            [("I202", 'ICU: {p, selectordinal} has no "other" branch, which ICU requires', 19)],
            ["n", "p"],
        ),
        (
            "{n, plural, other {l'{app}}}",
            [
                (
                    "I106",
                    "ICU: the apostrophe before {app} quotes it out of the message"
                    + APOSTROPHE_FIX,
                    20,
                ),
                (
                    "I103",
                    "ICU: unclosed quote at column 21 swallows the rest of the message; "
                    "write '' for a literal apostrophe",
                    20,
                ),
            ],
            ["n"],
        ),
    ],
)
def test_issues_that_do_not_stop_the_reading(
    text: str, issues: list[tuple[str, str, int]], tokens: list[str]
) -> None:
    parsed = parse(text)
    assert parsed.issues == tuple(SyntaxIssue(*issue) for issue in issues)
    assert [placeholder.token for placeholder in parsed.placeholders] == tokens


@pytest.mark.parametrize(
    ("text", "blocks"),
    [
        ("Hello {name}", []),
        ("{n, plural, one {a} other {b}}", [("n", "plural", ("one", "other"), 0)]),
        ("{n, plural, =0 {a} =1 {b} other {c}}", [("n", "plural", ("other",), 0, (0, 1))]),
        (
            "{n, plural, offset:1 =0 {a} =1 {b} =-2 {c} other {d}}",
            [("n", "plural", ("other",), 0, (0, 1, -2), 1)],
        ),
        (
            "{n, plural, offset:12345678901234567890 =12345678901234567890 {a} =3 {b} other {c}}",
            [("n", "plural", ("other",), 0, (3,), None)],
        ),
        ("{n, plural, one {a}}", [("n", "plural", ("one",), 0)]),
        (
            "{n, selectordinal, few {a} other {b}} {g, select, f {x} other {y}}",
            [("n", "selectordinal", ("few", "other"), 0), ("g", "select", ("f", "other"), 38)],
        ),
        (
            "{n, plural, one {{g, select, male {a} other {b}} x} =0 {z} other {y}}",
            [("n", "plural", ("one", "other"), 0, (0,)), ("g", "select", ("male", "other"), 17)],
        ),
        ("{n, plural, one {a} one {b} other {c}}", []),
    ],
)
def test_plural_blocks(text: str, blocks: list[tuple[Any, ...]]) -> None:
    assert plural_blocks(text) == [PluralBlock(*block) for block in blocks]
