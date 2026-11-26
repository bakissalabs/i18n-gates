from __future__ import annotations

import json

import pytest

from i18n_gates import jsonpos
from i18n_gates.jsonpos import (
    MAX_DEPTH,
    Anchor,
    Document,
    JsonError,
    JsonMember,
    JsonNumber,
    JsonValue,
    Position,
    item_at,
    kind,
    parse,
)
from i18n_gates.model import Location


def to_python(node: JsonValue) -> object:
    """Convert a tree to what ``json.loads`` returns, the last duplicate key winning."""
    if isinstance(node, tuple):
        return {key: to_python(value) for key, value in node}
    if isinstance(node, list):
        return [to_python(item) for item in node]
    if isinstance(node, JsonNumber):
        is_integer = not any(char in node.text for char in ".eE")
        return int(node.text) if is_integer else float(node.text)
    return node


def position(document: Document, at: Anchor) -> Position:
    """The position of an anchor, as the strict parser reports one."""
    location = document.location(at)
    assert location.line is not None
    assert location.column is not None
    return Position(location.line, location.column)


def dump(document: Document) -> object:
    """A tree with its kinds and positions spelled out, for comparing two parses."""

    def node(value: JsonValue) -> object:
        if isinstance(value, tuple):
            return [
                ("member", key, position(document, key_at), node(item), position(document, at))
                for key, key_at, item, at in jsonpos.members(value)
            ]
        if isinstance(value, list):
            return [
                ("item", node(item), position(document, item_at(value, index)))
                for index, item in enumerate(value)
            ]
        return (kind(value), value)

    return (node(document.root), document.position(document.offset))


def member(node: JsonValue, key: str) -> JsonMember:
    assert isinstance(node, tuple)
    return next(candidate for candidate in jsonpos.members(node) if candidate[0] == key)


def members(document: Document) -> list[tuple[str, Position, JsonValue, Position]]:
    """The members of the root object, with positions."""
    root = document.root
    assert isinstance(root, tuple)
    return [
        (key, position(document, key_at), value, position(document, value_at))
        for key, key_at, value, value_at in jsonpos.members(root)
    ]


def items(document: Document, node: JsonValue) -> list[Position]:
    """The positions of the items of an array."""
    assert isinstance(node, list)
    return [position(document, item_at(node, index)) for index in range(len(node))]


def error_of(text: str) -> JsonError:
    with pytest.raises(JsonError) as caught:
        parse(text)
    return caught.value


NESTED = '{\n  "a": {\n    "b": [1, "x", true],\n    "c": null\n  },\n  "d": -1.5e3\n}\n'


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_positions_of_keys_and_values_in_nested_containers(newline: str) -> None:
    document = parse(NESTED.replace("\n", newline))

    def at(anchor: Anchor) -> Position:
        return position(document, anchor)

    root = document.root
    assert isinstance(root, tuple)
    assert document.position(document.offset) == Position(1, 1)
    _a, a_at, a, a_value_at = member(root, "a")
    assert (at(a_at), at(a_value_at)) == (Position(2, 3), Position(2, 8))
    _b, b_at, b, b_value_at = member(a, "b")
    assert (at(b_at), at(b_value_at)) == (Position(3, 5), Position(3, 10))
    assert items(document, b) == [
        Position(3, 11),
        Position(3, 14),
        Position(3, 19),
    ]
    _c, c_at, _null, c_value_at = member(a, "c")
    assert (at(c_at), at(c_value_at)) == (Position(4, 5), Position(4, 10))
    _d, d_at, _number, d_value_at = member(root, "d")
    assert (at(d_at), at(d_value_at)) == (Position(6, 3), Position(6, 8))


def test_a_crlf_counts_as_one_line_break_and_a_lone_cr_as_one() -> None:
    document = parse('[\r\n"a",\r\r"b",\n\r"c"]')

    assert items(document, document.root) == [
        Position(2, 1),
        Position(4, 1),
        Position(6, 1),
    ]


