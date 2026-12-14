"""A real gettext project: Django's own catalogs in English, French, Polish, Russian, Arabic,
Japanese and Brazilian Portuguese (see ``fixtures/po-django/NOTICE.md``).

The English catalog leaves every ``msgstr`` empty, as Django ships it: gettext shows the
``msgid``, which is the source text. Every finding is a defect of the real data, kept as found:

- I001: the Arabic catalog leaves ``Ready`` (context ``Task``) untranslated, so an Arabic user
  reads the English word.
- I201: the Brazilian Portuguese header still says ``nplurals=2; plural=(n > 1);`` while its
  plural entries carry three forms. gettext never selects the third one, and CLDR 49 selects
  ``many`` for a million, which this rule cannot reach: Django updated the French header for
  that reason, not this one.
- I404 (warning): the Polish ``Enter a valid %(protocol)s address.`` ends with a space its
  source does not have.
- I401 (warning): the French ``Enter a valid date/time.`` is much longer than its source.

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
from i18n_gates.formats import SourceFile
from i18n_gates.formats.po import read

FIXTURE = Path(__file__).parent / "fixtures" / "po-django"
LOCALE = "django/conf/locale/{}/LC_MESSAGES/django.po"


def run(capsys: pytest.CaptureFixture[str], config: Path, *arguments: str) -> tuple[int, str, str]:
    code = cli.main(["check", "--config", str(config), *arguments])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"po-django.{name}"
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
    rules = sorted({finding["rule"] for finding in json.loads(out)["findings"]})
    assert rules == ["I001", "I201", "I401", "I404"]


def read_locale(locale: str, tag: str, *, is_source: bool = False) -> dict[str, object]:
    path = LOCALE.format(locale)
    (catalog,) = read(SourceFile(path, (FIXTURE / path).read_bytes(), tag, is_source))
    return {
        "messages": {key: message.value for key, message in catalog.messages.items()},
        "families": {
            key: {name: form.value for name, form in family.forms.items()}
            for key, family in catalog.families.items()
        },
        "syntaxes": sorted({str(message.syntax) for message in catalog.messages.values()}),
    }


def test_the_english_source_reads_as_its_msgids() -> None:
    english = read_locale("en", "en", is_source=True)
    messages = english["messages"]
    assert isinstance(messages, dict)
    assert messages["abbrev. month|May"] == "May"
    assert messages["Task|Ready"] == "Ready"
    assert english["families"] == {
        "Ensure that there are no more than %(max)s digit in total.": {
            "one": "Ensure that there are no more than %(max)s digit in total.",
            "other": "Ensure that there are no more than %(max)s digits in total.",
        },
        "Ensure this value has at least %(limit_value)d character (it has %(show_value)d).": {
            "one": "Ensure this value has at least %(limit_value)d character (it has "
            "%(show_value)d).",
            "other": "Ensure this value has at least %(limit_value)d characters (it has "
            "%(show_value)d).",
        },
    }
    assert english["syntaxes"] == ["None", "python-brace", "python-percent"]


@pytest.mark.parametrize(
    ("locale", "tag", "categories"),
    [
        ("fr", "fr", ["one", "many", "other"]),
        ("pl", "pl", ["one", "few", "many", "other"]),
        ("ru", "ru", ["one", "few", "many", "other"]),
        ("ar", "ar", ["zero", "one", "two", "few", "many", "other"]),
        ("ja", "ja", ["other"]),
        ("pt_BR", "pt-BR", ["one", "other", "msgstr[2]"]),
    ],
)
def test_translations_name_their_forms_after_cldr(
    locale: str, tag: str, categories: list[str]
) -> None:
    families = read_locale(locale, tag)["families"]
    assert isinstance(families, dict)
    assert {tuple(forms) for forms in families.values()} == {tuple(categories)}


def test_a_lost_python_format_argument_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "po-django"
    shutil.copytree(FIXTURE, project)
    french = project / LOCALE.format("fr")
    text = french.read_text(encoding="utf-8")
    lost = text.replace("une adresse %(protocol)s valide", "une adresse valide")
    assert lost != text
    french.write_text(lost, encoding="utf-8")
    _, out, _ = run(capsys, project / "i18n-gates.toml")
    (line,) = (line for line in out.splitlines() if " I102 " in line)
    assert line == (
        f"{LOCALE.format('fr')}:43:9  error  I102  "
        '"Enter a valid %(protocol)s address." lost %(protocol)s of its source'
    )
