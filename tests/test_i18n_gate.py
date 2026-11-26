from __future__ import annotations

from pathlib import Path

import pytest

from i18n_gates import config, runner
from i18n_gates.gates import Project
from i18n_gates.model import Finding


def check(tmp_path: Path, surface: str, files: dict[str, str], i18n: str = "") -> list[str]:
    """Run the i18n gate and render each finding as ``location rule message``."""
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    settings = config.parse(
        f'version = 1\n[i18n]\nsource-locale = "en"\n{i18n}\n'
        f'[[i18n.surfaces]]\nname = "app"\nformat = "json"\n{surface}\n'
    )
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    return [render(finding) for finding in findings]


def render(finding: Finding) -> str:
    return f"{finding.location} {finding.rule} {finding.message}"


def test_no_file_matches(tmp_path: Path) -> None:
    assert check(tmp_path, 'files = ["a/{locale}.json", "b/{locale}.json"]', {}) == [
        'i18n-gates.toml G002 surface "app": no catalog matches "a/{locale}.json", '
        '"b/{locale}.json"'
    ]


def test_no_source_catalog(tmp_path: Path) -> None:
    assert check(tmp_path, 'files = "{locale}.json"', {"fr.json": '{"a": "A"}'}) == [
        'i18n-gates.toml G002 surface "app": no catalog for the source locale en'
    ]


def test_unreadable_source_is_reported_once(tmp_path: Path) -> None:
    found = check(tmp_path, 'files = "{locale}.json"', {"en.json": '{"a": }', "fr.json": "{}"})
    assert found == [
        "en.json:1:7 G001 expected a value, found '}'",
        "fr.json G002 no key in the fr catalog",
    ]


def test_files_whose_name_is_not_a_locale_are_skipped(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'files = "m/{locale}.json"',
        {"m/en.json": '{"a": "A"}', "m/schema.json": "[]", "m/fr.json": '{"a": "Á"}'},
    )
    assert found == []


def test_android_resource_folders(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'files = "res/values{android}/strings.json"\nlocales = ["en", "fr", "es-MX", "de"]',
        {
            "res/values/strings.json": '{"a": "A"}',
            "res/values-fr/strings.json": '{"a": "A"}',
            "res/values-es-rMX/strings.json": '{"a": "A"}',
            "res/values-night/strings.json": "not even json",
        },
    )
    assert found == [
        "i18n-gates.toml I005 de is declared but has no catalog "
        "(expected res/values-de/strings.json)"
    ]


def test_a_language_catalog_serves_a_declared_region(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'files = "{locale}.json"\nlocales = ["en-US", "es-ES", "fr"]',
        {"en.json": '{"a": "A"}', "es.json": '{"a": "A"}', "fr.json": '{"a": "A"}'},
    )
    assert found == []


def test_undeclared_catalog(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'files = "{locale}.json"\nlocales = ["en"]',
        {"en.json": '{"a": "A"}', "it.json": '{"a": "A"}'},
    )
    assert found == ["it.json I005 the it catalog serves no locale declared in the configuration"]


def test_declared_locales_leave_out_a_name_cldr_does_not_know(tmp_path: Path) -> None:
    files = {
        "en.json": '{"a": "A"}',
        "es.json": '{"a": "A"}',
        "tlh.json": '{"a": "A"}',
        "app.json": '{"name": "shop"}',
        "api-v2.json": '{"url": "/"}',
        "it.json": '{"a": "A"}',
    }
    declared = 'files = "{locale}.json"\nlocales = ["en", "es-ES", "tlh-Latn"]'
    # app and api-v2 are no locales; tlh-Latn falls back on tlh, es-ES on es.
    assert check(tmp_path, declared, files, i18n='plurals = { tlh = ["other"] }') == [
        "it.json I005 the it catalog serves no locale declared in the configuration"
    ]
    # Without a declaration, every well-formed name is a catalog of its own.
    undeclared = check(tmp_path, 'files = "{locale}.json"', files)
    assert 'app.json:1:2 I002 "name" is not in the source locale en' in undeclared


