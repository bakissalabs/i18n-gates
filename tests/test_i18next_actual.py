"""A real i18next project: Actual Budget's catalogs, with English, German, French, Polish and
Russian plural families and ``{{}}`` interpolations (see ``fixtures/i18next-actual/NOTICE.md``).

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
from i18n_gates.formats.i18next import read

FIXTURE = Path(__file__).parent / "fixtures" / "i18next-actual"
CONFIG = FIXTURE / "i18n-gates.toml"


def run(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str, str]:
    code = cli.main(["check", "--config", str(CONFIG), *arguments])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"i18next-actual.{name}"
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


def test_the_only_errors_are_a_genuine_translated_variable_name(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The Russian translator translated the variable name itself: "{{процент}}" instead of
    # "{{percent}}". i18next finds no "процент" among the arguments of t() and leaves the
    # placeholder as text, so the percentage never shows. A genuine defect of the project.
    _, out, _ = run(capsys)
    errors = [line for line in out.splitlines() if "  error  " in line]
    assert errors == [
        'locale/ru.json:83:37  error  I101  "(decreased by {{percent}}%)" has {{процент}}, '
        "which its source does not have",
        'locale/ru.json:83:37  error  I102  "(decreased by {{percent}}%)" lost {{percent}} '
        "of its source",
    ]


def test_plural_families_follow_the_cldr_categories_of_each_locale() -> None:
    forms: dict[str, set[tuple[str, ...]]] = {}
    for locale in ("en", "de", "fr", "pl", "ru"):
        path = FIXTURE / "locale" / f"{locale}.json"
        (catalog,) = read(SourceFile(path.name, path.read_bytes(), locale))
        assert not catalog.findings
        assert not any(key.endswith(("_one", "_other")) for key in catalog.messages)
        forms[locale] = {tuple(family.forms) for family in catalog.families.values()}
    assert forms == {
        "en": {("one", "other")},
        "de": {("one", "other")},
        "fr": {("one", "many", "other")},
        "pl": {("one", "few", "many")},
        "ru": {("one", "few", "many")},
    }
