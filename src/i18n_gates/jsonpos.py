"""A strict JSON parser that keeps every duplicate key and finds positions on demand.

The standard library's :mod:`json` reports no positions and silently keeps the last of
duplicate keys, while a catalog checker needs both. :func:`parse` follows RFC 8259 strictly
and returns a :class:`Document`: the tree as the standard library's C scanner decodes it, in
which an object is the tuple of its ``(key, value)`` members in source order, duplicates
included, and an array a list. A reader anchors a key or a value on its container and its
place there (:func:`key_at`, :func:`value_at`); :meth:`Document.location` turns an anchor into
a line and a column.

Positions cost a pass over the text, which most documents never need: only a defect asks for
one. The first anchor a document places finds the offset of every key and value from the
decoded tree, with string searches rather than a character-by-character scan, and the others
reuse it. A text the scanner refuses is parsed again by a strict parser written for this
module, whose only purpose is to say what is wrong and where, in terms a translator can act on.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple, TypeAlias, cast

from i18n_gates.model import Location, Positions

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

#: The deepest nesting of arrays and objects the strict parser accepts, and the deepest a
#: reader walks: deeper input is rejected, not recursed into.
MAX_DEPTH = 512


class Position(NamedTuple):
    """A place in the text: ``line`` and ``column`` are 1-based, the column counts code points.

    A line ends at LF, at CRLF or at a lone CR, as in editors; a tab is one column.
    """

    line: int
    column: int


@dataclass(frozen=True, slots=True)
class JsonNumber:
    """A number, kept as its source text (``-1.5e3``) so that no precision is lost."""

    text: str


#: A string is a ``str`` and a literal is ``True``, ``False`` or ``None``. An object is the
#: tuple of its members in source order, duplicate keys included, and an array a list: what
#: the C scanner builds, the cheapest containers there are.
JsonValue: TypeAlias = "str | JsonNumber | bool | JsonArray | JsonObject | None"
JsonObject: TypeAlias = "tuple[tuple[str, JsonValue], ...]"
JsonArray: TypeAlias = "list[JsonValue]"
#: A key, a value or an item, as its container, its slot there (see :func:`key_at`) and a
#: shift in code points.
Anchor: TypeAlias = "tuple[JsonObject | JsonArray, int, int]"
#: A member with the anchors of its key and its value, for readers that pass members around.
JsonMember: TypeAlias = "tuple[str, Anchor, JsonValue, Anchor]"

_KINDS: dict[type, str] = {
    str: "a string",
    JsonNumber: "a number",
    bool: "a literal",
    type(None): "a literal",
    list: "an array",
    tuple: "an object",
}


def kind(value: JsonValue) -> str:
    """The kind of a value as messages name it, such as "a string" or "an object"."""
    return _KINDS[type(value)]


def key_at(node: JsonObject, index: int) -> Anchor:
    """The anchor of the key of a member: its opening quote."""
    return (node, 2 * index, 0)


def value_at(node: JsonObject, index: int) -> Anchor:
    """The anchor of the value of a member: its first character, a string's opening quote."""
    return (node, 2 * index + 1, 0)


def item_at(node: JsonArray, index: int) -> Anchor:
    """The anchor of an item of an array: its first character."""
    return (node, index, 0)


def inside(at: Anchor) -> Anchor:
    """The anchor of the first character inside a string, past its opening quote."""
    return (at[0], at[1], 1)


def members(node: JsonObject) -> list[JsonMember]:
    """The members of an object with the anchors of their keys and values."""
    return [
        (key, (node, slot, 0), value, (node, slot + 1, 0))
        for slot, (key, value) in zip(range(0, 2 * len(node), 2), node, strict=True)
    ]


