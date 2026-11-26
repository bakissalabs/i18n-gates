from __future__ import annotations

import pytest

from i18n_gates.model import Catalog, Finding, Location, Message, PluralFamily, Positions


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


def test_findings_that_differ_only_in_identity_have_a_fixed_order() -> None:
    where = Location("a.json", 1, 1)
    first = Finding("I001", "same", where, surface="web", locale="de")
    second = Finding("I001", "same", where, surface="web", locale="fr")
    assert sorted({second, first}, key=Finding.sort_key) == [first, second]


def test_a_finding_on_a_place_is_placed_only_when_asked_and_compares_by_location() -> None:
    asked: list[object] = []

    class Counting(Positions):
        __slots__ = ()

        def location(self, at: object) -> Location:
            asked.append(at)
            return Location("en.json", 4, 2)

    message = Message("title", "T", 7, 8, Counting())
    finding = Finding("I002", "orphan", message.place, key="title")
    assert asked == []

    placed = Finding("I002", "orphan", Location("en.json", 4, 2), key="title")
    assert finding == placed
    assert hash(finding) == hash(placed)
    assert asked == [7, 7]
    assert finding != "I002"
    assert message.value_place.location() == Location("en.json", 4, 2)


def test_a_family_without_a_place_of_its_own_is_on_its_first_form() -> None:
    first, later = Location("en.json", 2, 3), Location("en.json", 5, 1)
    family = PluralFamily(
        "items",
        {
            "one": Message("items.one", "1", later, later),
            "other": Message("items.other", "n", first, first),
        },
    )
    assert family.location == family.place.location() == first
    catalog = Catalog("en.json", "en", families={"items": family})
    assert catalog.place_of("items").location() == first
    catalog.messages["title"] = Message("title", "T", later, later)
    assert catalog.place_of("title").location() == later