def test_positions_asked_in_any_order_are_the_same() -> None:
    text = '[\n"a",\n\n"b", "c",\n"d"]'
    document = parse(text)
    root = document.root
    assert isinstance(root, list)
    expected = [Position(2, 1), Position(4, 1), Position(4, 6), Position(5, 1)]

    forward = [position(document, item_at(root, index)) for index in range(4)]
    backward = [position(document, item_at(root, index)) for index in reversed(range(4))]
    fresh = []
    for index in range(4):
        again = parse(text)
        assert isinstance(again.root, list)
        fresh.append(position(again, item_at(again.root, index)))

    assert forward == fresh == expected
    assert backward == expected[::-1]


def test_columns_count_code_points_and_a_tab_as_one_column() -> None:
    assert members(parse('{"é": "🎉", "k":\t1}')) == [
        ("é", Position(1, 2), "🎉", Position(1, 7)),
        ("k", Position(1, 12), JsonNumber("1"), Position(1, 17)),
    ]


def test_a_value_on_the_line_after_its_key_gets_its_own_line() -> None:
    assert members(parse('{"a":\n  "b", "c": "d"}')) == [
        ("a", Position(1, 2), "b", Position(2, 3)),
        ("c", Position(2, 8), "d", Position(2, 13)),
    ]


def test_strings_with_escapes_do_not_shift_what_follows() -> None:
    text = '{"a\\"b": "x\\\\", "\\u00e9": ["\\"", "\\\\\\"", 2], "c": "d\\u0022"}'

    document = parse(text)

    assert members(document) == [
        ('a"b', Position(1, 2), "x\\", Position(1, 10)),
        ("é", Position(1, 17), ['"', '\\"', JsonNumber("2")], Position(1, 27)),
        ("c", Position(1, 46), 'd"', Position(1, 51)),
    ]
    assert items(document, member(document.root, "é")[2]) == [
        Position(1, 28),
        Position(1, 34),
        Position(1, 42),
    ]


def test_duplicate_keys_are_all_kept_in_source_order() -> None:
    document = parse('{"a": "1", "b": 2, "a": "3", "a\\u0062": 4, "ab": "5"}')

    assert [(key, to_python(value)) for key, _at, value, _value_at in members(document)] == [
        ("a", "1"),
        ("b", 2),
        ("a", "3"),
        ("ab", 4),
        ("ab", "5"),
    ]


def test_values_are_plain_python_values_and_numbers_keep_their_text() -> None:
    document = parse(' \t\r\n[true, false, null, "s", -1.5e3, {}, []] \n')

    assert document.position(document.offset) == Position(2, 1)
    assert document.root == [True, False, None, "s", JsonNumber("-1.5e3"), (), []]
    assert [column for _line, column in items(document, document.root)] == [
        2,
        8,
        15,
        21,
        26,
        34,
        38,
    ]
    assert [kind(item) for item in document.root] == [
        "a literal",
        "a literal",
        "a literal",
        "a string",
        "a number",
        "an object",
        "an array",
    ]


@pytest.mark.parametrize(
    "text", ["0", "-0", "10", "0.5", "-1.5e3", "1E+2", "1e-2", "1e05", "123456789012345678901"]
)
def test_valid_numbers_keep_their_source_text(text: str) -> None:
    document = parse(text)

    assert (document.root, document.offset) == (JsonNumber(text), 0)


@pytest.mark.parametrize(("text", "value"), [(' "s" ', "s"), ("true", True), ("\nnull", None)])
def test_a_scalar_document_is_its_value(text: str, value: JsonValue) -> None:
    document = parse(text)

    assert document.root == value
    assert document.text[document.offset :].startswith(text.strip())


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
    assert to_python(parse(document).root) == {f"k{expected}": [expected]}
    assert dump(parse(document)) == dump(jsonpos._Parser(document).parse_document())


VALID_DOCUMENTS = [
    "{}",
    "[]",
    '""',
    "null",
    "-12.5e-3",
    ' {"a" : "b" , "c":"d"} ',
    '{"a": "b"}',
    '{"a": {"b": {"c": "d"}}, "e": "f"}',
    '{"a": [1, 2.5, -3e2, true, false, null, "x", [], {}]}',
    '{"a": [[1, [true]], {"b": [null, {}]}, "x"], "c": false, "d": 0}',
    '{"plural": {"one": "{n} file", "other": "{n} files"}}',
    '{"a": "x", "a": "y"}',
    '{"quote": "say \\"hi\\"", "path": "a\\/b", "emoji": "\\ud83d\\ude00 🎉"}',
    '{"é": "café", "日本": "語", "tab\\tkey": "v"}',
    '{"\\\\": "\\\\", "\\"": ["\\\\\\\\", "x"], "": ""}',
    '[\n  "a",\r\n  "b"\r  ]',
    '{"a"\t:\n[ 1 ,\n2 ] , "b" : { } }',
]


