"""Anchors: what tells apart findings that rule, file, surface, locale and key leave alike."""

from __future__ import annotations

from pathlib import Path

import pytest

from i18n_gates import config, runner
from i18n_gates.baseline import fingerprint
from i18n_gates.gates import Project
from i18n_gates.gates.a11y.syntax import Source
from i18n_gates.gates.a11y.tokenizer import Language, tokenize
from i18n_gates.model import Finding


def run(root: Path, toml: str, files: dict[str, str], gate: str) -> list[Finding]:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    settings = config.parse(f"version = 1\n{toml}")
    return runner.run(settings, Project(root, "i18n-gates.toml"), [gate], preview=True)


# ------------------------------------------------------------------------------- constants

THREE_SOURCES = """
[[constants.sets]]
name = "codes"
sources = [
  { name = "go", files = "a.go" },
  { name = "kotlin", files = "a.kt" },
  { name = "swift", files = "a.swift" },
  { name = "dart", files = "a.dart" },
]
"""


def test_a_value_missing_from_two_sources_is_two_fingerprints(tmp_path: Path) -> None:
    files = {
        "a.go": 'const A = "A"\nconst B = "B"\n',
        "a.kt": 'const val A = "A"\nconst val B = "B"\n',
        "a.swift": 'enum E { static let a = "A" }\n',
        "a.dart": "const a = 'A';\n",
    }
    found = run(tmp_path, THREE_SOURCES, files, "constants")
    assert [(f.rule, f.key, f.anchor) for f in found] == [
        ("C001", "B", "dart"),
        ("C001", "B", "swift"),
    ]
    assert found[0].location == found[1].location
    assert fingerprint(found[0]) != fingerprint(found[1])


def test_extra_values_and_source_errors_are_anchored_to_their_source(tmp_path: Path) -> None:
    sets = """
[[constants.sets]]
name = "codes"
expected = ["A"]
sources = [
  { name = "go", files = "a.go" },
  { name = "kotlin", files = "a.kt" },
  { name = "none", files = "missing/*.go" },
  { name = "empty", files = "empty.go" },
]
"""
    files = {"a.go": 'const A = "A"\nconst X = "X"\n', "a.kt": 'const val A = "A"\n'}
    files["empty.go"] = "package empty\n"
    found = run(tmp_path, sets, files, "constants")
    assert sorted((f.rule, f.anchor) for f in found) == [
        ("C002", "go"),
        ("G002", "empty"),
        ("G002", "none"),
    ]


def test_an_extra_value_without_expected_is_anchored_to_the_declaring_source(
    tmp_path: Path,
) -> None:
    sets = THREE_SOURCES.replace('  { name = "dart", files = "a.dart" },\n', "")
    files = {
        "a.go": 'const A = "A"\n',
        "a.kt": 'const val A = "A"\nconst val Z = "Z"\n',
        "a.swift": 'enum E { static let a = "A" }\n',
    }
    found = run(tmp_path, sets, files, "constants")
    assert [(f.rule, f.anchor) for f in found] == [("C002", "kotlin")]


def test_an_unreadable_constants_file_is_anchored_to_its_source(tmp_path: Path) -> None:
    sets = THREE_SOURCES.replace('  { name = "dart", files = "a.dart" },\n', "")
    files = {"a.go": 'const A = "A"\n', "a.kt": 'const val A = """A\n', "a.swift": ""}
    found = run(tmp_path, sets, files, "constants")
    assert ("G001", "kotlin") in [(f.rule, f.anchor) for f in found]


# ------------------------------------------------------------------------------------ a11y

COMPOSE = 'compose = "app"'
CLIPPED = 'Text(String.format("%.2f", total), maxLines = 1)'

KOTLIN = f"""package app

@Composable
fun Prices(total: Double) {{
    Column {{
        {CLIPPED}
        Text(String.format("%.0f", total), maxLines = 1)
    }}
}}

@Composable
fun Totals(total: Double) {{
    {CLIPPED}
}}
"""


def a11y(
    root: Path, text: str, *, name: str = "app/Screen.kt", toml: str = COMPOSE
) -> list[Finding]:
    return run(root, f"[a11y]\n{toml}\n", {name: text}, "a11y")


def test_sites_name_the_declaration_and_the_call(tmp_path: Path) -> None:
    found = a11y(tmp_path, KOTLIN)
    assert [f.anchor for f in found] == [
        'Prices: Text ( String . format ( "%.2f" , total ) , maxLines = 1 )',
        'Prices: Text ( String . format ( "%.0f" , total ) , maxLines = 1 )',
        'Totals: Text ( String . format ( "%.2f" , total ) , maxLines = 1 )',
    ]
    assert len({fingerprint(f) for f in found}) == 3


