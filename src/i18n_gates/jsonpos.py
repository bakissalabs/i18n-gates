"""A strict JSON parser that keeps the position of every node and every duplicate key.

The standard library's :mod:`json` reports no positions and silently keeps the last of
duplicate keys, while a catalog checker needs both. :func:`parse` follows RFC 8259 strictly
and returns a :class:`Document`: a light tree in which an object keeps all its members in
source order, duplicates included, and every key and value knows its offset in the text, which
:meth:`Document.position` turns into a line and a column on demand.

A valid text is decoded by the standard library's C scanner, which keeps every member when
asked for pairs; a second pass then finds the offset of each key and value from the decoded
tree, with string searches rather than a character-by-character scan. A text the scanner
refuses is parsed again by a strict parser written for this module, whose only purpose is to
say what is wrong and where, in terms a translator can act on.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, TypeAlias, cast

from i18n_gates.model import Location, make_location

if TYPE_CHECKING:
    from collections.abc import Callable

#: The deepest nesting of arrays and objects accepted; deeper input is rejected, not recursed.
MAX_DEPTH = 512


class Position(NamedTuple):
    """A place in the text: ``line`` and ``column`` are 1-based, the column counts code points.

    A line ends at LF, at CRLF or at a lone CR, as in editors; a tab is one column.
    """

    line: int
    column: int


# ``Position(line, column)`` from a ``(line, column)`` tuple, without the Python ``__new__`` of
# the class: readers ask for a position or two per value.
_new_position = cast("Callable[[tuple[int, int]], Position]", partial(tuple.__new__, Position))


@dataclass(frozen=True, slots=True)
class JsonNumber:
    """A number, kept as its source text (``-1.5e3``) so that no precision is lost."""

    text: str


class JsonObject(tuple["JsonMember", ...]):
    """An object: its members in source order, duplicate keys included.

    A member is ``(key, key_offset, value, value_offset)``: the offset of the key's opening
    quote and that of the value's first character, the opening quote of a string. A tuple, as
    the object itself, because a catalog has tens of thousands of them and tuples are the
    cheapest thing to build and to unpack.
    """

    __slots__ = ()


class JsonArray(tuple["JsonItem", ...]):
    """An array: each item as ``(value, offset)``, the offset of the item's first character."""

    __slots__ = ()


#: A string is a ``str`` and a literal is ``True``, ``False`` or ``None``.
JsonValue: TypeAlias = "str | JsonNumber | bool | JsonArray | JsonObject | None"
JsonMember: TypeAlias = "tuple[str, int, JsonValue, int]"
JsonItem: TypeAlias = "tuple[JsonValue, int]"

_KINDS: dict[type, str] = {
    str: "a string",
    JsonNumber: "a number",
    bool: "a literal",
    type(None): "a literal",
    JsonArray: "an array",
    JsonObject: "an object",
}


def kind(value: JsonValue) -> str:
    """The kind of a value as messages name it, such as "a string" or "an object"."""
    return _KINDS[type(value)]


