from __future__ import annotations

import codecs
import plistlib
from pathlib import Path

import pytest

from i18n_gates.formats import FORMATS, ParseError, SourceFile
from i18n_gates.formats.strings import read
from i18n_gates.model import Catalog, Location

PATH = "en.lproj/Localizable.strings"
FIXTURES = Path(__file__).parent / "fixtures" / "strings"
PLIST_HEADER = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"'
    ' "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
    '<plist version="1.0">\n'
)


def catalog(text: str | bytes, locale: str = "en", path: str = PATH) -> Catalog:
    data = text.encode() if isinstance(text, str) else text
    (result,) = read(SourceFile(path, data, locale))
    return result


def values_of(result: Catalog) -> dict[str, str]:
    return {key: message.value for key, message in result.messages.items()}


def values(text: str | bytes) -> dict[str, str]:
    return values_of(catalog(text))


def positions(result: Catalog) -> dict[str, tuple[Location, Location]]:
    return {
        key: (message.location, message.value_location) for key, message in result.messages.items()
    }


def at(line: int | None = None, column: int | None = None, path: str = PATH) -> Location:
    return Location(path, line, column)


def parse_error(text: str | bytes) -> tuple[str, int | None, int | None]:
    with pytest.raises(ParseError) as caught:
        catalog(text)
    return caught.value.message, caught.value.line, caught.value.column


def findings(result: Catalog) -> list[tuple[str, str, Location, str | None, str | None]]:
    return [(f.rule, f.message, f.location, f.locale, f.key) for f in result.findings]


def test_registered_reader() -> None:
    assert FORMATS["strings"].load_reader() is read


def test_entries_as_xcode_writes_them() -> None:
    result = catalog(
        "/* Title of the cart screen */\n"
        '"Cart" = "Panier";\n'
        "\n"
        "/* Greeting */\n"
        '"Hello, %@!" = "Bonjour, %@ !";\n',
        locale="fr",
    )
    assert values_of(result) == {"Cart": "Panier", "Hello, %@!": "Bonjour, %@ !"}
    assert positions(result) == {"Cart": (at(2, 1), at(2, 11)), "Hello, %@!": (at(5, 1), at(5, 17))}
    assert result.locale == "fr"
    assert result.path == PATH
    assert result.findings == []
    assert result.families == {}
    assert result.optional == set()
    assert result.aliases == set()
    assert all(message.formatted for message in result.messages.values())


def test_shorthand_entry_takes_its_key_as_value() -> None:
    result = catalog('"Done";\n  token ;\n"say \\"hi\\"" ;')
    assert values_of(result) == {"Done": "Done", "token": "token", 'say "hi"': 'say "hi"'}
    # The value is the key's text: its location is where the key's text starts.
    assert positions(result) == {
        "Done": (at(1, 1), at(1, 2)),
        "token": (at(2, 3), at(2, 3)),
        'say "hi"': (at(3, 1), at(3, 2)),
    }


def test_unquoted_tokens() -> None:
    result = catalog("a.b_c$D:9/x-1 = some/value.2;\nkey=v;\nx = y//not-a-comment;")
    assert values_of(result) == {
        "a.b_c$D:9/x-1": "some/value.2",
        "key": "v",
        "x": "y//not-a-comment",
    }
    assert positions(result) == {
        "a.b_c$D:9/x-1": (at(1, 1), at(1, 17)),
        "key": (at(2, 1), at(2, 5)),
        "x": (at(3, 1), at(3, 5)),
    }


def test_single_quoted_strings() -> None:
    result = catalog("'it\\'s' = 'say \"x\"';")
    assert values_of(result) == {"it's": 'say "x"'}
    assert positions(result) == {"it's": (at(1, 1), at(1, 12))}


def test_empty_strings() -> None:
    result = catalog('"" = "";')
    assert values_of(result) == {"": ""}
    assert positions(result) == {"": (at(1, 1), at(1, 7))}


