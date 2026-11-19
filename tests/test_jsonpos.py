from __future__ import annotations

import json

import pytest

from i18n_gates.jsonpos import (
    MAX_DEPTH,
    JsonArray,
    JsonError,
    JsonLiteral,
    JsonMember,
    JsonNumber,
    JsonObject,
    JsonString,
    JsonValue,
    Position,
    parse,
)


def to_python(node: JsonValue) -> object:
    """Convert a tree to what ``json.loads`` returns, the last duplicate key winning."""
    if isinstance(node, JsonObject):
        return {member.key: to_python(member.value) for member in node.members}
    if isinstance(node, JsonArray):
        return [to_python(item) for item in node.items]
    if isinstance(node, JsonNumber):
        is_integer = not any(char in node.text for char in ".eE")
        return int(node.text) if is_integer else float(node.text)
    return node.value


def member(node: JsonValue, key: str) -> JsonMember:
    assert isinstance(node, JsonObject)
    return next(candidate for candidate in node.members if candidate.key == key)


def error_of(text: str) -> JsonError:
    with pytest.raises(JsonError) as caught:
        parse(text)
    return caught.value


NESTED = '{\n  "a": {\n    "b": [1, "x", true],\n    "c": null\n  },\n  "d": -1.5e3\n}\n'


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_positions_of_keys_and_values_in_nested_containers(newline: str) -> None:
    root = parse(NESTED.replace("\n", newline))

    assert isinstance(root, JsonObject)
    assert root.position == Position(1, 1)
    a = member(root, "a")
    assert a.key_position == Position(2, 3)
    assert a.value.position == Position(2, 8)
    b = member(a.value, "b")
    assert b.key_position == Position(3, 5)
    assert isinstance(b.value, JsonArray)
    assert b.value.position == Position(3, 10)
    assert [item.position for item in b.value.items] == [
        Position(3, 11),
        Position(3, 14),
        Position(3, 19),
    ]
    c = member(a.value, "c")
    assert (c.key_position, c.value.position) == (Position(4, 5), Position(4, 10))
    d = member(root, "d")
    assert (d.key_position, d.value.position) == (Position(6, 3), Position(6, 8))


def test_a_crlf_counts_as_one_line_break_and_a_lone_cr_as_one() -> None:
    root = parse('[\r\n"a",\r\r"b",\n\r"c"]')

    assert isinstance(root, JsonArray)
    assert [item.position for item in root.items] == [
        Position(2, 1),
        Position(4, 1),
        Position(6, 1),
    ]


def test_columns_count_code_points_and_a_tab_as_one_column() -> None:
    root = parse('{"é": "🎉", "k":\t1}')

    assert [(m.key, m.key_position, m.value.position) for m in member_list(root)] == [
        ("é", Position(1, 2), Position(1, 7)),
        ("k", Position(1, 12), Position(1, 17)),
    ]


def member_list(node: JsonValue) -> tuple[JsonMember, ...]:
    assert isinstance(node, JsonObject)
    return node.members


def test_a_value_on_the_line_after_its_key_gets_its_own_line() -> None:
    root = parse('{"a":\n  "b", "c": "d"}')

    assert [(m.key_position, m.value.position) for m in member_list(root)] == [
        (Position(1, 2), Position(2, 3)),
        (Position(2, 8), Position(2, 13)),
    ]


def test_duplicate_keys_are_all_kept_in_source_order() -> None:
    root = parse('{"a": "1", "b": 2, "a": "3", "a\\u0062": 4, "ab": "5"}')

    assert [(m.key, to_python(m.value)) for m in member_list(root)] == [
        ("a", "1"),
        ("b", 2),
        ("a", "3"),
        ("ab", 4),
        ("ab", "5"),
    ]


def test_nodes_carry_their_kind_and_raw_number_text() -> None:
    root = parse(' \t\r\n[true, false, null, "s", -1.5e3, {}, []] \n')

    assert isinstance(root, JsonArray)
    assert root.items == (
        JsonLiteral(True, Position(2, 2)),
        JsonLiteral(False, Position(2, 8)),
        JsonLiteral(None, Position(2, 15)),
        JsonString("s", Position(2, 21)),
        JsonNumber("-1.5e3", Position(2, 26)),
        JsonObject((), Position(2, 34)),
        JsonArray((), Position(2, 38)),
    )


