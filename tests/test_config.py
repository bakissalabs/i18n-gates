from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from i18n_gates import config, formats, gates, placeholders
from i18n_gates.rules import BY_ID, Severity

MINIMAL = """
version = 1

[i18n]
source-locale = "en-US"

[[i18n.surfaces]]
name = "web"
format = "json"
files = "web/messages/{locale}.json"
"""


def parse(text: str) -> config.Config:
    return config.parse(text, "i18n-gates.toml")


def issues(text: str) -> list[str]:
    with pytest.raises(config.ConfigError) as caught:
        parse(text)
    return [str(issue) for issue in caught.value.issues]


def surface(extra: str = "", *, files: str = '"web/{locale}.json"', fmt: str = "json") -> str:
    return f"""
version = 1
[i18n]
source-locale = "en-US"
[[i18n.surfaces]]
name = "web"
format = "{fmt}"
files = {files}
{extra}
"""


def test_minimal_configuration() -> None:
    settings = parse(MINIMAL)
    assert settings.version == 1
    assert settings.i18n is not None
    web = settings.i18n.surfaces[0]
    assert web.files == ("web/messages/{locale}.json",)
    assert web.locales is None
    assert web.partial == ()
    assert settings.configured_gates() == ["i18n"]
    assert settings.i18n.length_ratio == 1.6


def test_full_i18n_configuration_is_normalized() -> None:
    settings = parse(
        """
version = 1
[i18n]
source-locale = "en_us"
brand-names = ["Acme"]
brand-apostrophe = "forbid"
same-locales = true
plurals = { fr = ["one", "other"] }
length-ratio = 2
length-ratio-min-length = 20
untranslated-allow = ["OK"]
ignore = [{ rule = "missing-key", keys = "debug.*" }]

[[i18n.surfaces]]
name = "android"
format = "json"
files = ["a/values{android}/strings.json", "b/{locale}.json"]
source-locale = "fr-fr"
locales = { from = "src/Locales.kt", pattern = '"(?P<locale>[a-z]{2}-[A-Z]{2})"' }
partial = [{ keys = ["legal.*", "press.*"], locales = ["en-US"] }]
ignore = [{ rule = "I003", locales = ["pl-PL"], reason = "intentional" }]

[rules]
I402 = "warn"
orphan-key = "off"
"""
    )
    assert settings.i18n is not None
    i18n = settings.i18n
    assert i18n.source_locale == "en-US"
    assert i18n.plurals == {"fr": ("one", "other")}
    assert i18n.length_ratio == 2.0
    assert isinstance(i18n.length_ratio, float)
    assert i18n.ignore[0].rule == "I001"
    android = i18n.surfaces[0]
    assert android.source_locale == "fr-FR"
    assert android.locales == config.LocalesFrom(
        from_="src/Locales.kt", pattern='"(?P<locale>[a-z]{2}-[A-Z]{2})"'
    )
    assert android.partial[0].keys == ("legal.*", "press.*")
    assert android.ignore[0].locales == ("pl-PL",)
    assert settings.rules == {"I402": "warn", "I002": "off"}
    assert settings.severity_of(BY_ID["I402"]) is Severity.WARNING
    assert settings.severity_of(BY_ID["I002"]) is Severity.OFF
    assert settings.severity_of(BY_ID["I001"]) is Severity.ERROR


