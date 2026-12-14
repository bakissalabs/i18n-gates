"""The GitHub Action script: its report, job summary and outputs, as a runner would see them."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("i18n_gates_action", ROOT / "action" / "run.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


action = _load()


@pytest.fixture
def runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The variables of a runner, with the step files in a temporary folder."""
    monkeypatch.chdir(ROOT)
    return {
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "octo/app",
        "GITHUB_SHA": "0123abc",
    }


def _outputs(environ: dict[str, str]) -> dict[str, str]:
    lines = Path(environ["GITHUB_OUTPUT"]).read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines)


def _summary(environ: dict[str, str]) -> str:
    return Path(environ["GITHUB_STEP_SUMMARY"]).read_text(encoding="utf-8")


def test_findings_fail_the_step_with_annotations_summary_and_sarif(
    runner: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sarif = tmp_path / "reports" / "i18n.sarif"
    runner |= {
        "INPUT_WORKING_DIRECTORY": str(FIXTURES / "four-surfaces"),
        "INPUT_SARIF_FILE": str(sarif),
    }
    assert action.run(runner) == 1
    log = capsys.readouterr()
    assert log.out.count("::error ") == 8
    assert log.out.count("::warning ") == 2
    assert log.err == ""
    assert _outputs(runner) == {
        "exit-code": "1",
        "errors": "8",
        "warnings": "2",
        "sarif-file": str(sarif.resolve()),
    }
    summary = _summary(runner)
    assert summary.startswith("### i18n-gates: 8 errors and 2 warnings\n")
    assert summary.count("\n| error | ") == 8
    assert summary.count("\n| warning | ") == 2
    assert (
        "[backend/i18n/fr-FR.json:3]"
        "(https://github.com/octo/app/blob/0123abc/backend/i18n/fr-FR.json#L3)"
    ) in summary
    document = json.loads(sarif.read_text(encoding="utf-8"))
    assert len(document["runs"][0]["results"]) == 10


def test_a_clean_project_passes(runner: dict[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    runner["INPUT_WORKING_DIRECTORY"] = str(FIXTURES / "action-clean")
    assert action.run(runner) == 0
    assert capsys.readouterr().out == "i18n-gates: no problems found.\n"
    assert _outputs(runner) == {"exit-code": "0", "errors": "0", "warnings": "0"}
    assert _summary(runner) == "### i18n-gates: no problems found\n"


def test_the_options_reach_the_command_line(runner: dict[str, str]) -> None:
    seen: list[list[str]] = []

    def main(arguments: list[str]) -> int:
        seen.append(list(arguments))
        if "json" in arguments:
            sys.stdout.write('{"summary": {"errors": 0, "warnings": 0}, "findings": []}')
        return 0

    runner |= {
        "INPUT_CONFIG": "ci/i18n.toml",
        "INPUT_GATES": "i18n,a11y",
        "INPUT_BASELINE": "ci/known.json",
        "INPUT_FORMAT": "text",
        "INPUT_STRICT": "True",
        "INPUT_PREVIEW": "true",
    }
    assert action.run(runner, main) == 0
    options = [
        "--config", "ci/i18n.toml", "--gate", "i18n,a11y", "--baseline", "ci/known.json",
        "--strict", "--preview",
    ]  # fmt: skip
    assert seen == [
        ["check", "--format", "text", *options],
        ["check", "--format", "json", *options],
    ]


def test_a_check_that_cannot_run_says_so(
    runner: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    runner |= {
        "INPUT_WORKING_DIRECTORY": str(FIXTURES / "action-clean"),
        "INPUT_CONFIG": "missing.toml",
    }
    assert action.run(runner) == 2
    assert "missing.toml" in capsys.readouterr().err
    assert _outputs(runner) == {"exit-code": "2"}
    assert _summary(runner).startswith("### i18n-gates could not run (exit code 2)\n")


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("INPUT_FORMAT", "html", "format must be one of text, json"),
        ("INPUT_STRICT", "yes", "strict must be true or false, not 'yes'"),
    ],
)
def test_a_bad_input_is_a_usage_error(
    runner: dict[str, str], capsys: pytest.CaptureFixture[str], name: str, value: str, message: str
) -> None:
    runner[name] = value
    assert action.run(runner) == 2
    assert capsys.readouterr().out.startswith(f"::error title=i18n-gates::{message}")
    assert _outputs(runner) == {"exit-code": "2"}


def test_without_runner_files_the_action_still_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    assert action.run({"INPUT_WORKING_DIRECTORY": str(FIXTURES / "action-clean")}) == 0


def _finding(**changes: Any) -> dict[str, Any]:
    finding = {
        "rule": "I001",
        "slug": "missing-key",
        "severity": "error",
        "path": "web/fr.json",
        "line": 4,
        "message": '"a" is missing',
        "docs": "https://example.com/I001.md",
    }
    return finding | changes


def _document(*findings: dict[str, Any]) -> dict[str, Any]:
    errors = sum(finding["severity"] == "error" for finding in findings)
    return {
        "summary": {"errors": errors, "warnings": len(findings) - errors},
        "findings": list(findings),
    }


def test_catalog_text_cannot_inject_markup_into_the_summary() -> None:
    message = '"x" is <img src=y onerror=z> | *bold* [link](u) `code`\nnext'
    summary = action.summary(_document(_finding(message=message)), {})
    row = summary.splitlines()[-1]
    assert row == (
        "| error | [I001](https://example.com/I001.md) missing-key | web/fr.json:4 | "
        '"x" is &lt;img src=y onerror=z&gt; \\| \\*bold\\* \\[link\\](u) \\`code\\` next |'
    )


def test_a_long_message_is_cut_and_a_whole_file_finding_has_no_line() -> None:
    environ = {"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r"}
    environ["GITHUB_SHA"] = "1"
    finding = _finding(line=None, path="app/i18n-gates.toml", message="m" * 400)
    row = action.summary(_document(finding), environ).splitlines()[-1]
    assert "[app/i18n-gates.toml](https://github.com/o/r/blob/1/app/i18n-gates.toml)" in row
    assert f"| {'m' * (action.MESSAGE_LIMIT - 1)}… |" in row


def test_a_path_outside_the_repository_has_no_link() -> None:
    environ = {"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r"}
    environ["GITHUB_SHA"] = "1"
    row = action.summary(_document(_finding(path="../x.json")), environ).splitlines()[-1]
    assert "| ../x.json:4 |" in row


def test_the_summary_lists_a_bounded_number_of_findings() -> None:
    findings = [_finding(severity="warning")] * (action.SUMMARY_LIMIT + 2)
    summary = action.summary(_document(*findings), {})
    assert summary.startswith("### i18n-gates: 0 errors and 502 warnings\n")
    assert summary.count("\n| warning | ") == action.SUMMARY_LIMIT
    assert summary.endswith("\nAnd 2 more findings: run `i18n-gates check` for the full list.\n")


def test_one_finding_is_singular() -> None:
    summary = action.summary(_document(_finding()), {})
    assert summary.startswith("### i18n-gates: 1 error and 0 warnings\n")


def test_a_missing_working_directory_is_a_usage_error(
    runner: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner["INPUT_WORKING_DIRECTORY"] = str(tmp_path / "nowhere")
    assert action.run(runner) == 2
    assert capsys.readouterr().out.startswith("::error title=i18n-gates::working-directory ")
    assert _outputs(runner) == {"exit-code": "2"}
