"""Real Flutter projects: the gen_l10n example of the Flutter documentation and the Flutter
Gallery, whose ARB files are read as gen_l10n reads them (see fixtures/arb-flutter/NOTICE.md).

Every finding is a defect of the real data, kept as found:

- I001: the example's Spanish file translates one message of five; gen_l10n falls back on
  English for the four others, so a Spanish user reads English.
- I004: the Gallery's ``intl_en.arb`` writes ``shrineProductChambrayShirt`` and its metadata
  twice (lines 2725 and 2757 of the original); the second silently replaces the first.
- I201: the plurals write ``=0`` and ``=1`` instead of the CLDR categories. In English, Polish
  and Arabic these exact matches name every integer of the categories they replace, so nothing
  is reported there. In Russian they do not: 21, 31… select ``one``, which is missing, so 21
  reads "21 пересадки" instead of "21 пересадка"; French has no ``many`` branch for a million.
- I401 (warning): two translations more than one and a half times as long as their source.

Set ``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite the reference outputs after a deliberate
change, then review the diff.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from i18n_gates import cli

FIXTURE = Path(__file__).parent / "fixtures" / "arb-flutter"


def run(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str, str]:
    code = cli.main(["check", "--config", str(FIXTURE / "i18n-gates.toml"), *arguments])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"arb-flutter.{name}"
    if os.environ.get("I18N_GATES_UPDATE_REFERENCES"):
        reference.write_text(actual, encoding="utf-8", newline="\n")
    assert actual == reference.read_text(encoding="utf-8")


def test_text_output(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys)
    assert (code, err) == (1, "")
    compare("txt", out)


def test_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, "--format", "json")
    assert (code, err) == (1, "")
    document = json.loads(out)
    document["tool"]["version"] = "<version>"
    compare("json", json.dumps(document, indent=2) + "\n")
    rules = sorted({finding["rule"] for finding in json.loads(out)["findings"]})
    assert rules == ["I001", "I004", "I201", "I401"]
