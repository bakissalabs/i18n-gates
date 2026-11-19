"""The reference project for the constants gate: one set in every language, one with expected.

Each language declares the shared error codes, lacks one of them and adds one of its own, so
that both rules are reported in every language. Set ``I18N_GATES_UPDATE_REFERENCES=1`` to
rewrite the reference outputs after a deliberate change, then review the diff.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from i18n_gates import cli

FIXTURE = Path(__file__).parent / "fixtures" / "constants"
CONFIG = FIXTURE / "i18n-gates.toml"

#: The file of each source of the error-codes set.
SOURCES = {
    "go": "backend/apperr/",
    "swift": "ios/Core/ServerError.swift",
    "kotlin": "android/core/ServerError.kt",
    "typescript": "web/src/errors.ts",
    "javascript": "admin/lib/errors.mjs",
    "dart": "flutter/lib/server_error.dart",
    "openapi": "api/openapi.yaml",
}


def run(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str]:
    code = cli.main(["check", "--config", str(CONFIG), "--gate", "constants", *arguments])
    captured = capsys.readouterr()
    assert captured.err == ""
    return code, captured.out


def findings(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    _code, out = run(capsys, "--format", "json")
    found: list[dict[str, Any]] = json.loads(out)["findings"]
    return found


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"constants.{name}"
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


@pytest.mark.parametrize("source", SOURCES)
def test_a_missing_and_an_extra_value_are_located_in_every_language(
    capsys: pytest.CaptureFixture[str], source: str
) -> None:
    found = [f for f in findings(capsys) if f["surface"] == "error-codes"]
    missing = [f for f in found if f["rule"] == "C001" and f'source "{source}" ' in f["message"]]
    assert len(missing) == 1, missing
    assert missing[0]["line"] is not None
    assert missing[0]["column"] is not None
    extra = [f for f in found if f["rule"] == "C002" and f["path"].startswith(SOURCES[source])]
    assert len(extra) == 1, extra
    assert extra[0]["line"] is not None
    assert extra[0]["column"] is not None
    assert f'only by source "{source}"' in extra[0]["message"]


def test_values_cited_in_comments_are_not_read(capsys: pytest.CaptureFixture[str]) -> None:
    keys = {finding["key"] for finding in findings(capsys)}
    assert "REMOVED_CODE" not in keys
    assert not {"NOT_A_DECLARATION", "NOT_CONST", "NOT_EXPORTED"} & keys


def test_declarations_with_an_end_of_line_comment_are_read(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Every source declares BUDGET_CLOSED followed by a comment: none reports it missing.
    keys = {finding["key"] for finding in findings(capsys)}
    assert "BUDGET_CLOSED" not in keys


def test_output_is_deterministic(capsys: pytest.CaptureFixture[str]) -> None:
    first = run(capsys)
    assert run(capsys) == first
