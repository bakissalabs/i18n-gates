"""Plural categories: the CLDR data, I201, I203, I204 and ``i18n-gates plurals``.

Set ``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite the reference outputs after a deliberate
change, then review the diff.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path
from typing import NamedTuple

import pytest

from i18n_gates import cli, config, plurals, runner
from i18n_gates.gates import Project
from i18n_gates.gates.i18n import plurals as plural_gate
from i18n_gates.placeholders import SYNTAXES, Parsed, Syntax
from i18n_gates.plurals import Kind, cldr

ROOT = Path(__file__).parent.parent
FIXTURE = Path(__file__).parent / "fixtures" / "plurals"


def required(tag: str, kind: Kind = Kind.CARDINAL) -> list[str]:
    rules = plurals.lookup(tag)
    assert rules is not None, tag
    return [category.name for category in rules.of(kind) if category.required]


def allowed(tag: str, kind: Kind = Kind.CARDINAL) -> list[str]:
    rules = plurals.lookup(tag)
    assert rules is not None, tag
    return [category.name for category in rules.of(kind)]


# ------------------------------------------------------------------------------- the data


def test_the_data_is_cldr_49() -> None:
    assert plurals.CLDR_VERSION == "49"
    assert len(cldr.CARDINAL) == 225
    assert len(cldr.ORDINAL) == 109


@pytest.mark.parametrize("language", ["fr", "es", "it", "pt"])
def test_romance_languages_require_many(language: str) -> None:
    # "1 million de jours": CLDR selects many for large round numbers.
    assert required(language) == ["one", "many", "other"]


def test_polish_does_not_require_other_for_integers() -> None:
    assert required("pl") == ["one", "few", "many"]
    assert allowed("pl") == ["one", "few", "many", "other"]


def test_the_most_specific_cldr_locale_wins() -> None:
    portugal = plurals.lookup("pt-PT")
    brazil = plurals.lookup("pt-BR")
    assert portugal is not None
    assert brazil is not None
    assert portugal.locale == "pt-PT"
    assert brazil.locale == "pt"
    # 0 is "one" in Brazil and "other" in Portugal.
    assert "0" in portugal.cardinal[-1].integers
    assert brazil.cardinal[0].integers.startswith("0, 1")


def test_fallback_through_script_and_region() -> None:
    rules = plurals.lookup("sr-Latn-RS")
    assert rules is not None
    assert rules.locale == "sr"
    assert plurals.lookup("tlh") is None


def test_english_ordinals_and_the_root_fallback() -> None:
    assert required("en", Kind.ORDINAL) == ["one", "two", "few", "other"]
    assert "ak" not in cldr.ORDINAL
    assert required("ak", Kind.ORDINAL) == ["other"]


def test_every_locale_has_other_and_categories_in_cldr_order() -> None:
    order = ("zero", "one", "two", "few", "many", "other")
    for table in (cldr.CARDINAL, cldr.ORDINAL):
        for locale, rules in table.items():
            names = [rule[0] for rule in rules]
            assert names[-1] == "other", locale
            assert names == sorted(names, key=order.index), locale


# ------------------------------------------------------------------------- the generator


def load_generator() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location("gen_cldr", ROOT / "tools" / "gen_cldr.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def source_document(table: dict[str, tuple[cldr.Rule, ...]], key: str) -> bytes:
    """A CLDR supplemental document holding ``table``, as cldr-json writes its rules."""
    rules = {
        locale: {
            f"pluralRule-count-{category}": " ".join(
                part
                for part in (
                    condition,
                    f"@integer {integers}" if integers else "",
                    f"@decimal {decimals}" if decimals else "",
                )
                if part
            )
            for category, condition, integers, decimals in entries
        }
        for locale, entries in table.items()
    }
    document = {"supplemental": {"version": {"_cldrVersion": "49"}, key: rules}}
    return json.dumps(document, ensure_ascii=False).encode()


def test_rendering_the_committed_data_gives_the_committed_module_byte_for_byte() -> None:
    generator = load_generator()
    cardinal = generator.rules_of(
        source_document(cldr.CARDINAL, "plurals-type-cardinal"), "plurals-type-cardinal"
    )
    ordinal = generator.rules_of(
        source_document(cldr.ORDINAL, "plurals-type-ordinal"), "plurals-type-ordinal"
    )
    module = generator.render(cardinal, ordinal).encode("utf-8")
    assert module == (ROOT / "src" / "i18n_gates" / "plurals" / "cldr.py").read_bytes()


def test_the_generator_parses_cldr_rules() -> None:
    generator = load_generator()
    assert generator.parse_rule("i = 1 and v = 0 @integer 1") == ("i = 1 and v = 0", "1", "")
    assert generator.parse_rule(" @integer 0, 2~16, … @decimal 0.0~1.5, …") == (
        "",
        "0, 2~16, …",
        "0.0~1.5, …",
    )
    assert generator.parse_rule("   @decimal 0.0~1.5") == ("", "", "0.0~1.5")


def test_the_generator_refuses_unpinned_or_unexpected_data(tmp_path: Path) -> None:
    generator = load_generator()
    (tmp_path / "plurals.json").write_bytes(b"{}")
    with pytest.raises(generator.SourceError, match="SHA-256"):
        generator.fetch("plurals.json", tmp_path)
    key = "plurals-type-cardinal"
    wrong_version = json.dumps({"supplemental": {"version": {"_cldrVersion": "48"}, key: {}}})
    with pytest.raises(generator.SourceError, match="CLDR 48"):
        generator.rules_of(wrong_version.encode(), key)
    no_other = {"xx": {"pluralRule-count-one": "n = 1 @integer 1"}}
    document = {"supplemental": {"version": {"_cldrVersion": "49"}, key: no_other}}
    with pytest.raises(generator.SourceError, match="no rule for other"):
        generator.rules_of(json.dumps(document).encode(), key)
    document["supplemental"][key] = {"xx": {"pluralRule-count-lots": "@integer 1"}}
    with pytest.raises(generator.SourceError, match="unexpected entry"):
        generator.rules_of(json.dumps(document).encode(), key)


# ------------------------------------------------------------------------------- the gate


def check(tmp_path: Path, files: dict[str, str], i18n: str = "", surface: str = "") -> list[str]:
    """Run the i18n gate on one json surface and render each finding."""
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    settings = config.parse(
        f'version = 1\n[i18n]\nsource-locale = "en"\n{i18n}\n'
        f'[[i18n.surfaces]]\nname = "app"\nformat = "json"\nfiles = "{{locale}}.json"\n{surface}\n'
    )
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    # Only what the key and plural checks report: the other checks have their own tests.
    return [
        f"{finding.location} {finding.rule} {finding.message}"
        for finding in findings
        if finding.rule[:2] in {"G0", "I0", "I2"}
    ]


def family(*categories: str) -> str:
    forms = ", ".join(f'"{category}": "{category} form"' for category in categories)
    return f'{{"items": {{{forms}}}}}'


ENGLISH = {"en.json": family("one", "other")}


def test_a_missing_category_is_reported_on_the_family(tmp_path: Path) -> None:
    found = check(tmp_path, {**ENGLISH, "es.json": family("one", "other")})
    assert found == [
        'es.json:1:12 I201 "items" has [one, other]; es needs [one, many, other] (CLDR 49): '
        "add many"
    ]


def test_a_category_the_locale_never_selects_is_reported(tmp_path: Path) -> None:
    found = check(tmp_path, {"en.json": family("zero", "one", "two", "other")})
    assert found == [
        'en.json:1:12 I201 "items" has [zero, one, two, other]; en needs [one, other] '
        "(CLDR 49): remove zero, two, never selected in en"
    ]


def test_missing_and_extra_together(tmp_path: Path) -> None:
    found = check(tmp_path, {**ENGLISH, "ru.json": family("one", "two", "other")})
    assert found == [
        'ru.json:1:12 I201 "items" has [one, two, other]; ru needs [one, few, many] '
        "(CLDR 49): add few, many; remove two, never selected in ru"
    ]


def test_polish_with_or_without_other_passes(tmp_path: Path) -> None:
    files = {
        **ENGLISH,
        "pl.json": family("one", "few", "many"),
        "pl-PL.json": family("one", "few", "many", "other"),
    }
    assert check(tmp_path, files) == []


def test_a_family_of_the_source_with_a_single_form_elsewhere(tmp_path: Path) -> None:
    found = check(tmp_path, {**ENGLISH, "de.json": '{"items": {"other": "n"}}'})
    assert found == [
        'de.json:1:12 I201 "items" has [other]; de needs [one, other] (CLDR 49): add one'
    ]


def test_portugal_is_checked_with_its_own_rules(tmp_path: Path) -> None:
    files = {**ENGLISH, "pt-PT.json": family("one", "many", "other")}
    assert check(tmp_path, files) == []


def test_configured_categories_replace_the_cldr_ones(tmp_path: Path) -> None:
    files = {
        **ENGLISH,
        "fr.json": family("one", "other"),
        "fr-CA.json": family("one", "many", "other"),
        "pt-PT.json": family("one", "other"),
        "pt-BR.json": family("one", "other"),
    }
    found = check(tmp_path, files, i18n='plurals = { fr = ["other", "one"], pt-PT = ["one"] }')
    assert found == [
        'pt-BR.json:1:12 I201 "items" has [one, other]; pt-BR needs [one, many, other] '
        "(CLDR 49): add many"
    ]


def test_a_configured_category_must_be_written(tmp_path: Path) -> None:
    found = check(
        tmp_path, {"en.json": family("one", "other")}, i18n='plurals = { en = ["zero", "other"] }'
    )
    assert found == [
        'en.json:1:12 I201 "items" has [one, other]; en needs [zero, other] ([i18n.plurals]): '
        "add zero"
    ]


def test_an_unknown_locale_is_reported_once_on_its_catalog(tmp_path: Path) -> None:
    files = {**ENGLISH, "tlh.json": family("one", "other")}
    found = check(tmp_path, files)
    assert found == [
        "tlh.json I203 CLDR 49 has no plural rules for tlh, so its plural forms cannot be "
        "checked; declare its categories in [i18n.plurals]"
    ]


def test_an_unknown_locale_without_plurals_has_nothing_to_check(tmp_path: Path) -> None:
    files = {"en.json": '{"items": "Items"}', "tlh.json": '{"items": "Doch"}'}
    assert check(tmp_path, files) == []


@pytest.mark.usefixtures("icu")
def test_an_icu_plural_or_selectordinal_is_a_plural_to_check(tmp_path: Path) -> None:
    files = {
        "en.json": '{"a": "plural:n:one,other", "b": "select:g:x"}',
        "tlh.json": '{"a": "selectordinal:rank:other", "b": "select:g:x"}',
        "tlh-Latn.json": '{"a": "plural:n:other"}',
        "tok.json": '{"a": "x", "b": "select:g:x"}',
    }
    found = check(tmp_path, files, surface='placeholders = "icu"')
    assert [line.split(" CLDR")[0] for line in found if " I203 " in line] == [
        "tlh-Latn.json I203",
        "tlh.json I203",
    ]


def test_configured_categories_teach_an_unknown_locale(tmp_path: Path) -> None:
    files = {**ENGLISH, "tlh.json": family("one", "other")}
    found = check(tmp_path, files, i18n='plurals = { tlh = ["other"] }')
    assert found == [
        'tlh.json:1:12 I201 "items" has [one, other]; tlh needs [other] ([i18n.plurals]): '
        "remove one, never selected in tlh"
    ]


def test_plural_findings_can_be_suspended(tmp_path: Path) -> None:
    files = {**ENGLISH, "fr.json": family("one", "other"), "tlh.json": family("one", "other")}
    ignore = (
        'ignore = [{ rule = "I201", keys = "items", locales = ["fr"] }, '
        '{ rule = "I203", locales = ["tlh"] }]'
    )
    assert check(tmp_path, files, i18n=ignore) == []


# ---------------------------------------------------------------- ICU plural arguments


class Block(NamedTuple):
    argument: str
    kind: str
    selectors: tuple[str, ...]


def fake_icu(text: str) -> list[Block]:
    """Stand-in for an ICU reader: ``plural:count:one,other|selectordinal:rank:one`` …"""
    blocks = []
    for part in text.split("|"):
        if part.count(":") == 2:
            kind, argument, categories = part.split(":")
            blocks.append(Block(argument, kind, tuple(categories.split(","))))
    return blocks


@pytest.fixture
def icu(monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("fake_icu_syntax")
    module.plural_blocks = fake_icu  # type: ignore[attr-defined]
    module.parse = lambda text: Parsed(())  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fake_icu_syntax", module)
    monkeypatch.setitem(SYNTAXES, "icu", Syntax("icu", "fake_icu_syntax", "ICU"))


@pytest.mark.usefixtures("icu")
def test_icu_plural_and_selectordinal(tmp_path: Path) -> None:
    files = {
        "en.json": '{"a": "plural:count:one,other|selectordinal:rank:one,two,few,other"}',
        "fr.json": '{"a": "plural:count:one,other|selectordinal:rank:one,two,other"}',
        "pl.json": '{"a": "plural:count:one,few,many,other|selectordinal:rank:other|select:g:x"}',
    }
    found = check(tmp_path, files, surface='placeholders = "icu"')
    assert found == [
        'fr.json:1:8 I201 "a": plural {count} has [one, other]; fr needs [one, many, other] '
        "(CLDR 49): add many",
        'fr.json:1:8 I204 "a": selectordinal {rank} has [one, two, other]; fr needs '
        "[one, other] (CLDR 49): remove two, never selected in fr",
    ]


@pytest.mark.usefixtures("icu")
def test_icu_in_plural_forms_and_unknown_keywords(tmp_path: Path) -> None:
    files = {
        "en.json": '{"items": {"one": "x", "other": "plural:n:one,lots,other"}}',
    }
    found = check(tmp_path, files, surface='placeholders = "icu"')
    assert found == [
        'en.json:1:34 I201 "items.other": plural {n} has [one, other, lots]; en needs '
        "[one, other] (CLDR 49): remove lots, never selected in en"
    ]


@pytest.mark.usefixtures("icu")
def test_ordinals_ignore_configured_categories_and_unknown_locales(tmp_path: Path) -> None:
    files = {
        "en.json": '{"a": "selectordinal:rank:other"}',
        "tlh.json": '{"a": "selectordinal:rank:other|plural:n:other"}',
    }
    found = check(
        tmp_path, files, i18n='plurals = { en = ["other"], tlh = ["other"] }',
        surface='placeholders = "icu"',
    )  # fmt: skip
    assert found == [
        'en.json:1:8 I204 "a": selectordinal {rank} has [other]; en needs '
        "[one, two, few, other] (CLDR 49): add one, two, few"
    ]


def test_a_syntax_without_the_hook_checks_families_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bare = types.ModuleType("bare_syntax")
    bare.parse = lambda text: Parsed(())  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "bare_syntax", bare)
    monkeypatch.setitem(SYNTAXES, "icu", Syntax("icu", "bare_syntax", "ICU"))
    files = {"en.json": '{"a": "plural:count:zero,other"}'}
    assert check(tmp_path, files, surface='placeholders = "icu"') == []
    assert plural_gate.SELECTORS_HOOK == "plural_blocks"


def test_the_icu_reader_feeds_the_plural_rules(tmp_path: Path) -> None:
    files = {
        "en.json": '{"a": "{n, plural, one {# day} other {# days}}"}',
        "fr.json": '{"a": "{n, plural, =0 {aucun} one {# jour} other {# jours}}"}',
    }
    found = check(tmp_path, files, surface='placeholders = "icu"')
    assert found == [
        'fr.json:1:8 I201 "a": plural {n} has [one, other, =0]; fr needs [one, many, other] '
        "(CLDR 49): add many"
    ]


def test_exact_matches_stand_for_the_categories_they_name_in_full(tmp_path: Path) -> None:
    files = {
        # English one is 1 alone; French one is 0 and 1; Arabic zero, one, two are 0, 1, 2.
        "en.json": '{"a": "{n, plural, =1 {# day} other {# days}}"}',
        "fr.json": '{"a": "{n, plural, =0 {a} =1 {b} many {c} other {d}}"}',
        "ar.json": '{"a": "{n, plural, =0 {a} =1 {b} =2 {c} few {d} many {e} other {f}}"}',
        # Russian one goes on (1, 21, 31…): no exact match can stand for it.
        "ru.json": '{"a": "{n, plural, =1 {a} few {b} many {c} other {d}}"}',
        # Spanish one is 1 alone; Portuguese one is 0 and 1, which =1 alone does not cover.
        "es.json": '{"a": "{n, plural, =1 {a} many {b} other {c}}"}',
        "pt.json": '{"a": "{n, plural, =1 {a} many {b} other {c}}"}',
        # An offset applies to keywords, not to exact matches: =2 is one after offset:1.
        "de.json": '{"a": "{n, plural, offset:1 =0 {a} =2 {b} other {c}}"}',
        "it.json": '{"a": "{n, plural, offset:1 =1 {a} many {b} other {c}}"}',
    }
    found = check(tmp_path, files, surface='placeholders = "icu"')
    assert found == [
        'it.json:1:8 I201 "a": plural {n} has [many, other, =1]; it needs [one, many, other] '
        "(CLDR 49): add one",
        'pt.json:1:8 I201 "a": plural {n} has [many, other, =1]; pt needs [one, many, other] '
        "(CLDR 49): add one",
        'ru.json:1:8 I201 "a": plural {n} has [few, many, other, =1]; ru needs [one, few, many] '
        "(CLDR 49): add one",
    ]


def test_cldr_samples_read_as_integers() -> None:
    rules = plurals.lookup("fr")
    assert rules is not None
    one, many, other = rules.cardinal
    assert one.integer_samples() == (0, 1)
    assert one.listed_integers() == frozenset({0, 1})
    assert many.integer_samples()[:2] == (1000000, 1000000)
    assert many.listed_integers() is None
    assert 5 in other.integer_samples()
    polish = plurals.lookup("pl")
    assert polish is not None
    assert polish.cardinal[-1].listed_integers() is None  # other: decimals only


def test_the_rules_of_the_module() -> None:
    assert plural_gate.RULES == ("I201", "I203", "I204")


# ------------------------------------------------------------------- reference project


def run_fixture(capsys: pytest.CaptureFixture[str], *arguments: str) -> str:
    code = cli.main(["check", "--config", str(FIXTURE / "i18n-gates.toml"), *arguments])
    captured = capsys.readouterr()
    assert captured.err == ""
    assert code == cli.FINDINGS
    return captured.out


def compare(name: str, actual: str) -> None:
    reference = FIXTURE.parent / f"plurals.{name}"
    if os.environ.get("I18N_GATES_UPDATE_REFERENCES"):
        reference.write_text(actual, encoding="utf-8", newline="\n")
    assert actual == reference.read_text(encoding="utf-8")


def test_reference_text_output(capsys: pytest.CaptureFixture[str]) -> None:
    compare("txt", run_fixture(capsys))


def test_reference_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    document = json.loads(run_fixture(capsys, "--format", "json"))
    document["tool"]["version"] = "<version>"
    compare("json", json.dumps(document, indent=2) + "\n")


# ---------------------------------------------------------------------- the command


def test_plurals_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["plurals", "pl_PL"]) == cli.OK
    out = capsys.readouterr().out
    assert out.startswith("pl-PL (CLDR 49, the rules of pl)\n\nCardinal: the form of a count")
    assert "  one    required  integers 1\n" in out
    assert "  many   required  integers 0, 5~19, 100, 1000, 10000, 100000, 1000000, …\n" in out
    assert "  other  optional  decimals 0.0~1.5," in out
    assert "Ordinal: the form of a rank, ICU selectordinal (I204)\n  other  required" in out


def test_plurals_command_shows_decimal_samples_under_integer_ones(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["plurals", "fr"]) == cli.OK
    out = capsys.readouterr().out
    assert out.startswith("fr (CLDR 49)\n")
    assert "  one    required  integers 0, 1\n                   decimals 0.0~1.5\n" in out


@pytest.mark.parametrize(
    ("tag", "error"),
    [
        ("tlh", "CLDR 49 has no plural rules for tlh"),
        ("f!", "invalid language 'f!'"),
    ],
)
def test_plurals_command_errors(tag: str, error: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["plurals", tag]) == cli.USAGE
    assert error in capsys.readouterr().err
