from __future__ import annotations

import time

import pytest

from i18n_gates.placeholders import Placeholder, SyntaxIssue
from i18n_gates.placeholders.c_printf import parse

BARE = "bare % in a formatted string: write %% for a literal percent sign"
MIXED = ": C printf cannot mix both"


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
        ("%s: %d", ["%1$s", "%2$d"]),
        ("%2$s %1$d", ["%2$s", "%1$d"]),
        ("%1$s %1$s", ["%1$s", "%1$s"]),
        ("%01$s", ["%1$s"]),
        # gettext compares types: signed, unsigned and floating conversions read one type each.
        ("%d %i", ["%1$d", "%2$d"]),
        ("%u %o %x %X %b", [f"%{i}$u" for i in range(1, 6)]),
        ("%e %E %f %F %g %G %a %A", [f"%{i}$f" for i in range(1, 9)]),
        ("%c %s %p %n", ["%1$c", "%2$s", "%3$p", "%4$n"]),
        # The size is part of the type; `q` and `L` spell `ll`, and `Z` spells `z`.
        (
            "%hhd %hd %ld %lld %qd %Ld %jd %zd %Zd %td",
            [
                "%1$hhd",
                "%2$hd",
                "%3$ld",
                "%4$lld",
                "%5$lld",
                "%6$lld",
                "%7$jd",
                "%8$zd",
                "%9$zd",
                "%10$td",
            ],
        ),
        ("%lu %llx %zu %hhn %ln", ["%1$lu", "%2$llu", "%3$zu", "%4$hhn", "%5$ln"]),
        ("%Lf %llf %qg", ["%1$Lf", "%2$Lf", "%3$Lf"]),
        ("%w8d %w16u %w32x %w64d", ["%1$w8d", "%2$w16u", "%3$w32u", "%4$w64d"]),
        ("%wf8d %wf16u %wf32d %wf64u", ["%1$wf8d", "%2$wf16u", "%3$wf32d", "%4$wf64u"]),
        # Wide characters and strings, however they are spelled.
        ("%lc %C %ls %S %lC %hS", ["%1$lc", "%2$lc", "%3$ls", "%4$ls", "%5$lc", "%6$ls"]),
        ("%lp %hp", ["%1$p", "%2$p"]),
        # The <inttypes.h> macros xgettext writes into a catalog.
        (
            "%<PRId64> %<PRIi32> %<PRIu16> %<PRIx8> %<PRIXPTR> %<PRIdPTR>",
            [
                "%1$<PRId64>",
                "%2$<PRId32>",
                "%3$<PRIu16>",
                "%4$<PRIu8>",
                "%5$<PRIuPTR>",
                "%6$<PRIdPTR>",
            ],
        ),
        (
            "%<PRIdMAX> %<PRIuLEAST8> %<PRIoFAST64> %<PRIiLEAST32>",
            ["%1$jd", "%2$w8u", "%3$wf64u", "%4$w32d"],
        ),
        ("%2$<PRIu64> %1$s", ["%2$<PRIu64>", "%1$s"]),
        # A star reads an `int` of its own, before the value.
        ("%*d", ["%1$d", "%2$d"]),
        ("%.*s %d", ["%1$d", "%2$s", "%3$d"]),
        ("%*.*f", ["%1$d", "%2$d", "%3$f"]),
        ("%2$*1$d", ["%1$d", "%2$d"]),
        ("%3$*1$.*2$f", ["%1$d", "%2$d", "%3$f"]),
        ("%1$*1$d", ["%1$d", "%1$d"]),
        # Flags, width and precision change the rendering, not the argument.
        (
            "%-10s %+d % d %#x %05d %'d %Id %.3f %.f %10.4Lf",
            ["%1$s", "%2$d", "%3$d", "%4$u", "%5$d", "%6$d", "%7$d", "%8$f", "%9$f", "%10$Lf"],
        ),
        # %% and glibc's %m read no argument, whatever stands between their signs.
        ("%d%% %m %s", ["%1$d", "%2$s"]),
        ("%5%, %-%, %l%, %1$% and %m", []),
        ("%*%", ["%1$d"]),
        # A space is a flag: gettext reads "50% off" as an unsigned argument; the gate makes it
        # text when no real directive stands beside it.
        ("50% off", ["%1$u"]),
        ("100% sure", ["%1$s"]),
        ("5% more", []),
    ],
)
def test_tokens(text: str, expected: list[str]) -> None:
    assert tokens(text) == expected


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        ("%s has %d files", "%2$d files for %1$s"),
        ("%d", "%1$i"),
        ("%x", "%1$#08X"),
        ("%.2f", "%1$e"),
        ("%lld", "%1$qd"),
        ("%Lf", "%1$llg"),
        ("%S", "%1$ls"),
        ("%zu", "%1$Zx"),
        ("%<PRIdMAX>", "%1$jd"),
        ("%<PRIuLEAST16>", "%1$w16o"),
        ("%*d", "%2$*1$d"),
        ("%*d", "%d %d"),
    ],
)
def test_spellings_of_the_same_arguments_share_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens == parse(translation).tokens


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        ("%d", "%u"),
        ("%d", "%ld"),
        ("%ld", "%lld"),
        ("%f", "%Lf"),
        ("%s", "%ls"),
        ("%c", "%lc"),
        ("%s %d", "%d %s"),
        ("%<PRId64>", "%lld"),
        ("%<PRId64>", "%w64d"),
        ("%s", "%2$s"),
    ],
)
def test_different_arguments_have_different_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens != parse(translation).tokens


def test_placeholders_keep_their_text_and_offset() -> None:
    assert parse("😀 é %-5s %*d %%").placeholders == (
        Placeholder("%1$s", "%-5s", 4),
        Placeholder("%2$d", "%*d", 9),
        Placeholder("%3$d", "%*d", 9),
    )