def test_explicit_locales_are_normalized() -> None:
    settings = parse(surface('locales = ["fr_fr", "pt-br"]'))
    assert settings.i18n is not None
    assert settings.i18n.surfaces[0].locales == ("fr-FR", "pt-BR")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            surface('fromat = "json"'),
            "i18n.surfaces[0].fromat: unknown key; did you mean 'format'?",
            id="surface key",
        ),
        pytest.param(
            MINIMAL.replace("source-locale", "source-local"),
            "i18n.source-local: unknown key; did you mean 'source-locale'?",
            id="i18n key",
        ),
        pytest.param(
            MINIMAL + "\n[i18m]\n",
            "i18m: unknown key; did you mean 'i18n'?",
            id="section",
        ),
        pytest.param(MINIMAL + "\n[zzz]\n", "zzz: unknown key", id="no suggestion"),
        pytest.param(
            surface(fmt="jsn"),
            "i18n.surfaces[0].format: unknown value 'jsn' (expected json, android-strings, "
            "xcstrings, strings, stringsdict, i18next, arb, go-i18n-toml, po); "
            "did you mean 'json'?",
            id="format",
        ),
        pytest.param(
            surface('brand-apostrophe = "forbidden"').replace(
                "[[i18n.surfaces]]", 'brand-apostrophe = "forbidden"\n[[i18n.surfaces]]'
            ),
            "i18n.brand-apostrophe: expected one of 'allow', 'forbid', got 'forbidden'; "
            "did you mean 'forbid'?",
            id="literal",
        ),
    ],
)
def test_unknown_names_come_with_a_suggestion(text: str, expected: str) -> None:
    assert expected in issues(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            surface(files="3"),
            "i18n.surfaces[0].files: expected a string or an array, got an integer",
        ),
        (surface(files="[]"), "i18n.surfaces[0].files: expected at least 1 item(s)"),
        (surface(files="[true]"), "i18n.surfaces[0].files[0]: expected a string, got a boolean"),
        (
            surface('locales = "fr-FR"'),
            "i18n.surfaces[0].locales: expected an array or a table, got a string",
        ),
        (
            surface("source-locale = 1979-05-27"),
            "i18n.surfaces[0].source-locale: expected a string, got a date or time",
        ),
        (
            MINIMAL + "\n[rules]\nI001 = 1.5\n",
            "rules.I001: expected one of 'error', 'warn', 'off', got 1.5",
        ),
        (
            MINIMAL.replace("[[i18n", 'same-locales = "yes"\n[[i18n'),
            "i18n.same-locales: expected a boolean, got a string",
        ),
        (
            MINIMAL.replace("[[i18n", "length-ratio = 1\n[[i18n"),
            "i18n.length-ratio: must be greater than 1",
        ),
        (
            MINIMAL.replace("[[i18n", "length-ratio = true\n[[i18n"),
            "i18n.length-ratio: expected a number, got a boolean",
        ),
        (
            MINIMAL.replace("[[i18n", "length-ratio-min-length = -1\n[[i18n"),
            "i18n.length-ratio-min-length: must be at least 0",
        ),
        (
            MINIMAL.replace("[[i18n", "plurals = 3\n[[i18n"),
            "i18n.plurals: expected a table, got an integer",
        ),
        (
            MINIMAL.replace("[[i18n", 'plurals = { fr = ["one", "lots"] }\n[[i18n'),
            "i18n.plurals.fr[1]: unknown value 'lots' (expected zero, one, two, few, many, other)",
        ),
        (
            MINIMAL.replace("[[i18n", 'plurals = { "x y" = ["one"] }\n[[i18n'),
            "i18n.plurals.x y: invalid",
        ),
        ('version = 1\ni18n = "yes"\n', "i18n: expected a table, got a string"),
        (
            surface('name = "bad name"').replace('name = "web"\n', ""),
            "i18n.surfaces[0].name: invalid value 'bad name': use letters, digits, '.', '-', '_'",
        ),
        ('version = 1\n[i18n]\nsource-locale = "en"\n', "i18n: missing required key 'surfaces'"),
    ],
)
def test_type_errors_name_the_path(text: str, expected: str) -> None:
    found = issues(text)
    assert any(issue.startswith(expected) for issue in found), found


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", "missing 'version = 1' at the top"),
        ("version = 2\n", "version: unsupported version 2; this release reads version 1"),
        ('version = "1"\n', "version: expected an integer, got a string"),
        ("version = 1\n", "nothing to check: add one of [i18n], [constants], [a11y]"),
        ("version = 1\n[i18n\n", "invalid TOML: "),
    ],
)
def test_version_and_document_errors(text: str, expected: str) -> None:
    assert any(issue.startswith(expected) for issue in issues(text))


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ('source-locale = "english"', "i18n.surfaces[0].source-locale: "),
        ('locales = ["fr-FR", "x"]', "i18n.surfaces[0].locales[1]: "),
        (
            'locales = { from = "src/*.kt", pattern = "(x)" }',
            "i18n.surfaces[0].locales.from: expected a single file, without wildcard or "
            "placeholder",
        ),
        (
            'locales = { from = "../Locales.kt", pattern = "(x)" }',
            "i18n.surfaces[0].locales.from: ",
        ),
        (
            'locales = { from = "Locales.kt", pattern = "(a)(b)" }',
            "i18n.surfaces[0].locales.pattern: the pattern needs a group named 'locale' or "
            "exactly one capture group",
        ),
        (
            'locales = { from = "Locales.kt", pattern = "(" }',
            "i18n.surfaces[0].locales.pattern: invalid regular expression: ",
        ),
        (
            'locales = { from = "Locales.kt" }',
            "i18n.surfaces[0].locales: missing required key 'pattern'",
        ),
        (
            'ignore = [{ rule = "I0001" }]',
            "i18n.surfaces[0].ignore[0].rule: unknown rule 'I0001'; did you mean 'I001'?",
        ),
        (
            'ignore = [{ rule = "missing-keys" }]',
            "i18n.surfaces[0].ignore[0].rule: unknown rule 'missing-keys'; did you mean 'I001'?",
        ),
        (
            'ignore = [{ rule = "nothing-like-it" }]',
            "i18n.surfaces[0].ignore[0].rule: unknown rule 'nothing-like-it'",
        ),
        (
            'partial = [{ keys = "a.*", locales = [] }]',
            "i18n.surfaces[0].partial[0].locales: expected at least 1 item(s)",
        ),
        ('placeholders = "mustache"', "i18n.surfaces[0].placeholders: unknown value 'mustache'"),
    ],
)
def test_value_errors(extra: str, expected: str) -> None:
    found = issues(surface(extra))
    assert any(issue.startswith(expected) for issue in found), found


