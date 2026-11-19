from __future__ import annotations

import datetime
import plistlib

import pytest

from i18n_gates.formats.plist import (
    PArray,
    PDict,
    PEntry,
    PlistError,
    Position,
    POther,
    PString,
    is_binary,
    parse,
)

HEADER = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"'
    ' "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
    '<plist version="1.0">\n'
)


def xml(body: str) -> bytes:
    """A property list as Xcode writes it, whose value starts on line 4."""
    return f"{HEADER}{body}\n</plist>\n".encode()


def at(line: int, column: int) -> Position:
    return Position(line, column)


def error_of(data: bytes) -> tuple[str, int | None, int | None]:
    with pytest.raises(PlistError) as caught:
        parse(data)
    return caught.value.message, caught.value.line, caught.value.column


def binary(objects: list[bytes], top: int = 0) -> bytes:
    """A binary property list of objects, each a reference of one byte, as ``bplist00`` lays
    them out: the header, the objects, their offsets, then the trailer."""
    body = b"".join(objects)
    offsets: list[int] = []
    position = 8
    for item in objects:
        offsets.append(position)
        position += len(item)
    trailer = (
        bytes(6)
        + bytes([1, 1])
        + len(objects).to_bytes(8, "big")
        + top.to_bytes(8, "big")
        + position.to_bytes(8, "big")
    )
    return b"bplist00" + body + bytes(offsets) + trailer


def test_every_kind_of_value_with_its_position() -> None:
    root = parse(
        xml(
            "<dict>\n"
            "\t<key>string</key>\n"
            "\t<string>Fish &amp; chips</string>\n"
            "\t<key>empty</key>\n"
            "\t<string></string>\n"
            "\t<key>closed</key>\n"
            "\t<string/>\n"
            "\t<key>scalars</key>\n"
            "\t<array>\n"
            "\t\t<integer> 42 </integer>\n"
            "\t\t<real>1.5</real>\n"
            "\t\t<true/>\n"
            "\t\t<false/>\n"
            "\t\t<date>2026-01-02T03:04:05Z</date>\n"
            "\t\t<data>\n\t\teHk=\n\t\t</data>\n"
            "\t\t<dict/>\n"
            "\t</array>\n"
            "</dict>"
        )
    )
    assert root == PDict(
        (
            PEntry("string", at(5, 2), PString("Fish & chips", at(6, 2), at(6, 10))),
            PEntry("empty", at(7, 2), PString("", at(8, 2), at(8, 10))),
            PEntry("closed", at(9, 2), PString("", at(10, 2), at(10, 2))),
            PEntry(
                "scalars",
                at(11, 2),
                PArray(
                    (
                        POther("integer", "42", at(13, 3)),
                        POther("real", "1.5", at(14, 3)),
                        POther("true", "", at(15, 3)),
                        POther("false", "", at(16, 3)),
                        POther("date", "2026-01-02T03:04:05Z", at(17, 3)),
                        POther("data", "eHk=", at(18, 3)),
                        PDict((), at(21, 3)),
                    ),
                    at(12, 2),
                ),
            ),
        ),
        at(4, 1),
    )


def test_a_dictionary_keeps_a_key_written_twice() -> None:
    root = parse(xml("<dict><key>a</key><string>1</string><key>a</key><string>2</string></dict>"))
    assert isinstance(root, PDict)
    assert [(entry.key, entry.key_position) for entry in root.entries] == [
        ("a", at(4, 7)),
        ("a", at(4, 37)),
    ]
    first = root.get("a")
    assert isinstance(first, PString)
    assert first.value == "1"
    assert root.get("b") is None


def test_comments_and_processing_instructions_are_not_values() -> None:
    root = parse(xml("<!-- note -->\n<?pi data?>\n<array><!-- x --><string>a</string></array>"))
    assert root == PArray((PString("a", at(6, 18), at(6, 26)),), at(6, 1))


def test_a_plist_without_xml_declaration_or_doctype() -> None:
    assert parse(b"<plist><string>a</string></plist>") == PString("a", at(1, 8), at(1, 16))


@pytest.mark.parametrize(
    ("data", "position"),
    [
        pytest.param(b"<plist>\r\n<string>a</string></plist>", at(2, 1), id="CRLF"),
        pytest.param(b"<plist>\r<string>a</string></plist>", at(2, 1), id="CR"),
        pytest.param(b"\xef\xbb\xbf<plist><string>a</string></plist>", at(1, 8), id="BOM"),
    ],
)
def test_lines_and_columns(data: bytes, position: Position) -> None:
    root = parse(data)
    assert isinstance(root, PString)
    assert root.position == position


def test_columns_count_code_points() -> None:
    # Past two characters that are six bytes in UTF-8 and three units in UTF-16.
    data = "<plist><string>é\U0001f600</string><string>b</string></plist>".encode()
    assert error_of(data) == ("a property list holds a single value", 1, 27)


