from __future__ import annotations

import time

import pytest

from i18n_gates.placeholders import Placeholder, SyntaxIssue
from i18n_gates.placeholders.python_percent import parse

BARE = "bare % in a formatted string: write %% for a literal percent sign"
BOTH = ": Python formats a value with a mapping or with a tuple, never both"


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
        ("%s has %d items", ["%1$s", "%2$d"]),
        ("%(name)s has %(count)d items", ["%(name)s", "%(count)d"]),
        ("%(name)s and %(name)s", ["%(name)s", "%(name)s"]),
        # Django's own catalogs: keys hold any character, balanced parentheses included.
        (
            "%(model_name)s with this %(field_labels)s already exists.",
            ["%(model_name)s", "%(field_labels)s"],
        ),
        ("%()s %( )s %(a-b.c)s %(é)s", ["%()s", "%( )s", "%(a-b.c)s", "%(é)s"]),
        ("%(total (net))s", ["%(total (net))s"]),
        ("%(a(b)c(d))d", ["%(a(b)c(d))d"]),
        ("%(%d)s", ["%(%d)s"]),
        # gettext types `s r a` alike, the integers alike and the floats alike.
        ("%s %r %a", ["%1$s", "%2$s", "%3$s"]),
        ("%d %i %u %o %x %X", [f"%{i}$d" for i in range(1, 7)]),
        ("%e %E %f %F %g %G", [f"%{i}$f" for i in range(1, 7)]),
        ("%c", ["%1$c"]),
        ("%(n)r %(n)X %(n)E %(n)c", ["%(n)s", "%(n)d", "%(n)f", "%(n)c"]),
        # Flags, width, precision and a length change the rendering, not the argument.
        (
            "%-10s %+d % d %#x %05.2f %.3s %.f",
            ["%1$s", "%2$d", "%3$d", "%4$d", "%5$f", "%6$s", "%7$f"],
        ),
        ("%(price)08.2f", ["%(price)f"]),
        ("%hd %ld %Lf %ls", ["%1$d", "%2$d", "%3$f", "%4$s"]),
        # A star reads an `int` of its own from the tuple, before the value.
        ("%*d", ["%1$d", "%2$d"]),
        ("%.*s %d", ["%1$d", "%2$s", "%3$d"]),
        ("%*.*f", ["%1$d", "%2$d", "%3$f"]),
        # An unnamed %.0s fills its position and prints nothing.
        ("%.0s%d", ["%2$d"]),
        ("%.00r %s", ["%2$s"]),
        ("%.1s %.s", ["%1$s", "%2$s"]),
        ("%(n).0s", ["%(n)s"]),
        # %% is a literal percent sign.
        ("100%% %s", ["%1$s"]),
        ("%%(name)s %%%%", []),
        ("%(a)s %%", ["%(a)s"]),
        # A space is a flag: Python reads "50% off" as an octal argument; the gate makes it text
        # when no real specifier stands beside it.
        ("50% off", ["%1$d"]),
        ("100% sure", ["%1$s"]),
    ],
)
def test_tokens(text: str, expected: list[str]) -> None:
    assert tokens(text) == expected


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        ("%(name)s has %(count)d", "%(count)d for %(name)s"),
        ("%(name)s", "%(name)-20r"),
        ("%d", "%i"),
        ("%x", "%#08X"),
        ("%.2f", "%e"),
        ("%(n)d", "%(n)ld"),
        ("%*d", "%d %d"),
    ],
)
def test_spellings_of_the_same_arguments_share_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens == parse(translation).tokens


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        ("%(count)d", "%(count)s"),
        ("%(name)s", "%(Name)s"),
        ("%s %d", "%d %s"),
        ("%d", "%f"),
        ("%s", "%c"),
        ("%s", "%(s)s"),
        ("%d", "%.0s"),
    ],
)
def test_different_arguments_have_different_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens != parse(translation).tokens


def test_placeholders_keep_their_text_and_offset() -> None:
    assert parse("😀 é %(name)-5s %%, %(n (x))d").placeholders == (
        Placeholder("%(name)s", "%(name)-5s", 4),
        Placeholder("%(n (x))d", "%(n (x))d", 19),
    )
    assert parse("é %*d").placeholders == (
        Placeholder("%1$d", "%*d", 2),
        Placeholder("%2$d", "%*d", 2),
    )