def test_comments_in_every_place() -> None:
    result = catalog(
        "// a line comment\n"
        '/* "x" = "y"; a block comment with an entry and a ; */\n'
        '"a" /* before = */ = /* after = */ "A" /* before ; */ ;// after ;\n'
        '/* /* comments do not nest */ "b" // to the end of the line\n'
        '= "B"; /**/ /* *** */\n'
        '"c" = "C";//\r"d" = "D"; // at the end'
    )
    assert values_of(result) == {"a": "A", "b": "B", "c": "C", "d": "D"}
    assert positions(result) == {
        "a": (at(3, 1), at(3, 37)),
        "b": (at(4, 31), at(5, 4)),
        "c": (at(6, 1), at(6, 8)),
        "d": (at(7, 1), at(7, 8)),
    }


def test_strings_hold_what_looks_like_comments() -> None:
    assert values('"/* not */" = "// not either";') == {"/* not */": "// not either"}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (r"\"", '"'),
        (r"\\", "\\"),
        (r"\'", "'"),
        (r"\n\t\r", "\n\t\r"),
        (r"\a\b\f\v", "\a\b\f\v"),
        (r"\U0041\U00e9", "A\u00e9"),
        # CoreFoundation reads only an uppercase \U as an escape.
        (r"\u0041", "u0041"),
        (r"\U41z", "Az"),
        (r"\Uz", "\0z"),
        (r"\U00411", "A1"),
        (r"\101\0101", "A\b1"),
        (r"\0", "\0"),
        (r"\7777", "\0" + "7"),
        (r"\8", "8"),
        (r"\251\200\373\376", "\u2019\xa0\xdf\0"),
        (r"\q\x\e", "qxe"),
        ("\\\n", "\n"),
        (r"\UD83D\UDE00", "\U0001f600"),
        (r"\UD83D!\UDE00", "\ufffd!\ufffd"),
        ("\U0001f600", "\U0001f600"),
    ],
)
def test_escapes(raw: str, expected: str) -> None:
    assert values(f'"key" = "{raw}";') == {"key": expected}


def test_escapes_in_keys() -> None:
    assert values(r'"a\"b\n" = x;') == {'a"b\n': "x"}


def test_whitespace() -> None:
    result = catalog('\v\f"a"\u2028=\u2029"A"\t;')
    assert values_of(result) == {"a": "A"}
    # U+2028 separates tokens but, as in every reader, only LF, CRLF and CR end a line.
    assert positions(result) == {"a": (at(1, 3), at(1, 10))}


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_line_ends(newline: str) -> None:
    text = newline.join(['/* one */"a" = "A";', "", '  "b" =', '"line one', 'line two";'])
    result = catalog(text)
    assert values_of(result) == {"a": "A", "b": f"line one{newline}line two"}
    assert positions(result) == {"a": (at(1, 10), at(1, 17)), "b": (at(3, 3), at(4, 2))}


def test_utf8_byte_order_mark_is_not_a_column() -> None:
    result = catalog(codecs.BOM_UTF8 + '"é" = "É";'.encode())
    assert values_of(result) == {"é": "É"}
    assert positions(result) == {"é": (at(1, 1), at(1, 8))}


UTF16_TEXT = '/* \U0001f600 */ "a" = "\U0001f600";\r\n"b" = "B";\n'


@pytest.mark.parametrize(
    "data",
    [
        UTF16_TEXT.encode("utf-16"),  # native order, with a byte order mark
        codecs.BOM_UTF16_LE + UTF16_TEXT.encode("utf-16-le"),
        codecs.BOM_UTF16_BE + UTF16_TEXT.encode("utf-16-be"),
        UTF16_TEXT.encode("utf-16-le"),
        UTF16_TEXT.encode("utf-16-be"),
    ],
    ids=["native", "le-bom", "be-bom", "le", "be"],
)
def test_utf16(data: bytes) -> None:
    result = catalog(data)
    assert values_of(result) == {"a": "\U0001f600", "b": "B"}
    # A character beyond U+FFFF is one column, though UTF-16 writes it as two units.
    assert positions(result) == {"a": (at(1, 9), at(1, 16)), "b": (at(2, 1), at(2, 8))}


