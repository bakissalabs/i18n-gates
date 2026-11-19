from __future__ import annotations

import json
import re
import sys
import types
from pathlib import Path

import pytest

from i18n_gates import config, runner
from i18n_gates.gates import Project
from i18n_gates.gates import i18n as i18n_gate
from i18n_gates.gates.i18n import quality
from i18n_gates.placeholders import SYNTAXES, Parsed, Placeholder, Syntax

ENABLE_I402 = '[rules]\nI402 = "warn"\n'
TIMES = "\N{MULTIPLICATION SIGN}"


@pytest.fixture(autouse=True)
def only_quality(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the quality checks alone, so that each test shows only what they report."""
    monkeypatch.setattr(i18n_gate, "CHECKS", (quality.check,))


def check(
    tmp_path: Path,
    catalogs: dict[str, dict[str, str]],
    i18n: str = "",
    *,
    rules: str = "",
    surface: str = "",
) -> list[str]:
    """Run the i18n gate on ``{locale}.json`` catalogs, rendering each finding on one line."""
    for locale, messages in catalogs.items():
        (tmp_path / f"{locale}.json").write_text(
            json.dumps(messages, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    settings = config.parse(
        f'version = 1\n{rules}[i18n]\nsource-locale = "en"\n{i18n}\n'
        f'[[i18n.surfaces]]\nname = "app"\nformat = "json"\nfiles = "{{locale}}.json"\n{surface}\n'
    )
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    return [f"{f.location} {f.severity} {f.rule} {f.message}" for f in findings]


def test_the_module_declares_its_rules() -> None:
    assert quality.RULES == ("I401", "I402", "I404")


def test_nothing_is_compared_without_a_source_catalog(tmp_path: Path) -> None:
    found = check(tmp_path, {"fr": {"a": "A very long title that goes on and on "}})
    assert found == [
        'i18n-gates.toml error G002 surface "app": no catalog for the source locale en'
    ]


# ------------------------------------------------------------------------------- I401


def test_a_translation_much_longer_than_its_source(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"title": "Delete account", "body": "Delete account"},
            "fr": {"title": "Supprimer définitivement le compte", "body": "Supprimer le compte"},
        },
    )
    assert found == [
        f'fr.json:2:13 warning I401 "title" is 2.5{TIMES} its source (34 characters for 14): '
        "check that it fits on screen"
    ]


def test_the_ratio_is_a_strict_limit_shown_rounded_up(tmp_path: Path) -> None:
    source = "x" * 20
    found = check(
        tmp_path,
        {"en": {"at": source, "over": source}, "fr": {"at": "y" * 32, "over": "y" * 33}},
    )
    assert found == [
        f'fr.json:3:12 warning I401 "over" is 1.7{TIMES} its source (33 characters for 20): '
        "check that it fits on screen"
    ]


def test_a_short_source_is_not_measured(tmp_path: Path) -> None:
    found = check(tmp_path, {"en": {"ok": "Done"}, "fr": {"ok": "C'est terminé, merci"}})
    assert found == []


def test_length_ratio_options(tmp_path: Path) -> None:
    catalogs = {
        "en": {"ok": "Done", "title": "Delete account"},
        "fr": {"ok": "C'est terminé", "title": "Supprimer définitivement le compte"},
    }
    assert check(tmp_path, catalogs, "length-ratio = 3") == []
    assert check(tmp_path, catalogs, "length-ratio = 3\nlength-ratio-min-length = 0") == [
        f'fr.json:2:10 warning I401 "ok" is 3.3{TIMES} its source (13 characters for 4): '
        "check that it fits on screen"
    ]


# ------------------------------------------------------------------------------- I402


def test_an_untranslated_value_is_off_by_default(tmp_path: Path) -> None:
    assert check(tmp_path, {"en": {"a": "Dashboard"}, "fr": {"a": "Dashboard"}}) == []


def test_an_untranslated_value(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {"en": {"a": "Dashboard", "b": "Settings"}, "fr": {"a": "Dashboard", "b": "Réglages"}},
        rules=ENABLE_I402,
    )
    assert found == [
        'fr.json:2:9 warning I402 "a" is identical to its source (en); translate it or add it '
        "to untranslated-allow"
    ]


def test_a_variant_of_the_source_language_may_keep_its_values(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {"en": {"a": "Dashboard"}, "en-GB": {"a": "Dashboard"}},
        rules=ENABLE_I402,
    )
    assert found == []


def test_allowed_values_brand_names_and_values_without_letters(tmp_path: Path) -> None:
    catalogs = {
        "en": {"ok": "OK", "brand": "Acme", "count": "42", "dash": "—", "percent": "100 %"},
        "de": {"ok": "OK", "brand": "Acme", "count": "42", "dash": "—", "percent": "100 %"},
    }
    reported = [line.split('"')[1] for line in check(tmp_path, catalogs, rules=ENABLE_I402)]
    assert reported == ["ok", "brand"]
    options = 'untranslated-allow = ["OK"]\nbrand-names = ["Acme"]'
    assert check(tmp_path, catalogs, options, rules=ENABLE_I402) == []


def _parse_brace(text: str) -> Parsed:
    return Parsed(
        tuple(
            Placeholder(match[1], match[0], match.start())
            for match in re.finditer(r"\{(\w+)\}", text)
        )
    )


def test_a_lone_placeholder_has_no_letter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("fake_brace_syntax")
    module.parse = _parse_brace  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fake_brace_syntax", module)
    monkeypatch.setitem(
        SYNTAXES, "python-brace", Syntax("python-brace", "fake_brace_syntax", "brace fields")
    )
    catalogs = {
        "en": {"alone": "{count}", "pair": "{done}/{total}", "text": "{count} files"},
        "fr": {"alone": "{count}", "pair": "{done}/{total}", "text": "{count} files"},
    }
    found = check(tmp_path, catalogs, rules=ENABLE_I402, surface='placeholders = "python-brace"')
    assert found == [
        'fr.json:4:12 warning I402 "text" is identical to its source (en); translate it or add '
        "it to untranslated-allow"
    ]


# ------------------------------------------------------------------------------- I404


def test_a_trailing_line_break_the_source_does_not_have(tmp_path: Path) -> None:
    found = check(tmp_path, {"en": {"a": "Total:"}, "fr": {"a": "Total :\n"}})
    assert found == [
        'fr.json:2:9 warning I404 "a" ends with "\\n" where its source ends with "": '
        "a trace of concatenation"
    ]


def test_edge_whitespace_compares_exactly(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"nbsp": " km", "same": " of ", "both": "Hello"},
            "fr": {"nbsp": "\N{NO-BREAK SPACE}km", "same": " de ", "both": "\tBonjour  "},
        },
    )
    assert found == [
        'fr.json:2:12 warning I404 "nbsp" starts with "\\xa0" where its source starts with " ": '
        "a trace of concatenation",
        'fr.json:4:12 warning I404 "both" starts with "\\t" where its source starts with "" and '
        'ends with "  " where its source ends with "": a trace of concatenation',
    ]


def test_blank_values_are_left_to_i003(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {"en": {"a": "Save", "b": "  "}, "fr": {"a": " ", "b": "Enregistrer les modifications"}},
        "length-ratio-min-length = 0",
        rules=ENABLE_I402,
    )
    assert found == []


# ------------------------------------------------------------------------------- plurals


def test_a_plural_form_is_compared_with_the_same_category(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"files.one": "One file", "files.other": "{n} files"},
            "de": {"files.one": "Eine Datei", "files.other": "{n} files"},
        },
        rules=ENABLE_I402,
    )
    assert found == [
        'de.json:3:19 warning I402 "files.other" is identical to its source (en); translate it '
        "or add it to untranslated-allow"
    ]


def test_a_category_the_source_lacks_is_compared_with_other(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"files.one": "One file left", "files.other": "{n} files"},
            "ru": {"files.one": "{n} файл", "files.few": "{n} files", "files.many": "{n} файлов "},
        },
        rules=ENABLE_I402,
    )
    assert found == [
        'ru.json:3:17 warning I402 "files.few" is identical to its source (en); translate it '
        "or add it to untranslated-allow",
        'ru.json:4:18 warning I404 "files.many" ends with " " where its source ends with "": '
        "a trace of concatenation",
    ]


def test_without_other_a_category_is_compared_with_the_longest_form(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"seats.zero": "No seat", "seats.one": "One seat left"},
            "pl": {"seats.few": "One seat left", "seats.many": "No seat"},
        },
        rules=ENABLE_I402,
    )
    assert found == [
        'pl.json:2:17 warning I402 "seats.few" is identical to its source (en); translate it '
        "or add it to untranslated-allow"
    ]


def test_the_length_of_a_category_the_source_lacks_is_measured_against_the_longest_form(
    tmp_path: Path,
) -> None:
    found = check(
        tmp_path,
        {
            "en": {"files.one": "One file was removed", "files.other": "{n} files removed"},
            "ru": {
                "files.few": "Удалено {n} файла из папки",
                "files.many": "Удалено {n} файлов из папки, которая была выбрана",
            },
        },
    )
    assert found == [
        f'ru.json:3:18 warning I401 "files.many" is 2.5{TIMES} its source (49 characters for 20): '
        "check that it fits on screen"
    ]


def test_a_key_plain_on_one_side_and_plural_on_the_other_is_skipped(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"a": "Dashboard", "b.one": "Dashboard", "b.other": "Dashboards"},
            "fr": {"a.one": "Dashboard", "a.other": "Dashboards", "b": "Dashboard"},
        },
        rules=ENABLE_I402,
    )
    assert found == []


def test_icu_plurals_are_not_measured(tmp_path: Path) -> None:
    source = "{n, plural, one {# day left} other {# days left}}"
    longer = "{n, plural, one {# dzień} few {# dni zostały} many {# dni zostało} other {# dnia}}"
    found = check(
        tmp_path,
        {
            "en": {"a": source, "b": "Open the app"},
            "pl": {"a": longer, "b": "Otwórz aplikację teraz"},
        },
        surface='placeholders = "icu"',
    )
    assert [line.split(" ")[2] for line in found] == ["I401"]
    assert '"b"' in found[0]
