from __future__ import annotations

import dataclasses
import io
import json
import runpy
import sys
from pathlib import Path

import pytest

from i18n_gates import __version__, cli, gates, rules
from i18n_gates.model import Finding, Location
from i18n_gates.report import text as text_report

CONFIG = """
version = 1
[i18n]
source-locale = "en"
[[i18n.surfaces]]
name = "web"
format = "json"
files = "{locale}.json"
"""


def project(tmp_path: Path, catalogs: dict[str, str], config: str = CONFIG) -> Path:
    (tmp_path / "i18n-gates.toml").write_text(config, encoding="utf-8")
    for locale, text in catalogs.items():
        (tmp_path / f"{locale}.json").write_text(text, encoding="utf-8")
    return tmp_path / "i18n-gates.toml"


def test_clean_project_exits_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(tmp_path, {"en": '{"a": "A"}', "fr": '{"a": "A fr"}'})
    assert cli.main(["check", "--config", str(path)]) == cli.OK
    assert capsys.readouterr().out == "No problems found.\n"


def test_check_is_the_default_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    project(tmp_path, {"en": '{"a": "A"}', "fr": "{}"})
    monkeypatch.chdir(tmp_path)
    assert cli.main([]) == cli.FINDINGS
    out = capsys.readouterr().out
    assert "fr.json  error  G002  no key in the fr catalog" in out
    assert out.endswith("Found 2 errors and 0 warnings.\n")
    assert cli.main(["--format", "json"]) == cli.FINDINGS
    assert json.loads(capsys.readouterr().out)["summary"] == {"errors": 2, "warnings": 0}


def test_strict_fails_on_warnings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(
        tmp_path, {"en": '{"a": "A"}', "fr": '{"a": ""}'}, CONFIG + '\n[rules]\nI003 = "warn"\n'
    )
    assert cli.main(["check", "--config", str(path)]) == cli.OK
    assert "fr.json:1:7  warning  I003" in capsys.readouterr().out
    assert cli.main(["check", "--config", str(path), "--strict"]) == cli.FINDINGS
    assert capsys.readouterr().out.endswith("Found 0 errors and 1 warning.\n")


def test_rule_turned_off(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(
        tmp_path, {"en": '{"a": "A"}', "fr": '{"a": ""}'}, CONFIG + '\n[rules]\nI003 = "off"\n'
    )
    assert cli.main(["check", "--config", str(path)]) == cli.OK
    capsys.readouterr()


def test_configuration_error_exits_two_with_a_suggestion(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = project(tmp_path, {}, CONFIG.replace("format =", "fromat ="))
    assert cli.main(["check", "--config", str(path)]) == cli.USAGE
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        f"{path}: i18n.surfaces[0].fromat: unknown key; did you mean 'format'?\n"
        f"{path}: i18n.surfaces[0]: missing required key 'format'\n"
    )


def test_missing_configuration(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "i18n-gates.toml"
    assert cli.main(["check", "--config", str(path)]) == cli.USAGE
    assert "not found; create it or pass --config" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("gate", "message"),
    [
        ("i18m", "unknown gate 'i18m'; did you mean 'i18n'?"),
        ("zzz", "unknown gate 'zzz'\n"),
        (",", "--gate needs at least one gate name"),
        ("a11y", "gate 'a11y' is not configured; add its section to the configuration"),
    ],
)
def test_gate_selection_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], gate: str, message: str
) -> None:
    path = project(tmp_path, {"en": '{"a": "A"}'})
    assert cli.main(["check", "--config", str(path), "--gate", gate]) == cli.USAGE
    assert message in capsys.readouterr().err


