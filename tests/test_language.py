from __future__ import annotations

import json
from pathlib import Path

import pytest

from i18n_gates import config, runner
from i18n_gates.formats import FORMATS
from i18n_gates.gates import Project
from i18n_gates.gates import i18n as i18n_gate
from i18n_gates.gates.i18n import language, loader
from i18n_gates.model import Catalog, Location, Message, PluralFamily


@pytest.fixture(autouse=True)
def language_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the key and language checks alone, so that each test shows only what they report."""
    monkeypatch.setattr(i18n_gate, "CHECKS", (i18n_gate.keys.check, language.check))


SURFACE = '[[i18n.surfaces]]\nname = "app"\nformat = "json"\nfiles = "{locale}.json"\n'


def check(
    tmp_path: Path, catalogs: dict[str, object], i18n: str = "", source: str = "en"
) -> list[str]:
    """Run the i18n gate on ``<locale>.json`` catalogs; render ``location rule message``."""
    for locale, content in catalogs.items():
        (tmp_path / f"{locale}.json").write_text(
            json.dumps(content, ensure_ascii=False), encoding="utf-8"
        )
    settings = config.parse(f'version = 1\n[i18n]\nsource-locale = "{source}"\n{i18n}\n{SURFACE}')
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    return [f"{finding.location} {finding.rule} {finding.message}" for finding in findings]


def cedilla(key: str, letters: str, fixed: str, *, plural: bool = True) -> str:
    verb = "take" if plural else "takes"
    return (
        f'I301 "{key}": {letters} {verb} a comma below in Romanian ({fixed}), not a cedilla; '
        "i18n-gates check --fix corrects it"
    )


def inflected(key: str, word: str, brand: str = "Acme") -> str:
    return (
        f'I302 "{key}": "{word}" inflects the brand name "{brand}", which is written the same '
        "in every language; let a common noun carry the case"
    )


# I301


def test_romanian_cedillas(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"a": "Settings and options", "b": "Close"},
            "ro": {"a": "Setări şi opţiuni", "b": "Închide"},
        },
    )
    assert found == [f"ro.json:1:7 {cedilla('a', 'ş and ţ', 'ș, ț')}"]


def test_one_finding_per_value_naming_each_letter_once(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"a": "A", "b": "B", "c": "C"},
            "ro-RO": {"a": "Şşş", "b": "Ţ ş ţ Ş", "c": "ţ"},
        },
    )
    assert found == [
        f"ro-RO.json:1:7 {cedilla('a', 'Ş and ş', 'Ș, ș')}",
        "ro-RO.json:1:19 " + cedilla("b", "Ţ, ş, ţ and Ş", "Ț, ș, ț, Ș"),
        f"ro-RO.json:1:35 {cedilla('c', 'ţ', 'ț', plural=False)}",
    ]


def test_cedillas_and_commas_where_they_belong(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"a": "Start now"},
            "tr": {"a": "Başlat Şimdi"},
            "ro": {"a": "Și țară"},
        },
    )
    assert found == []


def test_a_romanian_source_is_checked_too(tmp_path: Path) -> None:
    found = check(tmp_path, {"ro": {"a": "ş"}, "en": {"a": "s"}}, source="ro")
    assert found == [f"ro.json:1:7 {cedilla('a', 'ş', 'ș', plural=False)}"]


def test_plural_forms_are_checked_one_by_one(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"n": {"one": "# file", "other": "# files"}},
            "ro": {"n": {"one": "# fişier", "few": "# fișiere", "other": "# fişiere"}},
        },
    )
    assert found == [
        f"ro.json:1:15 {cedilla('n.one', 'ş', 'ș', plural=False)}",
        f"ro.json:1:56 {cedilla('n.other', 'ş', 'ș', plural=False)}",
    ]


# I302

BRANDS = 'brand-names = ["Acme"]'


def test_inflected_brands(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"a": "Open Acme", "b": "Made with Acme"},
            "fi": {"a": "Avaa Acmen", "b": "Tehty Acmesta, Acmen ja Acmen kanssa"},
            "sv": {"a": "Öppna Acmes app", "b": "Gjord med Acme"},
            "cs": {"a": "Otevřít Acmeu", "b": "Acme_beta"},
        },
        BRANDS,
    )
    assert found == [
        f"cs.json:1:7 {inflected('a', 'Acmeu')}",
        f"cs.json:1:29 {inflected('b', 'Acme_beta')}",
        f"fi.json:1:7 {inflected('a', 'Acmen')}",
        f"fi.json:1:26 {inflected('b', 'Acmen')}",
        f"fi.json:1:26 {inflected('b', 'Acmesta')}",
        f"sv.json:1:7 {inflected('a', 'Acmes')}",
    ]


def test_what_is_no_inflection(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {
                "a": "Acme app",
                "b": "Acme's plans",
                "c": "Search with Google",
                "d": "Acme",
                "e": "Go",
            },
            "fi": {
                # A compound: the common noun carries the case.
                "a": "Acme-sovellus",
                # An English possessive, whatever the apostrophe.
                "b": "Acme's plans and Acme\u2019s plans",
                # The source writes the word too.
                "c": "Hae Google",
                # The brand does not start the word.
                "d": "MyAcme",
                # A longer brand name is no inflection of a shorter one.
                "e": "Google",
            },
            "tr": {"a": "Acme'yi aç", "b": "Acme", "c": "Google", "d": "Acme", "e": "Go"},
        },
        'brand-names = ["Acme", "Go", "Google", ""]',
    )
    assert found == []


def test_a_longer_brand_inflected(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {"en": {"a": "With Google"}, "fi": {"a": "Googlella"}},
        'brand-names = ["Go", "Google"]',
    )
    assert found == [f"fi.json:1:7 {inflected('a', 'Googlella', 'Google')}"]


def test_a_forbidden_apostrophe(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"a": "Open Acme", "b": "Acme's plans"},
            "tr": {"a": "Acme'yi aç", "b": "Acme\u2019nin planlar\u0131, Acme's, Acme'si"},
        },
        f'{BRANDS}\nbrand-apostrophe = "forbid"',
    )
    assert found == [
        "tr.json:1:7 " + inflected("a", "Acme'yi"),
        "tr.json:1:26 " + inflected("b", "Acme'si"),
        "tr.json:1:26 " + inflected("b", "Acme\u2019nin"),
    ]


def test_the_source_locale_is_not_checked_for_brands(tmp_path: Path) -> None:
    assert check(tmp_path, {"en": {"a": "Acmes everywhere"}, "fr": {"a": "Acme"}}, BRANDS) == []


def test_brands_in_plural_forms_compare_with_every_source_form(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en": {"n": {"one": "# Acme file", "other": "# Acmeco files"}},
            "pl": {"n": {"one": "# Acmeco", "few": "# Acmen", "many": "# Acme"}},
        },
        BRANDS,
    )
    assert found == [f"pl.json:1:34 {inflected('n.few', 'Acmen')}"]


def test_without_brand_names_nothing_is_checked(tmp_path: Path) -> None:
    assert check(tmp_path, {"en": {"a": "A"}, "fi": {"a": "Acmen"}}) == []


def message(key: str, value: str) -> Message:
    return Message(key, value, Location("x", 1, 1), Location("x", 1, 5))


def surface_with(catalogs: list[Catalog]) -> loader.Surface:
    settings = config.parse(f'version = 1\n[i18n]\nsource-locale = "en"\n{BRANDS}\n{SURFACE}')
    assert settings.i18n is not None
    surface = loader.Surface(settings.i18n.surfaces[0], settings.i18n, "en", FORMATS["json"])
    surface.catalogs = {catalog.locale: catalog for catalog in catalogs}
    return surface


def test_without_a_source_value_every_inflection_counts() -> None:
    family = PluralFamily("p", {"one": message("p.one", "Acmen")}, Location("x"))
    translation = Catalog("fi.json", "fi", {"a": message("a", "Acmen")}, {"p": family})
    source = Catalog("en.json", "en", {"z": message("z", "Acmen")})
    for catalogs in ([translation], [source, translation]):
        found = list(language.check(surface_with(catalogs)))
        assert [(finding.rule, finding.key) for finding in found] == [
            ("I302", "a"),
            ("I302", "p.one"),
        ]
