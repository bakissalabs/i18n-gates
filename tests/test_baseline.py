"""The baseline file, the baseline command, and a check that fails only on new findings."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

import pytest

from i18n_gates import __version__, baseline, cli, config, rules
from i18n_gates.gates import i18n as i18n_gate
from i18n_gates.gates.i18n import language
from i18n_gates.model import Finding, Location

CONFIG = """version = 1

[i18n]
source-locale = "en"

[[i18n.surfaces]]
name = "web"
format = "json"
files = "{locale}.json"
"""

CONSTANTS = """
[[constants.sets]]
name = "codes"
sources = [{ name = "go", files = "codes.go" }, { name = "kotlin", files = "Codes.kt" }]
"""

A11Y = """
[a11y]
compose = "android"
swiftui = "ios"
"""

CLIPPED = 'Text(String.format("%.2f", total), maxLines = 1)'
KOTLIN = f"""package app

@Composable
fun Prices(total: Double) {{
    {CLIPPED}
}}
"""
SWIFT = """import SwiftUI

struct Card: View {
    var body: some View {
        Text("A").font(.system(size: 13))
    }
}
"""


def write(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def project(root: Path, en: str, fr: str, extra: str = "") -> Path:
    write(root, {"i18n-gates.toml": CONFIG + extra, "en.json": en, "fr.json": fr})
    return root / "i18n-gates.toml"


TWO_MISSING = ('{\n  "a": "A",\n  "b": "B",\n  "c": "C"\n}\n', '{\n  "a": "A fr"\n}\n')


def record(path: Path, *options: str) -> int:
    return cli.main(["baseline", "--config", str(path), *options])


def check(path: Path, *options: str) -> int:
    return cli.main(["check", "--config", str(path), *options])


# --------------------------------------------------------------------------- the module


def finding(rule: str = "I001", line: int = 1, key: str = "a", path: str = "fr.json") -> Finding:
    return Finding(rule, f"{key} at {line}", Location(path, line, 1), "web", "fr", key)


def test_entries_count_each_fingerprint_and_keep_the_first_message() -> None:
    found = [finding(line=9), finding(line=3), finding(key="b"), finding("I002", path="a.json")]
    grouped = baseline.entries(found)
    assert [(e.path, e.rule, e.count, e.message) for e in grouped[:1]] == [
        ("a.json", "I002", 1, "a at 1")
    ]
    assert {e.message: (e.path, e.rule, e.count) for e in grouped[1:]} == {
        "a at 3": ("fr.json", "I001", 2),
        "b at 1": ("fr.json", "I001", 1),
    }
    assert [e.fingerprint for e in grouped[1:]] == sorted(e.fingerprint for e in grouped[1:])


def test_compare_counts_known_new_and_fixed() -> None:
    recorded = baseline.entries([finding(line=1), finding(line=2), finding(key="gone")])
    found = [finding(line=7), finding(line=5), finding(line=6), finding(key="new")]
    result = baseline.compare(found, recorded, lambda rule: True)
    assert [(f.key, f.location.line) for f in result.new] == [("new", 1), ("a", 7)]
    assert (result.known, result.fixed) == (2, 1)
    unchecked = baseline.compare(found, recorded, lambda rule: False)
    assert unchecked.fixed == 0


def test_unreadable_and_empty_catalogs_are_never_recorded_nor_hidden() -> None:
    broken = [finding("G001", key="x"), finding("G002", key="y")]
    assert baseline.entries([*broken, finding()]) == baseline.entries([finding()])
    by_hand = [
        baseline.Entry(baseline.fingerprint(f), 1, f.rule, f.location.path, f.message)
        for f in broken
    ]
    assert baseline.merge([], by_hand, lambda rule: False) == []
    result = baseline.compare(broken, by_hand, lambda rule: True)
    assert (result.new, result.known, result.fixed) == (broken, 0, 0)


def test_the_file_is_deterministic_and_round_trips(tmp_path: Path) -> None:
    found = [finding(key="é"), finding(key="b", line=2), finding(key="b", line=4)]
    path = tmp_path / "b.json"
    baseline.write(path, baseline.entries(found), version="9.9")
    text = path.read_bytes()
    baseline.write(path, baseline.entries(list(reversed(found))), version="9.9")
    assert path.read_bytes() == text
    assert text.isascii()
    assert text.endswith(b"}\n")
    assert b"\r" not in text
    document = json.loads(text)
    assert document["schema"] == baseline.SCHEMA_VERSION
    assert document["tool"] == {"name": "i18n-gates", "version": "9.9"}
    assert list(document["findings"][0]) == ["fingerprint", "count", "rule", "path", "message"]
    assert baseline.load(path) == baseline.entries(found)


def test_scope_follows_gates_preview_and_severities() -> None:
    settings = config.parse(CONFIG + CONSTANTS + '\n[rules]\nI003 = "off"\n')
    every = baseline.scope(settings, ["i18n", "constants"], preview=False)
    assert every("I001")
    assert every("C001")
    assert every("G001")
    assert not every("I003")  # turned off
    assert not every("Z999")  # unknown to this version
    i18n_only = baseline.scope(settings, ["i18n"], preview=False)
    assert i18n_only("I001")
    assert not i18n_only("C001")
    assert not i18n_only("G001")


def test_scope_of_preview_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    preview = dataclasses.replace(rules.BY_ID["I003"], maturity=rules.Maturity.PREVIEW)
    monkeypatch.setitem(rules.BY_ID, "I003", preview)
    settings = config.parse(CONFIG)
    assert not baseline.scope(settings, ["i18n"], preview=False)("I003")
    assert baseline.scope(settings, ["i18n"], preview=True)("I003")
    named = config.parse(CONFIG + '\n[rules]\nI003 = "warn"\n')
    assert baseline.scope(named, ["i18n"], preview=False)("I003")


# ------------------------------------------------------------------------- the commands


def test_record_then_check_is_clean(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(tmp_path, *TWO_MISSING)
    assert check(path) == cli.FINDINGS
    capsys.readouterr()
    assert record(path) == cli.OK
    file = tmp_path / baseline.BASELINE_FILE
    assert capsys.readouterr().out == f"Recorded 2 findings in {file}.\n"
    document = json.loads(file.read_text(encoding="utf-8"))
    assert document["tool"]["version"] == __version__
    assert [(e["rule"], e["path"], e["count"]) for e in document["findings"]] == [
        ("I001", "en.json", 1),
        ("I001", "en.json", 1),
    ]
    assert check(path) == cli.OK
    captured = capsys.readouterr()
    assert captured.out == "No problems found.\n"
    assert captured.err == f"i18n-gates: 2 known findings hidden by the baseline {file}\n"


def test_a_new_finding_fails_while_known_ones_stay_hidden(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = project(tmp_path, *TWO_MISSING)
    record(path)
    write(tmp_path, {"en.json": TWO_MISSING[0].replace('"c": "C"', '"c": "C",\n  "d": "D"')})
    capsys.readouterr()
    assert check(path) == cli.FINDINGS
    out = capsys.readouterr().out
    assert '"d" is missing from fr' in out
    assert '"b"' not in out
    assert '"c"' not in out
    assert out.endswith("Found 1 error and 0 warnings.\n")


@pytest.mark.parametrize(("platform", "quote"), [("linux", "'"), ("win32", '"')])
def test_the_suggested_command_is_quoted_for_its_shell(
    monkeypatch: pytest.MonkeyPatch, platform: str, quote: str
) -> None:
    spaced, plain = Path("my app") / "i18n-gates.toml", Path("ci") / "known.json"
    options = argparse.Namespace(config=spaced, gate=None, preview=False, baseline=plain)
    monkeypatch.setattr(sys, "platform", platform)
    assert cli._record_command(options) == (
        f"i18n-gates baseline --config {quote}{spaced}{quote} --baseline {plain}"
    )


def test_a_fixed_finding_is_noticed_on_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = project(tmp_path, *TWO_MISSING)
    record(path)
    write(tmp_path, {"fr.json": '{\n  "a": "A fr",\n  "b": "B fr"\n}\n'})
    capsys.readouterr()
    assert check(path, "--format", "json") == cli.OK
    captured = capsys.readouterr()
    assert json.loads(captured.out)["findings"] == []
    file = tmp_path / baseline.BASELINE_FILE
    assert captured.err == (
        f"i18n-gates: 1 known finding hidden by the baseline {file}\n"
        f"i18n-gates: 1 finding recorded in {file} is fixed; run "
        f'"i18n-gates baseline --config {path}" to refresh it\n'
    )
    write(tmp_path, {"fr.json": '{"a": "A", "b": "B", "c": "C"}'})
    assert check(path) == cli.OK
    assert "2 findings recorded in" in capsys.readouterr().err


def test_a_broken_catalog_always_fails_the_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = project(tmp_path, *TWO_MISSING, extra=EMPTY_SURFACE)
    write(tmp_path, {"de.json": '{"a": "A",}', "admin/en.json": "{}"})
    assert record(path) == cli.OK
    file = tmp_path / baseline.BASELINE_FILE
    captured = capsys.readouterr()
    assert captured.out == f"Recorded 2 findings in {file}.\n"
    assert captured.err == (
        "i18n-gates: 2 findings of unreadable or empty catalogs (G001, G002) not recorded: "
        "check fails on them until they are fixed\n"
    )
    document = json.loads(file.read_text(encoding="utf-8"))
    assert [entry["rule"] for entry in document["findings"]] == ["I001", "I001"]
    assert check(path, "--format", "json") == cli.FINDINGS
    reported = json.loads(capsys.readouterr().out)["findings"]
    assert sorted((f["rule"], f["path"]) for f in reported) == [
        ("G001", "de.json"),
        ("G002", "admin/en.json"),
    ]


EMPTY_SURFACE = """
[[i18n.surfaces]]
name = "admin"
format = "json"
files = "admin/{locale}.json"
"""


def test_counts_are_a_multiset(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def source(count: int) -> str:
        return "package app\n\nfun Prices() {\n" + f"    {CLIPPED}\n" * count + "}\n"

    toml = 'version = 1\n[a11y]\ncompose = "android"\n'
    write(tmp_path, {"i18n-gates.toml": toml, "android/Prices.kt": source(2)})
    path = tmp_path / "i18n-gates.toml"
    assert record(path) == cli.OK
    assert "Recorded 2 findings" in capsys.readouterr().out
    write(tmp_path, {"android/Prices.kt": source(3)})
    assert check(path, "--format", "json") == cli.FINDINGS
    reported = json.loads(capsys.readouterr().out)["findings"]
    assert [(f["rule"], f["line"]) for f in reported] == [("A001", 6)]


def test_a_malformed_baseline_exits_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(tmp_path, *TWO_MISSING)
    file = tmp_path / baseline.BASELINE_FILE
    file.write_text("{\n  oops\n}\n", encoding="utf-8")
    assert check(path) == cli.USAGE
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        f"i18n-gates: error: {file}:2:3: the baseline is not valid JSON (Expecting property "
        f'name enclosed in double quotes); run "i18n-gates baseline --config {path}" to write '
        "it again\n"
    )
    assert record(path) == cli.OK
    assert "replacing an unreadable baseline" in capsys.readouterr().err
    assert check(path) == cli.OK


VALID = {"fingerprint": "0" * 32, "count": 1, "rule": "I001", "path": "fr.json", "message": "m"}


@pytest.mark.parametrize(
    ("document", "problem"),
    [
        ([], "not an i18n-gates baseline"),
        ({"findings": []}, "not an i18n-gates baseline"),
        ({"schema": 2, "findings": []}, "baseline schema 2 is not supported (this version reads"),
        ({"schema": True, "findings": []}, "baseline schema true is not supported"),
        ({"schema": 1}, '"findings" must be a list'),
        ({"schema": 1, "findings": [1]}, "findings[0]: must be an object"),
        (
            {"schema": 1, "findings": [{**VALID, "fingerprint": "A" * 32}]},
            'findings[0]: "fingerprint" must be 32 lowercase hexadecimal digits',
        ),
        ({"schema": 1, "findings": [{**VALID, "count": 0}]}, '"count" must be a positive'),
        ({"schema": 1, "findings": [{**VALID, "count": True}]}, '"count" must be a positive'),
        ({"schema": 1, "findings": [{**VALID, "rule": None}]}, '"rule" must be a string'),
        ({"schema": 1, "findings": [VALID, VALID]}, "findings[1]: the fingerprint of findings[0]"),
    ],
)
def test_baselines_that_are_not_valid(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], document: object, problem: str
) -> None:
    path = project(tmp_path, *TWO_MISSING)
    (tmp_path / baseline.BASELINE_FILE).write_text(json.dumps(document), encoding="utf-8")
    assert check(path) == cli.USAGE
    assert problem in capsys.readouterr().err


def test_unreadable_baselines(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(tmp_path, *TWO_MISSING)
    (tmp_path / "latin1.json").write_bytes(b'{"schema": 1, "\xe9": []}')
    assert check(path, "--baseline", str(tmp_path / "latin1.json")) == cli.USAGE
    assert "the baseline is not UTF-8 text" in capsys.readouterr().err
    (tmp_path / "folder").mkdir()
    assert check(path, "--baseline", str(tmp_path / "folder")) == cli.USAGE
    assert "cannot read the baseline" in capsys.readouterr().err
    assert record(path, "--baseline", str(tmp_path / "folder")) == cli.USAGE
    assert "cannot write the baseline" in capsys.readouterr().err


def test_no_baseline_reports_everything(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(tmp_path, *TWO_MISSING)
    record(path)
    capsys.readouterr()
    assert check(path, "--no-baseline") == cli.FINDINGS
    captured = capsys.readouterr()
    assert captured.out.endswith("Found 2 errors and 0 warnings.\n")
    assert captured.err == ""
    assert check(path, "--no-baseline", "--baseline", "x.json") == cli.USAGE
    assert "not allowed with argument" in capsys.readouterr().err


def test_a_baseline_elsewhere(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(tmp_path, *TWO_MISSING)
    other = tmp_path / "ci" / "known.json"
    other.parent.mkdir()
    assert record(path, "--baseline", str(other)) == cli.OK
    assert not (tmp_path / baseline.BASELINE_FILE).exists()
    assert check(path) == cli.FINDINGS  # the default file does not exist
    assert check(path, "--baseline", str(other)) == cli.OK
    capsys.readouterr()
    missing = tmp_path / "nowhere.json"
    assert check(path, "--gate", "i18n", "--preview", "--baseline", str(missing)) == cli.USAGE
    assert capsys.readouterr().err == (
        f'i18n-gates: error: {missing}: no such baseline; run "i18n-gates baseline --config '
        f'{path} --gate i18n --preview --baseline {missing}" to write it\n'
    )


def test_the_default_baseline_sits_next_to_the_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    project(tmp_path, *TWO_MISSING)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["baseline"]) == cli.OK
    assert capsys.readouterr().out == f"Recorded 2 findings in {baseline.BASELINE_FILE}.\n"
    assert cli.main([]) == cli.OK
    write(tmp_path, {"fr.json": '{"a": "A", "b": "B"}'})
    assert cli.main([]) == cli.OK
    assert 'run "i18n-gates baseline" to refresh it' in capsys.readouterr().err


def test_baseline_with_a_bad_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = project(tmp_path, *TWO_MISSING, extra="nonsense = 1\n")
    assert record(path) == cli.USAGE
    assert "nonsense" in capsys.readouterr().err
    path = project(tmp_path, *TWO_MISSING)
    assert record(path, "--gate", "a11y") == cli.USAGE
    assert "gate 'a11y' is not configured" in capsys.readouterr().err
    assert check(path, "--gate", "a11y") == cli.USAGE


def test_a_partial_run_keeps_and_ignores_the_other_rules(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = project(tmp_path, *TWO_MISSING, extra=CONSTANTS)
    write(
        tmp_path, {"codes.go": 'const A = "A"\nconst B = "B"\n', "Codes.kt": 'const val A = "A"\n'}
    )
    assert record(path) == cli.OK
    assert "Recorded 3 findings" in capsys.readouterr().out
    # The i18n findings are fixed; the constants entry is neither fixed nor dropped.
    write(tmp_path, {"fr.json": '{"a": "A", "b": "B", "c": "C"}'})
    assert check(path, "--gate", "i18n") == cli.OK
    assert "2 findings recorded in" in capsys.readouterr().err
    assert record(path, "--gate", "i18n") == cli.OK
    assert capsys.readouterr().out == (
        f"Recorded 0 findings in {tmp_path / baseline.BASELINE_FILE}; kept 1 finding of rules "
        "this run did not check.\n"
    )
    assert check(path) == cli.OK
    assert capsys.readouterr().err.startswith("i18n-gates: 1 known finding hidden")


def test_fix_applies_to_known_findings_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    if language.check not in i18n_gate.CHECKS:
        monkeypatch.setattr(i18n_gate, "CHECKS", (*i18n_gate.CHECKS, language.check))
    path = project(tmp_path, '{"a": "Settings"}', "{}")
    write(tmp_path, {"ro.json": '{"a": "Setări şi opţiuni"}'})
    (tmp_path / "fr.json").unlink()
    assert record(path) == cli.OK
    assert capsys.readouterr().out.startswith("Recorded 1 finding in")
    assert check(path) == cli.OK
    capsys.readouterr()
    assert check(path, "--fix") == cli.OK
    err = capsys.readouterr().err
    assert err.startswith("i18n-gates: fixed 1 finding in 1 file\n")
    assert "1 finding recorded in" in err
    assert "is fixed" in err
    assert "și" in (tmp_path / "ro.json").read_text(encoding="utf-8")


def test_inserted_lines_keep_every_finding_known(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = project(tmp_path, *TWO_MISSING, extra=CONSTANTS + A11Y)
    write(
        tmp_path,
        {
            "codes.go": 'const A = "A"\nconst B = "B"\n',
            "Codes.kt": 'const val A = "A"\n',
            "android/Prices.kt": KOTLIN,
            "ios/Card.swift": SWIFT,
        },
    )
    assert check(path, "--format", "json") == cli.FINDINGS
    before = json.loads(capsys.readouterr().out)["findings"]
    assert {f["rule"] for f in before} == {"I001", "C002", "A001", "A004"}
    assert record(path) == cli.OK
    capsys.readouterr()
    write(
        tmp_path,
        {
            "en.json": "\n\n" + TWO_MISSING[0].replace('"a": "A",', '"a": "A",\n\n'),
            "codes.go": '// codes\n\nconst Z0 = 1\nconst A = "A"\n\nconst B = "B"\n',
            "android/Prices.kt": KOTLIN.replace("package app\n", "package app\n\nimport x.y\n"),
            "ios/Card.swift": SWIFT.replace("import SwiftUI\n", "import SwiftUI\nimport Charts\n"),
        },
    )
    assert check(path, "--format", "json", "--no-baseline") == cli.FINDINGS
    after = json.loads(capsys.readouterr().out)["findings"]
    assert len(after) == len(before)
    assert all(a["line"] != b["line"] for a, b in zip(after, before, strict=True) if a["line"])
    assert check(path) == cli.OK
    captured = capsys.readouterr()
    assert captured.out == "No problems found.\n"
    assert captured.err == (
        f"i18n-gates: {len(before)} known findings hidden by the baseline "
        f"{tmp_path / baseline.BASELINE_FILE}\n"
    )


def test_help_names_the_baseline(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--help"]) == cli.OK
    assert "record the current findings" in capsys.readouterr().out
    assert cli.main(["baseline", "--help"]) == cli.OK
    out = capsys.readouterr().out
    assert "--baseline PATH" in out
    assert "--strict" not in out
    assert "--format" not in out
    assert cli.main(["check", "--help"]) == cli.OK
    assert "--no-baseline" in capsys.readouterr().out
