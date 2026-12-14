from __future__ import annotations

import time

import pytest

from i18n_gates.placeholders import Placeholder, SyntaxIssue
from i18n_gates.placeholders.printf import parse

BARE = "bare % in a formatted string: write %% for a literal percent sign"


def tokens(text: str) -> list[str]:
    parsed = parse(text)
    assert parsed.issues == ()
    return [placeholder.token for placeholder in parsed.placeholders]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hello", []),
        ("", []),
        ("%s", ["%1$s"]),
        ("%S", ["%1$s"]),
        ("%s and %d", ["%1$s", "%2$d"]),
        ("%2$d of %1$s", ["%2$d", "%1$s"]),
        ("%1$s, %1$s", ["%1$s", "%1$s"]),
        ("%01$s", ["%1$s"]),
        ("%b %B %h %H %c %C %o %x %X", [f"%{i}${c}" for i, c in enumerate("bbhhccoxx", 1)]),
        ("%e %E %f %g %G %a %A", [f"%{i}${c}" for i, c in enumerate("eefggaa", 1)]),
        ("%tY-%<tm-%<td", ["%1$tY", "%1$tm", "%1$td"]),
        ("%1$TH:%1$tM", ["%1$tH", "%1$tM"]),
        ("%ts %tc", ["%1$ts", "%2$tc"]),
        # `<` reuses the argument of the previous specifier, explicit or ordinary.
        ("%s %<S", ["%1$s", "%1$s"]),
        ("%3$s %<d", ["%3$s", "%3$d"]),
        ("%2$s %1$<d", ["%2$s", "%2$d"]),
        # Only ordinary specifiers advance the ordinary count.
        ("%s %3$d %s %<x", ["%1$s", "%3$d", "%2$s", "%2$x"]),
        # %% and %n are text: they take no argument and move no count.
        ("%d%% %n%s", ["%1$d", "%2$s"]),
        ("%-5% %s", ["%1$s"]),
        ("%%<s", []),
        ("%1$% %5% %1$n", []),
        # A space is a flag: Formatter reads `% o` as an octal argument.
        ("50% off", ["%1$o"]),
        ("%(,.2f", ["%1$f"]),
        ("%#x %+d %08.3f", ["%1$x", "%2$d", "%3$f"]),
    ],
)
def test_tokens(text: str, expected: list[str]) -> None:
    assert tokens(text) == expected


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        ("%s has %d items", "%2$d items for %1$s"),
        ("%s", "%1$S"),
        ("%.2f", "%1$5.1f"),
        ("%tY", "%1$TY"),
    ],
)
def test_spellings_of_the_same_arguments_share_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens == parse(translation).tokens


@pytest.mark.parametrize(
    ("source", "translation"),
    [("%1$s", "%1$d"), ("%s %d", "%d %s"), ("%tY", "%ty"), ("%s", "%2$s")],
)
def test_different_arguments_have_different_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens != parse(translation).tokens


def test_flags_width_and_precision_are_placeholders() -> None:
    parsed = parse("%.2f %5d %-10s %,d")
    assert parsed.placeholders == (
        Placeholder("%1$f", "%.2f", 0),
        Placeholder("%2$d", "%5d", 5),
        Placeholder("%3$s", "%-10s", 9),
        Placeholder("%4$d", "%,d", 15),
    )
    assert parsed.issues == ()


def test_escaped_percent_is_not_a_placeholder() -> None:
    assert parse("%%d") == parse("100%% sure") == parse("")


def test_offsets_count_code_points() -> None:
    parsed = parse("😀 é %s")
    assert parsed.placeholders == (Placeholder("%1$s", "%s", 4),)


@pytest.mark.parametrize(
    ("text", "detail", "offset"),
    [
        ("100%", "the value ends with '%'", 3),
        ("100%.", "the value ends with '%.'", 3),
        ("Save 50%. Now", "found '%.'", 7),
        ("%-", "the value ends with '%-'", 0),
        ("%1$", "the value ends with '%1$'", 0),
        ("%.f", "found '%.'", 0),
        ("%12", "the value ends with '%12'", 0),
        ("%1$.5", "the value ends with '%1$.5'", 0),
        ("%@", "the value ends with '%@'", 0),
        ("% à", "the value ends with '% à'", 0),
        ("%\nnext", "found '%'", 0),
        ("%q", "found '%q'", 0),
        ("%i items", "found '%i'", 0),
        ("%-5q", "found '%-5q'", 0),
        ("%t", "found '%t'", 0),
        ("%tq", "found '%tq'", 0),
        ("%Tn", "found '%Tn'", 0),
        ("%t%", "found '%t%'", 0),
        # Formatter refuses a flag other than `-`, `-` without a width or a precision on a
        # literal percent sign, and any modifier on %n.
        ("50 % %s", "found '% %'", 3),
        ("%,%", "found '%,%'", 0),
        ("%-%", "found '%-%'", 0),
        ("%<%", "found '%<%'", 0),
        ("%.1%", "found '%.1%'", 0),
        ("%-n", "found '%-n'", 0),
        ("%2n", "found '%2n'", 0),
        ("%.2n", "found '%.2n'", 0),
    ],
)
def test_invalid_percent_is_an_issue(text: str, detail: str, offset: int) -> None:
    assert parse(text).issues == (SyntaxIssue("I105", f"{BARE} ({detail})", offset),)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("%<s", "'%<s' reuses the previous argument, and none precedes it"),
        ("%%%<d", "'%<d' reuses the previous argument, and none precedes it"),
        ("%0$s", "'%0$s' names no argument: indexes run from 1 to 2147483647"),
        ("%000$s", "'%000$s' names no argument"),
        ("%2147483648$s", "'%2147483648$s' names no argument"),
        ("%99999999999$s", "'%99999999999$s' names no argument"),
    ],
)
def test_specifier_without_argument_is_an_issue(text: str, message: str) -> None:
    parsed = parse(text)
    assert parsed.placeholders == ()
    assert len(parsed.issues) == 1
    assert parsed.issues[0].rule == "I105"
    assert parsed.issues[0].message.startswith(message)


def test_largest_index_is_an_argument() -> None:
    assert tokens("%2147483647$s") == ["%2147483647$s"]


def test_issues_and_placeholders_are_all_reported() -> None:
    parsed = parse("%s: 100%! %q %d %")
    assert [p.token for p in parsed.placeholders] == ["%1$s", "%2$d"]
    assert [issue.offset for issue in parsed.issues] == [7, 10, 16]
    assert parse("%<s %s").placeholders == (Placeholder("%1$s", "%s", 4),)


@pytest.mark.parametrize(
    "text",
    [
        "%" + "0" * 100_000 + "!",
        "%" + "1" * 100_000 + "x",
        "%" + " " * 100_000,
        "%." * 50_000,
        "%%" * 50_000 + "%",
        "%s" * 50_000,
    ],
)
def test_parsing_stays_linear(text: str) -> None:
    start = time.perf_counter()
    parse(text)
    # Tens of thousands of characters: a linear parse takes a fraction of a second, but up to
    # several times more under branch coverage on a shared Windows runner; a quadratic one would
    # take minutes. The bound absorbs the runner, not the algorithm.
    assert time.perf_counter() - start < 5.0
