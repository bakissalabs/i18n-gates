from __future__ import annotations

import re
from pathlib import Path

import pytest

from i18n_gates import rules
from i18n_gates.formats import FORMATS, xcstrings
from i18n_gates.gates import GATES, a11y, constants
from i18n_gates.gates.i18n import keys, language, placeholders, plurals, quality
from i18n_gates.placeholders import DIALECTS, SYNTAXES

ROOT = Path(__file__).parent.parent

#: The rules the delivered modules report; each one has its page and its tests.
DELIVERED = tuple(
    dict.fromkeys(
        keys.RULES
        + placeholders.RULES
        + plurals.RULES
        + language.RULES
        + quality.RULES
        + constants.RULES
        + a11y.RULES
        + xcstrings.RULES
    )
)


def test_the_registry_declares_thirty_three_rules_with_unique_ids_and_slugs() -> None:
    assert len(rules.RULES) == 33
    assert len(rules.BY_ID) == 33
    assert len(rules.BY_SLUG) == 33
    for rule in rules.RULES:
        assert re.fullmatch(r"[GICA]\d{3}", rule.id), rule.id
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", rule.slug), rule.slug
        assert rule.summary.endswith("."), rule.id
        assert rule.gate is None or rule.gate in GATES, rule.id


def test_rule_families_belong_to_their_gate() -> None:
    gate_of_family = {"G": None, "I": "i18n", "C": "constants", "A": "a11y"}
    for rule in rules.RULES:
        assert rule.gate == gate_of_family[rule.id[0]], rule.id


def test_the_registries_declare_every_format_syntax_and_gate() -> None:
    assert list(FORMATS) == [
        "json", "android-strings", "xcstrings", "strings", "stringsdict", "i18next", "arb",
        "go-i18n-toml", "po",
    ]  # fmt: skip
    assert list(SYNTAXES) == [
        "printf", "apple-printf", "icu", "go-template", "i18next", "python-brace",
    ]  # fmt: skip
    assert list(DIALECTS) == ["c-printf", "python-percent", "flutter-icu"]
    assert not DIALECTS.keys() & SYNTAXES.keys()
    assert list(GATES) == ["i18n", "constants", "a11y"]
    for format_ in FORMATS.values():
        assert format_.placeholders is None or format_.placeholders in SYNTAXES


def test_registered_entry_points_resolve() -> None:
    for format_ in FORMATS.values():
        if format_.available:
            assert callable(format_.load_reader())
        else:
            with pytest.raises(LookupError):
                format_.load_reader()
    for gate in GATES.values():
        if gate.available:
            assert callable(gate.load())
        else:
            with pytest.raises(LookupError):
                gate.load()
    for syntax in (*SYNTAXES.values(), *DIALECTS.values()):
        assert syntax.summary
        if syntax.available:
            assert callable(syntax.load())
        else:
            with pytest.raises(LookupError):
                syntax.load()


def test_find_and_suggest() -> None:
    assert rules.find("i001") is rules.BY_ID["I001"]
    assert rules.find("Missing-Key") is rules.BY_ID["I001"]
    assert rules.find("nope") is None
    assert rules.suggest("missing-keys") == "I001"
    assert rules.suggest("I0001") == "I001"
    assert rules.suggest("zzzzzzzz") is None
    assert rules.BY_ID["I001"].docs_url.endswith("/docs/rules/I001.md")


@pytest.mark.parametrize("rule_id", DELIVERED)
def test_every_delivered_rule_has_its_page(rule_id: str) -> None:
    page = (ROOT / "docs" / "rules" / f"{rule_id}.md").read_text(encoding="utf-8")
    rule = rules.BY_ID[rule_id]
    assert page.startswith(f"# {rule.id} · {rule.slug}\n")
    for section in ("## What it refuses", "## Why", "## Example", "## Options", "## Suspending"):
        assert section in page, (rule_id, section)


@pytest.mark.parametrize("rule_id", DELIVERED)
def test_every_delivered_rule_has_a_test(rule_id: str) -> None:
    tests = "".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "tests").rglob("*")
        if path.is_file()
        and path.suffix in (".py", ".txt", ".json")
        and path.name != Path(__file__).name
    )
    assert f'"{rule_id}"' in tests or f"  {rule_id}  " in tests, rule_id


def test_every_page_is_a_rule() -> None:
    for page in (ROOT / "docs" / "rules").glob("*.md"):
        assert page.stem in rules.BY_ID, page.name
