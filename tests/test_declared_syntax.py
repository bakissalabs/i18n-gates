"""What a reader declares beyond keys and values: the syntax of each value, ordinal plural
families, and whether the file it reads is the source.

A stand-in format reads ``key<TAB>syntax<TAB>value`` lines (``-`` for no syntax); a key written
``name#category`` is a form of the plural family ``name``, ``name#ordinal#category`` a form
of an ordinal family, and ``name#exact#category`` a form of a family whose ``zero`` is an exact
match for 0.
"""

from __future__ import annotations

import sys
import types
from collections.abc import Iterator
from pathlib import Path

import pytest

from i18n_gates import config, runner
from i18n_gates.formats import FORMATS, Format, SourceFile
from i18n_gates.gates import Project
from i18n_gates.model import Catalog, Location, Message, PluralFamily
from i18n_gates.placeholders import DIALECTS, SYNTAXES, Parsed, Placeholder, Syntax, lookup

SEEN: list[tuple[str, bool]] = []


def read(source: SourceFile) -> list[Catalog]:
    """The stand-in reader."""
    assert source.locale is not None
    SEEN.append((source.path, source.is_source))
    catalog = Catalog(source.path, source.locale)
    for number, line in enumerate(source.data.decode().splitlines(), start=1):
        key, syntax, value = line.split("\t")
        where = Location(source.path, number, 1)
        message = Message(key, value, where, where, syntax=None if syntax == "-" else syntax)
        name, _, category = key.rpartition("#")
        if not name:
            catalog.messages[key] = message
            continue
        base, _, kind = name.partition("#")
        family = catalog.families.setdefault(
            name,
            PluralFamily(name, {}, where, ordinal=kind == "ordinal", exact_zero=kind == "exact"),
        )
        assert base
        family.forms[category] = message
    return [catalog]


def dollar(text: str) -> Parsed:
    """A syntax whose arguments are ``$words``."""
    found = []
    for offset, word in _words(text):
        if word.startswith("$"):
            found.append(Placeholder(word, word, offset))
    return Parsed(tuple(found))


def _words(text: str) -> Iterator[tuple[int, str]]:
    offset = 0
    for word in text.split(" "):
        yield offset, word
        offset += len(word) + 1


class Block(types.SimpleNamespace):
    argument: str
    kind: str
    selectors: tuple[str, ...]


def plural_blocks(text: str) -> list[Block]:
    """``plural:count:one,other`` is a plural block."""
    kind, _, rest = text.partition(":")
    if kind != "plural":
        return []
    argument, _, categories = rest.partition(":")
    return [Block(argument=argument, kind=kind, selectors=tuple(categories.split(",")))]


@pytest.fixture(autouse=True)
def stand_ins(monkeypatch: pytest.MonkeyPatch) -> None:
    SEEN.clear()
    reader = types.ModuleType("stand_in_format")
    reader.read = read  # type: ignore[attr-defined]
    with_blocks = types.ModuleType("stand_in_blocks")
    with_blocks.parse = lambda text: Parsed(())  # type: ignore[attr-defined]
    with_blocks.plural_blocks = plural_blocks  # type: ignore[attr-defined]
    words = types.ModuleType("stand_in_dollar")
    words.parse = dollar  # type: ignore[attr-defined]
    for module in (reader, with_blocks, words):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setitem(FORMATS, "po", Format("po", reader="stand_in_format:read"))
    monkeypatch.setitem(DIALECTS, "dollar", Syntax("dollar", "stand_in_dollar", "$words"))
    monkeypatch.setitem(DIALECTS, "blocks", Syntax("blocks", "stand_in_blocks", "blocks"))


def check(tmp_path: Path, files: dict[str, list[str]], surface: str = "") -> list[str]:
    for name, lines in files.items():
        (tmp_path / name).write_text("\n".join(lines), encoding="utf-8")
    settings = config.parse(
        'version = 1\n[i18n]\nsource-locale = "en"\n[[i18n.surfaces]]\nname = "app"\n'
        f'format = "po"\nfiles = "{{locale}}.po"\n{surface}\n'
    )
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    return [f"{finding.location} {finding.rule} {finding.message}" for finding in findings]


def test_lookup_finds_syntaxes_and_dialects() -> None:
    assert lookup("icu") is SYNTAXES["icu"]
    assert lookup("dollar") is DIALECTS["dollar"]
    with pytest.raises(KeyError):
        lookup("nothing")


def test_a_syntax_or_format_without_a_module_cannot_load() -> None:
    with pytest.raises(LookupError, match="has no reader"):
        Syntax("later", None, "not yet").load()
    with pytest.raises(LookupError, match="has no reader"):
        Format("later", reader=None).load_reader()


def test_the_loader_tells_the_reader_which_file_is_the_source(tmp_path: Path) -> None:
    check(tmp_path, {"en.po": ["a\t-\tA"], "fr.po": ["a\t-\tB"]})
    assert sorted(SEEN) == [("en.po", True), ("fr.po", False)]


