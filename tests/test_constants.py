from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

import pytest

from i18n_gates import config, runner
from i18n_gates.gates import Project
from i18n_gates.gates.constants import (
    Language,
    SourceError,
    declared_values,
    matched_values,
    tokenize,
)


def values(text: str, language: Language) -> list[str]:
    return [item.value for item in declared_values(text, language)]


def positions(text: str, language: Language) -> list[tuple[str, int, int]]:
    return [(item.value, item.line, item.column) for item in declared_values(text, language)]


def check(
    tmp_path: Path, sets: str, files: Mapping[str, str | bytes], prefix: str = ""
) -> list[str]:
    """Run the constants gate and render each finding as ``location rule message``.

    ``prefix`` places the configuration in that folder of its repository.
    """
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    settings = config.parse(f"version = 1\n{sets}")
    found = runner.run(settings, Project(tmp_path, "i18n-gates.toml", prefix), ["constants"])
    return [f"{finding.location} {finding.rule} {finding.message}" for finding in found]


TWO_SOURCES = """
[[constants.sets]]
name = "codes"
sources = [{ name = "go", files = "a.go" }, { name = "kotlin", files = "a.kt" }]
"""


# ----------------------------------------------------------------- end-of-line comments


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("go", 'const A = "A" // why\n'),
        ("go", 'const A = "A" /* why */\n'),
        ("swift", 'struct E { static let a = "A" // why\n}'),
        ("swift", 'enum E: String {\n  case a = "A" // why\n}'),
        ("kotlin", 'object E { const val A = "A" // why\n}'),
        ("typescript", 'export const A = "A"; // why\n'),
        ("javascript", 'export const A = "A" // why\n'),
        ("dart", "class E { static const a = 'A'; // why\n}"),
    ],
)
def test_a_declaration_followed_by_an_end_of_line_comment_is_not_reported_missing(
    language: Language, text: str
) -> None:
    # Matching `= "value"` at the end of the line missed every declaration with a comment
    # after it, and reported the value as missing from that source.
    assert values(text, language) == ["A"]


def test_end_of_line_comment_regression_through_the_gate(tmp_path: Path) -> None:
    files = {
        "a.go": 'package a\n\nconst A = "A" // the first code\nconst B = "B"\n',
        "a.kt": 'object A {\n  const val A = "A" /* first */\n  const val B = "B" // second\n}\n',
    }
    assert check(tmp_path, TWO_SOURCES, files) == []


# ------------------------------------------------------------------------- languages


def test_go_declarations() -> None:
    text = """package a
// const Comment = "COMMENT"
const Single = "SINGLE"
const Typed Code = "TYPED"
const Converted = Code("CONVERTED")
const Qualified = codes.Code("QUALIFIED")
const (
	A      = "A"
	B Code = "B"; C = "C"
	D      = iota
	E, F   = "E", "F"
	G      = `G`
	H      = "a" + "b"
	I      = Code("I") + "x"
	J      = Code(K)
	L      = f("L", 1)
)
var Variable = "VARIABLE"
func f() { x := "NO"; const local = "LOCAL" }
const Wrapped =
	"WRAPPED"
const Raw = `two
lines`
const Unclosed = Code("U"
"""
    assert values(text, "go") == [
        "SINGLE", "TYPED", "CONVERTED", "QUALIFIED", "A", "B", "C", "G", "LOCAL", "WRAPPED",
    ]  # fmt: skip


def test_go_positions_and_escapes() -> None:
    text = 'const (\n\tA = "\\u00e9\\x41\\101\\U0001F600\\t"\n)\nconst B = "\\q"\n'
    assert positions(text, "go") == [("éAA\U0001f600\t", 2, 6), ("q", 4, 11)]