def test_pattern_errors_come_from_the_file_rules() -> None:
    found = issues(surface(files='"/abs/{locale}.json"'))
    assert len(found) == 1
    assert found[0].startswith("i18n.surfaces[0].files[0]: ")


def test_every_issue_is_reported_at_once() -> None:
    found = issues(
        """
version = 1
[i18n]
source-locale = "en-US"
[[i18n.surfaces]]
name = "a"
format = "jsn"
files = "a/{locale}.json"
[[i18n.surfaces]]
name = "b"
fromat = "json"
files = 3
"""
    )
    assert len(found) == 4, found


def test_semantic_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    undelivered = dataclasses.replace(formats.FORMATS["xcstrings"], reader=None)
    monkeypatch.setitem(formats.FORMATS, "xcstrings", undelivered)
    supported = ", ".join(name for name, format_ in formats.FORMATS.items() if format_.available)
    found = issues(
        """
version = 1
[i18n]
[[i18n.surfaces]]
name = "web"
format = "json"
files = "web/messages.json"
[[i18n.surfaces]]
name = "web"
format = "xcstrings"
files = "ios/Localizable.xcstrings"
source-locale = "en"
"""
    )
    assert found == [
        "i18n.surfaces[0]: no source locale: set i18n.source-locale or this surface's",
        "i18n.surfaces[0].files[0]: add {locale} (or {android}) where the path names the locale",
        "i18n.surfaces[1].name: duplicate surface name 'web'",
        "i18n.surfaces[1].format: format 'xcstrings' is not supported by this version "
        f"(supported: {supported})",
    ]


def test_only_a_gettext_template_goes_without_a_placeholder() -> None:
    template = '["po/{locale}.po", "po/messages.pot"]'
    assert parse(surface(files=template, fmt="po")).i18n is not None
    assert issues(surface(files='["po/{locale}.po", "po/en.po"]', fmt="po")) == [
        "i18n.surfaces[0].files[1]: add {locale} (or {android}) where the path names the locale"
    ]
    assert issues(surface(files='"web/messages.pot"')) == [
        "i18n.surfaces[0].files[0]: add {locale} (or {android}) where the path names the locale"
    ]


def test_a_syntax_this_version_cannot_read_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    unread = dataclasses.replace(placeholders.SYNTAXES["python-brace"], module=None)
    monkeypatch.setitem(placeholders.SYNTAXES, "python-brace", unread)
    assert issues(surface('placeholders = "python-brace"')) == [
        "i18n.surfaces[0].placeholders: placeholder syntax 'python-brace' is not supported by "
        "this version (supported: printf, apple-printf, icu, go-template, i18next)"
    ]


def test_a_multi_locale_format_takes_no_placeholder(monkeypatch: pytest.MonkeyPatch) -> None:
    xcstrings = dataclasses.replace(formats.FORMATS["xcstrings"], reader="tests:none")
    monkeypatch.setitem(formats.FORMATS, "xcstrings", xcstrings)
    found = issues(surface(files='"ios/{locale}.xcstrings"', fmt="xcstrings"))
    assert found == [
        "i18n.surfaces[0].files[0]: a xcstrings file holds every locale: remove {locale}"
    ]
    assert parse(surface(files='"ios/Localizable.xcstrings"', fmt="xcstrings")).i18n is not None


def test_rules_table() -> None:
    found = issues(MINIMAL + '\n[rules]\nI999 = "off"\nmising-key = "warn"\n')
    assert found == [
        "rules.I999: unknown rule 'I999'",
        "rules.mising-key: unknown rule 'mising-key'; did you mean 'I001'?",
    ]


