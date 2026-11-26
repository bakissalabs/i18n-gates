"""The a11y gate: what it reads, what it reports at file level, and how a finding is suspended.

The fixture project ``fixtures/a11y/project`` marks each line a rule must report with an
``expect: <rule>`` comment; its reference output is ``fixtures/a11y/project.txt``. Set
``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite it after a deliberate change, then review the diff.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from i18n_gates import cli, config, runner
from i18n_gates.gates import Project
from i18n_gates.model import Finding

FIXTURES = Path(__file__).parent / "fixtures" / "a11y"
PROJECT = FIXTURES / "project"
CONFIG = PROJECT / "i18n-gates.toml"
_EXPECT = re.compile(r"expect: ([AG]\d{3})")


def write(root: Path, files: dict[str, str | bytes]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="")


def check(
    root: Path, a11y: str, files: dict[str, str | bytes], *, preview: bool = True
) -> list[str]:
    """Run the a11y gate; render each finding as ``location rule message``."""
    write(root, files)
    settings = config.parse(f"version = 1\n[a11y]\n{a11y}\n")
    findings = runner.run(settings, Project(root, "i18n-gates.toml"), ["a11y"], preview=preview)
    return [render(finding) for finding in findings]


def render(finding: Finding) -> str:
    return f"{finding.location} {finding.rule} {finding.message}"


def rules_at(lines: list[str]) -> list[str]:
    """Keep the location and rule of rendered findings."""
    return [" ".join(line.split()[:2]) for line in lines]


CLIPPED = 'Text(String.format("%.2f", total), maxLines = 1)\n'
CLIPPED_AT = "A001 numeric text is clipped"

# ------------------------------------------------------------------ reference project


def test_reference_output(capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(["check", "--config", str(CONFIG), "--gate", "a11y", "--preview"])
    captured = capsys.readouterr()
    assert captured.err == ""
    assert code == cli.FINDINGS
    reference = FIXTURES / "project.txt"
    if os.environ.get("I18N_GATES_UPDATE_REFERENCES"):
        reference.write_text(captured.out, encoding="utf-8", newline="\n")
    assert captured.out == reference.read_text(encoding="utf-8")


def test_no_message_names_a_line() -> None:
    """The position carries the line: a message that names one goes stale with every edit."""
    settings = config.load(CONFIG)
    findings = runner.run(settings, Project(PROJECT, "i18n-gates.toml"), ["a11y"], preview=True)
    assert findings
    assert [f.message for f in findings if re.search(r"\bline \d", f.message)] == []


def test_every_marked_line_is_reported_and_nothing_else() -> None:
    settings = config.load(CONFIG)
    findings = runner.run(settings, Project(PROJECT, "i18n-gates.toml"), ["a11y"], preview=True)
    expected: set[tuple[str, int, str]] = set()
    for path in sorted(PROJECT.rglob("*")):
        if path.suffix in (".kt", ".swift"):
            relative = path.relative_to(PROJECT).as_posix()
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                expected.update((relative, number, rule) for rule in _EXPECT.findall(line))
    found = {
        (finding.location.path, finding.location.line, finding.rule)
        for finding in findings
        if finding.location.path != "i18n-gates.toml"
    }
    assert found == expected
    assert {finding.rule for finding in findings} == {
        "A001",
        "A002",
        "A003",
        "A004",
        "G001",
        "G002",
    }


def test_preview_rules_need_the_flag_or_a_rules_entry(tmp_path: Path) -> None:
    fixed = 'Text("Label", modifier = Modifier.height(24.dp))\n'
    files: dict[str, str | bytes] = {"a/Main.kt": CLIPPED + fixed}
    assert rules_at(check(tmp_path, 'compose = "a"', files, preview=False)) == [
        "a/Main.kt:1:1 A001"
    ]
    assert rules_at(
        check(tmp_path, 'compose = "a"\n[rules]\nA002 = "warn"', files, preview=False)
    ) == ["a/Main.kt:1:1 A001", "a/Main.kt:2:35 A002"]


# ---------------------------------------------------------------------------- sources


def test_a_directory_is_read_recursively_and_other_files_are_ignored(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'compose = "app"',
        {"app/src/deep/Main.kt": CLIPPED, "app/Main.java": CLIPPED, "app/b.kts": CLIPPED},
    )
    assert rules_at(found) == ["app/src/deep/Main.kt:1:1 A001"]


def test_a_file_pattern_is_read_as_a_pattern(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {"ui/A.kt": CLIPPED, "ui/sub/B.kt": CLIPPED, "C.kt": CLIPPED}
    assert rules_at(check(tmp_path, 'compose = "ui/*.kt"', files)) == ["ui/A.kt:1:1 A001"]
    assert rules_at(check(tmp_path, 'compose = "C.kt"', files)) == ["C.kt:1:1 A001"]


def test_each_file_is_read_once_when_two_entries_match_it(tmp_path: Path) -> None:
    found = check(tmp_path, 'compose = ["ui", "ui/*.kt"]', {"ui/A.kt": CLIPPED})
    assert rules_at(found) == ["ui/A.kt:1:1 A001"]


def test_an_entry_that_reads_nothing_is_g002(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'compose = ["android/app/src/main/java", "ui"]\nswiftui = "ios/*.swift"',
        {"ui/notes.txt": "Text(x)", "ios/View.kt": CLIPPED},
    )
    assert found == [
        'i18n-gates.toml G002 a11y.compose: no Kotlin file matches "android/app/src/main/java"',
        'i18n-gates.toml G002 a11y.compose: no Kotlin file matches "ui"',
        'i18n-gates.toml G002 a11y.swiftui: no Swift file matches "ios/*.swift"',
    ]


def test_test_sources_are_not_read(tmp_path: Path) -> None:
    files: dict[str, str | bytes] = {
        "app/src/test/java/A.kt": CLIPPED,
        "app/src/androidTest/java/B.kt": CLIPPED,
        "shared/src/commonTest/kotlin/D.kt": CLIPPED,
        "shared/src/commonMain/kotlin/contest/E.kt": CLIPPED,
        "lib/src/latest/kotlin/F.kt": CLIPPED,
        "app/src/main/java/C.kt": CLIPPED,
        "ios/AppTests/V.swift": "let f = Font.system(size: 12)\n",
        "ios/App/ViewTests.swift": "let f = Font.system(size: 12)\n",
        "ios/App/Contest.swift": "let f = Font.system(size: 12)\n",
    }
    found = check(tmp_path, 'compose = ["app", "shared", "lib"]\nswiftui = "ios"', files)
    assert rules_at(found) == [
        "app/src/main/java/C.kt:1:1 A001",
        "ios/App/Contest.swift:1:14 A004",
        "lib/src/latest/kotlin/F.kt:1:1 A001",
        "shared/src/commonMain/kotlin/contest/E.kt:1:1 A001",
    ]


def test_an_entry_of_test_sources_only_says_so(tmp_path: Path) -> None:
    found = check(tmp_path, 'compose = "app/src/test"', {"app/src/test/java/A.kt": CLIPPED})
    assert found == ['i18n-gates.toml G002 a11y.compose: only test sources match "app/src/test"']


def test_invalid_utf8_is_g001_at_its_position(tmp_path: Path) -> None:
    found = check(tmp_path, 'compose = "a"', {"a/Main.kt": b'val a = 1\nval b = "\xe9"\n'})
    assert found == ["a/Main.kt:2:10 G001 invalid UTF-8 byte 0xe9"]


def test_a_source_the_tokenizer_cannot_read_is_g001_at_its_position(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'compose = "a"\nswiftui = "b"',
        {"a/Main.kt": 'val ok = 1\nval s = "unterminated\n' + CLIPPED, "b/V.swift": "}\n"},
    )
    assert rules_at(found) == ["a/Main.kt:2:9 G001", "b/V.swift:1:1 G001"]


def test_crlf_and_a_byte_order_mark_keep_positions(tmp_path: Path) -> None:
    source = "﻿// header\r\nfun a() {\r\n    " + CLIPPED.replace("\n", "\r\n") + "}\r\n"
    found = check(tmp_path, 'compose = "a"', {"a/Main.kt": source})
    assert rules_at(found) == ["a/Main.kt:3:5 A001"]
    swift = "struct V {\r\n  var body: some View {\r\n    Text(t)\r\n      .padding()\r\n"
    swift += "      .frame(height: 44)\r\n  }\r\n}\r\n"
    assert rules_at(check(tmp_path, 'swiftui = "b"', {"b/V.swift": swift})) == [
        "b/V.swift:5:8 A002"
    ]


# ------------------------------------------------------------------------ suppression


@pytest.mark.parametrize(
    "source",
    [
        CLIPPED.rstrip() + " // i18n-gates: ignore A001 -- at most two digits\n",
        "// i18n-gates: ignore A001 -- at most two digits\n" + CLIPPED,
        "// i18n-gates: ignore A002, A001 -- at most two digits\n" + CLIPPED,
        "// i18n-gates: ignore a001 -- at most two digits\n\n" + CLIPPED,
    ],
    ids=["same-line", "line-above", "several-rules", "blank-line-between"],
)
def test_a_suppression_with_a_reason_suspends_the_site(tmp_path: Path, source: str) -> None:
    assert check(tmp_path, 'compose = "a"', {"a/Main.kt": source}) == []


def test_a_suppression_without_a_reason_suspends_nothing_and_says_so(tmp_path: Path) -> None:
    source = "fun a() {\n    // i18n-gates: ignore A001\n    " + CLIPPED + "}\n"
    [finding] = check(tmp_path, 'compose = "a"', {"a/Main.kt": source})
    assert finding.startswith(f"a/Main.kt:3:5 {CLIPPED_AT}")
    assert finding.endswith(
        '; its suppression gives no reason, so it suspends nothing: write "-- <reason>"'
    )
    trailing = CLIPPED.rstrip() + " // i18n-gates: ignore A001 --\n"
    [finding] = check(tmp_path, 'compose = "a"', {"a/Main.kt": trailing})
    assert "its suppression gives no reason" in finding


def test_a_suppression_of_another_rule_or_line_suspends_nothing(tmp_path: Path) -> None:
    other_rule = "// i18n-gates: ignore A002 -- not this rule\n" + CLIPPED
    other_line = CLIPPED + "// i18n-gates: ignore A001 -- the line below\nval x = 1\n"
    above_code = "// i18n-gates: ignore A001 -- for the next code\nval x = 1\n" + CLIPPED
    for source in (other_rule, other_line, above_code):
        [finding] = check(tmp_path, 'compose = "a"', {"a/Main.kt": source})
        assert CLIPPED_AT in finding
        assert "suppression" not in finding


def test_a_comment_alone_above_suspends_a_multiline_call_at_its_anchor(tmp_path: Path) -> None:
    source = (
        "// i18n-gates: ignore A001 -- capped upstream\n"
        'Text(\n    text = "%d".format(count),\n    maxLines = 1,\n)\n'
    )
    assert check(tmp_path, 'compose = "a"', {"a/Main.kt": source}) == []


def test_suppression_is_per_site_not_per_file(tmp_path: Path) -> None:
    source = (
        "fun a() {\n"
        "    Modifier.clearAndSetSemantics { contentDescription = d }.clickable { }"
        " // i18n-gates: ignore A003 -- decorative\n"
        "    Modifier.clearAndSetSemantics { contentDescription = d }.clickable { }\n"
        "}\n"
    )
    assert rules_at(check(tmp_path, 'compose = "a"', {"a/Main.kt": source})) == [
        "a/Main.kt:3:14 A003"
    ]


def test_swift_suppression(tmp_path: Path) -> None:
    source = (
        "// i18n-gates: ignore A004 -- the watch face is fixed\n"
        "let a = Font.system(size: 12)\n"
        "let b = Font.system(size: 12)\n"
    )
    assert rules_at(check(tmp_path, 'swiftui = "a"', {"a/V.swift": source})) == [
        "a/V.swift:3:14 A004"
    ]


# ------------------------------------------------------------- strings and comments


@pytest.mark.parametrize(
    ("language", "code"),
    [
        ("kotlin", 'Text(String.format("%.2f", total), maxLines = 1)'),
        ("kotlin", "Text(title, Modifier.height(24.dp))"),
        ("kotlin", "Modifier.clearAndSetSemantics { contentDescription = d }.clickable { }"),
        ("swift", "Text(title).padding().frame(height: 44)"),
        ("swift", "Text(title).font(.system(size: 12))"),
    ],
    ids=["A001", "A002-compose", "A003", "A002-swiftui", "A004"],
)
def test_strings_and_comments_are_skipped(tmp_path: Path, language: str, code: str) -> None:
    entry, name = (
        ('compose = "a"', "a/Main.kt") if language == "kotlin" else ('swiftui = "a"', "a/V.swift")
    )
    reported = check(tmp_path, entry, {name: f"{code}\n"})
    assert len(reported) == 1, reported
    quoted = code.replace('"', '\\"')
    hidden = f'// {code}\n/* {code}\n   {code} */\nval s = "{quoted}"\nval raw = """\n{code}\n"""\n'
    if language == "swift":
        hidden = hidden.replace("val ", "let ")
    assert check(tmp_path, entry, {name: hidden}) == []


def test_preview_code_is_not_reported(tmp_path: Path) -> None:
    kotlin = (
        '@Preview(name = "dark")\n@PreviewLightDark\n@Composable\nprivate fun APreview() {\n'
        f"    {CLIPPED}}}\n"
        "@Composable\nfun Shown(@PreviewParameter(P::class) p: P) {\n"
        f"    {CLIPPED}}}\n"
    )
    swift = (
        '#Preview("dark") {\n  Text(t).font(.system(size: 12))\n}\n'
        "struct V_Previews: PreviewProvider {\n  static var previews: some View {\n"
        "    Text(t).font(.system(size: 12))\n  }\n}\n"
        "let shown = Font.system(size: 12)\n"
    )
    found = check(
        tmp_path, 'compose = "a"\nswiftui = "b"', {"a/Main.kt": kotlin, "b/V.swift": swift}
    )
    assert rules_at(found) == ["a/Main.kt:9:5 A001", "b/V.swift:9:18 A004"]


@pytest.mark.parametrize(
    ("kotlin", "reported"),
    [
        ("@Preview\n@Composable\ninternal fun P() {\n    CLIPPED}\n", False),
        ("@Preview\nval p = 1\nfun shown() {\n    CLIPPED}\n", True),
        ("class A {\n    @Preview\n    fun p() = Unit\n}\nfun shown() {\n    CLIPPED}\n", True),
    ],
)
def test_preview_functions(tmp_path: Path, kotlin: str, reported: bool) -> None:
    found = check(tmp_path, 'compose = "a"', {"a/Main.kt": kotlin.replace("CLIPPED", CLIPPED)})
    assert bool(found) is reported


def test_a_preview_macro_without_a_body(tmp_path: Path) -> None:
    swift = "#Preview\nlet f = Font.system(size: 12)\n"
    assert rules_at(check(tmp_path, 'swiftui = "a"', {"a/V.swift": swift})) == [
        "a/V.swift:2:14 A004"
    ]


def test_configured_numeric_text(tmp_path: Path) -> None:
    source = (
        "Text(money(total), maxLines = 1)\n"
        'Text("money(total)", maxLines = 1)\n'
        "Text(name, maxLines = 1, modifier = Modifier.semantics { d = money(total) })\n"
    )
    entry = "compose = \"a\"\nnumeric-text = ['\\bmoney\\(']"
    assert rules_at(check(tmp_path, entry, {"a/Main.kt": source})) == ["a/Main.kt:1:1 A001"]
