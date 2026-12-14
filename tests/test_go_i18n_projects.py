"""Real Go projects that localize with go-i18n: the example of go-i18n itself and the
AutoMuteUs Discord bot, whose TOML message files are read as go-i18n reads them (see
fixtures/go-i18n-projects/NOTICE.md).

Every finding is a defect of the real data, kept as found:

- I201: the example's Spanish plurals have ``one`` and ``other`` but no ``many``. go-i18n's own
  plural rules (``internal/plural/rule_gen.go``, generated from CLDR) give Spanish ``one``,
  ``many`` and ``other``, so ``goi18n merge`` lists ``many`` to translate, and a count of a
  million makes the localizer fail with "message has no plural form".
- I001 and I002: AutoMuteUs translations come from Crowdin and lag behind ``active.en.toml``.
  Four source messages are missing from French, Japanese and Russian, and the three
  translations hold ``commands.stats.reset.button.cancel``, which the source does not have.
- I404 (warning): the English ``PremiumDescriptionDaysRemaining`` starts with a space: the bot
  inserts it into ``PremiumDescription`` through ``{{.DaysString}}``, a concatenation that
  leaves each translation to guess the spacing; Japanese drops the space.

Set ``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite the reference outputs after a deliberate
change, then review the diff.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from i18n_gates import cli
from i18n_gates.formats import SourceFile
from i18n_gates.formats.go_i18n import read

FIXTURE = Path(__file__).parent / "fixtures" / "go-i18n-projects"


def run(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str, str]:
    code = cli.main(["check", "--config", str(FIXTURE / "i18n-gates.toml"), *arguments])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"go-i18n-projects.{name}"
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
    found = json.loads(out)["findings"]
    assert sorted({finding["rule"] for finding in found}) == ["I001", "I002", "I201", "I404"]
    # Every placeholder of every translation matches its source: none is reported.
    assert not [finding for finding in found if finding["rule"].startswith("I1")]


def test_the_example_reads_as_plurals_and_plain_messages() -> None:
    path = FIXTURE / "example" / "active.es.toml"
    (catalog,) = read(SourceFile("active.es.toml", path.read_bytes(), "es"))
    assert sorted(catalog.messages) == ["HelloPerson"]
    assert sorted(catalog.families) == ["MyUnreadEmails", "PersonUnreadEmails"]
    assert list(catalog.families["MyUnreadEmails"].forms) == ["one", "other"]
    assert catalog.findings == []