class Document(Positions):
    """A parsed text: its top-level value, where that value starts, and positions on demand.

    The anchors of a document are placed in ``path``. Its first anchor finds the offsets of
    every member and item; a line index then gives each offset its line.
    """

    __slots__ = ("_line_starts", "_offsets", "offset", "path", "root", "text")

    def __init__(self, text: str, root: JsonValue, offset: int, path: str = "") -> None:
        self.text = text
        self.root = root
        self.offset = offset
        self.path = path
        #: The offsets in each container, by its id: an object's are key, value, key, value…
        self._offsets: dict[int, list[int]] | None = None
        self._line_starts: list[int] | None = None

    def location(self, at: object) -> Location:
        """The location of an anchor of this document."""
        container, slot, shift = cast("Anchor", at)
        offsets = self._offsets
        if offsets is None:
            offsets = self._offsets = _offsets(self.text, self.root, self.offset)
        line, column = self.position(offsets[id(container)][slot] + shift)
        return Location(self.path, line, column)

    def position(self, offset: int) -> Position:
        """The line and column of an offset of the text."""
        line_starts = self._line_starts
        if line_starts is None:
            line_starts = self._line_starts = _line_starts(self.text)
        line = bisect_right(line_starts, offset)
        return Position(line, offset - line_starts[line - 1] + 1)


class JsonError(ValueError):
    """A syntax error, with where it happened.

    ``message`` starts in lowercase and has no trailing period; ``str()`` appends the position.
    """

    message: str
    position: Position

    def __init__(self, message: str, position: Position) -> None:
        super().__init__(f"{message} (line {position.line}, column {position.column})")
        self.message = message
        self.position = position


def parse(text: str, path: str = "") -> Document:
    """Parse one JSON document; raise :class:`JsonError` on any deviation from RFC 8259.

    ``path`` is the file the document places its anchors in. The caller strips a UTF-8 byte
    order mark first: one left at the start is an error here.
    """
    try:
        root = _DECODER.decode(text)
    except (ValueError, RecursionError):
        return _Parser(text, path).parse_document()
    # A valid text has a value.
    start = _NOT_WHITESPACE.search(text).start()  # type: ignore[union-attr]
    return Document(text, root, start, path)


def too_deep(document: Document, at: Anchor) -> JsonError:
    """The error for a container nested deeper than :data:`MAX_DEPTH`, at its anchor."""
    location = document.location(at)
    return JsonError(
        f"nesting deeper than {MAX_DEPTH} levels",
        Position(cast("int", location.line), cast("int", location.column)),
    )


def _refuse_constant(name: str) -> object:
    """Refuse ``NaN`` and ``Infinity``, which the standard library accepts and RFC 8259 not."""
    raise ValueError(name)


_DECODER = json.JSONDecoder(
    object_pairs_hook=tuple,
    parse_int=JsonNumber,
    parse_float=JsonNumber,
    parse_constant=_refuse_constant,
)
# The standard library's C string scanner, which its type stubs leave out: (text, offset
# after the opening quote) -> (value, offset after the closing quote).
_scanstring: Callable[[str, int], tuple[str, int]] = json.decoder.scanstring  # type: ignore[attr-defined]

# What separates a key from its value, and an array item from the previous one or the "[".
_COLON = re.compile(r"[ \t\n\r]*:[ \t\n\r]*")
_ITEM_GAP = re.compile(r"[ \t\n\r,]*")
_LITERAL_LENGTHS: dict[bool | None, int] = {True: 4, False: 5, None: 4}
_LINE_BREAK = re.compile(r"\r\n?|\n")
_NOT_WHITESPACE = re.compile(r"[^ \t\n\r]")


def _line_starts(text: str) -> list[int]:
    """The offset of each line's first character, and a sentinel past the end of the text."""
    line_starts = [0]
    line_starts.extend(match.end() for match in _LINE_BREAK.finditer(text))
    line_starts.append(len(text) + 1)
    return line_starts