FROM_SWIFT = (
    'files = "{locale}.json"\nlocales = { from = "L.swift", pattern = \'case \\w+ = "(\\w+)"\' }'
)


def test_locales_read_from_code(tmp_path: Path) -> None:
    code = 'enum L {\n  case en = "en"\n  case fr = "fr"\n  case de = "de"\n}\n'
    found = check(
        tmp_path,
        FROM_SWIFT,
        {"L.swift": code, "en.json": '{"a": "A"}', "fr.json": '{"a": "A"}', "it.json": "{}"},
    )
    assert found == [
        "L.swift:4:14 I005 de is declared but has no catalog (expected de.json)",
        'en.json:1:2 I001 "a" is missing from it (it.json)',
        "it.json G002 no key in the it catalog",
        "it.json I005 the it catalog serves no locale declared in L.swift",
    ]


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({}, "L.swift G001 cannot read the locales of surface 'app': "),
        (
            {"L.swift": "nothing here"},
            "L.swift G002 no locale matches the pattern of surface 'app'",
        ),
        (
            {"L.swift": 'case x = "english"'},
            "L.swift:1:11 G001 invalid locale in the locales of surface 'app': invalid language",
        ),
    ],
)
def test_locales_from_code_errors(tmp_path: Path, files: dict[str, str], expected: str) -> None:
    found = check(
        tmp_path,
        FROM_SWIFT,
        {"en.json": '{"a": "A"}', **files},
    )
    assert len(found) == 1
    assert found[0].startswith(expected), found


def test_missing_orphan_and_empty(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'files = "{locale}.json"',
        {
            "en.json": '{\n "a": "A",\n "b": "B",\n "n": {"one": "1", "other": " "}\n}',
            "fr.json": '{\n "a": "A",\n "c": "C",\n "n": {"one": "1", "many": "", "other": "n"}\n}',
        },
    )
    assert found == [
        'en.json:3:2 I001 "b" is missing from fr (fr.json)',
        'en.json:4:30 I003 "n.other" is empty',
        'fr.json:3:2 I002 "c" is not in the source locale en',
        'fr.json:4:29 I003 "n.many" is empty',
    ]


def test_several_files_per_locale_are_merged(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'files = "{locale}/*.json"',
        {
            "en/a.json": '{"a": "A"}',
            "en/b.json": '{"b": "B", "items": {"one": "1", "other": "n"}}',
            "fr/a.json": '{"a": "A", "b": "B"}',
            "fr/b.json": '{"b": "B2", "items": {"one": "1", "many": "m", "other": "n"}}',
        },
    )
    assert found == ['fr/b.json:1:2 I004 "b" is also defined in fr/a.json on line 1']


def test_partial_namespace(tmp_path: Path) -> None:
    legal = ", ".join(f'"legal.p{index}": "P{index}"' for index in range(5))
    en = f'{{"home": "Home", {legal}}}'
    found = check(
        tmp_path,
        'files = "{locale}.json"\npartial = [{ keys = "legal.*", locales = ["en", "fr"] }]',
        {
            "en.json": en,
            "fr.json": '{"home": "Accueil", "legal.p0": "x"}',
            "de.json": '{"home": "Start", "legal.p3": "x"}',
            "es.json": '{"home": "Inicio"}',
            "it.json": en,
        },
    )
    assert found == [
        'de.json:1:19 I006 "legal.*" is partly translated in de (1 of 5 keys): translate all '
        'or none; missing "legal.p0", "legal.p1", "legal.p2" and 1 more',
        'en.json:1:36 I001 "legal.p1" is missing from fr (fr.json)',
        'en.json:1:54 I001 "legal.p2" is missing from fr (fr.json)',
        'en.json:1:72 I001 "legal.p3" is missing from fr (fr.json)',
        'en.json:1:90 I001 "legal.p4" is missing from fr (fr.json)',
    ]


