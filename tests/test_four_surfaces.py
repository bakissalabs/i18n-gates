"""The reference project: four JSON surfaces whose defects cover I001 to I006.

Set ``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite the reference outputs after a deliberate
change, then review the diff.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from i18n_gates import cli

FIXTURE = Path(__file__).parent / "fixtures" / "four-surfaces"
CONFIG = FIXTURE / "i18n-gates.toml"


def run(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str]:
    code = cli.main(["check", "--config", str(CONFIG), *arguments])
    captured = capsys.readouterr()
    assert captured.err == ""
    return code, captured.out


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"four-surfaces.{name}"
    if os.environ.get("I18N_GATES_UPDATE_REFERENCES"):
        reference.write_text(actual, encoding="utf-8", newline="\n")
    assert actual == reference.read_text(encoding="utf-8")


def test_text_output(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys)
    assert code == 1
    compare("txt", out)


def test_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys, "--format", "json")
    assert code == 1
    document = json.loads(out)
    document["tool"]["version"] = "<version>"
    compare("json", json.dumps(document, indent=2) + "\n")


def test_every_key_rule_is_reported_at_a_file_and_line(capsys: pytest.CaptureFixture[str]) -> None:
    _code, out = run(capsys, "--format", "json")
    findings = json.loads(out)["findings"]
    rules = {finding["rule"] for finding in findings}
    assert {"I001", "I002", "I003", "I004", "I005", "I006"} <= rules
    for finding in findings:
        if finding["rule"] != "I005" or finding["path"].endswith(".swift"):
            assert finding["line"] is not None, finding


def test_output_is_deterministic(capsys: pytest.CaptureFixture[str]) -> None:
    first = run(capsys)
    assert run(capsys) == first


def test_polish_family_without_other_is_not_read_as_orphan_keys(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _code, out = run(capsys, "--format", "json")
    polish = [finding for finding in json.loads(out)["findings"] if finding["locale"] == "pl-PL"]
    assert polish == []
