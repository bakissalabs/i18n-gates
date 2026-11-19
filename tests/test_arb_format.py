from __future__ import annotations

from pathlib import Path

import pytest

from i18n_gates import cli
from i18n_gates.formats import FORMATS, ParseError, SourceFile
from i18n_gates.formats.arb import read
from i18n_gates.model import Catalog, Location

PATH = "lib/l10n/app_en.arb"


def catalog(text: str | bytes, locale: str = "en") -> Catalog:
    data = text.encode() if isinstance(text, str) else text
    (result,) = read(SourceFile(PATH, data, locale))
    return result


def found(result: Catalog) -> list[tuple[str, str, int | None, int | None]]:
    return [
        (finding.rule, finding.message, finding.location.line, finding.location.column)
        for finding in result.findings
    ]


def test_registered_with_icu_as_its_default_syntax() -> None:
    arb = FORMATS["arb"]
    assert arb.load_reader() is read
    assert (arb.placeholders, arb.multi_locale, arb.implicit_plurals) == ("icu", False, False)


def test_messages_metadata_and_global_keys() -> None:
    result = catalog(
        "{\n"
        '  "@@locale": "en",\n'
        '  "@@last_modified": "2020-01-01",\n'
        '  "title": "Hello",\n'
        '  "@title": {"description": "A greeting"},\n'
        '  "count": "{n, plural, one{# item} other{# items}}"\n'
        "}\n"
    )
    assert list(result.messages) == ["title", "count"]
    title = result.messages["title"]
    assert title.value == "Hello"
    assert title.location == Location(PATH, 4, 3)
    assert title.value_location == Location(PATH, 4, 12)
    assert title.syntax == "flutter-icu"
    assert result.messages["count"].syntax == "flutter-icu"
    assert result.families == {}
    assert result.findings == []
    assert (result.path, result.locale) == (PATH, "en")


@pytest.mark.parametrize(
    ("value", "kind"),
    [("1", "a number"), ("null", "a literal"), ('["x"]', "an array"), ('{"a": "b"}', "an object")],
)
def test_a_message_is_a_string(value: str, kind: str) -> None:
    result = catalog(f'{{"ok": "fine", "bad": {value}}}')
    assert list(result.messages) == ["ok"]
    assert found(result) == [("G001", f'"bad" is {kind}; a message is a string', 1, 23)]
    assert result.findings[0].key == "bad"
    assert result.findings[0].locale == "en"


def test_key_written_twice_keeps_the_first() -> None:
    result = catalog('{\n  "a": "first",\n  "@a": {},\n  "a": "second",\n  "@a": {}\n}')
    assert result.messages["a"].value == "first"
    assert found(result) == [
        ("I004", '"a" is defined twice; the first definition is on line 2', 4, 3),
        ("I004", '"@a" is defined twice; the first definition is on line 3', 5, 3),
    ]
    assert [finding.key for finding in result.findings] == ["a", "@a"]


def test_key_written_twice_in_metadata() -> None:
    result = catalog(
        '{"a": "{x}",\n "@a": {"placeholders": {"x": {}, "x": {}}, "placeholders": 1}}'
    )
    assert found(result) == [
        (
            "I004",
            '"placeholders" is defined twice in "@a"; the first definition is on line 2',
            2,
            45,
        ),
        (
            "I004",
            '"x" is defined twice in "@a.placeholders"; the first definition is on line 2',
            2,
            35,
        ),
    ]
    assert {finding.key for finding in result.findings} == {"a"}


@pytest.mark.parametrize("tag", ["en", "EN", "en-GB", "pt_BR"])
def test_locale_that_matches_the_path(tag: str) -> None:
    locale = {"EN": "en", "pt_BR": "pt-BR"}.get(tag, tag)
    assert catalog(f'{{"@@locale": "{tag}", "a": "b"}}', locale).findings == []


def test_locale_that_differs_from_the_path() -> None:
    result = catalog('{\n  "@@locale": "fr_CA",\n  "a": "b"\n}', "fr")
    assert found(result) == [("I005", '"@@locale" is fr-CA but the path names fr', 2, 15)]
    finding = result.findings[0]
    assert (finding.key, finding.locale) == ("@@locale", "fr")


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (
            '"english"',
            "\"@@locale\": invalid language 'english' in 'english': expected 2 or 3 letters",
        ),
        ('""', '"@@locale": empty locale tag'),
        ("7", '"@@locale" is a number; it is a locale tag string'),
    ],
)
def test_invalid_locale_is_a_parse_error(value: str, message: str) -> None:
    result = catalog(f'{{"@@locale": {value}, "a": "b"}}')
    assert found(result) == [("G001", message, 1, 14)]
    assert result.findings[0].key == "@@locale"
    assert list(result.messages) == ["a"]