@pytest.mark.parametrize(
    ("data", "message", "line", "column"),
    [
        (codecs.BOM_UTF16_LE + '"a" = "b";\n"'.encode("utf-16-le") + b"c", "truncated data", 2, 2),
        ('"a"\n = "'.encode("utf-16-le") + b"\x00\xd8x\x00", "illegal UTF-16 surrogate", 2, 5),
    ],
)
def test_invalid_utf16(data: bytes, message: str, line: int, column: int) -> None:
    assert parse_error(data) == (f"invalid UTF-16: {message}", line, column)


def test_invalid_utf8() -> None:
    data = codecs.BOM_UTF8 + b'"a" = "b";\n"\xc3\xa9" = "\xff";'
    assert parse_error(data) == ("invalid UTF-8 byte 0xff", 2, 8)


@pytest.mark.parametrize(
    "text",
    ["", "\n\n", "/* a comment */\n// another", codecs.BOM_UTF8, codecs.BOM_UTF16_LE],
)
def test_empty_file_is_an_empty_catalog(text: str | bytes) -> None:
    result = catalog(text)
    assert result.is_empty()
    assert result.findings == []


@pytest.mark.parametrize(
    ("text", "message", "line", "column"),
    [
        ('"a" = "b', "unterminated string", 1, 7),
        ('"a" = "b\\"', "unterminated string", 1, 7),
        ("'a' = 'b\";", "unterminated string", 1, 7),
        ('"a" = "b"; /* "c" = "d";', "unterminated comment", 1, 12),
        ('"a" = "b" /* x', "unterminated comment", 1, 11),
        ('"a" "b";', "expected '=' or ';' after the key, found '\"'", 1, 5),
        ('"a"', "expected '=' or ';' after the key, found the end of the file", 1, 4),
        ("a+b = c;", "expected '=' or ';' after the key, found '+'", 1, 2),
        ('"a" = ;', "expected a string after '=', found ';'", 1, 7),
        ('"a" = ', "expected a string after '=', found the end of the file", 1, 7),
        ('"a" = ("x");', "expected a string after '=', found '('", 1, 7),
        ('"a" = <0fbd>;', "expected a string after '=', found '<'", 1, 7),
        ('"a" = "b"', "expected ';' after the value, found the end of the file", 1, 10),
        ('"a" = "b" "c" = "d";', "expected ';' after the value, found '\"'", 1, 11),
        ('"a" = b/* x */;', "expected ';' after the value, found '*'", 1, 9),
        ('"a" = "b"; ; "c" = "d";', "expected a key, found ';'", 1, 12),
        ('"a" = "b"; }', "expected a key, found '}'", 1, 12),
        ('{ "a" = "b"; }', "expected a key, found '{'", 1, 1),
        ('\xa0"a" = "b";', "expected a key, found '\\xa0'", 1, 1),
        ('é = "b";', "expected a key, found 'é'", 1, 1),
        (
            '"a" = "b";\r\n\r\n  "c" = "d"\r\n"e" = "f";',
            "expected ';' after the value, found '\"'",
            4,
            1,
        ),
    ],
)
def test_syntax_errors(text: str, message: str, line: int, column: int) -> None:
    assert parse_error(text) == (message, line, column)


def test_duplicates_keep_the_first_definition() -> None:
    result = catalog('"a" = "1";\n"b" = "B";\n  "a" = "2";\n"a";\n"b" = "B";', locale="fr")
    assert values_of(result) == {"a": "1", "b": "B"}
    assert positions(result)["a"] == (at(1, 1), at(1, 8))
    assert findings(result) == [
        ("I004", '"a" is defined twice; the first definition is on line 1', at(3, 3), "fr", "a"),
        ("I004", '"a" is defined twice; the first definition is on line 1', at(4, 1), "fr", "a"),
        ("I004", '"b" is defined twice; the first definition is on line 2', at(5, 1), "fr", "b"),
    ]


def test_a_reader_needs_a_locale() -> None:
    with pytest.raises(AssertionError):
        read(SourceFile(PATH, b'"a" = "b";', None))


def plist_text(body: str) -> str:
    """An XML property list whose body starts on line 4."""
    return f"{PLIST_HEADER}{body}\n</plist>\n"


