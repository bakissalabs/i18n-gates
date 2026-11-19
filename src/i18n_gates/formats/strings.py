r"""The ``strings`` format: Apple ``.strings`` files, as ``en.lproj/Localizable.strings``.

One file holds one locale, named by its ``.lproj`` folder. The file is read as CoreFoundation
reads it at run time, so that the checks see the table the app loads.

Encodings: UTF-8, with or without a byte order mark, and UTF-16 with a byte order mark, which
``genstrings`` and older versions of Xcode write. A file without a byte order mark that holds
NUL bytes is UTF-16 too, little- or big-endian by where its NUL bytes fall. Positions count
the code points of the decoded text, the byte order mark excluded.

The text form is the old-style property list grammar of a strings file:

- whitespace (ASCII controls 9 to 13, the space, U+2028 and U+2029), ``/* ... */`` comments,
  which do not nest, and ``//`` comments, which end at the end of the line, separate tokens;
- an entry is ``key = value;``, where each side is a string in double or single quotes, or an
  unquoted token of ASCII letters, digits and ``_$/:.-``; ``"key";`` is short for an entry
  whose value is its key;
- in a quoted string, ``\n``, ``\t``, ``\r``, ``\a``, ``\b``, ``\f`` and ``\v`` are control
  characters, ``\U`` and up to four hexadecimal digits the UTF-16 code unit they name, and a
  backslash with up to three octal digits a byte of the NeXTSTEP encoding; two escaped
  surrogate halves form one character, and a lone half, which no text can hold, becomes
  U+FFFD. A backslash before any other character keeps that character (``\"``, ``\\``,
  ``\'``), and so before a lowercase ``u``: ``\u00e9`` shows as ``u00e9``.

A file CoreFoundation refuses (an unterminated string, a missing ``=`` or ``;``) is refused
where it stops. Where CoreFoundation is lenient, the reader is stricter rather than read a
different table:

- CoreFoundation stops at a character that cannot start a key and silently ignores the rest of
  the file, and it lets an unterminated ``/*`` comment run to the end: both hide every entry
  after them, and are refused;
- an old-style array, dictionary or data value, which only a property list holds, and a file
  wrapped in braces are refused: no strings file Xcode writes has them;
- of a key written twice, CoreFoundation keeps the last value; the reader reports the second
  definition and keeps the first, as every reader of this package does.

Xcode now compiles a String Catalog, and may compile a ``.strings`` file, to a property list
under the same name. A file that starts with ``<?xml``, ``<!DOCTYPE`` or ``<plist`` (after a
byte order mark and whitespace), or a binary property list, is read as one: its root is a
dictionary of strings, and an entry whose value is not a string is reported and skipped. A
binary property list has no lines, so its positions name the file only.
"""

from __future__ import annotations

import bisect
import codecs
import re
from typing import NoReturn

from i18n_gates import files
from i18n_gates.formats import ParseError, SourceFile, plist
from i18n_gates.model import Catalog, Finding, Location, Message

_XML_STARTS = ("<?xml", "<!DOCTYPE", "<plist")
# The whitespace CoreFoundation skips: ASCII controls 9 to 13, the space, and the Unicode line
# and paragraph separators. A no-break space is not whitespace.
_SPACES = "\t\n\v\f\r \u2028\u2029"
_SKIP = re.compile(r"(?:[\t-\r \u2028\u2029]++|//[^\n\r\u2028\u2029]*+|/\*.*?\*/)*+", re.DOTALL)
_TOKEN = re.compile(r"[A-Za-z0-9_$/:.-]++")
# Possessive quantifiers: an unterminated string fails in one pass, without backtracking.
_QUOTED = {
    '"': re.compile(r'"([^"\\]*+(?:\\.[^"\\]*+)*+)"', re.DOTALL),
    "'": re.compile(r"'([^'\\]*+(?:\\.[^'\\]*+)*+)'", re.DOTALL),
}
_ESCAPE = re.compile(r"\\(?:([0-7]{1,3})|U([0-9A-Fa-f]{0,4})|(.))", re.DOTALL)
_ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_SURROGATE = re.compile("[\ud800-\udfff]")
_LINE_BREAK = re.compile(r"\r\n?|\n")
# Bytes 0x80 to 0xFF of NeXTSTEP Latin, as CoreFoundation decodes an octal escape: 0xFE and
# 0xFF have no character, for which it writes U+0000.
_NEXTSTEP = (
    "\xa0\xc0\xc1\xc2\xc3\xc4\xc5\xc7\xc8\xc9\xca\xcb\xcc\xcd\xce\xcf"
    "\xd0\xd1\xd2\xd3\xd4\xd5\xd6\xd9\xda\xdb\xdc\xdd\xde\xb5\xd7\xf7"
    "\xa9\xa1\xa2\xa3\u2044\xa5\u0192\xa7\xa4\u2019\u201c\xab\u2039\u203a\ufb01\ufb02"
    "\xae\u2013\u2020\u2021\xb7\xa6\xb6\u2022\u201a\u201e\u201d\xbb\u2026\u2030\xac\xbf"
    "\xb9\u02cb\xb4\u02c6\u02dc\xaf\u02d8\u02d9\xa8\xb2\u02da\xb8\xb3\u02dd\u02db\u02c7"
    "\u2014\xb1\xbc\xbd\xbe\xe0\xe1\xe2\xe3\xe4\xe5\xe7\xe8\xe9\xea\xeb"
    "\xec\xc6\xed\xaa\xee\xef\xf0\xf1\u0141\xd8\u0152\xba\xf2\xf3\xf4\xf5"
    "\xf6\xe6\xf9\xfa\xfb\u0131\xfc\xfd\u0142\xf8\u0153\xdf\xfe\xff\x00\x00"
)