@pytest.mark.parametrize(
    ("metadata", "message", "column"),
    [
        ('"text"', '"@a" is a string; metadata is an object', 20),
        ('{"placeholders": ["x"]}', '"@a.placeholders" is an array; it is an object', 37),
        (
            '{"placeholders": {"x": "String"}}',
            '"@a.placeholders.x" is a string; a placeholder is an object',
            43,
        ),
    ],
)
def test_malformed_metadata(metadata: str, message: str, column: int) -> None:
    result = catalog(f'{{"a": "{{x}}", "@a": {metadata}}}')
    assert found(result) == [("G001", message, 1, column)]
    assert result.findings[0].key == "a"


def test_placeholders_declared_and_used_match() -> None:
    result = catalog(
        '{"a": "{name} has {count, plural, one{# file} other{{count} files}}",'
        ' "@a": {"placeholders": {"count": {"type": "int"}, "name": {}}},'
        ' "b": "{g, select, x{{when, date, ::yMd}} other{-}}",'
        ' "@b": {"placeholders": {"g": {}, "when": {"type": "DateTime"}}}}'
    )
    assert result.findings == []


def test_undeclared_argument_is_i101_on_the_value() -> None:
    result = catalog(
        '{\n  "a": "Hi {nmae} and {other}, {nmae}",\n'
        '  "@a": {"placeholders": {"name": {}, "other": {}}}\n}'
    )
    assert found(result) == [
        ("I101", '"a": {nmae} is not among the placeholders declared in "@a"', 2, 8),
        ("I102", '"a": the placeholder {name} declared in "@a" is not used by the message', 3, 27),
    ]
    assert {(finding.key, finding.locale) for finding in result.findings} == {("a", "en")}


def test_selector_argument_counts_as_used() -> None:
    result = catalog(
        '{"a": "{n, plural, one{one} other{many}}", "@a": {"placeholders": {"n": {}}}}'
    )
    assert result.findings == []


def test_argument_after_an_apostrophe_counts_as_used() -> None:
    # Standard ICU would quote {app} out of the message; gen_l10n shows it.
    result = catalog('{"a": "Ouvrir l\'{app}", "@a": {"placeholders": {"app": {}}}}', "fr")
    assert result.findings == []


def test_metadata_without_placeholders_declares_nothing() -> None:
    # gen_l10n infers the placeholders of such a message from its text.
    assert catalog('{"a": "{x}", "@a": {"description": "d"}}').findings == []


def test_invalid_message_is_not_compared() -> None:
    # The gate reports I103; the arguments after the defect are unknown.
    assert catalog('{"a": "{x", "@a": {"placeholders": {"y": {}}}}').findings == []


def test_metadata_of_a_missing_or_malformed_message_is_not_compared() -> None:
    result = catalog(
        '{"@gone": {"placeholders": {"x": {}}}, "bad": 1, "@bad": {"placeholders": {"x": {}}}}'
    )
    assert found(result) == [("G001", '"bad" is a number; a message is a string', 1, 47)]


@pytest.mark.parametrize("text", ["", "  \n", "﻿"])
def test_blank_file_is_an_empty_catalog(text: str) -> None:
    result = catalog(text)
    assert result.is_empty()
    assert result.findings == []


@pytest.mark.parametrize(
    ("text", "message", "line", "column"),
    [
        ('{"a": "x",}', "trailing comma before '}'", 1, 10),
        ('["a"]', "an ARB file is a JSON object, not an array", 1, 1),
        ('\n"a"', "an ARB file is a JSON object, not a string", 2, 1),
        (b'{"a": "\xff"}', "invalid UTF-8 byte 0xff", 1, 8),
    ],
)
def test_unreadable_files_raise_a_located_error(
    text: str | bytes, message: str, line: int, column: int
) -> None:
    with pytest.raises(ParseError) as caught:
        catalog(text)
    assert caught.value.message.startswith(message)
    assert (caught.value.line, caught.value.column) == (line, column)


def test_a_path_always_names_the_locale() -> None:
    with pytest.raises(AssertionError):
        read(SourceFile(PATH, b"{}", None))


def write_project(root: Path, placeholders: str = "") -> Path:
    l10n = root / "lib" / "l10n"
    l10n.mkdir(parents=True)
    (l10n / "app_en.arb").write_text('{"open": "Open {app}"}\n', encoding="utf-8")
    (l10n / "app_fr.arb").write_text('{"open": "Ouvrir l\'{app}"}\n', encoding="utf-8")
    config = root / "i18n-gates.toml"
    config.write_text(
        'version = 1\n[i18n]\nsource-locale = "en"\n[[i18n.surfaces]]\nname = "app"\n'
        f'format = "arb"\nfiles = "lib/l10n/app_{{locale}}.arb"\n{placeholders}',
        encoding="utf-8",
    )
    return config


def test_gate_reads_apostrophes_as_gen_l10n_does(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["check", "--config", str(write_project(tmp_path))]) == 0
    assert capsys.readouterr().err == ""


def test_configured_icu_overrides_the_dialect(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_project(tmp_path, 'placeholders = "icu"\n')
    assert cli.main(["check", "--config", str(config)]) == 1
    out = capsys.readouterr().out
    assert "lib/l10n/app_fr.arb:1:10  error  I106" in out
    assert "I102" in out
