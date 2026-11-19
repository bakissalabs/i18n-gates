from __future__ import annotations

from pathlib import Path

import pytest

from i18n_gates import config, runner
from i18n_gates.gates import Project
from i18n_gates.gates import i18n as i18n_gate
from i18n_gates.gates.i18n import placeholders


@pytest.fixture(autouse=True)
def only_placeholders(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the placeholder checks alone, so that each test shows only what they report."""
    monkeypatch.setattr(i18n_gate, "CHECKS", (placeholders.check,))


def check(
    tmp_path: Path,
    files: dict[str, str],
    *,
    source: str = "en",
    surface: str = 'format = "json"\nfiles = "{locale}.json"\nplaceholders = "printf"',
) -> list[str]:
    """Run the i18n gate; render each finding as ``location rule message``."""
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    settings = config.parse(
        f'version = 1\n[i18n]\nsource-locale = "{source}"\n'
        f'[[i18n.surfaces]]\nname = "app"\n{surface}\n'
    )
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    return [f"{finding.location} {finding.rule} {finding.message}" for finding in findings]


ANDROID = 'format = "android-strings"\nfiles = "res/values{android}/strings.xml"'


def strings(*entries: str) -> str:
    return "<resources>\n" + "".join(f"  {entry}\n" for entry in entries) + "</resources>\n"


# ------------------------------------------------------------------ I101, I102


def test_reordered_and_respelled_arguments_match(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"a": "%s has %d files"}',
            "fr.json": '{"a": "%2$d fichiers pour %1$s"}',
        },
    )
    assert found == []


def test_invented_and_lost_arguments(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"a": "Hello %1$s", "b": "You have %1$d left to assign"}',
            "fr.json": '{"a": "Bonjour %1$s, %2$d messages", "b": "Il te reste à répartir"}',
        },
    )
    assert found == [
        'fr.json:1:8 I101 "a" has %2$d, which its source does not have',
        'fr.json:1:44 I102 "b" lost %1$d of its source',
    ]


def test_a_changed_conversion_is_both_unknown_and_lost(tmp_path: Path) -> None:
    found = check(tmp_path, {"en.json": '{"a": "%1$s"}', "fr.json": '{"a": "%1$d"}'})
    assert found == [
        'fr.json:1:8 I101 "a" has %1$d, which its source does not have',
        'fr.json:1:8 I102 "a" lost %1$s of its source',
    ]


def test_a_surface_without_syntax_compares_nothing(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {"en.json": '{"a": "%s {name}"}', "fr.json": '{"a": "rien"}'},
        surface='format = "json"\nfiles = "{locale}.json"',
    )
    assert found == []


def test_a_plural_form_may_omit_an_argument(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"days": {"one": "Last day", "other": "%d days left"}}',
            "pl.json": '{"days": {"one": "Ostatni dzień", "few": "%d dni", "many": "%d dni"}}',
        },
    )
    assert found == []


def test_slavic_source_family_still_compares_placeholders(tmp_path: Path) -> None:
    # Taking the source text of a family from its "other" form compared nothing at all once
    # the source was Polish, which has no "other" form for integers.
    found = check(
        tmp_path,
        {
            "pl.json": '{"files": {"one": "%d plik", "few": "%d pliki", "many": "%d plików"}}',
            "en.json": '{"files": {"one": "One file", "other": "%s files"}}',
        },
        source="pl",
    )
    assert found == [
        'en.json:1:20 I102 "files" lost %d of its source',
        'en.json:1:41 I101 "files.other" has %s, which its source does not have',
    ]


def test_a_family_compares_the_union_of_its_forms(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"n": {"one": "%2$s: one item", "other": "%2$s: %1$d items"}}',
            "fr.json": '{"n": {"one": "Un article", "other": "%1$d articles"}}',
        },
    )
    assert found == ['fr.json:1:16 I102 "n" lost %2$s of its source']


def test_plain_on_one_side_family_on_the_other(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"n": "%d items"}',
            "fr.json": '{"n": {"one": "Un article", "other": "%d articles"}}',
        },
    )
    assert found == []


def test_family_in_the_source_plain_in_the_translation(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"n": {"one": "%d item", "other": "%d items"}}',
            "fr.json": '{"n": "%d articles"}',
        },
    )
    assert found == []


def test_only_keys_of_the_source_are_compared(tmp_path: Path) -> None:
    found = check(tmp_path, {"en.json": '{"a": "A"}', "fr.json": '{"a": "A", "b": "%s"}'})
    assert found == []


# ------------------------------------------------------------------ I105


def test_bare_percent_in_a_formatted_android_string(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "res/values/strings.xml": strings(
                '<string name="discount">%1$d%% off</string>',
                '<string name="plain">100% sure</string>',
                '<string name="literal" formatted="false">%d of 100%</string>',
            ),
            "res/values-fr/strings.xml": strings(
                '<string name="discount">Remise de %1$d %</string>',
                '<string name="plain">Sûr à 100%</string>',
                '<string name="literal" formatted="false">%d sur 100 %</string>',
            ),
        },
        surface=ANDROID,
    )
    assert found == [
        'res/values-fr/strings.xml:2:27 I105 "discount": bare % in a formatted string: write %% '
        "for a literal percent sign (the value ends with '%')"
    ]


def test_bare_percent_after_a_lost_argument_still_crashes(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "res/values/strings.xml": strings('<string name="done">Done at %1$d%%</string>'),
            "res/values-fr/strings.xml": strings('<string name="done">Fini à 100%</string>'),
        },
        surface=ANDROID,
    )
    assert [line.split(" ")[1] for line in found] == ["I102", "I105"]


def test_formatted_false_in_the_source_covers_its_translations(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "res/values/strings.xml": strings(
                '<string name="a" formatted="false">%s and 50% more</string>'
            ),
            "res/values-fr/strings.xml": strings('<string name="a">50% de plus</string>'),
        },
        surface=ANDROID,
    )
    assert found == []


def test_formatted_false_plurals_are_text(tmp_path: Path) -> None:
    plurals = (
        '<plurals name="p" formatted="false"><item quantity="one">{0}% one</item>'
        '<item quantity="other">{0}% %d</item></plurals>'
    )
    found = check(
        tmp_path,
        {
            "res/values/strings.xml": strings(plurals.format("100")),
            "res/values-fr/strings.xml": strings(plurals.format("50")),
        },
        surface=ANDROID,
    )
    assert found == []


# ------------------------------------------------------------------ ICU


ICU = 'format = "json"\nfiles = "{locale}.json"\nplaceholders = "icu"'


def test_icu_syntax_rules(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": (
                '{"items": "{count, plural, one {# item} other {# items}}",'
                ' "open": "Open {app}", "days": "{n, plural, one {# day} other {# days}}"}'
            ),
            "fr.json": (
                '{"items": "{count, plural, one {# article} other {# articles}",'
                ' "open": "Ouvrir l\'{app}", "days": "{n, plural, one {# jour}}"}'
            ),
        },
        surface=ICU,
    )
    assert found == [
        'fr.json:1:12 I103 "items": ICU: unclosed brace opened at column 1',
        'fr.json:1:74 I102 "open" lost {app} of its source',
        'fr.json:1:74 I106 "open": ICU: the apostrophe before {app} quotes it out of the '
        "message; write \u2019 (U+2019) or ''",
        'fr.json:1:100 I202 "days": ICU: {n, plural} has no "other" branch, which ICU requires',
    ]


def test_icu_source_is_checked_too(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"a": "{n, select, male {He}}"}',
            "fr.json": '{"a": "{n, select, other {Il}}"}',
        },
        surface=ICU,
    )
    assert found == [
        'en.json:1:8 I202 "a": ICU: {n, select} has no "other" branch, which ICU requires'
    ]


def test_valid_icu_passes(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"a": "{n, plural, =0 {No file} one {# file} other {# files}} in {dir}"}',
            "pl.json": (
                '{"a": "{n, plural, one {# plik} few {# pliki} many {# plików} other {# pliku}}'
                ' w {dir}"}'
            ),
        },
        surface=ICU,
    )
    assert found == []


# ------------------------------------------------------------------ Go templates


def test_go_template_rules(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"reminder": "{{if .Grace}}Your plan ends on {{.Date}}.{{end}}"}',
            "es.json": '{"reminder": "{{ if .Grace }}Tu plan termina el {{.Date}}."}',
        },
        surface='format = "json"\nfiles = "{locale}.json"\nplaceholders = "go-template"',
    )
    assert found == [
        'es.json:1:15 I102 "reminder" lost {{end}} of its source',
        'es.json:1:15 I104 "reminder": Go template: {{ if .Grace }} has no {{end}}',
    ]


# ------------------------------------------------------------------ apple-printf


def test_apple_printf_compares_length_modifiers(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {"en.json": '{"a": "%@ has %ld files"}', "fr.json": '{"a": "%@ a %d fichiers"}'},
        surface='format = "json"\nfiles = "{locale}.json"\nplaceholders = "apple-printf"',
    )
    assert found == [
        'fr.json:1:8 I101 "a" has %d, which its source does not have',
        'fr.json:1:8 I102 "a" lost %ld of its source',
    ]


def test_a_percentage_is_text_until_a_real_specifier_appears(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.json": '{"a": "100% sure", "b": "50% off %s"}',
            "it.json": '{"a": "sicuro al 100%", "b": "%s"}',
        },
    )
    # Next to a real specifier, "% o" consumes the first argument, as Java does: %s is the
    # second one in the source.
    assert found == [
        'it.json:1:31 I101 "b" has %s, which its source does not have',
        'it.json:1:31 I102 "b" lost % o, %s of its source',
    ]
