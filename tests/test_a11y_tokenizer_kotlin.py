r"""The Kotlin side of the a11y tokenizer, and the parts both languages share.

Comments, strings and templates, numbers and operators, positions, the masked view, bracket
pairing, every :class:`LexError`, and the suppression comments.
"""

from __future__ import annotations

import pytest

from i18n_gates.files import decode_utf8
from i18n_gates.gates.a11y.tokenizer import (
    MAX_NESTING,
    Kind,
    Lexed,
    LexError,
    Suppression,
    tokenize,
)


def lex(source: str) -> Lexed:
    return tokenize(source, "kotlin")


def texts(source: str) -> list[str]:
    return [token.text for token in lex(source).tokens]


def kinds(source: str) -> list[tuple[Kind, str]]:
    return [(token.kind, token.text) for token in lex(source).tokens]


def strings(source: str) -> list[str]:
    return [token.text for token in lex(source).tokens if token.kind is Kind.STRING]


def error_of(source: str) -> tuple[str, int, int]:
    with pytest.raises(LexError) as caught:
        lex(source)
    return caught.value.message, caught.value.line, caught.value.column


def suppressions(source: str) -> list[Suppression]:
    return list(lex(source).suppressions)


# ------------------------------------------------------------------------------- comments


@pytest.mark.parametrize(
    "source",
    [
        'a // b ( "c\nd',
        "a /* b ( */ d",
        "a /* outer /* inner ( */ still ) comment */ d",
        'a /** KDoc: it\'s "quoted" {@link x} (\n * more\n */ d',
        "a /*/ still a comment */ d",
        "a //\nd",
    ],
)
def test_comments_hold_no_tokens(source: str) -> None:
    assert texts(source) == ["a", "d"]


def test_a_line_comment_may_end_the_source() -> None:
    assert texts("a // b") == ["a"]


# -------------------------------------------------------------------------------- strings


@pytest.mark.parametrize(
    "literal",
    [
        r'"plain"',
        r'"a \"quoted\" word"',
        r'"\$notATemplate"',
        r'"\\"',
        r'"\u0041\t\n"',
        r'"it\'s (unbalanced { in text"',
        '""',
        "'\"'",
        r"'\''",
        "'A'",
        "'$'",
        r"'\u0041'",
        r"'\\'",
        "'('",
    ],
)
def test_a_literal_without_template_is_one_string_token(literal: str) -> None:
    assert kinds(f"f({literal})") == [
        (Kind.NAME, "f"),
        (Kind.SYMBOL, "("),
        (Kind.STRING, literal),
        (Kind.SYMBOL, ")"),
    ]


def test_an_escaped_backslash_does_not_escape_the_template_after_it() -> None:
    assert kinds(r'"\\$x"') == [(Kind.STRING, r'"\\$x"'), (Kind.NAME, "x")]


def test_template_code_follows_its_string_inside_its_span() -> None:
    lexed = lex('"Total: ${price(x)}!"')
    assert [token.text for token in lexed.tokens] == [
        '"Total: ${price(x)}!"',
        "price",
        "(",
        "x",
        ")",
    ]
    string, *inner = lexed.tokens
    assert all(string.start < token.start and token.end < string.end for token in inner)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # A lambda: its braces do not close the template.
        ('"${items.map { it * 2 }}"', ["items", ".", "map", "{", "it", "*", "2", "}"]),
        (
            '"${ if (a) { b } else { c } }"',
            ["if", "(", "a", ")", "{", "b", "}", "else", "{", "c", "}"],
        ),
        # A string inside a template, holding a closing brace and a quote.
        ('"${if (x) "a}" else "\\""}"', ["if", "(", "x", ")", '"a}"', "else", '"\\""']),
        # A template inside a template.
        ('"a${"b${c}d"}e"', ['"b${c}d"', "c"]),
        ('"${map["k"]}"', ["map", "[", '"k"', "]"]),
        ("\"${'}'}\"", ["'}'"]),
    ],
)
def test_template_code_is_read_as_code(source: str, expected: list[str]) -> None:
    assert texts(source) == [source, *expected]