def test_swift_declarations() -> None:
    text = r'''import Foundation
enum ServerError: String, CaseIterable {
    case budgetClosed = "BUDGET_CLOSED"
    case conflict, `default`
    case rate =
      "RATE"
    case number = 1
    static let header = "x-client"
    var retryable: Bool { switch self { case .conflict: return true default: return false } }
    enum Inner: Int { case one = 1 }
    enum Nested { case two }
    case last = "LAST",
         after
}
enum Plain { case notRaw }
enum Mixed: String {
    case interpolated = "a\(b)", kept = "KEPT"
    case a(String)
}
struct H {
    static let name: String = "NAME" /* note */
    static let interpolated = "a\(b)c"
    static let raw = #"RAW"\#(x)"#
    static let quoted = #"say "hi""#
    static let escaped = #"tab\#t"#
    static let unicode = "\u{1F600}"
    let instance = "INSTANCE"
    static let multi = """
    MULTI
    """
}
enum Generic<T>: Swift.String { case generic }
enum Code: Swift.Int { case one }
enum Dangling: String
'''
    assert values(text, "swift") == [
        "BUDGET_CLOSED", "conflict", "default", "RATE", "x-client", "LAST", "after", "KEPT",
        "NAME", 'say "hi"', "tab\t", "\U0001f600", "generic",
    ]  # fmt: skip


def test_swift_braces_outside_a_type() -> None:
    assert values("}\n}\nenum E: String { case a }\ncase b\n", "swift") == ["a"]


def test_kotlin_declarations() -> None:
    text = r'''package a
object E {
    const val A = "A"
    const val B: String = "B"
    const val TEMPLATE = "x${y}z"
    const val NAME_TEMPLATE = "x$y"
    const val ESCAPED = "\$NOT"
    const val DOLLAR = "costs 5$"
    const val CHAR = 'c'
    const val RAW = """raw"""
    val notConst = "NO"
    /* /* nested */ const val NESTED = "NESTED" */
    const val `QUOTED` = "QUOTED"
    const val NESTED_TEMPLATE = "${"}"}"
    const val CONCAT = "a" +
        "b"
}
'''
    assert values(text, "kotlin") == ["A", "B", "$NOT", "costs 5$", "QUOTED"]


def test_typescript_and_javascript_declarations() -> None:
    text = r"""// export const COMMENT = "COMMENT"
export const A = "A"; // why
export const B: string = 'B'
export const C = `C` as const;
export const D = `x${y + `${z}`}`;
const local = "NO";
export const R = /"/.test(x) ? "a" : "b";
export const S = a / b / c;
export const T = x.map((v) => v).filter(Boolean)
export const E = "E"
export const F =
  "F";
export const G = "a", H = "b";
export const I = "\x41\u0042\u{43}";
export const J = "line\
continued";
export const K = { "key": "value" };
export const M = "M" as Code;
function f() { return /'/g }
export const N = typeof x === "string" ? 1 : 2;
"""
    assert values(text, "typescript") == ["A", "B", "C", "E", "F", "ABC"]
    assert values(text, "javascript") == values(text, "typescript")


def test_dart_declarations() -> None:
    text = r"""class E {
  static const a = 'A'; // why
  static const String b = "B";
  const E();
  const E.named({this.x = 'NO'});
  static const raw = r'R$x';
  static const template = 'T$x';
  static const braces = 'T${x.y}';
  static const adjacent = 'E'
      'F';
  static const multi = '''M''';
  final f = const ['NO'];
  static const wrapped =
      'WRAPPED';
  /* /* nested */ static const nested = 'NESTED'; */
}
const top = "TOP";
const String? nullable = 'NULLABLE';
const a = 'x', b = 'y';
"""
    assert values(text, "dart") == ["A", "B", "R$x", "WRAPPED", "TOP", "NULLABLE"]


def test_carriage_returns_and_byte_order_mark() -> None:
    text = '\ufeffconst A = "A"\r\nconst B = "B"\rconst C = "C"'
    assert positions(text, "go") == [("A", 1, 11), ("B", 2, 11), ("C", 3, 11)]


