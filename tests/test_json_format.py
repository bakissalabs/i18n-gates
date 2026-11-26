from __future__ import annotations

import pytest

from i18n_gates.formats import ParseError, SourceFile
from i18n_gates.formats.json import read
from i18n_gates.jsonpos import MAX_DEPTH
from i18n_gates.model import Catalog, Location, group_plural_suffixes


def catalog(text: str | bytes, locale: str = "en") -> Catalog:
    data = text.encode() if isinstance(text, str) else text
    (result,) = read(SourceFile("en.json", data, locale))
    return result


def test_nested_and_flat_keys_read_the_same() -> None:
    nested = catalog('{"cart": {"title": "Cart", "empty": {"label": "Empty"}}}')
    flat = catalog('{"cart.title": "Cart", "cart.empty.label": "Empty"}')
    assert list(nested.messages) == list(flat.messages) == ["cart.title", "cart.empty.label"]
    title = nested.messages["cart.title"]
    assert title.value == "Cart"
    assert title.location == Location("en.json", 1, 11)
    assert title.value_location == Location("en.json", 1, 21)


def test_a_value_starts_past_its_opening_quote() -> None:
    result = catalog('{"a": "A",\n "e": "", "n": {"b": "\\u00e9"}}')
    locations = {key: message.value_location for key, message in result.messages.items()}
    assert locations == {
        "a": Location("en.json", 1, 8),
        "e": Location("en.json", 2, 8),
        "n.b": Location("en.json", 2, 23),
    }


def test_duplicate_key_is_reported_not_silently_overwritten() -> None:
    result = catalog('{\n  "a": "first",\n  "a": "second"\n}')
    assert result.messages["a"].value == "first"
    (finding,) = result.findings
    assert finding.rule == "I004"
    assert finding.location == Location("en.json", 3, 3)
    assert finding.message == '"a" is defined twice; the first definition is on line 2'
    assert finding.key == "a"
    assert finding.locale == "en"


def test_duplicate_object_loses_its_whole_content() -> None:
    result = catalog('{"a": {"b": "1"},\n "a": {"c": "2"}}')
    assert list(result.messages) == ["a.b"]
    assert [finding.key for finding in result.findings] == ["a"]


def test_flat_key_colliding_with_a_nested_one() -> None:
    result = catalog('{"a.b": "flat",\n "a": {"b": "nested"}}')
    assert result.messages["a.b"].value == "flat"
    (finding,) = result.findings
    assert finding.rule == "I004"
    assert finding.location == Location("en.json", 2, 8)


@pytest.mark.parametrize(
    ("value", "kind"),
    [("1", "a number"), ("true", "a literal"), ("null", "a literal"), ('["x"]', "an array")],
)
def test_a_value_must_be_a_string_or_an_object(value: str, kind: str) -> None:
    result = catalog(f'{{"ok": "fine", "bad": {value}}}')
    assert list(result.messages) == ["ok"]
    (finding,) = result.findings
    assert finding.rule == "G001"
    assert finding.message == f'"bad" is {kind}; a value is a string or an object'
    assert finding.location == Location("en.json", 1, 23)


@pytest.mark.parametrize(
    ("text", "message", "line", "column"),
    [
        ('{"a": "x",}', "trailing comma before '}'", 1, 10),
        ('["a"]', "a catalog is a JSON object, not an array", 1, 1),
        ('"a"', "a catalog is a JSON object, not a string", 1, 1),
        ("3", "a catalog is a JSON object, not a number", 1, 1),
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


def test_byte_order_mark_and_crlf() -> None:
    result = catalog(b'\xef\xbb\xbf{\r\n  "a": "x"\r\n}')
    assert result.messages["a"].location == Location("en.json", 2, 3)


def test_a_json_file_needs_a_locale() -> None:
    with pytest.raises(AssertionError):
        read(SourceFile("x.json", b"{}", None))


def families(
    text: str, known: frozenset[str] = frozenset()
) -> tuple[list[str], dict[str, list[str]]]:
    result = catalog(text)
    group_plural_suffixes(result, known)
    return list(result.messages), {key: list(f.forms) for key, f in result.families.items()}


def test_plural_suffixes_become_families() -> None:
    plain, found = families('{"items": {"other": "%d items", "one": "%d item"}, "title": "T"}')
    assert plain == ["title"]
    assert found == {"items": ["one", "other"]}


def test_category_names_without_a_base_are_plain_keys() -> None:
    plain, found = families('{".one": "1", ".other": "n"}')
    assert (plain, found) == ([".one", ".other"], {})


def test_polish_family_without_other_is_a_family() -> None:
    _plain, found = families('{"d.one": "dzień", "d.few": "dni", "d.many": "dni"}')
    assert found == {"d": ["one", "few", "many"]}


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('{"chip": {"other": "Other"}}', id="a lone other is a label"),
        pytest.param('{"step": {"one": "1", "two": "2", "three": "3"}}', id="non-category child"),
        pytest.param('{"a": {"one": {"x": "1"}, "other": "2"}}', id="non-leaf category"),
        pytest.param('{"a": "A", "a.one": "1", "a.other": "2"}', id="base is a key"),
        pytest.param('{"one": "1", "other": "2"}', id="top level"),
    ],
)
def test_not_a_family(text: str) -> None:
    _plain, found = families(text)
    assert found == {}


def test_a_family_of_the_source_is_a_family_with_a_single_form() -> None:
    plain, found = families('{"items.one": "1", "items.label": "L"}', frozenset({"items"}))
    assert found == {"items": ["one"]}
    assert plain == ["items.label"]


def test_family_location_is_its_first_form() -> None:
    result = catalog('{"items": {\n "other": "n",\n "one": "1"}}')
    group_plural_suffixes(result, frozenset())
    assert result.families["items"].location == Location("en.json", 2, 2)


def test_nesting_deeper_than_the_parser_allows_is_refused_at_the_bracket_too_many() -> None:
    levels = MAX_DEPTH + 1
    text = '{"k":' * levels + '"v"' + "}" * levels
    with pytest.raises(ParseError) as caught:
        catalog(text)
    assert caught.value.message == f"nesting deeper than {MAX_DEPTH} levels"
    assert (caught.value.line, caught.value.column) == (1, MAX_DEPTH * 5 + 1)
    assert ".".join(["k"] * MAX_DEPTH) in catalog(text[5:-1]).messages


def test_a_clean_file_never_works_out_a_position() -> None:
    message = catalog('{"a": {"b": "c"}}').messages["a.b"]
    assert message.positions._offsets is None  # type: ignore[attr-defined]
    assert message.value_location == Location("en.json", 1, 14)