@pytest.mark.parametrize(
    "text", ["0", "-0", "10", "0.5", "-1.5e3", "1E+2", "1e-2", "1e05", "123456789012345678901"]
)
def test_valid_numbers_keep_their_source_text(text: str) -> None:
    assert parse(text) == JsonNumber(text, Position(1, 1))


@pytest.mark.parametrize(
    ("escaped", "expected"),
    [
        ('\\"', '"'),
        ("\\\\", "\\"),
        ("\\/", "/"),
        ("\\b", "\b"),
        ("\\f", "\f"),
        ("\\n", "\n"),
        ("\\r", "\r"),
        ("\\t", "\t"),
        ("\\u00e9", "é"),
        ("\\u00E9", "é"),
        ("a\\nb\\tc", "a\nb\tc"),
        ("\\ud83c\\udf89", "🎉"),
        ("\\ud800", "\ud800"),
        ("\\udc00", "\udc00"),
        ("\\ud800x", "\ud800x"),
        ("\\ud800\\u0041", "\ud800A"),
        ("\\ud800\\ud800\\udc00", "\ud800\U00010000"),
    ],
)
def test_escapes_decode_like_the_standard_library(escaped: str, expected: str) -> None:
    document = f'{{"k{escaped}": ["{escaped}"]}}'

    assert json.loads(document) == {f"k{expected}": [expected]}
    assert to_python(parse(document)) == {f"k{expected}": [expected]}


VALID_DOCUMENTS = [
    "{}",
    "[]",
    '""',
    "null",
    ' {"a" : "b" , "c":"d"} ',
    '{"a": "b"}',
    '{"a": {"b": {"c": "d"}}, "e": "f"}',
    '{"a": [1, 2.5, -3e2, true, false, null, "x", [], {}]}',
    '{"plural": {"one": "{n} file", "other": "{n} files"}}',
    '{"a": "x", "a": "y"}',
    '{"quote": "say \\"hi\\"", "path": "a\\/b", "emoji": "\\ud83d\\ude00 🎉"}',
    '{"é": "café", "日本": "語", "tab\\tkey": "v"}',
    '[\n  "a",\r\n  "b"\r  ]',
]


@pytest.mark.parametrize("text", VALID_DOCUMENTS)
def test_decoded_values_match_the_standard_library(text: str) -> None:
    assert to_python(parse(text)) == json.loads(text)