def test_a_declaration_at_the_end_of_the_file() -> None:
    assert values('const A = "A"', "go") == ["A"]
    assert values('export const A = "A" as const', "typescript") == ["A"]
    assert values("const", "go") == []
    assert values("const A =", "go") == []
    assert values("const A", "go") == []
    assert values('const A\n= "A"', "go") == []
    assert values('static let a = "A"', "swift") == ["A"]
    assert values("static let", "swift") == []
    assert values("enum", "swift") == []
    assert values("enum E: String { case a =", "swift") == []
    assert values("enum E<T", "swift") == []
    assert values("const A = Code(", "go") == []
    assert values("const A = pkg.", "go") == []


def test_edges_of_the_tokenizer() -> None:
    assert values('/* a\nb */ const A = "A"\nconst (B)\nconst (\n\tC = "C"\n', "go") == ["A", "C"]
    assert values('#if DEBUG\nstatic let a = "A"\n#endif\nenum E: String { case b,', "swift") == [
        "A",
        "b",
    ]
    assert values('/a\\/"/.test(x)\nexport const A = "A"', "typescript") == ["A"]
    assert values('const val A = "${m{x}}"\nconst val B = "B"', "kotlin") == ["B"]


def test_numbers_and_punctuation_are_tokens() -> None:
    kinds = [(token.kind, token.text) for token in tokenize("a = 1.5e3 + 0x1F", "go")]
    assert kinds == [
        ("name", "a"), ("punct", "="), ("other", "1.5e3"), ("punct", "+"), ("other", "0x1F"),
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("language", "text", "line", "column"),
    [
        ("go", "const A = `A", 1, 11),
        ("go", "x\n/* never closed", 2, 1),
        ("swift", 'let a = """\nA\n', 1, 9),
        ("swift", 'let a = #"""\nA\n', 1, 9),
        ("kotlin", 'val a = """A""', 1, 9),
        ("typescript", "x = `${y", 1, 5),
        ("dart", "const a = r'''A", 1, 11),
    ],
)
def test_unterminated_multiline_literals_are_errors(
    language: Language, text: str, line: int, column: int
) -> None:
    with pytest.raises(SourceError) as caught:
        tokenize(text, language)
    message = "unterminated comment" if "/*" in text else "unterminated string"
    assert (caught.value.message, caught.value.line, caught.value.column) == (message, line, column)


@pytest.mark.parametrize(
    ("language", "text", "expected"),
    [
        ("go", 'const A = "A\nconst B = "B"', ["B"]),
        ("go", 'r := \'a\nconst B = "B"', ["B"]),
        ("kotlin", 'val `name = 1\nconst val B = "B"', ["B"]),
        ("kotlin", 'val a = "${b\nconst val B = "B"', ["B"]),
        ("swift", 'let r = /"/\nstatic let b = "B"', ["B"]),
        ("swift", 'let a = #"A\nstatic let b = "B"', ["B"]),
        ("dart", "const a = r'A\nconst b = 'B';", ["B"]),
        ("dart", "const a = 'A\\", []),
        ("typescript", "const C = () => <div>hi</div>\nexport const B = 'B'", ["B"]),
        ("typescript", "const C = <p>don't</p>;\nexport const B = 'B'", ["B"]),
        ("typescript", 'const mid = this.width! / 2; const s = "a"\nexport const B = "B"', ["B"]),
        ("typescript", "x = /abc\nexport const B = 'B'", ["B"]),
    ],
)
def test_a_literal_its_line_does_not_close_costs_that_line_only(
    language: Language, text: str, expected: list[str]
) -> None:
    assert values(text, language) == expected


def test_kotlin_raw_strings_and_characters_in_templates() -> None:
    text = (
        'val p = """C:\\"""\nval j = """"quoted""""\nval s = "${s.trim(\'"\')}"\n'
        'const val P = "$$"\nconst val D = "$1"\nconst val B = "B"'
    )
    assert values(text, "kotlin") == ["$$", "$1", "B"]