@pytest.mark.parametrize(
    ("literal", "names"),
    [
        ('"$count items"', ["count"]),
        ('"$a.b"', ["a"]),
        ('"$ab$cd"', ["ab", "cd"]),
        ('"$snake_case1!"', ["snake_case1"]),
        ('"$_x"', ["_x"]),
        ('"$été"', ["été"]),
        ('"$1 $ $ $"', []),
        ('"cost: $"', []),
        ('"$a$"', ["a"]),
    ],
)
def test_short_templates_read_their_name(literal: str, names: list[str]) -> None:
    assert kinds(literal) == [(Kind.STRING, literal)] + [(Kind.NAME, name) for name in names]


@pytest.mark.parametrize(
    ("literal", "names"),
    [
        # `$$` opens a template, a lone `$` is text.
        ('$$"a$b$$c${d}$${e}"', ["c", "e"]),
        ('$$"io.example.*$Impl*"', []),
        ('$$"%1$s"', []),
        ('$$"$$$x"', ["x"]),
        ('$$$"$$x$$$y"', ["y"]),
        ('$$"""{"id": "${id}", "n": $${n}}"""', ["n"]),
    ],
)
def test_multi_dollar_strings_take_their_own_template_prefix(
    literal: str, names: list[str]
) -> None:
    assert kinds(f"f({literal})") == [
        (Kind.NAME, "f"),
        (Kind.SYMBOL, "("),
        (Kind.STRING, literal),
        *((Kind.NAME, name) for name in names),
        (Kind.SYMBOL, ")"),
    ]


def test_a_dollar_outside_a_string_prefix_is_part_of_a_name() -> None:
    assert kinds("$x + a$b") == [(Kind.NAME, "$x"), (Kind.SYMBOL, "+"), (Kind.NAME, "a$b")]


# ---------------------------------------------------------------------------- raw strings


def test_a_raw_string_has_no_escapes_and_may_span_lines() -> None:
    source = 'val s = """\n  C:\\dir\\ "quoted" \'\n  // not a comment ( \\"""\nnext()'
    lexed = lex(source)
    assert [token.text for token in lexed.tokens] == [
        "val",
        "s",
        "=",
        source[8 : source.index("\nnext")],
        "next",
        "(",
        ")",
    ]
    assert lexed.tokens[3].line == 1
    assert (lexed.tokens[4].line, lexed.tokens[4].column) == (4, 1)


def test_a_raw_string_reads_its_templates() -> None:
    assert kinds('"""$a ${b} ${\'$\'}c $"""') == [
        (Kind.STRING, '"""$a ${b} ${\'$\'}c $"""'),
        (Kind.NAME, "a"),
        (Kind.NAME, "b"),
        (Kind.STRING, "'$'"),
    ]


@pytest.mark.parametrize(
    ("source", "literal"),
    [
        ('"""a"""" + b', '"""a""""'),
        ('"""a""""" + b', '"""a"""""'),
        ('"""""" + b', '""""""'),
        ('"""""""" + b', '""""""""'),
    ],
)
def test_a_raw_string_ends_with_its_last_three_quotes(source: str, literal: str) -> None:
    assert texts(source) == [literal, "+", "b"]


# ------------------------------------------------------------------------- names and symbols


