from __future__ import annotations

import pytest

from i18n_gates.model import Catalog, Finding, Location, Message, PluralFamily


def test_location_text() -> None:
    assert str(Location("a.json")) == "a.json"
    assert str(Location("a.json", 3)) == "a.json:3"
    assert str(Location("a.json", 3, 7)) == "a.json:3:7"


def test_a_whole_file_sorts_before_its_lines() -> None:
    assert Location("a.json").sort_key() < Location("a.json", 1, 1).sort_key()


def test_a_finding_names_a_registered_rule() -> None:
    with pytest.raises(ValueError, match="unknown rule 'X999'"):
        Finding("X999", "message", Location("a.json"))


def test_catalog_entries() -> None:
    where = Location("en.json", 2, 3)
    message = Message("items.one", "1", where, where)
    catalog = Catalog("en.json", "en")
    assert catalog.is_empty()
    catalog.families["items"] = PluralFamily("items", {"one": message}, where)
    catalog.messages["title"] = Message("title", "T", Location("en.json", 1, 2), where)
    assert catalog.keys == {"items", "title"}
    assert catalog.location_of("items") == where
    assert catalog.location_of("title") == Location("en.json", 1, 2)
    assert not catalog.is_empty()