def read(source: SourceFile) -> list[Catalog]:
    """Read a ``.strings`` file, text or compiled to a property list."""
    if source.locale is None:
        raise AssertionError("a strings file names its locale in its .lproj folder")
    catalog = Catalog(source.path, source.locale)
    codec = _utf16_codec(source.data)
    if plist.is_binary(source.data) or _is_xml(source.data, codec):
        _read_plist(source, catalog)
    else:
        _read_text(_Parser(source.path, _decode(source.data, codec)), catalog)
    return [catalog]


def _utf16_codec(data: bytes) -> str | None:
    """The UTF-16 codec of ``data``, its byte order mark included; ``None`` for UTF-8."""
    if data.startswith(codecs.BOM_UTF16_LE):
        return "utf-16-le"
    if data.startswith(codecs.BOM_UTF16_BE):
        return "utf-16-be"
    if b"\0" not in data:
        return None
    # Mostly ASCII text: the NUL high bytes come second in little-endian UTF-16.
    return "utf-16-le" if data[1::2].count(0) > data[0::2].count(0) else "utf-16-be"


def _is_xml(data: bytes, codec: str | None) -> bool:
    """Whether ``data`` starts as an XML property list does."""
    head = data[:512].decode(codec or "utf-8", "ignore").lstrip("\ufeff" + _SPACES)
    return head.startswith(_XML_STARTS)


def _decode(data: bytes, codec: str | None) -> str:
    """The text of ``data``, without its byte order mark; ParseError where it is invalid."""
    if codec is None:
        try:
            return files.decode_utf8(data)
        except files.FileReadError as error:
            raise ParseError(error.message, error.line, error.column) from error
    body = data[2:] if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else data
    try:
        return body.decode(codec)
    except UnicodeDecodeError as error:
        valid = body[: error.start].decode(codec)
        where = _Lines("", valid).at(len(valid))
        raise ParseError(f"invalid UTF-16: {error.reason}", where.line, where.column) from error


class _Lines:
    """The line starts of a text, to turn an offset into a location."""

    def __init__(self, path: str, text: str) -> None:
        self.path = path
        self.starts = [0, *(match.end() for match in _LINE_BREAK.finditer(text))]

    def at(self, offset: int) -> Location:
        line = bisect.bisect_right(self.starts, offset)
        return Location(self.path, line, offset - self.starts[line - 1] + 1)