def test_gate_selection(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(tmp_path, {"en": '{"a": "A"}'})
    assert cli.main(["check", "--config", str(path), "--gate", " i18n ,"]) == cli.OK
    capsys.readouterr()


def test_preview_rules_need_the_flag_or_a_rules_entry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    preview = dataclasses.replace(rules.BY_ID["I003"], maturity=rules.Maturity.PREVIEW)
    monkeypatch.setitem(rules.BY_ID, "I003", preview)
    path = project(tmp_path, {"en": '{"a": "A"}', "fr": '{"a": ""}'})
    assert cli.main(["check", "--config", str(path)]) == cli.OK
    assert cli.main(["check", "--config", str(path), "--preview"]) == cli.FINDINGS
    path.write_text(CONFIG + '\n[rules]\nI003 = "error"\n', encoding="utf-8")
    assert cli.main(["check", "--config", str(path)]) == cli.FINDINGS
    capsys.readouterr()


def test_bad_command_line_exits_two(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["check", "--format", "xml"]) == cli.USAGE
    assert "invalid choice: 'xml'" in capsys.readouterr().err


def test_version_and_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--version"]) == cli.OK
    assert capsys.readouterr().out == f"i18n-gates {__version__} (CLDR 49)\n"
    assert cli.main(["--help"]) == cli.OK
    assert "Without a command, i18n-gates runs check." in capsys.readouterr().out


def test_internal_error_exits_three(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_arguments: object) -> list[object]:
        raise RuntimeError("boom")

    monkeypatch.setattr(gates.Gate, "load", lambda _self: explode)
    path = project(tmp_path, {"en": '{"a": "A"}'})
    assert cli.main(["check", "--config", str(path)]) == cli.INTERNAL
    err = capsys.readouterr().err
    assert f"i18n-gates {__version__}: internal error. Please report it at {cli.ISSUES_URL}" in err
    assert "RuntimeError: boom" in err


def test_color_only_on_a_terminal_without_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    monkeypatch.delenv("NO_COLOR", raising=False)
    assert cli.color_enabled(Terminal())
    assert not cli.color_enabled(io.StringIO())
    monkeypatch.setenv("NO_COLOR", "1")
    assert not cli.color_enabled(Terminal())
    monkeypatch.setenv("NO_COLOR", "")
    assert cli.color_enabled(Terminal())


def test_explain_shows_the_packaged_page(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "rule_page", lambda rule_id: f"# {rule_id} · page\n\nBody.\n")
    assert cli.main(["explain", "missing-key"]) == cli.OK
    assert capsys.readouterr().out == (
        "# I001 · page\n\nBody.\n\n"
        "https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I001.md\n"
    )


def test_explain_without_packaged_pages(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.rule_page("I001") is None  # a source checkout ships no rules_docs
    assert cli.main(["explain", "a001"]) == cli.OK
    out = capsys.readouterr().out
    assert out.startswith("# A001 compose-clipped-number\n\nDefault: error, preview.\n")
    assert cli.main(["explain", "I001"]) == cli.OK
    assert "Default: error.\n" in capsys.readouterr().out


def test_explain_unknown_rule(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["explain", "mising-key"]) == cli.USAGE
    assert capsys.readouterr().err == (
        "i18n-gates: error: unknown rule 'mising-key'; did you mean I001?\n"
    )
    assert cli.main(["explain", "zzzzzz"]) == cli.USAGE
    assert capsys.readouterr().err == "i18n-gates: error: unknown rule 'zzzzzz'\n"


def test_text_colors() -> None:
    finding = Finding("I003", "empty", Location("a.json", 1, 2), severity=rules.Severity.WARNING)
    rendered = text_report.render([finding], color=True)
    assert "\033[1ma.json:1:2\033[0m  \033[33mwarning\033[0m  \033[2mI003\033[0m  empty" in rendered


def test_python_dash_m(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["i18n-gates", "--version"])
    with pytest.raises(SystemExit) as caught:
        runpy.run_module("i18n_gates", run_name="__main__")
    assert caught.value.code == cli.OK
    assert capsys.readouterr().out == f"i18n-gates {__version__} (CLDR 49)\n"