@pytest.mark.parametrize("text", VALID_DOCUMENTS)
def test_decoded_values_match_the_standard_library(text: str) -> None:
    assert to_python(parse(text).root) == json.loads(text)


@pytest.mark.parametrize("text", VALID_DOCUMENTS)
def test_the_strict_parser_builds_the_same_tree(text: str) -> None:
    # A valid text never reaches the strict parser, which must still read it the same.
    assert dump(parse(text)) == dump(jsonpos._Parser(text).parse_document())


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


def depth_of(node: JsonValue) -> int:
    depth = 0
    while not isinstance(node, JsonNumber):
        depth += 1
        assert isinstance(node, list | tuple)
        node = node[0] if isinstance(node, list) else node[0][1]
    return depth


@pytest.mark.parametrize(("opening", "closing"), [("[", "]"), ('{"k":', "}"), ('[{"k":', "}]")])
def test_nesting_up_to_max_depth_is_accepted(opening: str, closing: str) -> None:
    levels = MAX_DEPTH // (opening.count("[") + opening.count("{"))
    text = opening * levels + "0" + closing * levels

    assert depth_of(parse(text).root) == MAX_DEPTH
    assert depth_of(jsonpos._Parser(text).parse_document().root) == MAX_DEPTH


def deepest(node: JsonValue, depth: int) -> Anchor:
    """The anchor of the container at ``depth``, in a chain of first members and items."""
    for _ in range(depth - 2):
        node = node[0] if isinstance(node, list) else node[0][1]  # type: ignore[index]
    if isinstance(node, list):
        return item_at(node, 0)
    assert isinstance(node, tuple)
    return jsonpos.value_at(node, 0)


@pytest.mark.parametrize(("opening", "closing", "width"), [("[", "]", 1), ('{"k":', "}", 5)])
@pytest.mark.parametrize("levels", [MAX_DEPTH + 1, 100_000])
def test_nesting_beyond_max_depth_is_an_error_at_the_bracket_too_many(
    opening: str, closing: str, width: int, levels: int
) -> None:
    # Unterminated, and deeper than the standard library can recurse: the strict parser says
    # where. A valid text that deep is refused where a reader walks it (too_deep).
    texts = [opening * levels]
    if levels > MAX_DEPTH + 1:
        texts.append(opening * levels + "0" + closing * levels)
    for text in texts:
        error = error_of(text)

        assert error.message == f"nesting deeper than {MAX_DEPTH} levels"
        assert error.position == Position(1, MAX_DEPTH * width + 1)


@pytest.mark.parametrize(("opening", "closing", "width"), [("[", "]", 1), ('{"k":', "}", 5)])
def test_a_reader_refuses_a_valid_text_nested_too_deep_at_the_bracket_too_many(
    opening: str, closing: str, width: int
) -> None:
    levels = MAX_DEPTH + 1
    document = parse(opening * levels + "0" + closing * levels)

    error = jsonpos.too_deep(document, deepest(document.root, levels))

    assert error.message == f"nesting deeper than {MAX_DEPTH} levels"
    assert error.position == Position(1, MAX_DEPTH * width + 1)


@pytest.mark.parametrize("deep", ["[" * 600 + "]" * 600, '{"k":' * 600 + "0" + "}" * 600])
def test_positions_step_over_what_is_nested_too_deep_to_be_read(deep: str) -> None:
    document = parse(f'{{"deep": {deep},\n "after": "x"}}')

    assert members(document)[1][1:] == (Position(2, 2), "x", Position(2, 11))


def test_positions_are_found_only_when_asked_and_in_the_file_named() -> None:
    document = parse('{"a": "b"}', "en.json")
    assert document._offsets is None

    assert document.location(member(document.root, "a")[3]) == Location("en.json", 1, 7)
    assert document.location(jsonpos.inside(member(document.root, "a")[3])).column == 8
