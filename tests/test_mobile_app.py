"""The reference project: Android, web (ICU) and backend (Go template) catalogs whose defects
cover the placeholder, language and quality rules.

Set ``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite the reference outputs after a deliberate
change, then review the diff.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from i18n_gates import cli

FIXTURE = Path(__file__).parent / "fixtures" / "mobile-app"


def run(capsys: pytest.CaptureFixture[str], config: Path, *arguments: str) -> tuple[int, str, str]:
    code = cli.main(["check", "--config", str(config), *arguments])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"mobile-app.{name}"
    if os.environ.get("I18N_GATES_UPDATE_REFERENCES"):
        reference.write_text(actual, encoding="utf-8", newline="\n")
    assert actual == reference.read_text(encoding="utf-8")


def test_text_output(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, FIXTURE / "i18n-gates.toml")
    assert (code, err) == (1, "")
    compare("txt", out)


def test_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, FIXTURE / "i18n-gates.toml", "--format", "json")
    assert (code, err) == (1, "")
    document = json.loads(out)
    document["tool"]["version"] = "<version>"
    compare("json", json.dumps(document, indent=2) + "\n")


def test_fix_corrects_the_romanian_cedillas_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "mobile-app"
    shutil.copytree(FIXTURE, project)
    romanian = project / "android" / "res" / "values-ro" / "strings.xml"
    before = romanian.read_bytes()
    code, out, err = run(capsys, project / "i18n-gates.toml", "--fix")
    assert code == 1
    assert err == "i18n-gates: fixed 4 findings in 1 file\n"
    assert " I301 " not in out
    expected = before
    for wrong, right in (("ş", "ș"), ("ţ", "ț")):
        expected = expected.replace(wrong.encode(), right.encode())
    assert romanian.read_bytes() == expected
    for path in FIXTURE.rglob("*"):
        copy = project / path.relative_to(FIXTURE)
        if path.is_file() and copy != romanian:
            assert copy.read_bytes() == path.read_bytes(), path
