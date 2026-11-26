from __future__ import annotations

import pytest

from i18n_gates.formats import FORMATS, ParseError, SourceFile
from i18n_gates.formats.i18next import read
from i18n_gates.jsonpos import MAX_DEPTH
from i18n_gates.model import Catalog, Location


def catalog(text: str | bytes, locale: str = "en") -> Catalog:
    data = text.encode() if isinstance(text, str) else text
    (result,) = read(SourceFile("en.json", data, locale))
    return result


def test_the_registry_reads_i18next_files_with_their_own_syntax() -> None:
    format_ = FORMATS["i18next"]
    assert format_.load_reader() is read
    assert format_.placeholders == "i18next"
    assert not format_.implicit_plurals
    assert not format_.multi_locale


def test_nested_and_flat_keys_read_the_same() -> None:
    nested = catalog('{"cart": {"title": "Cart", "empty": {"label": "Empty"}}}')
    flat = catalog('{"cart.title": "Cart", "cart.empty.label": "Empty"}')
    assert list(nested.messages) == list(flat.messages) == ["cart.title", "cart.empty.label"]
    title = nested.messages["cart.title"]
    assert title.value == "Cart"
    assert title.location == Location("en.json", 1, 11)
    assert title.value_location == Location("en.json", 1, 21)
    assert title.syntax is None
    assert title.formatted


def test_an_array_reads_as_keys_by_index() -> None:
    result = catalog('{"steps": ["One", {"title": "Two"}, ["Three"]],\n "empty": []}')
    assert {key: message.value for key, message in result.messages.items()} == {
        "steps.0": "One",
        "steps.1.title": "Two",
        "steps.2.0": "Three",
    }
    first = result.messages["steps.0"]
    assert first.location == Location("en.json", 1, 12)
    assert first.value_location == Location("en.json", 1, 13)
    assert result.messages["steps.1.title"].location == Location("en.json", 1, 20)
    assert not result.findings


def test_an_array_item_colliding_with_a_flat_key() -> None:
    result = catalog('{"a.0": "flat",\n "a": ["listed"]}')
    assert result.messages["a.0"].value == "flat"
    (finding,) = result.findings
    assert finding.rule == "I004"
    assert finding.location == Location("en.json", 2, 8)
    assert finding.message == '"a.0" is defined twice; the first definition is on line 1'


def test_duplicate_key_is_reported_not_silently_overwritten() -> None:
    result = catalog('{\n  "a": "first",\n  "a": "second"\n}', locale="de")
    assert result.messages["a"].value == "first"
    (finding,) = result.findings
    assert finding.rule == "I004"
    assert finding.location == Location("en.json", 3, 3)
    assert finding.message == '"a" is defined twice; the first definition is on line 2'
    assert (finding.key, finding.locale) == ("a", "de")


def test_flat_key_colliding_with_a_nested_one() -> None:
    result = catalog('{"a.b": "flat",\n "a": {"b": "nested"}}')
    assert result.messages["a.b"].value == "flat"
    (finding,) = result.findings
    assert finding.rule == "I004"
    assert finding.location == Location("en.json", 2, 8)


@pytest.mark.parametrize(
    ("value", "kind"),
    [("1", "a number"), ("true", "a literal"), ("null", "a literal"), ("[2]", "a number")],
)
def test_a_value_must_be_a_string_an_object_or_an_array(value: str, kind: str) -> None:
    result = catalog(f'{{"ok": "fine", "bad": {value}}}')
    assert list(result.messages) == ["ok"]
    (finding,) = result.findings
    assert finding.rule == "G001"
    key = "bad.0" if value.startswith("[") else "bad"
    assert finding.message == f'"{key}" is {kind}; a value is a string, an object or an array'
    assert finding.key == key
    assert finding.location.line == 1
    assert finding.location.column == (24 if value.startswith("[") else 23)


