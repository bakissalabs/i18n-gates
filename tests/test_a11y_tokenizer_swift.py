r"""The Swift side of the a11y tokenizer: comments, strings, regex literals and Swift syntax."""

from __future__ import annotations

import pytest

from i18n_gates.gates.a11y.tokenizer import Kind, Lexed, LexError, tokenize


def lex(source: str) -> Lexed:
    return tokenize(source, "swift")


def texts(source: str) -> list[str]:
    return [token.text for token in lex(source).tokens]


def strings(source: str) -> list[str]:
    return [token.text for token in lex(source).tokens if token.kind is Kind.STRING]


def error_of(source: str) -> tuple[str, int, int]:
    with pytest.raises(LexError) as caught:
        lex(source)
    return caught.value.message, caught.value.line, caught.value.column


# ------------------------------------------------------------------------------- comments


@pytest.mark.parametrize(
    "source",
    [
        "a // b ( c\nd",
        "a /// Doc ( comment\nd",
        "a /* b ( */ d",
        "a /* outer /* inner ( */ still ) comment */ d",
        "a /**\n * doc {\n */ d",
    ],
)
def test_comments_are_skipped(source: str) -> None:
    assert texts(source) == ["a", "d"]


def test_comment_text_is_blanked_in_the_masked_view() -> None:
    source = 'let s = "abc" // note\nlet r = /x+/ /* c */'
    assert lex(source).masked == 'let s = "   "        \nlet r = /  /        '


# -------------------------------------------------------------------------------- strings


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r'f("a \"b\" \\ \u{1F600} \n")', ["f", "(", r'"a \"b\" \\ \u{1F600} \n"', ")"]),
        (r'"\\" + x', [r'"\\"', "+", "x"]),
        (r'"\(price(x, f(y))) €"', [r'"\(price(x, f(y))) €"', "price", "(", "x", ",", "f",
                                    "(", "y", ")", ")"]),
        (r'"a \(b ? "x)" : "(y") c"', [r'"a \(b ? "x)" : "(y") c"', "b", "?", '"x)"', ":",
                                       '"(y"']),
        (r'"\(items.map { "\($0)" }.joined())"', [r'"\(items.map { "\($0)" }.joined())"',
                                                  "items", ".", "map", "{", r'"\($0)"', "$0",
                                                  "}", ".", "joined", "(", ")"]),
        (r'"\("\(a)")"', [r'"\("\(a)")"', r'"\(a)"', "a"]),
        (r'"a\(x)b\(y)c"', [r'"a\(x)b\(y)c"', "x", "y"]),
    ],
)  # fmt: skip
def test_strings_and_their_interpolations(source: str, expected: list[str]) -> None:
    assert texts(source) == expected


def test_interpolation_tokens_follow_their_string_in_source_order() -> None:
    tokens = lex(r'x = "a\(b)c" + d').tokens
    assert [token.text for token in tokens] == ["x", "=", r'"a\(b)c"', "b", "+", "d"]
    assert [token.start for token in tokens] == sorted(token.start for token in tokens)


def test_string_text_is_blanked_but_interpolations_are_kept() -> None:
    assert lex(r'"ab\(c)d"').masked == r'"  \(c) "'


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('"""\n  a "quoted" ""two"" \\""" b\n  """', ['"""\n  a "quoted" ""two"" \\""" b\n  """']),
        ('"""\n  joined \\\n  line\n  """ + x', ['"""\n  joined \\\n  line\n  """', "+", "x"]),
        ('"""\n  \\(f("""\n    inner\n    """))\n  """',
         ['"""\n  \\(f("""\n    inner\n    """))\n  """', "f", "(", '"""\n    inner\n    """',
          ")"]),
        ('"""\r\n  crlf \\\r\n  """', ['"""\r\n  crlf \\\r\n  """']),
    ],
)  # fmt: skip
def test_multiline_strings(source: str, expected: list[str]) -> None:
    assert texts(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r'#"a "quoted" \(x) \n"#', [r'#"a "quoted" \(x) \n"#']),
        (r'##"a "# b \#(x)"##', [r'##"a "# b \#(x)"##']),
        (r'#"\#(price(x)) \#n \#\#"#', [r'#"\#(price(x)) \#n \#\#"#', "price", "(", "x", ")"]),
        (r'##"\##(x) \#(y)"##', [r'##"\##(x) \#(y)"##', "x"]),
        ('#"""\n  a """ b "#\n  \\#(x)\n  """#', ['#"""\n  a """ b "#\n  \\#(x)\n  """#', "x"]),
    ],
)  # fmt: skip
def test_raw_strings(source: str, expected: list[str]) -> None:
    assert texts(source) == expected