@pytest.mark.parametrize(
    "name",
    ['`it\'s a "test" (with brackets`', "`with spaces`", "`fun`", "`$x`"],
)
def test_a_backticked_name_is_one_name(name: str) -> None:
    assert kinds(f"fun {name}() {{}}") == [
        (Kind.NAME, "fun"),
        (Kind.NAME, name),
        (Kind.SYMBOL, "("),
        (Kind.SYMBOL, ")"),
        (Kind.SYMBOL, "{"),
        (Kind.SYMBOL, "}"),
    ]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("@Composable fun F()", ["@", "Composable", "fun", "F", "(", ")"]),
        ('@file:JvmName("Ui")', ["@", "file", ":", "JvmName", "(", '"Ui"', ")"]),
        ("return@forEach", ["return", "@", "forEach"]),
        ("loop@ for (i in 1..2) break@loop", ["loop", "@", "for", "(", "i", "in", "1"]),
        ("a?.b ?: c", ["a", "?.", "b", "?:", "c"]),
        ("String::class", ["String", "::", "class"]),
        ("{ x -> x }", ["{", "x", "->", "x", "}"]),
        ("a == b = c", ["a", "==", "b", "=", "c"]),
        ("a === b !== c != d", ["a", "===", "b", "!==", "c", "!=", "d"]),
        ("a!! && b || !c", ["a", "!!", "&&", "b", "||", "!", "c"]),
        ("x !in y", ["x", "!", "in", "y"]),
        ("i++ + --j", ["i", "++", "+", "--", "j"]),
        ("a += 1; b <= c", ["a", "+=", "1", ";", "b", "<=", "c"]),
        ("List<List<Int>>", ["List", "<", "List", "<", "Int", ">", ">"]),
        ("a / b # c", ["a", "/", "b", "#", "c"]),
        ("val café = 1", ["val", "café", "=", "1"]),
    ],
)
def test_names_and_operators(source: str, expected: list[str]) -> None:
    assert texts(source)[: len(expected)] == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("48.dp", ["48", ".", "dp"]),
        ("1.5f", ["1.5f"]),
        ("0xFF_00_00_00", ["0xFF_00_00_00"]),
        ("0xFFL", ["0xFFL"]),
        ("0b1010_0101u", ["0b1010_0101u"]),
        ("1_000L", ["1_000L"]),
        ("2u", ["2u"]),
        ("2uL", ["2uL"]),
        ("1e-3", ["1e-3"]),
        ("1.5E+10", ["1.5E+10"]),
        ("1..10", ["1", "..", "10"]),
        ("1..<10", ["1", "..<", "10"]),
        ("0.5f.dp", ["0.5f", ".", "dp"]),
        (".5f", [".5f"]),
        ("x * .45f", ["x", "*", ".45f"]),
        (".5.dp", [".5", ".", "dp"]),
        ("1.0.toInt()", ["1.0", ".", "toInt", "(", ")"]),
        ("a.b", ["a", ".", "b"]),
        ("٣", ["٣"]),
    ],
)
def test_numbers(source: str, expected: list[str]) -> None:
    assert texts(source) == expected
    first = lex(source).tokens[0]
    assert first.kind is (Kind.NUMBER if expected[0][0] in ".0123456789٣" else Kind.NAME)


# ------------------------------------------------------------------------------ positions


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_lines_and_columns_follow_every_line_ending(newline: str) -> None:
    source = newline.join(["a", "  b", "", '   "s" c'])
    assert [(token.text, token.line, token.column) for token in lex(source).tokens] == [
        ("a", 1, 1),
        ("b", 2, 3),
        ('"s"', 4, 4),
        ("c", 4, 8),
    ]


def test_mixed_line_endings() -> None:
    lexed = lex("a\r\nb\rc\nd")
    assert [(token.line, token.column) for token in lexed.tokens] == [
        (1, 1),
        (2, 1),
        (3, 1),
        (4, 1),
    ]


def test_a_raw_string_keeps_crlf_and_the_next_line_is_right() -> None:
    lexed = lex('"""a\r\nb"""\r\nc')
    assert lexed.tokens[0].text == '"""a\r\nb"""'
    assert (lexed.tokens[1].line, lexed.tokens[1].column) == (3, 1)


def test_columns_count_code_points() -> None:
    lexed = lex('"😀😀" + été')
    assert [(token.text, token.column) for token in lexed.tokens] == [
        ('"😀😀"', 1),
        ("+", 6),
        ("été", 8),
    ]