def _offsets(text: str, root: JsonValue, start: int) -> dict[int, list[int]]:
    """The offsets of the keys and values of every object and of the items of every array.

    Keys and values come in the decoded tree in source order, so each one is the next of its
    kind from where the previous one ended: a string is the next quote, an object the next
    brace, an array the next bracket, since only whitespace and punctuation separate them.
    A string written without escapes is as long in the text as its value plus the quotes,
    which spares decoding it again: its closing quote is then right there, unescaped, since a
    quote inside a string always is. One with escapes is scanned to its closing quote.

    The walk keeps its own stack rather than recursing, so that a reader deep in a document
    can ask for a position there, however deep the document goes.
    """
    found: dict[int, list[int]] = {}
    if not isinstance(root, tuple | list):
        return found
    find = text.find
    scanstring = _scanstring
    # The containers around the one being walked: whether each is an object, its offsets so
    # far, and its members or items not walked yet.
    stack: list[tuple[bool, list[int], Iterator[Any]]] = []
    rest: Iterator[Any] = iter(root)
    offsets: list[int] = []
    is_object = isinstance(root, tuple)
    found[id(root)] = offsets
    pos = start + 1
    value: Any
    while True:
        for entry in rest:
            if is_object:
                key, value = entry
                at = find('"', pos)
                pos = at + 1 + len(key)
                if text[pos] != '"' or text[pos - 1] == "\\":
                    pos = scanstring(text, at + 1)[1] - 1
                offsets.append(at)
                pos += 1
            else:
                value = entry
            cls = value.__class__
            if cls is str:
                at = find('"', pos)
                pos = at + 1 + len(value)
                if text[pos] != '"' or text[pos - 1] == "\\":
                    pos = scanstring(text, at + 1)[1] - 1
                pos += 1
            elif cls is tuple or cls is list:
                at = find("{" if cls is tuple else "[", pos)
                offsets.append(at)
                stack.append((is_object, offsets, rest))
                is_object, offsets, rest = cls is tuple, [], iter(value)
                found[id(value)] = offsets
                pos = at + 1
                break
            else:
                # A colon always follows a key in a valid text; the gap before an item may be
                # empty, which the pattern matches.
                gap = _COLON if is_object else _ITEM_GAP
                at = gap.match(text, pos).end()  # type: ignore[union-attr]
                pos = at + (len(value.text) if cls is JsonNumber else _LITERAL_LENGTHS[value])
            offsets.append(at)
        else:
            pos = find("}" if is_object else "]", pos) + 1
            if not stack:
                return found
            is_object, offsets, rest = stack.pop()


# A run of ordinary string characters, then what ends it: the closing quote, the backslash of
# an escape, or a control character, which RFC 8259 forbids unescaped.
_STRING_CHUNK = re.compile(r'([^"\\\x00-\x1f]*)(["\\\x00-\x1f])')
# ASCII digits only: ``\d`` would also accept other scripts' digits.
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?P<fraction>\.[0-9]+)?(?P<exponent>[eE][-+]?[0-9]+)?")
# What follows an entry: a comma and the whitespace up to the next entry, or the closer.
_OBJECT_SEPARATOR = re.compile(r"[ \t\n\r]*([,}])[ \t\n\r]*")
_ARRAY_SEPARATOR = re.compile(r"[ \t\n\r]*([,\]])[ \t\n\r]*")
_HEX4 = re.compile(r"[0-9a-fA-F]{4}")
# A bare word: a literal, or the unquoted text or Python constant that an error names.
_WORD = re.compile(r"[^\W\d]\w*")

_LITERALS: dict[str, bool | None] = {"true": True, "false": False, "null": None}
_LITERAL_LOOKALIKES = frozenset({"true", "false", "null", "none", "nan", "infinity", "undefined"})
_SIMPLE_ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}
_LINE_BREAK_IN_STRING = "unescaped line break in a string (write it as \\n)"
_CONTROL_MESSAGES = {
    "\n": _LINE_BREAK_IN_STRING,
    "\r": _LINE_BREAK_IN_STRING,
    "\t": "unescaped tab in a string (write it as \\t)",
}