def test_a_byte_order_mark_is_not_a_column_in_an_error() -> None:
    assert error_of(b"\xef\xbb\xbf<plist>") == ("invalid XML: no element found", 1, 8)
    assert error_of(b"\xef\xbb\xbf<array/>") == ("the root element is <array>, not <plist>", 1, 1)


@pytest.mark.parametrize(
    ("declared", "codec", "column"),
    [
        pytest.param("UTF-16", "utf-16", 47, id="byte order mark"),
        pytest.param("UTF-16LE", "utf-16-le", 49, id="little endian"),
        pytest.param("UTF-16BE", "utf-16-be", 49, id="big endian"),
    ],
)
def test_utf16_xml(declared: str, codec: str, column: int) -> None:
    text = (
        f'<?xml version="1.0" encoding="{declared}"?><plist><string>Été \U0001f600</string></plist>'
    )
    root = parse(text.encode(codec))
    assert root == PString("Été \U0001f600", at(1, column), at(1, column + 8))


@pytest.mark.parametrize(
    ("declared", "reason"),
    [("x-unknown", "unknown encoding: x-unknown"), ("Shift_JIS", "multi-byte encodings")],
)
def test_an_unsupported_declared_encoding(declared: str, reason: str) -> None:
    message, line, column = error_of(
        f'<?xml version="1.0" encoding="{declared}"?><plist/>'.encode()
    )
    assert message.startswith(f"the declared encoding is not supported ({reason}")
    assert message.endswith("; save the file as UTF-8")
    assert (line, column) == (1, None)


BILLION_LAUGHS = """<?xml version="1.0"?>
<!DOCTYPE plist [
  <!ENTITY lol "lol">
  <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
  <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
]>
<plist><string>&lol3;</string></plist>
"""

EXTERNAL_ENTITY = """<?xml version="1.0"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "x.dtd" [
  <!ENTITY secret SYSTEM "file:///etc/passwd">
]>
<plist><string>&secret;</string></plist>
"""

REFUSED_DOCTYPE = "a DOCTYPE that declares anything is not allowed in a property list"


@pytest.mark.parametrize(
    ("text", "message", "line", "column"),
    [
        pytest.param(BILLION_LAUGHS, REFUSED_DOCTYPE, 2, 17, id="billion laughs"),
        pytest.param(EXTERNAL_ENTITY, REFUSED_DOCTYPE, 2, 62, id="external entity"),
        pytest.param(
            "<!DOCTYPE plist []><plist><string/></plist>",
            REFUSED_DOCTYPE,
            1,
            17,
            id="empty internal subset",
        ),
        pytest.param(
            HEADER + "<string>a &secret; b</string></plist>",
            "the entity reference &secret; is not allowed in a property list",
            4,
            11,
            id="entity of the external DTD",
        ),
        pytest.param(
            '<!DOCTYPE plist SYSTEM "file:///etc/passwd">\n<plist><string>&x;</string></plist>',
            "the entity reference &x; is not allowed in a property list",
            2,
            16,
            id="entity of a local DTD",
        ),
        pytest.param(
            "<plist><string>&nbsp;</string></plist>",
            "invalid XML: undefined entity",
            1,
            16,
            id="no DTD at all",
        ),
    ],
)
def test_entities_are_refused(text: str, message: str, line: int, column: int) -> None:
    assert error_of(text.encode()) == (message, line, column)


def test_predefined_and_character_references_are_text() -> None:
    root = parse(b"<plist><string>&lt;&gt;&amp;&quot;&apos;&#233;&#x1F600;</string></plist>")
    assert root == PString("<>&\"'é\U0001f600", at(1, 8), at(1, 16))


def test_the_apple_doctype_is_accepted() -> None:
    assert parse(xml("<string>a</string>")) == PString("a", at(4, 1), at(4, 9))