class _Parser:
    """A cursor over the text of a strings file."""

    def __init__(self, path: str, text: str) -> None:
        self.text = text
        self.lines = _Lines(path, text)
        self.pos = 0

    def fail(self, message: str) -> NoReturn:
        where = self.lines.at(self.pos)
        raise ParseError(message, where.line, where.column)

    def found(self) -> str:
        """The next character, as an error message names it."""
        char = self.text[self.pos : self.pos + 1]
        return repr(char) if char else "the end of the file"

    def skip(self) -> str:
        """Skip whitespace and comments; return the next character, ``""`` at the end."""
        match = _SKIP.match(self.text, self.pos)
        if match is None:
            raise AssertionError("the pattern matches the empty string")
        self.pos = match.end()
        if self.text.startswith("/*", self.pos):
            self.fail("unterminated comment")
        return self.text[self.pos : self.pos + 1]

    def string(self) -> tuple[str, int, int] | None:
        """The string that starts here: its value, its offset, the offset of its text.

        ``None`` when no string starts here.
        """
        start = self.pos
        pattern = _QUOTED.get(self.text[start : start + 1])
        if pattern is not None:
            match = pattern.match(self.text, start)
            if match is None:
                self.fail("unterminated string")
            self.pos = match.end()
            return _unescape(match[1]), start, start + 1
        match = _TOKEN.match(self.text, start)
        if match is None:
            return None
        self.pos = match.end()
        return match[0], start, start


def _read_text(parser: _Parser, catalog: Catalog) -> None:
    lines: dict[str, int | None] = {}
    while parser.skip():
        key_string = parser.string()
        if key_string is None:
            parser.fail(f"expected a key, found {parser.found()}")
        key, key_offset, value_offset = key_string
        value = key
        separator = parser.skip()
        if separator == "=":
            parser.pos += 1
            parser.skip()
            value_string = parser.string()
            if value_string is None:
                parser.fail(f"expected a string after '=', found {parser.found()}")
            value, _, value_offset = value_string
            if parser.skip() != ";":
                parser.fail(f"expected ';' after the value, found {parser.found()}")
        elif separator != ";":
            parser.fail(f"expected '=' or ';' after the key, found {parser.found()}")
        parser.pos += 1
        location = parser.lines.at(key_offset)
        if key in lines:
            _duplicate(catalog, key, location, lines[key])
            continue
        lines[key] = location.line
        catalog.messages[key] = Message(key, value, location, parser.lines.at(value_offset))


def _unescape(raw: str) -> str:
    """The text of a quoted string, its escapes resolved."""
    if "\\" not in raw:
        return raw
    text = _ESCAPE.sub(_escaped, raw)
    if _SURROGATE.search(text):
        # A character beyond U+FFFF is written as two escaped halves (\UD83D\UDE00): pair
        # them, and replace a lone half.
        text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return text


def _escaped(match: re.Match[str]) -> str:
    octal, hexadecimal, char = match.groups()
    if octal is not None:
        byte = int(octal, 8) & 0xFF  # CoreFoundation keeps the low byte of \400 to \777
        return chr(byte) if byte < 0x80 else _NEXTSTEP[byte - 0x80]
    if hexadecimal is not None:
        return chr(int(hexadecimal or "0", 16))
    return _ESCAPES.get(char, char)


def _read_plist(source: SourceFile, catalog: Catalog) -> None:
    try:
        root = plist.parse(source.data)
    except plist.PlistError as error:
        raise ParseError(error.message, error.line, error.column) from error
    if not isinstance(root, plist.PDict):
        where = _location(source.path, root.position)
        raise ParseError(
            f"the root of the property list is <{_element(root)}>, not <dict>",
            where.line,
            where.column,
        )
    lines: dict[str, int | None] = {}
    for entry in root.entries:
        key, value = entry.key, entry.value
        location = _location(source.path, entry.key_position)
        if key in lines:
            _duplicate(catalog, key, location, lines[key])
            continue
        lines[key] = location.line
        if not isinstance(value, plist.PString):
            catalog.findings.append(
                Finding(
                    "G001",
                    f'the value of "{key}" is <{_element(value)}>, not <string>',
                    location,
                    locale=catalog.locale,
                    key=key,
                )
            )
            continue
        value_location = _location(source.path, value.value_position)
        catalog.messages[key] = Message(key, value.value, location, value_location)


def _location(path: str, position: plist.Position | None) -> Location:
    """A location from a property list position, which a binary property list has not."""
    return Location(path) if position is None else Location(path, *position)


def _element(node: plist.PNode) -> str:
    """The XML element of a property list node."""
    if isinstance(node, plist.PDict):
        return "dict"
    if isinstance(node, plist.PArray):
        return "array"
    if isinstance(node, plist.PString):
        return "string"
    return node.kind


def _duplicate(catalog: Catalog, key: str, where: Location, first_line: int | None) -> None:
    catalog.findings.append(
        Finding(
            "I004",
            f'"{key}" is defined twice; the first definition is on line {first_line}',
            where,
            locale=catalog.locale,
            key=key,
        )
    )