@pytest.mark.parametrize(
    ("text", "message", "line", "column"),
    [
        ('{"a": "x",}', "trailing comma before '}'", 1, 10),
        ('["a"]', "a catalog is a JSON object, not an array", 1, 1),
        ('"a"', "a catalog is a JSON object, not a string", 1, 1),
        ("3", "a catalog is a JSON object, not a number", 1, 1),
        ("null", "a catalog is a JSON object, not a literal", 1, 1),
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


def test_a_file_names_its_locale() -> None:
    with pytest.raises(AssertionError):
        read(SourceFile("translation.json", b"{}", None))


def test_a_bom_is_skipped() -> None:
    result = catalog(b'\xef\xbb\xbf{"a": "x"}')
    assert result.messages["a"].location == Location("en.json", 1, 2)


# Plurals


def test_suffixed_keys_form_a_family_in_cldr_order() -> None:
    result = catalog(
        '{"item_other": "{{count}} items",\n "item_one": "One item",\n "title": "Cart"}'
    )
    assert list(result.messages) == ["title"]
    family = result.families["item"]
    assert list(family.forms) == ["one", "other"]
    assert family.forms["one"].key == "item_one"
    assert family.forms["one"].value == "One item"
    assert family.forms["one"].location == Location("en.json", 2, 2)
    assert family.location == Location("en.json", 1, 2)
    assert not family.ordinal
    assert family.exact_zero
    assert result.keys == {"item", "title"}


def test_every_cldr_category_is_a_form() -> None:
    forms = ", ".join(
        f'"n_{category}": "{category}"'
        for category in ("other", "many", "few", "two", "one", "zero")
    )
    result = catalog(f"{{{forms}}}", locale="ar")
    assert list(result.families["n"].forms) == ["zero", "one", "two", "few", "many", "other"]
    assert not result.messages


@pytest.mark.parametrize("locale", ["ja", "zh-Hans", "ko", "th", "id"])
def test_a_lone_other_form_is_a_family_where_only_other_is_required(locale: str) -> None:
    result = catalog('{"item_other": "{{count}} 個"}', locale=locale)
    assert list(result.families["item"].forms) == ["other"]
    assert not result.messages


@pytest.mark.parametrize("locale", ["en", "de", "fr", "pl", "ar", "vi", "xx"])
def test_a_lone_other_form_is_a_plain_key_where_more_is_required_or_unknown(locale: str) -> None:
    # "gender_other" ("Other") is a common snake_case key; a plural written with its other
    # form only reads as this plain key too, reported as missing and unknown keys.
    result = catalog('{"gender_male": "Male", "gender_other": "Other"}', locale=locale)
    assert list(result.messages) == ["gender_male", "gender_other"]
    assert not result.families


def test_a_lone_ordinal_other_follows_the_ordinal_rules_of_the_locale() -> None:
    text = '{"rank_ordinal_other": "{{count}}."}'
    family = catalog(text, locale="de").families["rank_ordinal"]
    assert family.ordinal
    assert list(family.forms) == ["other"]
    assert list(catalog(text, locale="en").messages) == ["rank_ordinal_other"]


@pytest.mark.parametrize("key", ["step_one", "page_two", "level_zero", "count_many"])
def test_a_lone_form_other_than_other_is_a_plain_key(key: str) -> None:
    result = catalog(f'{{"{key}": "x"}}')
    assert list(result.messages) == [key]
    assert not result.families


def test_ordinal_suffixes_form_an_ordinal_family() -> None:
    result = catalog(
        '{"place_ordinal_one": "{{count}}st", "place_ordinal_two": "{{count}}nd",'
        ' "place_ordinal_few": "{{count}}rd", "place_ordinal_other": "{{count}}th",'
        ' "place_one": "{{count}} place", "place_other": "{{count}} places"}'
    )
    ordinal = result.families["place_ordinal"]
    assert ordinal.ordinal
    assert not ordinal.exact_zero
    assert list(ordinal.forms) == ["one", "two", "few", "other"]
    cardinal = result.families["place"]
    assert not cardinal.ordinal
    assert list(cardinal.forms) == ["one", "other"]
    assert not result.messages


def test_a_key_named_ordinal_is_a_cardinal_family() -> None:
    result = catalog('{"ordinal_one": "a", "ordinal_other": "b"}')
    assert not result.families["ordinal"].ordinal


def test_a_context_is_part_of_the_family_key() -> None:
    result = catalog(
        '{"friend": "A friend", "friend_male_one": "A boyfriend",'
        ' "friend_male_other": "{{count}} boyfriends", "friend_female_one": "A girlfriend",'
        ' "friend_female_other": "girlfriends"}'
    )
    assert list(result.messages) == ["friend"]
    assert set(result.families) == {"friend_male", "friend_female"}


def test_a_plain_key_named_like_a_family_keeps_its_forms_plain() -> None:
    result = catalog('{"item": "Item", "item_one": "One item", "item_other": "Items"}')
    assert list(result.messages) == ["item", "item_one", "item_other"]
    assert not result.families


def test_a_form_that_is_the_base_of_another_family_stays_in_its_own() -> None:
    result = catalog('{"a_one": "1", "a_other": "n", "a_one_one": "x", "a_one_other": "y"}')
    assert set(result.families) == {"a"}
    assert list(result.messages) == ["a_one_one", "a_one_other"]


def test_nested_plural_forms_group_under_their_dotted_key() -> None:
    result = catalog('{"cart": {"item_one": "One", "item_other": "Many", "item": {"x": "y"}}}')
    assert set(result.families) == {"cart.item"}
    assert list(result.messages) == ["cart.item.x"]


@pytest.mark.parametrize(
    "keys",
    [("item", "item_plural"), ("item_0", "item_1", "item_2"), ("_one", "_other")],
)
def test_v3_suffixes_and_bare_categories_are_plain_keys(keys: tuple[str, ...]) -> None:
    result = catalog("{" + ", ".join(f'"{key}": "x"' for key in keys) + "}")
    assert list(result.messages) == list(keys)
    assert not result.families


def test_the_dotted_category_children_of_the_json_format_are_plain_keys() -> None:
    result = catalog('{"item": {"one": "One", "other": "Many"}}')
    assert list(result.messages) == ["item.one", "item.other"]
    assert not result.families


def test_a_duplicate_form_is_reported_and_the_first_kept() -> None:
    result = catalog('{"n_one": "first",\n "n_other": "x",\n "n_one": "second"}')
    assert result.families["n"].forms["one"].value == "first"
    (finding,) = result.findings
    assert (finding.rule, finding.key) == ("I004", "n_one")


@pytest.mark.parametrize("locale", ["en", "de", "ar", "lv", "xx"])
def test_a_zero_key_is_always_a_form_of_an_exact_zero_family(locale: str) -> None:
    # i18next looks item_zero up for a count of 0 in every language (Translator.js,
    # needsZeroSuffixLookup), so the plural check allows it everywhere.
    result = catalog(
        '{"item_zero": "No items", "item_one": "One item", "item_other": "{{count}} items"}',
        locale=locale,
    )
    family = result.families["item"]
    assert list(family.forms) == ["zero", "one", "other"]
    assert family.exact_zero
    assert not result.messages


def test_an_ordinal_family_has_no_exact_zero() -> None:
    # i18next never looks key_ordinal_zero up for a count of 0: the zero lookup skips ordinals.
    result = catalog('{"rank_ordinal_zero": "0th", "rank_ordinal_other": "{{count}}th"}')
    family = result.families["rank_ordinal"]
    assert list(family.forms) == ["zero", "other"]
    assert not family.exact_zero
    assert not result.messages


@pytest.mark.parametrize(("opening", "closing", "width"), [('{"k":', "}", 5), ("[", "]", 1)])
def test_nesting_deeper_than_the_parser_allows_is_refused_at_the_bracket_too_many(
    opening: str, closing: str, width: int
) -> None:
    levels = MAX_DEPTH  # under the root object
    text = '{"k":' + opening * levels + '"v"' + closing * levels + "}"
    with pytest.raises(ParseError) as caught:
        catalog(text)
    assert caught.value.message == f"nesting deeper than {MAX_DEPTH} levels"
    assert (caught.value.line, caught.value.column) == (1, 5 + (MAX_DEPTH - 1) * width + 1)