class Document:
    """A parsed text: its top-level value, where that value starts, and positions on demand.

    Readers ask for positions mostly in source order, so a position is counted from the
    previous one rather than looked up in an index of every line, which would cost more to
    build than all the lookups together. A text with a CR, where a line may also end at
    CRLF or at a lone CR, gets the index.
    """

    __slots__ = ("_cursor", "_line_starts", "offset", "root", "text")

    def __init__(self, text: str, root: JsonValue, offset: int) -> None:
        self.text = text
        self.root = root
        self.offset = offset
        self._line_starts = _line_starts(text) if "\r" in text else None
        #: The last offset asked for, its line, and the offset where that line starts.
        self._cursor = (0, 1, 0)

    def position(self, offset: int) -> Position:
        """The line and column of an offset of the text."""
        line_starts = self._line_starts
        if line_starts is not None:
            line = bisect_right(line_starts, offset)
            return _new_position((line, offset - line_starts[line - 1] + 1))
        last, line, start = self._cursor
        text = self.text
        if offset >= last:
            breaks = text.count("\n", last, offset)
            if breaks:
                line += breaks
                start = text.rfind("\n", last, offset) + 1
        else:
            breaks = text.count("\n", offset, last)
            if breaks:
                line -= breaks
                start = text.rfind("\n", 0, offset) + 1
        self._cursor = (offset, line, start)
        return _new_position((line, offset - start + 1))

    def locator(self, path: str) -> Callable[[int], Location]:
        """A function from an offset of the text to its location in the file at ``path``.

        It does what :meth:`position` does with a cursor of its own, and builds the location
        in the same call: a reader asks for one or two per value.
        """
        line_starts = self._line_starts
        if line_starts is not None:
            starts = line_starts
            line_of = partial(bisect_right, starts)

            def indexed(offset: int) -> Location:
                line = line_of(offset)
                return make_location((path, line, offset - starts[line - 1] + 1))

            return indexed
        count, rfind = self.text.count, self.text.rfind
        last, line, start = 0, 1, 0

        def counted(offset: int) -> Location:
            nonlocal last, line, start
            if offset >= last:
                breaks = count("\n", last, offset)
                if breaks:
                    line += breaks
                    start = rfind("\n", last, offset) + 1
            else:
                breaks = count("\n", offset, last)
                if breaks:
                    line -= breaks
                    start = rfind("\n", 0, offset) + 1
            last = offset
            return make_location((path, line, offset - start + 1))

        return counted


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


def parse(text: str) -> Document:
    """Parse one JSON document; raise :class:`JsonError` on any deviation from RFC 8259.

    The caller strips a UTF-8 byte order mark first: one left at the start is an error here.
    """
    try:
        decoded = _DECODER.decode(text)
    except (ValueError, RecursionError):
        decoded = _REFUSED
    if decoded is not _REFUSED:
        try:
            return _locate(text, decoded)
        except _TooDeepError:
            pass  # the strict parser says where
    return _Parser(text).parse_document()


def _refuse_constant(name: str) -> object:
    """Refuse ``NaN`` and ``Infinity``, which the standard library accepts and RFC 8259 not."""
    raise ValueError(name)


_DECODER = json.JSONDecoder(
    object_pairs_hook=tuple,
    parse_int=JsonNumber,
    parse_float=JsonNumber,
    parse_constant=_refuse_constant,
)
_REFUSED = object()
# The standard library's C string scanner, which its type stubs leave out: (text, offset
# after the opening quote) -> (value, offset after the closing quote).
_scanstring: Callable[[str, int], tuple[str, int]] = json.decoder.scanstring  # type: ignore[attr-defined]


class _TooDeepError(Exception):
    """A valid text nested deeper than :data:`MAX_DEPTH`."""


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