def test_the_byte_order_mark_is_gone_before_the_tokenizer() -> None:
    lexed = lex(decode_utf8(b"\xef\xbb\xbfval x = 1"))
    assert (lexed.tokens[0].text, lexed.tokens[0].column) == ("val", 1)


def test_tokens_are_sorted_and_slice_the_source() -> None:
    source = (
        '@Composable fun F(n: Int) { Text("${n.format { "${it}" }} $n", maxLines = 1) }\n'
        '/* c */ val r = """${"x"}""" // i18n-gates: ignore A001 -- r\n'
        "val c = '\"'"
    )
    tokens = lex(source).tokens
    assert [token.start for token in tokens] == sorted(token.start for token in tokens)
    assert all(source[token.start : token.end] == token.text for token in tokens)


# -------------------------------------------------------------------------- masked source


def test_masked_blanks_comments_and_string_text_only() -> None:
    source = 'val s = "a${b}c$d" // note\r\n/* x\n y */ f(\'z\', """q\n""")'
    expected = 'val s = " ${b} $d"        \r\n    \n      f(\' \', """ \n""")'
    lexed = lex(source)
    assert lexed.masked == expected
    assert len(lexed.masked) == len(source)


# ------------------------------------------------------------------------------- brackets


def test_brackets_pair_across_lines_and_templates() -> None:
    source = 'f(a[b], {\n  "${ {c} }"\n})'
    lexed = lex(source)
    texts_ = [token.text for token in lexed.tokens]
    pairs = {
        (texts_[index], texts_[partner], lexed.tokens[partner].line)
        for index, partner in lexed.partner.items()
        if texts_[index] in "([{"
    }
    assert pairs == {("(", ")", 3), ("[", "]", 1), ("{", "}", 3), ("{", "}", 2)}
    assert lexed.closing(1) == len(texts_) - 1
    assert lexed.closing(len(texts_) - 1) == 1


@pytest.mark.parametrize(
    ("source", "error"),
    [
        # Unbalanced and unclosed brackets.
        ("f(a]", ("unbalanced ']'", 1, 4)),
        ("f(a)\n)", ("unbalanced ')'", 2, 1)),
        ('"${ ) }"', ("unbalanced ')'", 1, 5)),
        ("f(a,\n  b", ("'(' is never closed", 1, 2)),
        ("{ [ }", ("unbalanced '}'", 1, 5)),
        # Unterminated literals and comments, at the position of their opening.
        ('f("abc)', ("unterminated string", 1, 3)),
        ('f("abc\n")', ("unterminated string", 1, 3)),
        ('f("abc\r")', ("unterminated string", 1, 3)),
        ('f("abc\\\ndef")', ("unterminated string", 1, 3)),
        ('x\n  """raw\n', ("unterminated string", 2, 3)),
        ('$$"abc', ("unterminated string", 1, 1)),
        ("c = 'ab'", ("invalid character literal", 1, 5)),
        ("c = '", ("invalid character literal", 1, 5)),
        ("c = ''", ("invalid character literal", 1, 5)),
        ("x /* a /* b */\n", ("unterminated comment", 1, 3)),
        ("fun `a b\n` ()", ("unterminated backticked name", 1, 5)),
        ("fun `a b", ("unterminated backticked name", 1, 5)),
        # An unterminated template runs to the end of the source.
        ('"${a', ("unterminated string interpolation", 1, 5)),
        ('"""${a\n', ("unterminated string interpolation", 2, 1)),
    ],
)
def test_lex_errors(source: str, error: tuple[str, int, int]) -> None:
    assert error_of(source) == error


def test_nesting_up_to_the_limit_is_read() -> None:
    source = '"${' * MAX_NESTING + "x" + '}"' * MAX_NESTING
    assert texts(source)[-1] == "x"


def test_deeper_nesting_is_a_lex_error_not_a_recursion_error() -> None:
    depth = MAX_NESTING + 1
    source = '"${' * depth + "x" + '}"' * depth
    assert error_of(source) == ("string interpolations are nested too deeply", 1, 3 * depth + 1)


# --------------------------------------------------------------------------- suppressions