def test_a_gate_this_version_cannot_run_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    gate = dataclasses.replace(gates.GATES["a11y"], runner=None)
    monkeypatch.setitem(gates.GATES, "a11y", gate)
    found = issues('version = 1\n[a11y]\ncompose = "android/src"\n')
    assert found == ["a11y: the a11y gate is not supported by this version"]


def test_constants_section() -> None:
    settings = parse(
        """
version = 1
[[constants.sets]]
name = "errors"
expected = ["E1", "E2"]
sources = [
  { name = "go", files = "backend/*.go" },
  { name = "custom", files = "x.txt", pattern = 'code "(\\w+)"' },
  { name = "typed", files = "x.txt", language = "kotlin" },
]
"""
    )
    assert settings.constants is not None
    assert settings.constants.sets[0].expected == ("E1", "E2")
    assert settings.configured_gates() == ["constants"]


def test_constants_semantic_checks() -> None:
    found = issues(
        """
version = 1
[[constants.sets]]
name = "errors"
sources = [{ name = "go", files = "a.go" }, { name = "go", files = "a.txt" }]
[[constants.sets]]
name = "errors"
sources = [{ name = "only", files = "a.go", language = "cobol" }]
[[constants.sets]]
name = "flags"
sources = [{ name = "only", files = "a.go", pattern = "(" }]
"""
    )
    assert found == [
        "constants.sets[1].sources[0].language: expected one of 'go', 'swift', 'kotlin', "
        "'typescript', 'javascript', 'dart', got 'cobol'",
        "constants.sets[2].sources[0].pattern: invalid regular expression: missing ), "
        "unterminated subpattern at position 0",
    ]
    found = issues(
        """
version = 1
[[constants.sets]]
name = "errors"
sources = [{ name = "go", files = "a.go" }, { name = "go", files = "a.txt" }]
[[constants.sets]]
name = "errors"
sources = [{ name = "only", files = "a.go" }]
[[constants.sets]]
name = "events"
expected = ["opened"]
sources = [{ name = "both", files = "a.go", language = "go", pattern = "(x)" }]
"""
    )
    assert found == [
        "constants.sets[0].sources[1].name: duplicate source 'go'",
        "constants.sets[0].sources[1]: cannot infer the language of 'a.txt': set language or "
        "pattern",
        "constants.sets[1].name: duplicate set name 'errors'",
        "constants.sets[1].sources: compare at least two sources, or set 'expected'",
        "constants.sets[2].sources[0]: set language or pattern, not both",
    ]


def test_a11y_section() -> None:
    settings = parse("version = 1\n[a11y]\nswiftui = \"ios\"\nnumeric-text = ['money\\(']\n")
    assert settings.a11y is not None
    assert settings.a11y.swiftui == ("ios",)
    assert issues("version = 1\n[a11y]\n") == ["a11y: set compose, swiftui or both"]
    assert issues('version = 1\n[a11y]\ncompose = "a"\nnumeric-text = ["("]\n') == [
        "a11y.numeric-text[0]: invalid regular expression: missing ), unterminated subpattern "
        "at position 0"
    ]


def test_load(tmp_path: Path) -> None:
    path = tmp_path / "i18n-gates.toml"
    path.write_text("﻿" + MINIMAL, encoding="utf-8")
    assert config.load(path).version == 1


def test_load_missing_file(tmp_path: Path) -> None:
    with pytest.raises(config.ConfigError) as caught:
        config.load(tmp_path / "i18n-gates.toml")
    assert str(caught.value).endswith("i18n-gates.toml: not found; create it or pass --config")


def test_load_unreadable_file(tmp_path: Path) -> None:
    with pytest.raises(config.ConfigError) as caught:
        config.load(tmp_path)
    assert ": cannot read: " in str(caught.value)
    path = tmp_path / "latin1.toml"
    path.write_bytes(b"version = 1 # \xe9\n")
    with pytest.raises(config.ConfigError, match="cannot read: "):
        config.load(path)


def test_issue_without_path() -> None:
    assert str(config.Issue("", "nothing")) == "nothing"


def test_option_refuses_a_mutable_default() -> None:
    with pytest.raises(TypeError, match="mutable defaults must be empty"):
        config.option("doc", default=["x"])


def test_toml_names() -> None:
    assert config.toml_name("source_locale") == "source-locale"
    assert config.toml_name("from_") == "from"