# --------------------------------------------------------------------------------- regexes


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"let r = #/a/b\/#c/#", ["let", "r", "=", r"#/a/b\/#c/#"]),
        ("let r = ##/a/#b/##", ["let", "r", "=", "##/a/#b/##"]),
        ("let r = #/(a/#.count", ["let", "r", "=", "#/(a/#", ".", "count"]),
        ("let r = #/\n  a+ # one (\n  /b/ # two\n  /#\nx",
         ["let", "r", "=", "#/\n  a+ # one (\n  /b/ # two\n  /#", "x"]),
        ("let r = #/  \r\n  a\r\n/#", ["let", "r", "=", "#/  \r\n  a\r\n/#"]),
    ],
)  # fmt: skip
def test_extended_regex_literals(source: str, expected: list[str]) -> None:
    assert texts(source) == expected


@pytest.mark.parametrize(
    ("source", "regex"),
    [
        ("let r = /a+b/", "/a+b/"),
        (r"let r = /[:\/\p{C}]/", r"/[:\/\p{C}]/"),
        ("x.firstMatch(of: /[(]a/)", "/[(]a/"),
        (r"x.split(separator: /\s*\)/)", r"/\s*\)/"),
        ("switch s {\ncase /^a$/: break\n}", "/^a$/"),
        ("return /x/", "/x/"),
        ("try /x/.wholeMatch(in: s)", "/x/"),
        ("[/a/, /b c/]", "/a/"),
        ("let r = !/x/", "/x/"),
        ("let r = x + /y/", "/y/"),
        ("let r = x +/y/", "/y/"),
        (r'"\(/a/.regex)"', "/a/"),
        (r'"\(a) \(/b/)"', "/b/"),
        ("let r = (/a(b)c/)", "/a(b)c/"),
        (r"let r = /a\ /", r"/a\ /"),
    ],
)
def test_bare_regex_literals(source: str, regex: str) -> None:
    assert regex in strings(source)


@pytest.mark.parametrize(
    "source",
    [
        "let y = a / b",
        "let y = x/2",
        "let y = a/b/c",
        "let y = (a) / (b)",
        "let y = (a)/(b)/2",
        "let y = arr[0] / 2 / 3",
        "let y = arr[0]/2/3",
        "let y = { 1 }()/2/3",
        "let y = items.map { $0 / 2 }",
        "let y = items.map { $0/2/3 }",
        "y /= 2",
        "let y = x!/2/3",
        "let y = x! /2/3",
        "let y = x+/z/",
        "let y = 4/2/1",
        'let y = "a"/b/c',
        "let y = reduce(0, /)",
        "let y = reduce(0, /) + f(1, /)",
        "let y = foo(/, /)",
        "let y = [x / 2, /a /]",
        "let y = (/ a/)",
        "let y = (/a/* b */)",
        "static func / (l: V, r: V) -> V",
        "static func /(l: V, r: V) -> V { l }",
        "infix operator /^/ : MultiplicationPrecedence",
        "let y = { $0 /^/ $1 }",
        "let y = (/a\n/)",
        "let y = f(/a) + g(/b)",
        "let y = [/a\\\n/]",
        "let y = width/2 - (geo.size.width/2)",
        r'let y = "\(a)" / b',
    ],
)
def test_divisions_and_operators_stay_code(source: str) -> None:
    assert not any(text.startswith("/") for text in strings(source))
    assert "/" in lex(source).masked


def test_a_regex_ending_on_a_comment_is_division() -> None:
    assert texts("let y = (/x//c\n)") == ["let", "y", "=", "(", "/", "x", ")"]


def test_regex_text_is_one_token_and_blanked() -> None:
    lexed = lex("f(/a(b)/)")
    assert [token.text for token in lexed.tokens] == ["f", "(", "/a(b)/", ")"]
    assert lexed.masked == "f(/    /)"


