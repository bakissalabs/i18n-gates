from __future__ import annotations

import time

import pytest

from i18n_gates.placeholders import Placeholder, SyntaxIssue
from i18n_gates.placeholders.python_brace import parse

UNCLOSED = "unclosed '{' in a format string: write '{{' for a literal brace"
SINGLE = "single '}' in a format string: write '}}' for a literal brace"


def tokens(text: str) -> list[str]:
    parsed = parse(text)
    assert parsed.issues == ()
    return [placeholder.token for placeholder in parsed.placeholders]


def messages(text: str) -> list[str]:
    return [issue.message for issue in parse(text).issues]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hello", []),
        ("", []),
        ("{name}", ["{name}"]),
        ("Hello {name}, you have {count} messages", ["{name}", "{count}"]),
        ("{0} and {1}", ["{0}", "{1}"]),
        ("{1} before {0}", ["{1}", "{0}"]),
        ("{00} {01}", ["{0}", "{1}"]),
        # Automatic numbering counts the empty fields in order.
        ("{} and {}", ["{0}", "{1}"]),
        ("{} {name} {}", ["{0}", "{name}", "{1}"]),
        ("{0} {name} {0}", ["{0}", "{name}", "{0}"]),
        # The argument is the first part of the field name.
        ("{user.name}", ["{user}"]),
        ("{items[0]}", ["{items}"]),
        ("{data[key].attr[0]}", ["{data}"]),
        ("{0.real} {1[x]}", ["{0}", "{1}"]),
        ("{.real} {[0]}", ["{0}", "{1}"]),
        ("{a[}]}", ["{a}"]),
        ("{a[:!{]}", ["{a}"]),
        ("{1.5}", ["{1}"]),
        # Conversion and format spec change the rendering, not the argument.
        ("{name!r} {name!s} {name!a}", ["{name}", "{name}", "{name}"]),
        ("{price:>10.2f} {count:,} {flag:}", ["{price}", "{count}", "{flag}"]),
        ("{name!r:>10}", ["{name}"]),
        ("{!r}", ["{0}"]),
        ("{:%Y-%m-%d}", ["{0}"]),
        # A field nested in a format spec is an argument of its own, numbered after its field.
        ("{price:{width}.2f}", ["{price}", "{width}"]),
        ("{:{}} {}", ["{0}", "{1}", "{2}"]),
        ("{0:{1}.{2}}", ["{0}", "{1}", "{2}"]),
        ("{value:{fill}{align}{width}}", ["{value}", "{fill}", "{align}", "{width}"]),
        ("{a!r:>{w}}", ["{a}", "{w}"]),
        ("{a:{{}}}", ["{a}"]),
        # Any name that is not a decimal index is a keyword, spaces and signs included.
        ("{ } {-1} {0x} {a b} {é}", ["{ }", "{-1}", "{0x}", "{a b}", "{é}"]),
        # Python reads any Unicode decimal digit as an index.
        ("{٣} {3}", ["{3}", "{3}"]),
        ("{²}", ["{²}"]),
        ("{" + "0" * 1000 + "7}", ["{7}"]),
        ("{9223372036854775807}", ["{9223372036854775807}"]),
        # Doubled braces are literal.
        ("{{name}}", []),
        ("{{}} {{{name}}}", ["{name}"]),
        ("}}{{", []),
    ],
)
def test_tokens(text: str, expected: list[str]) -> None:
    assert tokens(text) == expected


@pytest.mark.parametrize(
    ("source", "translation"),
    [
        ("{} has {} items", "{1} items for {0}"),
        ("{name}", "{name!r:>20}"),
        ("{user.name}", "{user[name]}"),
        ("{0}", "{00}"),
        ("{price:{width}}", "{width}{price}"),
    ],
)
def test_spellings_of_the_same_arguments_share_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens == parse(translation).tokens


@pytest.mark.parametrize(
    ("source", "translation"),
    [("{name}", "{Name}"), ("{}", "{1}"), ("{0}", "{zero}"), ("{a.b}", "{b}")],
)
def test_different_arguments_have_different_tokens(source: str, translation: str) -> None:
    assert parse(source).tokens != parse(translation).tokens


def test_placeholders_keep_their_text_and_offset() -> None:
    assert parse("😀 é {name!r:>{width}} {{x}} {}").placeholders == (
        Placeholder("{name}", "{name!r:>{width}}", 4),
        Placeholder("{width}", "{width}", 13),
        Placeholder("{0}", "{}", 28),
    )