@pytest.mark.parametrize(
    ("text", "detail", "offset"),
    [
        ("100%", "the value ends with '%'", 3),
        ("Save 50%. Now", "found '%. '", 7),
        ("%-", "the value ends with '%-'", 0),
        ("%1$", "the value ends with '%1$'", 0),
        ("%5.2", "the value ends with '%5.2'", 0),
        ("%l", "the value ends with '%l'", 0),
        ("%y items", "found '%y'", 0),
        ("%k", "the value ends with '%k'", 0),
        ("%@ ", "found '%@'", 0),
        ("%D ", "found '%D'", 0),
        ("%U ", "found '%U'", 0),
        ("%ly ", "found '%ly'", 0),
        ("%w5d", "found '%w'", 0),
        ("%*5d", "found '%*5'", 0),
        ("% à", "the value ends with '% à'", 0),
        ("%\nnext", "found '%'", 0),
        ("é 100%!", "the value ends with '%!'", 5),
        ("%<PRId64", "the value ends with '%<PRId64'", 0),
        ("%<PRIq64> files", "found '%<PRIq64>'", 0),
        ("%<PRId24>", "the value ends with '%<PRId24>'", 0),
        ("%<foo>", "the value ends with '%<foo>'", 0),
    ],
)
def test_a_percent_that_starts_no_directive_is_an_issue(
    text: str, detail: str, offset: int
) -> None:
    assert parse(text).issues == (SyntaxIssue("I105", f"{BARE} ({detail})", offset),)


@pytest.mark.parametrize(
    ("text", "message", "offset"),
    [
        ("%hs", "'%hs' gives the size 'h' to %s, which takes no such size", 0),
        ("%llc", "'%llc' gives the size 'll' to %c, which takes no such size", 0),
        ("é %lf", "'%lf' gives the size 'l' to %f, which takes no such size", 2),
        ("%hf", "'%hf' gives the size 'h' to %f, which takes no such size", 0),
        ("%zg", "'%zg' gives the size 'z' to %g, which takes no such size", 0),
        ("%0$s", "'%0$s' names argument 0: arguments are numbered from 1", 0),
        ("%*0$d", "'%*0$d' names argument 0: arguments are numbered from 1", 0),
        ("%.*00$d", "'%.*00$d' names argument 0: arguments are numbered from 1", 0),
        (
            "%1$s %s",
            "'%s' takes the next argument after a directive numbering its own" + MIXED,
            5,
        ),
        ("%s %2$s", "'%2$s' numbers its argument after a directive that does not" + MIXED, 3),
        ("%*1$d", "'%*1$d' takes the next argument after a directive numbering its own" + MIXED, 0),
        ("%1$*d", "'%1$*d' numbers its argument after a directive that does not" + MIXED, 0),
        ("%1$d %1$s", "'%1$s' reads argument 1 with another type than '%1$d'", 5),
        ("%1$*1$s", "'%1$*1$s' reads argument 1 with another type than '%1$*1$s'", 0),
        ("%1$d %1$ld", "'%1$ld' reads argument 1 with another type than '%1$d'", 5),
        (
            "%2$s",
            "'%2$s' reads argument 2, but no directive reads argument 1: numbered arguments"
            " must all be read up to the highest",
            0,
        ),
        (
            "%1$s %3$d %1$s",
            "'%3$d' reads argument 3, but no directive reads argument 2: numbered arguments"
            " must all be read up to the highest",
            5,
        ),
        (
            "%1$s %99999999999999999999999$d",
            "'%99999999999999999999999$d' reads argument 99999999999999999999999, but no"
            " directive reads argument 2: numbered arguments must all be read up to the highest",
            5,
        ),
    ],
)
def test_what_gettext_refuses_is_an_issue(text: str, message: str, offset: int) -> None:
    assert parse(text).issues == (SyntaxIssue("I105", message, offset),)


def test_an_argument_with_two_types_is_reported_once() -> None:
    parsed = parse("%1$d %1$s %1$ld")
    assert [issue.offset for issue in parsed.issues] == [5]


def test_mixed_numbering_is_reported_once_and_hides_the_numbered_checks() -> None:
    parsed = parse("%s %3$d %s %1$s")
    assert [issue.offset for issue in parsed.issues] == [3]
    assert [p.token for p in parsed.placeholders] == ["%1$s", "%3$d", "%2$s", "%1$s"]


def test_issues_come_in_order_and_placeholders_are_all_read() -> None:
    parsed = parse("%2$s 100%! %hs %1$d %")
    assert [p.token for p in parsed.placeholders] == ["%2$s", "%1$d"]
    assert [issue.offset for issue in parsed.issues] == [8, 11, 20]


@pytest.mark.parametrize(
    "text",
    [
        "%" + "0" * 100_000 + "!",
        "%" + "1" * 100_000 + "x",
        "%" + "1" * 100_000 + "$d",
        "%*" + "1" * 100_000 + "!",
        "%" + " " * 100_000,
        "%" + "'" * 100_000 + "q",
        "%<PRI" + "d" * 100_000,
        "%." * 50_000,
        "%%" * 50_000 + "%",
        "%s" * 50_000,
        "".join(f"%{i}$s" for i in range(20_000, 0, -1)),
    ],
)
def test_parsing_stays_linear(text: str) -> None:
    start = time.perf_counter()
    parse(text)
    # Tens of thousands of characters: a linear parse takes a fraction of a second, but up to
    # several times more under branch coverage on a shared Windows runner; a quadratic one would
    # take minutes. The bound absorbs the runner, not the algorithm.
    assert time.perf_counter() - start < 5.0