def test_an_expression_continued_on_the_next_line_is_not_a_literal() -> None:
    swift = (
        'struct S {\n  static let a = "a"\n    + "b"\n  static let c = "c"\n    .uppercased()\n}'
    )
    assert values(swift, "swift") == []
    web = 'export const A = "a"\n  .toUpperCase()\nexport const B = "b"\n[1].map(f)\n'
    assert values(web, "typescript") == []
    assert values('export const A = "a"\n\nexport const B = "b"\n', "javascript") == ["a", "b"]
    assert values('object O {\n  const val A = "a"\n}', "kotlin") == ["a"]


def test_a_dart_constructor_initializer_is_not_a_declaration() -> None:
    text = "class E {\n  const E() : code = 'X';\n  const E.b(this.code) : other = 'Y', super();\n}"
    assert values(text, "dart") == []


def test_swift_notification_names_and_raw_value_initializers() -> None:
    text = """extension Notification.Name {
    static let didLogin = Notification.Name("didLogin")
    static let didLogout = Notification.Name(rawValue: "didLogout")
    static let other = Notification.Name(name: "other")
    static let url = URL(string: "https://example.com")!
}
"""
    assert values(text, "swift") == ["didLogin", "didLogout"]


def test_surrogate_pairs_and_go_bytes_are_decoded() -> None:
    assert values('export const A = "\\uD83D\\uDE00"', "typescript") == ["\U0001f600"]
    assert values('const val A = "\\uD83D\\uDE00"', "kotlin") == ["\U0001f600"]
    assert values('export const A = "\\uD83D"', "typescript") == []
    assert values('const A = "\\xc3\\xa9 \\303\\251"', "go") == ["é é"]
    assert values('const A = "\\xff"', "go") == []


def test_invalid_escapes_make_a_value_unknown() -> None:
    assert values('const A = "\\u{zz}"\nconst B = "\\u{110000}"\nconst C = "\\xZZ"', "go") == []
    assert values('export const A = "\\u{FFFFFFFFFFFFFFFFFFFFFF}"', "typescript") == []
    assert values('export const A = "\\u{41"', "typescript") == []


def test_matched_values() -> None:
    text = "codes:\r\n  - A\r\n  - \r\n  - B # note\n"
    found = matched_values(text, re.compile(r"^  - (\w*)", re.MULTILINE))
    assert [(item.value, item.line, item.column) for item in found] == [("A", 2, 5), ("B", 4, 5)]
    whole = matched_values("x A1 B2", re.compile(r"[A-Z]\d"))
    assert [(item.value, item.line, item.column) for item in whole] == [("A1", 1, 3), ("B2", 1, 6)]


# ------------------------------------------------------------------------------ the gate


def test_identical_sources_pass(tmp_path: Path) -> None:
    files = {
        "a.go": 'const A = "A"\nconst B = "B"\n',
        "a.kt": 'const val B = "B"\nconst val A = "A"',
    }
    assert check(tmp_path, TWO_SOURCES, files) == []


def test_two_sources_report_each_extra_value(tmp_path: Path) -> None:
    files = {
        "a.go": 'const A = "A"\nconst B = "B"\n',
        "a.kt": 'const val A = "A"\nconst val C = "C"',
    }
    assert check(tmp_path, TWO_SOURCES, files) == [
        'a.go:2:11 C002 "B" is declared only by source "go" (set "codes"); missing from "kotlin"',
        'a.kt:2:15 C002 "C" is declared only by source "kotlin" (set "codes"); missing from "go"',
    ]