@pytest.mark.parametrize(
    ("text", "detail", "offset"),
    [
        ("100%", "the value ends with '%'", 3),
        ("é 100%", "the value ends with '%'", 5),
        ("Save 50%. Now", "found '%. '", 7),
        ("%-", "the value ends with '%-'", 0),
        ("%5", "the value ends with '%5'", 0),
        ("%.5", "the value ends with '%.5'", 0),
        ("%l", "the value ends with '%l'", 0),
        ("%(name)", "the value ends with '%(name)'", 0),
        ("%(name)5", "the value ends with '%(name)5'", 0),
        ("%y items", "found '%y'", 0),
        ("%(name)y items", "found '%(name)y'", 0),
        ("%p ", "found '%p'", 0),
        ("%n ", "found '%n'", 0),
        ("%1$s", "found '%1$'", 0),
        # Python reads one length letter, then refuses the second as a conversion.
        ("%lld", "found '%ll'", 0),
        # Only a bare %% is a literal percent sign.
        ("%5% ", "found '%5%'", 0),
        ("%-% ", "found '%-%'", 0),
        ("%(a)% ", "found '%(a)%'", 0),
        ("% à", "the value ends with '% à'", 0),
        ("%\nnext", "found '%'", 0),
    ],
)
def test_a_percent_that_starts_no_specifier_is_an_issue(
    text: str, detail: str, offset: int
) -> None:
    assert parse(text).issues == (SyntaxIssue("I105", f"{BARE} ({detail})", offset),)


@pytest.mark.parametrize(
    ("text", "message", "offset"),
    [
        ("%(a)s %s", "'%s' has no mapping key after a specifier with one" + BOTH, 6),
        ("%d %(a)s", "'%(a)s' has a mapping key after a specifier without one" + BOTH, 3),
        ("%*d %(a)s", "'%(a)s' has a mapping key after a specifier without one" + BOTH, 4),
        ("%(a)s gets 50% off", "'% o' has no mapping key after a specifier with one" + BOTH, 13),
        ("%(a)*d", "'%(a)*d' reads a width or precision from '*' after a mapping key" + BOTH, 0),
        ("%(a).*f", "'%(a).*f' reads a width or precision from '*' after a mapping key" + BOTH, 0),
        (
            "é %(name",
            "'%(' opens a mapping key that no ')' closes: write %% for a literal percent sign",
            2,
        ),
        (
            "%(a(b)s %d",
            "'%(' opens a mapping key that no ')' closes: write %% for a literal percent sign",
            0,
        ),
    ],
)
def test_what_python_raises_on_is_an_issue(text: str, message: str, offset: int) -> None:
    assert parse(text).issues == (SyntaxIssue("I105", message, offset),)


def test_mixing_is_reported_once() -> None:
    parsed = parse("%(a)s %s %(b)s %d")
    assert [issue.offset for issue in parsed.issues] == [6]
    assert [p.token for p in parsed.placeholders] == ["%(a)s", "%1$s", "%(b)s", "%2$d"]


def test_reading_goes_on_after_an_issue() -> None:
    parsed = parse("%s: 100%! %y %(k)q %(n)d%")
    assert [p.token for p in parsed.placeholders] == ["%1$s", "%(n)d"]
    assert [issue.offset for issue in parsed.issues] == [7, 10, 13, 19, 24]


def test_the_character_that_breaks_a_specifier_is_consumed_with_it() -> None:
    # Python reads `%-%` as a specifier with the conversion '%', which it refuses.
    parsed = parse("%-%s")
    assert parsed.placeholders == ()
    assert len(parsed.issues) == 1


def test_an_unclosed_key_ends_the_reading() -> None:
    parsed = parse("%s %(a %d")
    assert [p.token for p in parsed.placeholders] == ["%1$s"]
    assert [issue.offset for issue in parsed.issues] == [3]


@pytest.mark.parametrize(
    "text",
    [
        "%" + "0" * 100_000 + "!",
        "%" + "1" * 100_000 + "x",
        "%" + " " * 100_000,
        "%(" * 50_000,
        "%(" + "(" * 100_000,
        "%(a)" * 50_000,
        "%(" + "()" * 50_000 + ")s",
        "%." * 50_000,
        "%%" * 50_000 + "%",
        "%s" * 50_000,
        "%(k)s" * 20_000,
    ],
)
def test_parsing_stays_linear(text: str) -> None:
    start = time.perf_counter()
    parse(text)
    # Tens of thousands of characters: a linear parse takes a fraction of a second, but up to
    # several times more under branch coverage on a shared Windows runner; a quadratic one would
    # take minutes. The bound absorbs the runner, not the algorithm.
    assert time.perf_counter() - start < 5.0