@pytest.mark.parametrize(
    ("text", "message", "line", "column"),
    [
        ("", "expected a value, found the end of the input", 1, 1),
        ("  \n ", "expected a value, found the end of the input", 2, 2),
        ("\ufeff{}", "byte order mark (U+FEFF) not allowed at the start of the text", 1, 1),
        ("{} x", "unexpected data after the top-level value", 1, 4),
        ('"a" "b"', "unexpected data after the top-level value", 1, 5),
        ("[1,]", "trailing comma before ']'", 1, 3),
        ('{"a": 1,}', "trailing comma before '}'", 1, 8),
        ('{"a": "b", }', "trailing comma before '}'", 1, 10),
        ('{\n  "a": [\n    1,\n  ]\n}', "trailing comma before ']'", 3, 6),
        ("{,}", "expected a string key, found ','", 1, 2),
        (
            "{'a': 1}",
            "expected a string key, found a single quote (strings need double quotes)",
            1,
            2,
        ),
        ("{a: 1}", "expected a string key, found 'a' (strings need double quotes)", 1, 2),
        ('{"a" 1}', "expected ':' after the key, found '1'", 1, 6),
        ('{\r\n"a" "b"}', "expected ':' after the key, found '\"'", 2, 5),
        ('{"a": "b" "c": "d"}', "expected ',' or '}' after an object member, found '\"'", 1, 11),
        ('{"a": 1', "expected ',' or '}' after an object member, found the end of the input", 1, 8),
        (
            '{"a": 1\n',
            "expected ',' or '}' after an object member, found the end of the input",
            2,
            1,
        ),
        ("[1 2]", "expected ',' or ']' after an array item, found '2'", 1, 4),
        ("[", "expected a value, found the end of the input", 1, 2),
        ('{"a":}', "expected a value, found '}'", 1, 6),
        ("[,1]", "expected a value, found ','", 1, 2),
        ("[1, // note\n2]", "expected a value, found '/' (comments are not allowed)", 1, 5),
        (
            "NaN",
            "expected a value, found 'NaN' (JSON literals are lowercase true, false and null)",
            1,
            1,
        ),
        (
            "[True]",
            "expected a value, found 'True' (JSON literals are lowercase true, false and null)",
            1,
            2,
        ),
        ("[hello]", "expected a value, found 'hello' (strings need double quotes)", 1, 2),
        ("[\u00a0]", "expected a value, found U+00A0", 1, 2),
        ('"abc', "unterminated string opened at line 1, column 1", 1, 5),
        ('{\n"a": "b\\', "unterminated string opened at line 2, column 6", 2, 9),
        ('["a\nb"]', "unescaped line break in a string (write it as \\n)", 1, 4),
        ('"a\r\nb"', "unescaped line break in a string (write it as \\n)", 1, 3),
        ('"a\tb"', "unescaped tab in a string (write it as \\t)", 1, 3),
        ('"a\x01b"', "control character U+0001 in a string (write \\u0001)", 1, 3),
        ('"\\x"', "invalid escape '\\x'", 1, 2),
        ('"it\\\'s"', "invalid escape '\\''", 1, 4),
        ('"\\\n"', "invalid escape: '\\' followed by U+000A", 1, 2),
        (
            '"\\u12g4"',
            "invalid unicode escape: '\\u' must be followed by 4 hexadecimal digits",
            1,
            2,
        ),
        (
            '"\\ud800\\u12"',
            "invalid unicode escape: '\\u' must be followed by 4 hexadecimal digits",
            1,
            8,
        ),
        ("-", "expected a digit after '-', found the end of the input", 1, 2),
        (
            "-Infinity",
            "expected a digit after '-', found 'Infinity' "
            "(JSON literals are lowercase true, false and null)",
            1,
            2,
        ),
        ("01", "leading zeros are not allowed in a number", 1, 1),
        ("[-007]", "leading zeros are not allowed in a number", 1, 3),
        ("1.", "expected a digit after the decimal point, found the end of the input", 1, 3),
        ("[1.]", "expected a digit after the decimal point, found ']'", 1, 4),
        (".5", "expected a value, found '.'", 1, 1),
        ("+1", "expected a value, found '+'", 1, 1),
        ("1e", "expected a digit in the exponent, found the end of the input", 1, 3),
        ("1.5E+", "expected a digit in the exponent, found the end of the input", 1, 6),
        ("[1e-]", "expected a digit in the exponent, found ']'", 1, 5),
        ("1.5.3", "unexpected data after the top-level value", 1, 4),
        ("1e5.0", "unexpected data after the top-level value", 1, 4),
        ("1e5e", "unexpected data after the top-level value", 1, 4),
    ],
)
def test_syntax_errors_say_what_and_where(text: str, message: str, line: int, column: int) -> None:
    error = error_of(text)

    assert (error.message, error.position) == (message, Position(line, column))


def test_an_error_is_a_value_error_whose_text_ends_with_its_position() -> None:
    error = error_of('{"a": 1,}')

    assert isinstance(error, ValueError)
    assert str(error) == "trailing comma before '}' (line 1, column 8)"


@pytest.mark.parametrize(("opening", "closing"), [("[", "]"), ('{"k":', "}"), ('[{"k":', "}]")])
def test_nesting_up_to_max_depth_is_accepted(opening: str, closing: str) -> None:
    levels = MAX_DEPTH // (opening.count("[") + opening.count("{"))
    node = parse(opening * levels + "0" + closing * levels)

    depth = 0
    while not isinstance(node, JsonNumber):
        depth += 1
        node = node.items[0] if isinstance(node, JsonArray) else member_list(node)[0].value
    assert depth == MAX_DEPTH


@pytest.mark.parametrize(("opening", "width"), [("[", 1), ('{"k":', 5)])
def test_nesting_beyond_max_depth_is_an_error_at_the_bracket_too_many(
    opening: str, width: int
) -> None:
    error = error_of(opening * (MAX_DEPTH + 1))

    assert error.message == f"nesting deeper than {MAX_DEPTH} levels"
    assert error.position == Position(1, MAX_DEPTH * width + 1)
