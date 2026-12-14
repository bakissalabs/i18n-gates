"""The Apple reference project: a String Catalog synced by Xcode, and a legacy project whose
``.strings`` (UTF-16, as genstrings writes it) and ``.stringsdict`` files sit in ``.lproj``
folders. Their defects cover every reader and the i18n rules that apply to Apple catalogs.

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

FIXTURE = Path(__file__).parent / "fixtures" / "apple-app"
CATALOG = "App/Localizable.xcstrings"


def run(capsys: pytest.CaptureFixture[str], config: Path, *arguments: str) -> tuple[int, str, str]:
    code = cli.main(["check", "--config", str(config), *arguments])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"apple-app.{name}"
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


def catalog_project(tmp_path: Path, text: str) -> Path:
    """A project whose only surface is one String Catalog, with source locale en."""
    (tmp_path / "App").mkdir()
    (tmp_path / CATALOG).write_text(text, encoding="utf-8")
    config = tmp_path / "i18n-gates.toml"
    config.write_text(
        'version = 1\n[i18n]\nsource-locale = "en"\n'
        f'[[i18n.surfaces]]\nname = "app"\nformat = "xcstrings"\nfiles = "{CATALOG}"\n',
        encoding="utf-8",
    )
    return config


def test_a_catalog_in_another_source_language_is_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = catalog_project(
        tmp_path,
        '{\n  "sourceLanguage" : "fr",\n  "strings" : {\n    "Panier" : {\n\n    }\n  },\n'
        '  "version" : "1.0"\n}\n',
    )
    code, out, _ = run(capsys, config)
    assert code == 1
    assert 'i18n-gates.toml  error  G002  surface "app": no catalog for the source locale en' in out


def test_an_unreadable_catalog_is_reported_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = catalog_project(tmp_path, '{\n  "sourceLanguage" : "en",\n')
    code, out, _ = run(capsys, config)
    assert code == 1
    assert out.count("  G00") == 1
    assert f"{CATALOG}:3:1  error  G001" in out


def test_fix_corrects_a_value_the_source_copies_under_a_variant_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The source catalog compares the French iPhone variant with its default value, which it
    # copies under the variant key: one written value, two messages, one fix.
    config = catalog_project(
        tmp_path,
        "{\n"
        '  "sourceLanguage" : "ro",\n'
        '  "strings" : {\n'
        '    "Continue" : {\n'
        '      "localizations" : {\n'
        '        "fr" : {\n'
        '          "variations" : {\n'
        '            "device" : {\n'
        '              "iphone" : {\n'
        '                "stringUnit" : {\n'
        '                  "state" : "translated",\n'
        '                  "value" : "Touchez"\n'
        "                }\n"
        "              },\n"
        '              "other" : {\n'
        '                "stringUnit" : {\n'
        '                  "state" : "translated",\n'
        '                  "value" : "Continuer"\n'
        "                }\n"
        "              }\n"
        "            }\n"
        "          }\n"
        "        },\n"
        '        "ro" : {\n'
        '          "stringUnit" : {\n'
        '            "state" : "translated",\n'
        '            "value" : "Continuaţi"\n'
        "          }\n"
        "        }\n"
        "      }\n"
        "    }\n"
        "  },\n"
        '  "version" : "1.0"\n'
        "}\n",
    )
    config.write_text(config.read_text(encoding="utf-8").replace('"en"', '"ro"'), encoding="utf-8")
    code, _, err = run(capsys, config, "--fix")
    assert err == "i18n-gates: fixed 1 finding in 1 file\n"
    assert code == 0
    assert '"value" : "Continuați"' in (tmp_path / CATALOG).read_text(encoding="utf-8")


def test_the_tables_of_one_locale_merge_their_plural_families(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for locale in ("en", "fr"):
        folder = tmp_path / f"{locale}.lproj"
        source = FIXTURE / "Legacy" / "Resources" / f"{locale}.lproj" / "Localizable.stringsdict"
        folder.mkdir()
        shutil.copyfile(source, folder / "Localizable.stringsdict")
        renamed = source.read_text(encoding="utf-8").replace("cart.", "checkout.")
        (folder / "Checkout.stringsdict").write_text(renamed, encoding="utf-8")
    config = tmp_path / "i18n-gates.toml"
    config.write_text(
        'version = 1\n[i18n]\nsource-locale = "en"\n[[i18n.surfaces]]\nname = "plurals"\n'
        'format = "stringsdict"\nfiles = "{locale}.lproj/*.stringsdict"\n',
        encoding="utf-8",
    )
    _, out, _ = run(capsys, config)
    assert out.count("  I201  ") == 2
    assert 'fr.lproj/Checkout.stringsdict:9:3  error  I201  "checkout.items"' in out