def test_xml_property_list() -> None:
    result = catalog(
        plist_text(
            "<dict>\n"
            "\t<key>Cart</key>\n"
            "\t<string>Panier</string>\n"
            "\t<key>Fish &amp; Chips</key>\n"
            "\t<string>Poisson &amp; frites</string>\n"
            "\t<key>empty</key>\n"
            "\t<string></string>\n"
            "</dict>"
        ),
        locale="fr",
    )
    assert values_of(result) == {
        "Cart": "Panier",
        "Fish & Chips": "Poisson & frites",
        "empty": "",
    }
    assert positions(result) == {
        "Cart": (at(5, 2), at(6, 10)),
        "Fish & Chips": (at(7, 2), at(8, 10)),
        "empty": (at(9, 2), at(10, 10)),
    }
    assert result.findings == []


@pytest.mark.parametrize(
    "data",
    [
        b"<plist><dict><key>a</key><string>A</string></dict></plist>",
        b"\n\t <plist><dict><key>a</key><string>A</string></dict></plist>",
        b'<?xml version="1.0"?><plist><dict><key>a</key><string>A</string></dict></plist>',
        b"<!DOCTYPE plist><plist><dict><key>a</key><string>A</string></dict></plist>",
        codecs.BOM_UTF8 + b"<plist><dict><key>a</key><string>A</string></dict></plist>",
        '<?xml version="1.0" encoding="UTF-16"?>\n<plist><dict><key>a</key><string>A</string>'
        "</dict></plist>".encode("utf-16"),
    ],
    ids=["plist", "whitespace", "xml", "doctype", "utf8-bom", "utf16"],
)
def test_xml_property_list_detection(data: bytes) -> None:
    assert values(data) == {"a": "A"}


def test_property_list_entries_that_are_not_strings() -> None:
    result = catalog(
        plist_text(
            "<dict>\n"
            "\t<key>count</key>\n"
            "\t<integer>3</integer>\n"
            "\t<key>list</key>\n"
            "\t<array><string>x</string></array>\n"
            "\t<key>nested</key>\n"
            "\t<dict/>\n"
            "\t<key>ok</key>\n"
            "\t<string>OK</string>\n"
            "\t<key>count</key>\n"
            "\t<string>3</string>\n"
            "\t<key>ok</key>\n"
            "\t<string>again</string>\n"
            "</dict>"
        ),
        locale="de",
    )
    assert values_of(result) == {"ok": "OK"}
    assert findings(result) == [
        ("G001", 'the value of "count" is <integer>, not <string>', at(5, 2), "de", "count"),
        ("G001", 'the value of "list" is <array>, not <string>', at(7, 2), "de", "list"),
        ("G001", 'the value of "nested" is <dict>, not <string>', at(9, 2), "de", "nested"),
        (
            "I004",
            '"count" is defined twice; the first definition is on line 5',
            at(13, 2),
            "de",
            "count",
        ),
        (
            "I004",
            '"ok" is defined twice; the first definition is on line 11',
            at(15, 2),
            "de",
            "ok",
        ),
    ]


@pytest.mark.parametrize(
    ("body", "element"),
    [("<array/>", "array"), ("<string>x</string>", "string"), ("<true/>", "true")],
)
def test_property_list_root_must_be_a_dictionary(body: str, element: str) -> None:
    message = f"the root of the property list is <{element}>, not <dict>"
    assert parse_error(plist_text(body)) == (message, 4, 1)


def test_invalid_xml_property_list() -> None:
    text = plist_text("<dict>\n\t<key>a</key>\n</dict>")
    assert parse_error(text) == ('the key "a" has no value', 5, 2)
    assert parse_error("<plist><dict>") == ("invalid XML: no element found", 1, 14)


def test_binary_property_list() -> None:
    data = plistlib.dumps({"a": "A", "n": 1, "b": "\U0001f600"}, fmt=plistlib.FMT_BINARY)
    result = catalog(data)
    assert values_of(result) == {"a": "A", "b": "\U0001f600"}
    assert positions(result) == {"a": (at(), at()), "b": (at(), at())}
    assert findings(result) == [
        ("G001", 'the value of "n" is <integer>, not <string>', at(), "en", "n"),
    ]