@pytest.mark.parametrize(
    ("text", "message", "offset"),
    [
        ("}", SINGLE, 0),
        ("50} off", SINGLE, 2),
        ("{a:}}", SINGLE, 4),
        ("{a:{b}}}", SINGLE, 7),
        ("{", UNCLOSED, 0),
        ("é {", UNCLOSED, 2),
        ("{name", UNCLOSED, 0),
        ("{a[0}", UNCLOSED, 0),
        ("{a:{b}", UNCLOSED, 0),
        ("{a:", UNCLOSED, 0),
        ("{a!", UNCLOSED, 0),
        ("{a!r", UNCLOSED, 0),
        ("{a!}", UNCLOSED, 0),
        (
            "{a{b}",
            "unexpected '{' in the name of a format field (found '{a{'): write '{{' for a literal"
            " brace",
            0,
        ),
        ("{a!x}", "'{a!x}' has an unknown conversion '!x': Python knows !r, !s and !a", 0),
        ("é {!R:>5}", "'{!R:>5}' has an unknown conversion '!R': Python knows !r, !s and !a", 2),
        ("{a!rx}", "'{a!rx}' follows '!r' with 'x' where Python expects ':' or '}'", 0),
        ("{!}x}", "'{!}x}' follows '!}' with 'x' where Python expects ':' or '}'", 0),
        ("{a[0]x}", "'{a[0]x}' follows ']' with a character other than '.' or '['", 0),
        ("{a.}", "'{a.}' has an empty attribute or index", 0),
        ("{a..b}", "'{a..b}' has an empty attribute or index", 0),
        ("{a[]}", "'{a[]}' has an empty attribute or index", 0),
        ("{a.[0]}", "'{a.[0]}' has an empty attribute or index", 0),
        (
            "{} {0}",
            "'{0}' is numbered by hand after a field numbered automatically: Python refuses to"
            " mix both",
            3,
        ),
        (
            "{0} {}",
            "'{}' is numbered automatically after a field numbered by hand: Python refuses to"
            " mix both",
            4,
        ),
        (
            "{:{0}}",
            "'{0}' is numbered by hand after a field numbered automatically: Python refuses to"
            " mix both",
            2,
        ),
        ("{:{:{}}}", "'{:{}}' nests format specs more than one level deep", 2),
        (
            "{9223372036854775808}",
            "'{9223372036854775808}' has an index larger than Python reads",
            0,
        ),
        ("{" + "9" * 30 + "}", "'{" + "9" * 30 + "}' has an index larger than Python reads", 0),
    ],
)
def test_what_str_format_refuses_is_an_issue(text: str, message: str, offset: int) -> None:
    assert parse(text).issues == (SyntaxIssue("I105", message, offset),)


def test_a_named_field_does_not_take_part_in_the_numbering() -> None:
    assert tokens("{} {name} {}") == ["{0}", "{name}", "{1}"]
    assert tokens("{1} {name} {0}") == ["{1}", "{name}", "{0}"]


def test_a_field_with_an_issue_still_names_its_argument() -> None:
    parsed = parse("{name!x} {0} {}")
    assert [p.token for p in parsed.placeholders] == ["{name}", "{0}", "{0}"]
    assert [issue.offset for issue in parsed.issues] == [0, 13]
    assert parse("{" + "9" * 30 + "}").placeholders == ()


def test_reading_goes_on_after_an_issue() -> None:
    parsed = parse("} {a} {b!q} {c{d} {e")
    assert [p.token for p in parsed.placeholders] == ["{a}", "{b}", "{d}"]
    assert [issue.offset for issue in parsed.issues] == [0, 6, 12, 18]


def test_the_nested_fields_of_a_too_deep_spec_are_not_read() -> None:
    parsed = parse("{a:{b:{c}}}")
    assert [p.token for p in parsed.placeholders] == ["{a}", "{b}"]
    assert len(parsed.issues) == 1


@pytest.mark.parametrize(
    "text",
    [
        "{" * 100_000,
        "}" * 100_001,
        "{a" * 50_000,
        "{a[" * 50_000,
        "{:" * 50_000,
        "{a!" * 50_000,
        "{:{}}" * 20_000,
        "{" + "0" * 100_000 + "}",
        "{" + "1" * 100_000 + "}",
        "{a" + ".b" * 50_000 + "}",
        "{a:" + "{" * 50_000 + "}" * 49_999,
        "{}" * 50_000,
    ],
)
def test_parsing_stays_linear(text: str) -> None:
    start = time.perf_counter()
    parse(text)
    # Tens of thousands of characters: a linear parse takes a fraction of a second, but up to
    # several times more under branch coverage on a shared Windows runner; a quadratic one would
    # take minutes. The bound absorbs the runner, not the algorithm.
    assert time.perf_counter() - start < 5.0
