from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from i18n_gates import config, schema

PUBLISHED = Path(__file__).parent.parent / "schema" / "i18n-gates.schema.json"

ACCEPTED = """
version = 1

[i18n]
source-locale = "en-US"
brand-names = ["Acme"]
brand-apostrophe = "forbid"
same-locales = true
plurals = { fr = ["one", "other"] }
length-ratio = 1.8
length-ratio-min-length = 10
untranslated-allow = ["OK"]
ignore = [{ rule = "I402", keys = ["brand.*"], locales = ["de-DE"], reason = "names" }]

[[i18n.surfaces]]
name = "web"
format = "json"
files = ["web/messages/{locale}.json"]
source-locale = "en-US"
locales = { from = "web/i18n/routing.ts", pattern = "'([a-z]{2}-[A-Z]{2})'" }
partial = [{ keys = "legal.*", locales = ["en-US", "fr-FR"] }]
ignore = [{ rule = "I001", keys = "debug.*" }]

[[i18n.surfaces]]
name = "admin"
format = "json"
files = "admin/{locale}.json"
locales = ["en-US", "fr-FR"]

[rules]
I402 = "warn"
I401 = "off"
"""

# Every section, including formats and gates this version does not run yet.
FULL = (
    ACCEPTED.partition("[rules]")[0]
    + """
[[i18n.surfaces]]
name = "android"
format = "android-strings"
files = "android/res/values{android}/strings.xml"
locales = ["en-US", "fr-FR"]

[[constants.sets]]
name = "error-codes"
expected = ["E1"]
sources = [
  { name = "go", files = "backend/*.go" },
  { name = "swift", files = ["ios/Errors.swift"], language = "swift" },
  { name = "custom", files = "x.txt", pattern = "code (\\\\w+)" },
]

[a11y]
compose = "android/app/src/main/java"
swiftui = ["ios/App"]
numeric-text = ['formatMoney\\(']

[rules]
I402 = "warn"
I401 = "off"
"""
)


def validator() -> Any:
    return jsonschema.Draft202012Validator(schema.generate())


def test_published_schema_is_generated_from_the_model() -> None:
    assert PUBLISHED.read_text(encoding="utf-8") == schema.render(), (
        "regenerate it: python -m i18n_gates.schema > schema/i18n-gates.schema.json"
    )


def test_schema_is_a_valid_draft_2020_12_schema() -> None:
    jsonschema.Draft202012Validator.check_schema(schema.generate())


def test_every_model_field_is_documented() -> None:
    document = schema.generate()
    for definition in [document, *document["$defs"].values()]:
        assert definition["description"]
        for name, prop in definition["properties"].items():
            assert prop["description"], name


def test_a_configuration_the_tool_accepts_is_valid_for_the_schema() -> None:
    config.parse(ACCEPTED)
    validator().validate(tomllib.loads(ACCEPTED))
    validator().validate(tomllib.loads(FULL))
    validator().validate(
        {
            "version": 1,
            "i18n": {
                "source-locale": "en",
                "surfaces": [{"name": "a", "format": "json", "files": "a/{locale}.json"}],
            },
        }
    )


@pytest.mark.parametrize(
    "toml",
    [
        pytest.param("version = 2\n[i18n]\n", id="version"),
        pytest.param(ACCEPTED.replace('format = "json"', 'fromat = "json"'), id="unknown key"),
        pytest.param(ACCEPTED.replace('format = "json"', 'format = "yaml"'), id="unknown format"),
        pytest.param(ACCEPTED.replace("same-locales = true", "same-locales = 1"), id="type"),
        pytest.param(ACCEPTED.replace('name = "web"', 'name = "bad name"'), id="name pattern"),
        pytest.param(ACCEPTED.replace("length-ratio = 1.8", "length-ratio = 1"), id="bound"),
        pytest.param(ACCEPTED.replace('I402 = "warn"', 'I402 = "loud"'), id="severity"),
        pytest.param(
            ACCEPTED.replace('brand-apostrophe = "forbid"', 'brand-apostrophe = "x"'), id="literal"
        ),
        pytest.param(ACCEPTED.replace('fr = ["one", "other"]', 'fr = ["lots"]'), id="category"),
        pytest.param(
            ACCEPTED.replace('files = "admin/{locale}.json"', "files = []"), id="min items"
        ),
        pytest.param(
            ACCEPTED.replace(
                'locales = ["en-US", "fr-FR"]\n\n[rules]', 'locales = "fr-FR"\n\n[rules]'
            ),
            id="union",
        ),
        pytest.param("version = 1\n[i18n]\n", id="required"),
    ],
)
def test_a_structural_error_fails_both_the_tool_and_the_schema(toml: str) -> None:
    assert toml != ACCEPTED
    document = tomllib.loads(toml)
    assert not validator().is_valid(document)
    with pytest.raises(config.ConfigError):
        config.parse(toml)


def test_render_is_stable_json() -> None:
    assert json.loads(schema.render()) == schema.generate()
    assert schema.render().endswith("}\n")