def test_a_declared_syntax_reads_the_value(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.po": ["a\tdollar\tHi $name", "b\t-\t$x"],
            "fr.po": ["a\tdollar\tSalut $nom", "b\t-\t$y"],
        },
    )
    # "b" declares no syntax and its format has none: its value is not read.
    assert found == [
        'fr.po:1:1 I101 "a" has $nom, which its source does not have',
        'fr.po:1:1 I102 "a" lost $name of its source',
    ]


def test_a_translation_is_read_in_the_syntax_of_its_source(tmp_path: Path) -> None:
    found = check(tmp_path, {"en.po": ["a\tdollar\tHi $name"], "fr.po": ["a\t-\tSalut"]})
    assert found == ['fr.po:1:1 I102 "a" lost $name of its source']


def test_a_configured_syntax_overrides_the_declared_one(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {"en.po": ["a\tdollar\tHi $name %s"], "fr.po": ["a\tdollar\tSalut $nom %s"]},
        surface='placeholders = "printf"',
    )
    assert found == []


def test_a_plural_family_declares_its_syntax_on_its_forms(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.po": ["n#one\tdollar\tOne file", "n#other\tdollar\t$count files"],
            "de.po": ["n#one\tdollar\tEine Datei", "n#other\tdollar\t$anzahl Dateien"],
        },
    )
    assert found == [
        'de.po:1:1 I102 "n" lost $count of its source',
        'de.po:2:1 I101 "n#other" has $anzahl, which its source does not have',
    ]


def test_the_plural_hook_follows_the_declared_syntax(tmp_path: Path) -> None:
    found = check(
        tmp_path,
        {
            "en.po": ["a\tblocks\tplural:count:one,other", "b\t-\tplural:count:one"],
            "es.po": ["a\tblocks\tplural:count:one,other", "b\t-\tplural:count:one"],
        },
    )
    assert found == [
        'es.po:1:1 I201 "a": plural {count} has [one, other]; es needs [one, many, other] '
        "(CLDR 49): add many"
    ]


def test_an_ordinal_family_is_checked_against_the_ordinal_categories(tmp_path: Path) -> None:
    english = [f"rank#ordinal#{category}\t-\t{category}" for category in ("one", "two", "few")]
    found = check(
        tmp_path,
        {
            "en.po": [*english, "rank#ordinal#other\t-\tth"],
            "fr.po": ["rank#ordinal#one\t-\ter", "rank#ordinal#two\t-\tnd"],
            "ja.po": ["rank#ordinal#other\t-\t番"],
        },
    )
    assert found == [
        'fr.po:1:1 I204 "rank#ordinal" has [one, two]; fr needs [one, other] (CLDR 49): '
        "add other; remove two, never selected in fr"
    ]


def test_a_zero_exact_match_is_allowed_everywhere(tmp_path: Path) -> None:
    def forms(*categories: str) -> list[str]:
        return [f"n#exact#{category}\t-\t{category}" for category in categories]

    found = check(
        tmp_path,
        {
            "en.po": forms("zero", "one", "other"),
            "ar.po": forms("zero", "one", "two", "few", "many", "other"),
            # Arabic zero is 0 alone: an exact match for 0 stands for it.
            "de.po": forms("zero", "other"),
        },
    )
    assert found == [
        'de.po:1:1 I201 "n#exact" has [zero, other]; de needs [one, other] (CLDR 49): add one'
    ]
    # In Arabic, zero is a category of its own; without it, it is still required.
    alone = tmp_path / "alone"
    alone.mkdir()
    found = check(
        alone,
        {"en.po": forms("one", "other"), "ar.po": forms("one", "two", "few", "many", "other")},
    )
    assert found == [
        'ar.po:1:1 I201 "n#exact" has [one, two, few, many, other]; ar needs '
        "[zero, one, two, few, many, other] (CLDR 49): add zero"
    ]


def test_a_plain_translation_of_a_plural_source_is_its_other_form(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        FORMATS, "po", Format("po", reader="stand_in_format:read", plain_is_other=True)
    )
    found = check(
        tmp_path,
        {
            "en.po": ["n#one\t-\tOne file", "n#other\t-\tFiles", "a\t-\tA"],
            "fr.po": ["n\t-\tFichiers", "a\t-\tA"],
            "ja.po": ["n\t-\tファイル", "a\t-\tA"],
        },
    )
    assert found == [
        'fr.po:1:1 I201 "n" has [other]; fr needs [one, many, other] (CLDR 49): add one, many'
    ]


def test_without_a_source_catalog_plain_messages_stay_plain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        FORMATS, "po", Format("po", reader="stand_in_format:read", plain_is_other=True)
    )
    found = check(tmp_path, {"fr.po": ["n\t-\tFichiers"]})
    assert found == ['i18n-gates.toml G002 surface "app": no catalog for the source locale en']