def test_ignore_entries(tmp_path: Path) -> None:
    files = {
        "en.json": '{"a": "A", "debug.x": "X", "b": "B"}',
        "fr.json": '{"a": ""}',
        "de.json": '{"a": "A", "b": "B"}',
    }
    surface = (
        'files = "{locale}.json"\n'
        'ignore = [{ rule = "I001", keys = "debug.*" }, { rule = "I003", locales = ["fr"] }]'
    )
    found = check(
        tmp_path, surface, files, 'ignore = [{ rule = "I001", locales = ["fr"], keys = "b" }]'
    )
    assert found == []
    found = check(
        tmp_path, 'files = "{locale}.json"', files, 'ignore = [{ rule = "I005", keys = "*" }]'
    )
    assert 'en.json:1:12 I001 "debug.x" is missing from de (de.json)' in found


def test_ignore_by_key_skips_findings_without_a_key(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'files = "{locale}.json"\nlocales = ["en", "de"]\nignore = [{ rule = "I005", keys = "*" }]',
        {"en.json": '{"a": "A"}'},
    )
    assert found == ["i18n-gates.toml I005 de is declared but has no catalog (expected de.json)"]


def test_same_locales_across_surfaces(tmp_path: Path) -> None:
    for name, text in {
        "a/en.json": '{"a": "A"}',
        "a/fr.json": '{"a": "A"}',
        "b/en.json": '{"a": "A"}',
        "b/de.json": '{"a": "A"}',
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    settings = config.parse(
        'version = 1\n[i18n]\nsource-locale = "en"\nsame-locales = true\n'
        '[[i18n.surfaces]]\nname = "a"\nformat = "json"\nfiles = "a/{locale}.json"\n'
        '[[i18n.surfaces]]\nname = "b"\nformat = "json"\nfiles = "b/{locale}.json"\n'
        'locales = ["en", "de"]\n'
    )
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    assert [render(finding) for finding in findings] == [
        'i18n-gates.toml I005 surface "a" does not serve de, which b serves',
        'i18n-gates.toml I005 surface "b" does not serve fr, which a serves',
    ]


def test_same_locales_follows_catalog_resolution(tmp_path: Path) -> None:
    for name in ("a/en.json", "a/es.json", "b/en.json", "b/es.json"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text('{"a": "A"}', encoding="utf-8")
    settings = config.parse(
        'version = 1\n[i18n]\nsource-locale = "en"\nsame-locales = true\n'
        '[[i18n.surfaces]]\nname = "a"\nformat = "json"\nfiles = "a/{locale}.json"\n'
        'locales = ["en", "es-ES"]\n'
        '[[i18n.surfaces]]\nname = "b"\nformat = "json"\nfiles = "b/{locale}.json"\n'
        'ignore = [{ rule = "I005", locales = ["fr"] }]\n'
    )
    assert runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"]) == []
    settings = config.parse(
        'version = 1\n[i18n]\nsource-locale = "en"\nsame-locales = true\n'
        '[[i18n.surfaces]]\nname = "a"\nformat = "json"\nfiles = "a/{locale}.json"\n'
        'locales = ["en", "es", "fr"]\n'
        '[[i18n.surfaces]]\nname = "b"\nformat = "json"\nfiles = "b/{locale}.json"\n'
        'ignore = [{ rule = "I005", locales = ["fr"] }]\n'
    )
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    assert [render(finding) for finding in findings] == [
        "i18n-gates.toml I005 fr is declared but has no catalog (expected a/fr.json)"
    ]


def test_malformed_android_locale_folder(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        'files = "res/values{android}/s.json"',
        {"res/values/s.json": '{"a": "A"}', "res/values-b+english/s.json": '{"a": "A"}'},
    )
    assert len(found) == 1
    assert found[0].startswith(
        "res/values-b+english/s.json G001 the folder does not name a valid locale: "
    )