def test_a_trailing_suppression_suspends_its_own_line() -> None:
    source = "a()\nText(maxLines = 1) // i18n-gates: ignore A001 -- a two-digit badge\nb()"
    assert suppressions(source) == [Suppression(2, frozenset({"A001"}), "a two-digit badge", 2)]


def test_a_suppression_alone_suspends_the_next_line_with_code() -> None:
    source = (
        "a()\n"
        "    // i18n-gates: ignore A002 -- fixed by design\n"
        "\n"
        "    // an ordinary comment\n"
        "    /* a block\n comment */\n"
        "    Text()\n"
    )
    assert suppressions(source) == [Suppression(7, frozenset({"A002"}), "fixed by design", 2)]


def test_a_suppression_on_the_first_line_waits_for_code() -> None:
    assert suppressions("// i18n-gates: ignore A003 -- r\nx") == [
        Suppression(2, frozenset({"A003"}), "r", 1)
    ]


def test_consecutive_suppressions_all_suspend_the_next_line() -> None:
    source = "// i18n-gates: ignore A001 -- one\n// i18n-gates: ignore A002 -- two\nx"
    assert suppressions(source) == [
        Suppression(3, frozenset({"A001"}), "one", 1),
        Suppression(3, frozenset({"A002"}), "two", 2),
    ]


@pytest.mark.parametrize(
    ("comment", "rules", "reason"),
    [
        ("// i18n-gates: ignore A001, A002 -- both", {"A001", "A002"}, "both"),
        ("// i18n-gates: ignore A001,A002,A003 -- all", {"A001", "A002", "A003"}, "all"),
        ("// i18n-gates: ignore a003 -- lowercase", {"A003"}, "lowercase"),
        ("//i18n-gates:ignore A001--tight", {"A001"}, "tight"),
        ("// i18n-gates: ignore A001 -- a -- b  ", {"A001"}, "a -- b"),
        ("// i18n-gates: ignore A001", {"A001"}, None),
        ("// i18n-gates: ignore A001 --", {"A001"}, None),
        ("// i18n-gates: ignore A001 --   ", {"A001"}, None),
    ],
)
def test_suppression_rules_and_reason(comment: str, rules: set[str], reason: str | None) -> None:
    assert suppressions(f"x {comment}") == [Suppression(1, frozenset(rules), reason, 1)]


@pytest.mark.parametrize(
    "source",
    [
        "x // i18n-gates: ignore",
        "x // i18n-gates: ignore stuff",
        "x // i18n-gates: ignore A001 junk -- r",
        "x // i18n-gates: ignore A1 -- r",
        "x // i18n-gates: ignoreA001 -- r",
        "x // i18n-gates ignore A001 -- r",
        "x // see i18n-gates: ignore A001 -- r",
        "x /// i18n-gates: ignore A001 -- r",
        "x /* i18n-gates: ignore A001 -- r */",
        "x /*\n// i18n-gates: ignore A001 -- r\n*/ y",
        '"// i18n-gates: ignore A001 -- r"\ny',
        '"""\n// i18n-gates: ignore A001 -- r\n"""\ny',
    ],
)
def test_malformed_or_hidden_suppressions_are_ignored(source: str) -> None:
    assert suppressions(source) == []


def test_a_suppression_with_no_code_after_it_suspends_nothing() -> None:
    assert suppressions("x()\n// i18n-gates: ignore A001 -- r\n\n") == []


def test_a_suppression_after_a_multiline_string_trails_its_last_line() -> None:
    source = 'val s = """\n  a ${b}\n""" // i18n-gates: ignore A001 -- r\nnext()'
    assert suppressions(source) == [Suppression(3, frozenset({"A001"}), "r", 3)]


def test_a_suppression_before_a_multiline_string_suspends_its_first_line() -> None:
    source = 'x()\n// i18n-gates: ignore A001 -- r\n"""\n"""'
    assert suppressions(source) == [Suppression(3, frozenset({"A001"}), "r", 2)]