def _locate(text: str, decoded: Any) -> Document:  # noqa: PLR0915 - closures, for speed
    """Build the tree of a valid text from what the C scanner decoded, with offsets.

    Keys and values come in the decoded tree in source order, so each one is the next of its
    kind from where the previous one ended: a string is the next quote, an object the next
    brace, an array the next bracket, since only whitespace and punctuation separate them.
    A string written without escapes is as long in the text as its value plus the quotes,
    which spares decoding it again: its closing quote is then right there, unescaped, since a
    quote inside a string always is. One with escapes is scanned to its closing quote.
    """
    find = text.find
    scanstring = _scanstring
    depth = 0

    def object_(pairs: tuple[tuple[str, Any], ...], brace: int) -> tuple[JsonObject, int]:
        nonlocal depth
        depth += 1
        if depth > MAX_DEPTH:
            raise _TooDeepError
        members: list[JsonMember] = []
        append = members.append
        pos = brace + 1
        for key, value in pairs:
            key_at = find('"', pos)
            pos = key_at + 1 + len(key)
            if text[pos] != '"' or text[pos - 1] == "\\":
                pos = scanstring(text, key_at + 1)[1] - 1
            cls = value.__class__
            if cls is str:
                value_at = find('"', pos + 1)
                pos = value_at + 1 + len(value)
                if text[pos] != '"' or text[pos - 1] == "\\":
                    pos = scanstring(text, value_at + 1)[1] - 1
                pos += 1
                append((key, key_at, value, value_at))
            elif cls is tuple:
                value_at = find("{", pos)
                node, pos = object_(value, value_at)
                append((key, key_at, node, value_at))
            elif cls is list:
                value_at = find("[", pos)
                array_node, pos = array(value, value_at)
                append((key, key_at, array_node, value_at))
            else:
                # A colon always follows a key in a valid text.
                value_at = _COLON.match(text, pos + 1).end()  # type: ignore[union-attr]
                pos = value_at + (len(value.text) if cls is JsonNumber else _LITERAL_LENGTHS[value])
                append((key, key_at, value, value_at))
        depth -= 1
        return JsonObject(members), find("}", pos) + 1

    def array(items: list[Any], bracket: int) -> tuple[JsonArray, int]:
        nonlocal depth
        depth += 1
        if depth > MAX_DEPTH:
            raise _TooDeepError
        located: list[JsonItem] = []
        append = located.append
        pos = bracket + 1
        for item in items:
            cls = item.__class__
            if cls is str:
                item_at = find('"', pos)
                pos = item_at + 1 + len(item)
                if text[pos] != '"' or text[pos - 1] == "\\":
                    pos = scanstring(text, item_at + 1)[1] - 1
                pos += 1
                append((item, item_at))
            elif cls is tuple:
                item_at = find("{", pos)
                node, pos = object_(item, item_at)
                append((node, item_at))
            elif cls is list:
                item_at = find("[", pos)
                array_node, pos = array(item, item_at)
                append((array_node, item_at))
            else:
                # The gap may be empty: the pattern always matches.
                item_at = _ITEM_GAP.match(text, pos).end()  # type: ignore[union-attr]
                pos = item_at + (len(item.text) if cls is JsonNumber else _LITERAL_LENGTHS[item])
                append((item, item_at))
        depth -= 1
        return JsonArray(located), find("]", pos) + 1

    # A valid text has a value.
    start = _NOT_WHITESPACE.search(text).start()  # type: ignore[union-attr]
    cls = decoded.__class__
    root: JsonValue = decoded
    if cls is tuple:
        root = object_(decoded, start)[0]
    elif cls is list:
        root = array(decoded, start)[0]
    return Document(text, root, start)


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

    It builds the same tree as the fast path, so that a text the C scanner refuses yet RFC
    8259 accepts (none is known) still reads the same; its errors are what it is for.
    """

    __slots__ = ("_depth", "_handlers", "_line_starts", "_text")

    def __init__(self, text: str) -> None:
        self._text = text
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
        return Document(self._text, value, start)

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
        members: list[JsonMember] = []
        pos = self._skip(start + 1)
        if text.startswith("}", pos):
            pos += 1
        else:
            while True:
                key_start = pos
                key, pos = self._key_and_colon(pos)
                value_start = pos
                node, pos = self._value_parser(pos)(pos)
                members.append((key, key_start, node, value_start))
                pos, closed = self._separator(pos, _OBJECT_SEPARATOR, "}", "an object member")
                if closed:
                    break
        self._depth -= 1
        return JsonObject(members), pos

    def _array(self, start: int) -> tuple[JsonArray, int]:
        self._enter(start)
        text = self._text
        items: list[JsonItem] = []
        pos = self._skip(start + 1)
        if text.startswith("]", pos):
            pos += 1
        else:
            while True:
                item_start = pos
                item, pos = self._value_parser(pos)(pos)
                items.append((item, item_start))
                pos, closed = self._separator(pos, _ARRAY_SEPARATOR, "]", "an array item")
                if closed:
                    break
        self._depth -= 1
        return JsonArray(items), pos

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