def test_binary_property_list_errors() -> None:
    assert parse_error(plistlib.dumps(["a"], fmt=plistlib.FMT_BINARY)) == (
        "the root of the property list is <array>, not <dict>",
        None,
        None,
    )
    message, line, column = parse_error(b"bplist00garbage")
    assert message.startswith("invalid binary property list")
    assert (line, column) == (None, None)


# The fixtures: what genstrings, Xcode and xcstringstool write.

FIXTURE_VALUES = {
    "en": {
        "%lld items": "%lld items",
        "Café": "Café",
        "Cart": "Cart",
        "checkout.button": "Check out",
        "Hello, %@!": "Hello, %@!",
        'Say "hi"\nthen leave': 'Say "hi"\nthen leave',
    },
    "fr": {
        "%lld items": "%lld articles",
        "Café": "Café",
        "Cart": "Panier",
        "checkout.button": "Payer",
        "Hello, %@!": "Bonjour, %@ !",
        'Say "hi"\nthen leave': "Dites « salut »\npuis partez",
    },
}
# Every entry is under its comment; the value columns are the same in both files.
FIXTURE_POSITIONS = {
    "%lld items": ((2, 1), (2, 17)),
    "Café": ((5, 1), (5, 11)),
    "Cart": ((8, 1), (8, 11)),
    "checkout.button": ((11, 1), (11, 22)),
    "Hello, %@!": ((14, 1), (14, 17)),
    'Say "hi"\nthen leave': ((17, 1), (17, 29)),
}


def fixture(relative: str, locale: str) -> Catalog:
    return catalog((FIXTURES / relative).read_bytes(), locale, relative)


@pytest.mark.parametrize(
    ("relative", "locale"),
    [
        ("en.lproj/Localizable.strings", "en"),
        ("fr.lproj/Localizable.strings", "fr"),
        ("genstrings/en.lproj/Localizable.strings", "en"),
    ],
)
def test_text_fixtures(relative: str, locale: str) -> None:
    result = fixture(relative, locale)
    assert values_of(result) == FIXTURE_VALUES[locale]
    assert positions(result) == {
        key: (at(*key_at, path=relative), at(*value_at, path=relative))
        for key, (key_at, value_at) in FIXTURE_POSITIONS.items()
    }
    assert result.findings == []


def test_genstrings_writes_utf16_with_a_byte_order_mark() -> None:
    data = (FIXTURES / "genstrings/en.lproj/Localizable.strings").read_bytes()
    assert data.startswith(codecs.BOM_UTF16_LE)


def test_compiled_text_fixtures() -> None:
    relative = "compiled/fr.lproj/Localizable.strings"
    french = fixture(relative, "fr")
    assert values_of(french) == {
        "Cart": "Panier",
        'Fish & "Chips"': "Poisson & « frites »",
        "Hello, %@!": "Bonjour, %@ !",
        "checkout.button": "Payer",
    }
    assert positions(french) == {
        "Cart": (at(5, 2, relative), at(6, 10, relative)),
        'Fish & "Chips"': (at(7, 2, relative), at(8, 10, relative)),
        "Hello, %@!": (at(9, 2, relative), at(10, 10, relative)),
        "checkout.button": (at(11, 2, relative), at(12, 10, relative)),
    }
    assert french.findings == []
    # xcstringstool leaves out of the source locale every value that is its key.
    relative = "compiled/en.lproj/Localizable.strings"
    english = fixture(relative, "en")
    assert values_of(english) == {"checkout.button": "Check out"}
    assert positions(english) == {"checkout.button": (at(5, 2, relative), at(6, 10, relative))}


def test_compiled_binary_fixtures() -> None:
    relative = "compiled-binary/fr.lproj/Localizable.strings"
    french = fixture(relative, "fr")
    assert values_of(french) == {
        "Cart": "Panier",
        "Hello, %@!": "Bonjour, %@ !",
        "checkout.button": "Payer",
        'Fish & "Chips"': "Poisson & « frites »",
    }
    nowhere = at(path=relative)
    assert set(positions(french).values()) == {(nowhere, nowhere)}
    assert french.findings == []
    english = fixture("compiled-binary/en.lproj/Localizable.strings", "en")
    assert values_of(english) == {"checkout.button": "Check out"}