def test_inserted_lines_and_layout_keep_every_fingerprint(tmp_path: Path) -> None:
    before = [fingerprint(f) for f in a11y(tmp_path, KOTLIN)]
    edited = KOTLIN.replace("package app\n", "package app\n\nimport a.b\nimport c.d\n")
    edited = edited.replace("    Column {\n", "    val label = 1\n    Column {\n        Spacer()\n")
    edited = edited.replace(CLIPPED, CLIPPED.replace(", maxLines", ",\n            maxLines"))
    after = a11y(tmp_path, edited)
    assert [f.location.line for f in after] != [6, 7, 13]
    assert [fingerprint(f) for f in after] == before


def test_renaming_the_declaration_changes_the_fingerprint(tmp_path: Path) -> None:
    before = [fingerprint(f) for f in a11y(tmp_path, KOTLIN)]
    after = [fingerprint(f) for f in a11y(tmp_path, KOTLIN.replace("Totals", "Sums"))]
    assert before[:2] == after[:2]
    assert before[2] != after[2]


def test_identical_sites_in_one_declaration_are_ranked(tmp_path: Path) -> None:
    text = f"@Composable\nfun A() {{\n    {CLIPPED}\n    {CLIPPED}\n    {CLIPPED}\n}}\n"
    found = a11y(tmp_path, text)
    anchors = [f.anchor or "" for f in found]
    assert anchors[1] == f"{anchors[0]} #2"
    assert anchors[2] == f"{anchors[0]} #3"


def test_a_suppressed_site_keeps_the_rank_of_the_next_one(tmp_path: Path) -> None:
    plain = f"fun A() {{\n    {CLIPPED}\n    {CLIPPED}\n}}\n"
    suppressed = plain.replace(
        f"    {CLIPPED}\n    ", f"    {CLIPPED} // i18n-gates: ignore A001 -- fixed width\n    ", 1
    )
    last = fingerprint(a11y(tmp_path, plain)[1])
    assert [fingerprint(f) for f in a11y(tmp_path, suppressed)] == [last]


def test_swift_sites(tmp_path: Path) -> None:
    text = """import SwiftUI

struct Card: View {
    var body: some View {
        VStack {
            Text("A").font(.system(size: 13))
            Text("B").frame(height: 44)
        }
    }
}

extension Card.Style {
    static let caption = Font.system(size: 12)
}
"""
    found = a11y(tmp_path, text, name="ios/Card.swift", toml='swiftui = "ios"')
    assert [(f.rule, f.anchor) for f in found] == [
        ("A004", "Card.body: system ( size : 13 )"),
        ("A002", "Card.body: frame ( height : 44 )"),
        ("A004", "Card.Style: system ( size : 12 )"),
    ]


def test_entries_matching_nothing_are_told_apart(tmp_path: Path) -> None:
    found = a11y(tmp_path, KOTLIN, toml='compose = ["app", "none", "gone/*.kt"]')
    g002 = [f for f in found if f.rule == "G002"]
    assert [f.anchor for f in g002] == ["compose: gone/*.kt", "compose: none"]
    assert len({fingerprint(f) for f in g002}) == 2


def declarations(text: str, language: Language, marker: str = "MARK") -> list[str]:
    """The declaration path of each ``MARK`` name in ``text``."""
    source = Source("a", tokenize(text, language), language)
    return [
        source.declaration(index)
        for index, token in enumerate(source.tokens)
        if token.text == marker
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("class A(val x: Int) { fun b() { MARK } }", ["A.b"]),
        ("fun <T> A.b(x: T) = Column { MARK }", ["A.b"]),
        ("enum class E { X; fun f() { MARK } }", ["E.f"]),
        ("class A { companion object { MARK } }", ["A"]),
        ("object : Callback { MARK }", [""]),
        ("val (a, b) = pair { MARK }", [""]),
        ("x.let { MARK }", [""]),
        ("class A { init { MARK } }", ["A.init"]),
        ("fun f() {\n    val x = 1\n    Column { MARK }\n}", ["f"]),
        ("fun f() {\n    val x by remember { MARK }\n}", ["f.x"]),
        ("fun f(\n    a: Int,\n): Int\n{ MARK }", ["f"]),
        ("fun f(): Modifier =\n    composed { MARK }", ["f"]),
        ("abstract fun f()\nColumn { MARK }", [""]),
        ("run { MARK }\nfun <T", [""]),
    ],
)
def test_kotlin_declarations(text: str, expected: list[str]) -> None:
    assert declarations(text, "kotlin") == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("struct A: View { var body: some View { MARK } }", ["A.body"]),
        ("extension A.B { func f() { MARK } }", ["A.B.f"]),
        ("class A { class func f() { MARK } }", ["A.f"]),
        ("struct A { init(x: Int) { MARK } }", ["A.init"]),
        ("func f() { if let x = y { MARK } }", ["f"]),
        ("func f() { guard let x = y else { MARK } }", ["f"]),
        ("func f() { do { } catch let error { MARK } }", ["f"]),
        ("func f() { self.init { MARK } }", ["f"]),
    ],
)
def test_swift_declarations(text: str, expected: list[str]) -> None:
    assert declarations(text, "swift") == expected