@pytest.mark.parametrize(
    ("body", "message", "line", "column"),
    [
        pytest.param("", "the property list holds no value", 3, 1, id="empty plist"),
        pytest.param(
            "<string>a</string>\n<string>b</string>",
            "a property list holds a single value",
            5,
            1,
            id="two values",
        ),
        pytest.param(
            "<key>a</key>", "a property list holds a single value", 4, 1, id="a key at the root"
        ),
        pytest.param(
            "<dict>\n\t<key>a</key>\n</dict>", 'the key "a" has no value', 5, 2, id="key alone"
        ),
        pytest.param(
            "<dict>\n\t<key>a</key>\n\t<key>b</key>\n</dict>",
            "a dictionary expects a value here, not <key>",
            6,
            2,
            id="two keys",
        ),
        pytest.param(
            "<dict>\n\t<string>a</string>\n</dict>",
            "a dictionary expects a <key> here, not <string>",
            5,
            2,
            id="value without key",
        ),
        pytest.param(
            "<array><key>a</key></array>", "an array cannot hold a <key>", 4, 8, id="key in array"
        ),
        pytest.param(
            "<dict>\n\t\n\t  hello</dict>",
            "text is not allowed directly in <dict>",
            6,
            4,
            id="text in a dict",
        ),
        pytest.param(
            "<array> x</array>",
            "text is not allowed directly in <array>",
            4,
            9,
            id="text in an array",
        ),
        pytest.param(
            "<string>a</string> b",
            "text is not allowed directly in <plist>",
            4,
            20,
            id="text in the plist",
        ),
        pytest.param(
            "<string>a <b>bold</b></string>",
            "<string> cannot hold an element",
            4,
            11,
            id="markup in a string",
        ),
        pytest.param(
            "<dict><key><string/></key></dict>",
            "<key> cannot hold an element",
            4,
            12,
            id="element in a key",
        ),
        pytest.param(
            "<array><set/></array>",
            "unknown property list element <set>",
            4,
            8,
            id="unknown element",
        ),
        pytest.param(
            "<array><plist/></array>",
            "unknown property list element <plist>",
            4,
            8,
            id="nested plist",
        ),
        pytest.param(
            "<dict>\n\t<key>a</key>\n\t<dict>\n\t\t<key>b</key>\n\t\t<array>\n"
            "\t\t\t<dict><key>c</key></dict>\n\t\t</array>\n\t</dict>\n</dict>",
            'the key "c" has no value',
            9,
            10,
            id="nested error",
        ),
        pytest.param(
            "<dict>\n\t<key>a</string>\n</dict>",
            "invalid XML: mismatched tag",
            5,
            10,
            id="malformed",
        ),
    ],
)
def test_structural_errors_are_located(body: str, message: str, line: int, column: int) -> None:
    assert error_of(xml(body)) == (message, line, column)


@pytest.mark.parametrize(
    ("data", "message", "line", "column"),
    [
        (b"", "invalid XML: no element found", 1, 1),
        (b"\n<dict/>", "the root element is <dict>, not <plist>", 2, 1),
        (b"<plist>\xff</plist>", "invalid XML: not well-formed (invalid token)", 1, 8),
        (b"<plist><true/></plist><plist/>", "invalid XML: junk after document element", 1, 23),
    ],
)
def test_unreadable_xml(data: bytes, message: str, line: int, column: int) -> None:
    assert error_of(data) == (message, line, column)


def test_is_binary() -> None:
    assert is_binary(b"bplist00\xd0")
    assert not is_binary(b"<?xml")
    assert not is_binary(b"bplist")


def test_binary_values_have_no_position() -> None:
    value = {
        "string": "Fish & chips",
        "scalars": [
            42,
            1.5,
            True,
            False,
            datetime.datetime(2026, 1, 2, 3, 4, 5),
            b"xy",
            {},
        ],
    }
    root = parse(plistlib.dumps(value, fmt=plistlib.FMT_BINARY, sort_keys=False))
    assert root == PDict(
        (
            PEntry("string", None, PString("Fish & chips", None, None)),
            PEntry(
                "scalars",
                None,
                PArray(
                    (
                        POther("integer", "42", None),
                        POther("real", "1.5", None),
                        POther("true", "", None),
                        POther("false", "", None),
                        POther("date", "2026-01-02T03:04:05Z", None),
                        POther("data", "eHk=", None),
                        PDict((), None),
                    ),
                    None,
                ),
            ),
        ),
        None,
    )


def test_a_binary_key_that_is_not_a_string() -> None:
    # A dictionary of one entry whose key is the integer 1 and whose value is "a".
    root = parse(binary([b"\xd1\x01\x02", b"\x10\x01", b"\x51a"]))
    assert root == PDict((PEntry("1", None, PString("a", None, None)),), None)


INVALID = "invalid binary property list"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        pytest.param(b"bplist00", f"{INVALID}: Invalid file", id="header only"),
        pytest.param(
            plistlib.dumps({"a": "b"}, fmt=plistlib.FMT_BINARY)[:-1],
            f"{INVALID}: Invalid file",
            id="truncated",
        ),
        pytest.param(
            binary([b"\xd1\x01\x02", b"\xa0", b"\x51a"]),
            f"{INVALID}: Invalid file",
            id="list as key",
        ),
        pytest.param(binary([b"\x00"]), f"{INVALID}: unexpected NoneType", id="null"),
        pytest.param(binary([b"\x80\x03"]), f"{INVALID}: unexpected UID", id="UID"),
        pytest.param(binary([b"\xa1\x00"]), f"{INVALID}: nested too deeply", id="cycle"),
    ],
)
def test_invalid_binary(data: bytes, message: str) -> None:
    assert error_of(data) == (message, None, None)