def test_three_sources_report_a_missing_value_at_a_declaration(tmp_path: Path) -> None:
    sets = """
[[constants.sets]]
name = "events"
sources = [
  { name = "web", files = "web/*.ts" },
  { name = "ios", files = "Events.swift" },
  { name = "android", files = "Events.kt" },
]
"""
    files = {
        "web/a.ts": 'export const OPENED = "opened";\n',
        "web/b.ts": 'export const CLOSED = "closed";\nexport const AGAIN = "opened";\n',
        "Events.swift": "enum Event: String {\n    case opened\n}\n",
        "Events.kt": 'const val OPENED = "opened"\nconst val CLOSED = "closed"\n',
    }
    assert check(tmp_path, sets, files) == [
        'web/b.ts:1:23 C001 "closed" is missing from source "ios" (set "events"); '
        'declared here by "web"'
    ]


def test_expected_values(tmp_path: Path) -> None:
    sets = """
[[constants.sets]]
name = "flags"
expected = ["new-checkout", "dark-mode", "new-checkout"]
sources = [{ name = "dart", files = "flags.dart" }]
"""
    files = {"flags.dart": "const newCheckout = 'new-checkout';\nconst beta = 'beta';\n"}
    assert check(tmp_path, sets, files) == [
        'flags.dart:2:14 C002 "beta" is not an expected value of set "flags" '
        '(declared by source "dart")',
        'i18n-gates.toml C001 "dark-mode" is missing from source "dart" (set "flags"); '
        "expected by the configuration",
    ]


def test_explicit_language_and_pattern(tmp_path: Path) -> None:
    sets = """
[[constants.sets]]
name = "headers"
sources = [
  { name = "go", files = "headers.txt", language = "go" },
  { name = "doc", files = "HEADERS.md", pattern = '^- `([^`]+)`' },
]
"""
    files = {"headers.txt": 'const H = "x-client"\n', "HEADERS.md": "# Headers\n\n- `x-client`\n"}
    assert check(tmp_path, sets, files) == []


def test_a_source_without_a_file_or_a_value_fails(tmp_path: Path) -> None:
    files = {"a.kt": "object Empty\n"}
    assert check(tmp_path, TWO_SOURCES, files) == [
        'i18n-gates.toml G002 set "codes": source "go": no file matches "a.go"',
        'i18n-gates.toml G002 set "codes": source "kotlin": no value declared in a.kt',
    ]


def test_a_source_without_a_value_is_named_from_the_repository_root(tmp_path: Path) -> None:
    files = {"a.go": 'const A = "a"\n', "a.kt": "object Empty\n"}
    assert check(tmp_path, TWO_SOURCES, files, prefix="apps/shop/") == [
        'apps/shop/i18n-gates.toml G002 set "codes": source "kotlin": no value declared in '
        "apps/shop/a.kt",
    ]


def test_an_unreadable_source_is_left_out_of_the_comparison(tmp_path: Path) -> None:
    sets = """
[[constants.sets]]
name = "codes"
sources = [
  { name = "go", files = "*.go" },
  { name = "kotlin", files = "a.kt" },
  { name = "swift", files = "a.swift" },
]
"""
    files: dict[str, str | bytes] = {
        "a.go": 'const A = "A"\n',
        "b.go": b'const B = "\xff"\n',
        "a.kt": 'const val A = "A"\nconst val S = """unterminated\n',
        "a.swift": 'struct S { static let a = "A" }\n',
    }
    assert check(tmp_path, sets, files) == [
        'a.kt:2:15 G001 set "codes": source "kotlin": unterminated string',
        'b.go:1:12 G001 set "codes": source "go": invalid UTF-8 byte 0xff',
    ]


def test_expected_values_skip_an_unreadable_source(tmp_path: Path) -> None:
    sets = """
[[constants.sets]]
name = "codes"
expected = ["A"]
sources = [{ name = "go", files = "a.go" }, { name = "kotlin", files = "a.kt" }]
"""
    files = {"a.go": "const A = `\n", "a.kt": 'const val A = "A"\n'}
    assert check(tmp_path, sets, files) == [
        'a.go:1:11 G001 set "codes": source "go": unterminated string'
    ]
