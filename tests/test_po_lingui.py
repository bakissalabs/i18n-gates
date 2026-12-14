"""A real Lingui project: the Next.js example of js-lingui, whose gettext catalogs hold ICU
messages (see ``fixtures/po-lingui/NOTICE.md``).

Lingui fills the source catalog's ``msgstr`` with its ``msgid``, leaves ``Plural-Forms``
empty, and generates a ``pseudo.po`` pseudo-locale, which is not a locale and is not read.
Every finding is a defect of the real data, kept as found:

- I201: the Spanish plural has ``one`` and ``other`` but not ``many``, which CLDR 49 selects
  for a million ("1 millón de programadores").
- I401 (warning): the Spanish ``Translation Demo`` is much longer than its source.

Set ``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite the reference outputs after a deliberate
change, then review the diff.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from i18n_gates import cli

FIXTURE = Path(__file__).parent / "fixtures" / "po-lingui"


def run(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str, str]:
    code = cli.main(["check", "--config", str(FIXTURE / "i18n-gates.toml"), *arguments])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"po-lingui.{name}"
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
    assert rules == ["I201", "I401"]
