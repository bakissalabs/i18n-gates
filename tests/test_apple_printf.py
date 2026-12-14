from __future__ import annotations

import time

import pytest

from i18n_gates.placeholders import Placeholder
from i18n_gates.placeholders.apple_printf import parse


def tokens(text: str) -> list[str]:
    parsed = parse(text)
    assert parsed.issues == ()
    return [placeholder.token for placeholder in parsed.placeholders]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hello", []),
        ("", []),
        ("%@", ["%1$@"]),
        ("%@ has %d items", ["%1$@", "%2$d"]),
        ("%2$ld items for %1$@", ["%2$ld", "%1$@"]),
        ("%01$@", ["%1$@"]),
        ("%0$@", ["%0$@"]),
        ("%u %o %p %c %C %s %S", [f"%{i}${c}" for i, c in enumerate("uopcCsS", 1)]),
        # Synonyms read the same argument and share their spelling.
        ("%i %D %U %O", ["%1$d", "%2$d", "%3$u", "%4$o"]),
        ("%X %F %E %G %A", ["%1$x", "%2$f", "%3$e", "%4$g", "%5$a"]),
        ("%x %f %e %g %a", ["%1$x", "%2$f", "%3$e", "%4$g", "%5$a"]),
        # Lengths are kept: they change the size of the argument.
        (
            "%hhd %hd %ld %lld %Lf %zu %td %jd",
            ["%1$hhd", "%2$hd", "%3$ld", "%4$lld", "%5$Lf", "%6$zu", "%7$td", "%8$jd"],
        ),
        ("%qd %lu", ["%1$lld", "%2$lu"]),
        # Flags, width and precision change the rendering, not the argument.
        (
            "%-10@ %'d %+.2f %#x %05ld % d %.f",
            [f"%{i}${c}" for i, c in enumerate(["@", "d", "f", "x", "ld", "d", "f"], 1)],
        ),
        # A `*` reads its own argument, before the value.
        ("%*d %@", ["%2$d", "%3$@"]),
        ("%.*f %@", ["%2$f", "%3$@"]),
        ("%*.*f", ["%3$f"]),
        ("%3$*1$.*2$f", ["%3$f"]),
        ("%*2$d %@", ["%1$d", "%2$@"]),
        # %% is a literal percent sign, and a % that starts no specifier is printed as it is.
        ("%%d 100%% %@", ["%1$@"]),
        ("100% sure: %@", ["%1$s", "%2$@"]),
        ("100%. %@ 50%", ["%1$@"]),
        ("%k %y %- %@ %", ["%1$@"]),
        ("%.3$*d", []),
        # A stringsdict substitution keeps its name and takes an argument.
        ("%#@files@ in %@", ["%#@files@", "%2$@"]),
        ("%1$#@files@ in %2$@", ["%#@files@", "%2$@"]),
        ("%2$#@files@ %#@folders@ %@", ["%#@files@", "%#@folders@", "%2$@"]),
        ("%#@@", ["%1$@"]),
        ("%#@a b@", ["%1$@"]),
    ],
)
def test_tokens(text: str, expected: list[str]) -> None:
    assert tokens(text) == expected


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        ("%@ has %ld items", "%2$ld items for %1$@"),
        ("%d", "%1$i"),
        ("%.2f", "%1$5.1F"),
        ("%qd", "%lld"),
        ("%#@files@ in %@", "%2$@: %1$#@files@"),
    ],
)
def test_spellings_of_the_same_arguments_share_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens == parse(translation).tokens


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        ("%d", "%ld"),
        ("%ld", "%lld"),
        ("%@ %d", "%d %@"),
        ("%s", "%@"),
        ("%c", "%C"),
        ("%#@files@", "%#@folders@"),
        ("%#@files@ in %@", "%@: %#@files@"),
    ],
)
def test_different_arguments_have_different_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens != parse(translation).tokens


def test_placeholders_keep_their_text_and_offset() -> None:
    assert parse("😀 %#@files@ %-5ld").placeholders == (
        Placeholder("%#@files@", "%#@files@", 2),
        Placeholder("%2$ld", "%-5ld", 12),
    )


@pytest.mark.parametrize(
    "text",
    [
        "%" + "0" * 100_000 + "!",
        "%" + "1" * 100_000 + "x",
        "%." + "1" * 100_000 + "!",
        "%#@" + "a" * 100_000,
        "%" + "'" * 100_000,
        "%%" * 50_000 + "%",
        "%@" * 50_000,
    ],
)
def test_parsing_stays_linear(text: str) -> None:
    start = time.perf_counter()
    parse(text)
    # Tens of thousands of characters: a linear parse takes a fraction of a second, but up to
    # several times more under branch coverage on a shared Windows runner; a quadratic one would
    # take minutes. The bound absorbs the runner, not the algorithm.
    assert time.perf_counter() - start < 5.0