# ---------------------------------------------------------------------------- Swift syntax


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("#if os(iOS)\nA()\n#elseif DEBUG\nB()\n#else\nC()\n#endif",
         ["#", "if", "os", "(", "iOS", ")", "A", "(", ")", "#", "elseif", "DEBUG", "B", "(", ")",
          "#", "else", "C", "(", ")", "#", "endif"]),
        ("if #available(iOS 17, *) {}",
         ["if", "#", "available", "(", "iOS", "17", ",", "*", ")", "{", "}"]),
        ("#selector(tap(_:))", ["#", "selector", "(", "tap", "(", "_", ":", ")", ")"]),
        ('#Preview { Text("a") }', ["#", "Preview", "{", "Text", "(", '"a"', ")", "}"]),
        ("@ScaledMetric var size = 44", ["@", "ScaledMetric", "var", "size", "=", "44"]),
        ("@State private var on = false", ["@", "State", "private", "var", "on", "=", "false"]),
        ("Toggle(isOn: $on) { $0 }", ["Toggle", "(", "isOn", ":", "$on", ")", "{", "$0", "}"]),
        ("let `default` = `class`.x", ["let", "`default`", "=", "`class`", ".", "x"]),
        (r"items.sorted(by: \.name)", ["items", ".", "sorted", "(", "by", ":", "\\", ".", "name",
                                       ")"]),
        ("func f<T: View>(_ t: T) -> some View",
         ["func", "f", "<", "T", ":", "View", ">", "(", "_", "t", ":", "T", ")", "->", "some",
          "View"]),
        ("a...b; a..<b; a?.b == c", ["a", "...", "b", ";", "a", "..<", "b", ";", "a", "?.", "b",
                                     "==", "c"]),
        ("x.padding(48.5).frame(height: 0x1F)", ["x", ".", "padding", "(", "48.5", ")", ".",
                                                 "frame", "(", "height", ":", "0x1F", ")"]),
        ("let n = 0o17 + 0b1010 + 1_000", ["let", "n", "=", "0o17", "+", "0b1010", "+", "1_000"]),
        ("t.0.count", ["t", ".", "0", ".", "count"]),
    ],
)  # fmt: skip
def test_swift_syntax(source: str, expected: list[str]) -> None:
    assert texts(source) == expected


def test_trailing_closures_are_paired() -> None:
    lexed = lex('Button("Go") {\n  go()\n} label: {\n  Text("a")\n}')
    opening = [index for index, token in enumerate(lexed.tokens) if token.text == "{"]
    assert [lexed.tokens[lexed.closing(index)].line for index in opening] == [3, 5]


def test_number_kinds_and_member_access() -> None:
    tokens = lex("x.frame(height: 44.dp)").tokens
    assert [(token.kind, token.text) for token in tokens[6:9]] == [
        (Kind.NUMBER, "44"),
        (Kind.SYMBOL, "."),
        (Kind.NAME, "dp"),
    ]


def test_crlf_line_endings_keep_lines_and_columns() -> None:
    source = 'let a = 1\r\n"""\r\n  x\r\n  """\r\nlet b = /c/\r\n'
    tokens = lex(source).tokens
    positions = {token.text: (token.line, token.column) for token in tokens}
    assert positions["b"] == (5, 5)
    assert positions["/c/"] == (5, 9)
    assert lex(source).masked.count("\r\n") == 5


def test_columns_count_code_points() -> None:
    tokens = lex('let café = "é😀"; let 名前 = café').tokens
    assert [(token.text, token.column) for token in tokens] == [
        ("let", 1),
        ("café", 5),
        ("=", 10),
        ('"é😀"', 12),
        (";", 16),
        ("let", 18),
        ("名前", 22),
        ("=", 25),
        ("café", 27),
    ]


def test_tokens_carry_offsets() -> None:
    source = 'f(#"a"#)'
    for token in lex(source).tokens:
        assert source[token.start : token.end] == token.text


def test_suppression_after_a_multiline_string() -> None:
    source = 'let s = """\n  a\n  """ // i18n-gates: ignore A004 -- fixed glyph\nlet t = 1'
    (suppression,) = lex(source).suppressions
    assert (suppression.line, suppression.comment_line, suppression.reason) == (
        3,
        3,
        "fixed glyph",
    )


# ---------------------------------------------------------------------------------- errors


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('let s = "abc\nlet t = 1', ("unterminated string", 1, 9)),
        ('let s = "abc\\\nlet t = 1', ("unterminated string", 1, 9)),
        ('let s = "abc\r\n"', ("unterminated string", 1, 9)),
        ('x\nlet s = "abc', ("unterminated string", 2, 9)),
        ('let s = ##"abc"#\n', ("unterminated string", 1, 9)),
        ('let s = #"abc"##', ("too many '#' characters in closing delimiter", 1, 16)),
        ('let s = #"""\n  abc\n  """', ("unterminated string", 1, 9)),
        ('let s = """\n  abc\n', ("unterminated string", 1, 9)),
        ('let s = "\\(a"', ("unterminated string", 1, 13)),
        ('let s = "\\(a', ("unterminated string interpolation", 1, 13)),
        ("let r = #/abc\n/#", ("unterminated regex literal", 1, 9)),
        ("let r = ##/abc/#", ("unterminated regex literal", 1, 9)),
        ("let r = #/\n  abc\n", ("unterminated regex literal", 1, 9)),
        ("let r = #/abc", ("unterminated regex literal", 1, 9)),
        ("x /* a /* b */", ("unterminated comment", 1, 3)),
        ("let `a = 1", ("unterminated backticked name", 1, 5)),
        ("f(/a(/)", ("'(' is never closed", 1, 2)),
        ("f { (", ("'(' is never closed", 1, 5)),
    ],
)
def test_errors_point_at_the_defect(source: str, expected: tuple[str, int, int]) -> None:
    assert error_of(source) == expected