class _Parser:
    """One strict parse of one text: the text, its line index and the current nesting depth.

    It builds the same tree as the C scanner, so that a text the scanner refuses yet RFC 8259
    accepts (none is known) still reads the same; its errors are what it is for.
    """

    __slots__ = ("_depth", "_handlers", "_line_starts", "_path", "_text")

    def __init__(self, text: str, path: str = "") -> None:
        self._text = text
        self._path = path
        self._line_starts = _line_starts(text)
        self._depth = 0
        handlers: dict[str, Callable[[int], tuple[JsonValue, int]]] = dict.fromkeys(
            "-0123456789", self._number
        )
        handlers.update({'"': self._string, "{": self._object, "[": self._array})
        self._handlers = handlers

    def parse_document(self) -> Document:
        """Parse the whole text as exactly one value surrounded by optional whitespace."""
        if self._text.startswith("﻿"):
            raise self._error("byte order mark (U+FEFF) not allowed at the start of the text", 0)
        start = self._skip(0)
        value, pos = self._value_parser(start)(start)
        pos = self._skip(pos)
        if pos < len(self._text):
            raise self._error("unexpected data after the top-level value", pos)
        return Document(self._text, value, start, self._path)

    # Each handler takes the offset of the value's first character and returns the node and
    # the offset just after it.

    def _value_parser(self, pos: int) -> Callable[[int], tuple[JsonValue, int]]:
        # Returned rather than called, so that a nesting level costs a single Python frame
        # (the container's own): MAX_DEPTH levels then stay well under the default recursion
        # limit of 1000.
        return self._handlers.get(self._text[pos : pos + 1], self._literal)

    def _object(self, start: int) -> tuple[JsonObject, int]:
        self._enter(start)
        text = self._text
        members: list[tuple[str, JsonValue]] = []
        pos = self._skip(start + 1)
        if text.startswith("}", pos):
            pos += 1
        else:
            while True:
                key, pos = self._key_and_colon(pos)
                node, pos = self._value_parser(pos)(pos)
                members.append((key, node))
                pos, closed = self._separator(pos, _OBJECT_SEPARATOR, "}", "an object member")
                if closed:
                    break
        self._depth -= 1
        return tuple(members), pos

    def _array(self, start: int) -> tuple[JsonArray, int]:
        self._enter(start)
        text = self._text
        items: JsonArray = []
        pos = self._skip(start + 1)
        if text.startswith("]", pos):
            pos += 1
        else:
            while True:
                item, pos = self._value_parser(pos)(pos)
                items.append(item)
                pos, closed = self._separator(pos, _ARRAY_SEPARATOR, "]", "an array item")
                if closed:
                    break
        self._depth -= 1
        return items, pos

    def _enter(self, bracket: int) -> None:
        self._depth += 1
        if self._depth > MAX_DEPTH:
            raise self._error(f"nesting deeper than {MAX_DEPTH} levels", bracket)

    def _key_and_colon(self, pos: int) -> tuple[str, int]:
        """Read a member's key and colon; return the key and the offset of the value."""
        text = self._text
        if not text.startswith('"', pos):
            raise self._expected("expected a string key", pos)
        key, pos = self._string(pos)
        pos = self._skip(pos)
        if not text.startswith(":", pos):
            raise self._expected("expected ':' after the key", pos)
        return key, self._skip(pos + 1)

    def _separator(
        self, pos: int, pattern: re.Pattern[str], closer: str, entry: str
    ) -> tuple[int, bool]:
        """Read what follows an entry; return the next offset and whether the closer was read.

        After a comma, the next offset is that of the next entry; after the closer, it is just
        past the closer.
        """
        found = pattern.match(self._text, pos)
        if found is None:
            raise self._expected(f"expected ',' or '{closer}' after {entry}", self._skip(pos))
        if found.group(1) == closer:
            return found.end(1), True
        if self._text.startswith(closer, found.end()):
            raise self._error(f"trailing comma before '{closer}'", found.start(1))
        return found.end(), False

    def _number(self, start: int) -> tuple[JsonNumber, int]:
        text = self._text
        number = _NUMBER.match(text, start)
        if number is None:
            raise self._expected("expected a digit after '-'", start + 1)
        end = number.end()
        # The regex stops at the first character outside the grammar; the ones that can only
        # mean a malformed number are reported here, any other is left to the caller.
        if end < len(text):
            char = text[end]
            if "0" <= char <= "9":
                raise self._error("leading zeros are not allowed in a number", end - 1)
            if char == "." and number["fraction"] is None and number["exponent"] is None:
                raise self._expected("expected a digit after the decimal point", end + 1)
            if char in "eE" and number["exponent"] is None:
                sign_end = end + 2 if text.startswith(("+", "-"), end + 1) else end + 1
                raise self._expected("expected a digit in the exponent", sign_end)
        return JsonNumber(number.group()), end

    def _literal(self, start: int) -> tuple[bool | None, int]:
        word = _WORD.match(self._text, start)
        if word is not None and word.group() in _LITERALS:
            return _LITERALS[word.group()], word.end()
        raise self._expected("expected a value", start)

    def _string(self, quote: int) -> tuple[str, int]:
        text = self._text
        chunks: list[str] = []
        pos = quote + 1
        while True:
            chunk = _STRING_CHUNK.match(text, pos)
            if chunk is None:
                raise self._unterminated(quote)
            content, terminator = chunk.groups()
            pos = chunk.end()
            if terminator == '"':
                chunks.append(content)
                return "".join(chunks), pos
            if terminator != "\\":
                code = ord(terminator)
                message = _CONTROL_MESSAGES.get(
                    terminator, f"control character U+{code:04X} in a string (write \\u{code:04x})"
                )
                raise self._error(message, pos - 1)
            if pos == len(text):
                raise self._unterminated(quote)
            chunks.append(content)
            char, pos = self._escape(pos)
            chunks.append(char)

    def _escape(self, pos: int) -> tuple[str, int]:
        """Decode the escape whose backslash is just before ``pos`` (``pos`` is in the text)."""
        text = self._text
        char = text[pos]
        simple = _SIMPLE_ESCAPES.get(char)
        if simple is not None:
            return simple, pos + 1
        if char != "u":
            if char.isprintable():
                raise self._error(f"invalid escape '\\{char}'", pos - 1)
            raise self._error(f"invalid escape: '\\' followed by U+{ord(char):04X}", pos - 1)
        code = self._hex4(pos + 1, pos - 1)
        pos += 5
        # Like the standard library, combine a high surrogate with a following low one and keep
        # any other surrogate as is: a lone one is valid JSON, if not valid Unicode.
        if 0xD800 <= code <= 0xDBFF and text.startswith("\\u", pos):
            low = _HEX4.match(text, pos + 2)
            if low is not None and 0xDC00 <= (low_code := int(low.group(), 16)) <= 0xDFFF:
                code = 0x10000 + ((code - 0xD800) << 10 | (low_code - 0xDC00))
                pos += 6
        return chr(code), pos

    def _hex4(self, pos: int, backslash: int) -> int:
        digits = _HEX4.match(self._text, pos)
        if digits is None:
            raise self._error(
                "invalid unicode escape: '\\u' must be followed by 4 hexadecimal digits", backslash
            )
        return int(digits.group(), 16)

    def _skip(self, pos: int) -> int:
        """Return the offset of the first non-whitespace character from ``pos``, or the end."""
        found = _NOT_WHITESPACE.search(self._text, pos)
        return len(self._text) if found is None else found.start()

    def _position(self, offset: int) -> Position:
        line = bisect_right(self._line_starts, offset)
        return Position(line, offset - self._line_starts[line - 1] + 1)

    def _error(self, message: str, offset: int) -> JsonError:
        return JsonError(message, self._position(offset))

    def _expected(self, expectation: str, offset: int) -> JsonError:
        return self._error(f"{expectation}, found {self._describe(offset)}", offset)

    def _unterminated(self, quote: int) -> JsonError:
        # Reported at the end of the input, where the closing quote is missing, but the
        # opening quote is the one a reader needs to find.
        opening = self._position(quote)
        return self._error(
            f"unterminated string opened at line {opening.line}, column {opening.column}",
            len(self._text),
        )

    def _describe(self, offset: int) -> str:
        """Name what is at ``offset`` for an error message, with a hint for common mistakes."""
        text = self._text
        if offset >= len(text):
            return "the end of the input"
        char = text[offset]
        if char == "'":
            return "a single quote (strings need double quotes)"
        if char == "/":
            return "'/' (comments are not allowed)"
        word = _WORD.match(text, offset)
        if word is not None:
            hint = (
                "JSON literals are lowercase true, false and null"
                if word.group().lower() in _LITERAL_LOOKALIKES
                else "strings need double quotes"
            )
            return f"'{word.group()}' ({hint})"
        if char.isprintable():
            return f"'{char}'"
        return f"U+{ord(char):04X}"
