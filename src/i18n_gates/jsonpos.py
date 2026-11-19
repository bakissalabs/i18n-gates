"""A strict JSON parser that keeps the position of every node and every duplicate key.

The standard library's :mod:`json` reports no positions and silently keeps the last of
duplicate keys, while a catalog checker needs both. :func:`parse` follows RFC 8259 strictly
and returns a small tree: every node knows its line and column, and an object keeps all its
members in source order, duplicates included, for the caller to report.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple, TypeAlias

if TYPE_CHECKING:
    from collections.abc import Callable

#: The deepest nesting of arrays and objects accepted; deeper input is rejected, not recursed.
MAX_DEPTH = 512


class Position(NamedTuple):
    """A place in the text: ``line`` and ``column`` are 1-based, the column counts code points.

    A line ends at LF, at CRLF or at a lone CR, as in editors; a tab is one column. A named
    tuple because the parser builds two per member, and tuples build several times faster.
    """

    line: int
    column: int


@dataclass(frozen=True, slots=True)
class JsonString:
    """A string; ``position`` is that of its opening quote."""

    value: str
    position: Position


@dataclass(frozen=True, slots=True)
class JsonNumber:
    """A number, kept as its source text (``-1.5e3``) so that no precision is lost."""

    text: str
    position: Position


@dataclass(frozen=True, slots=True)
class JsonLiteral:
    """One of ``true``, ``false`` and ``null``, as ``True``, ``False`` and ``None``."""

    value: bool | None
    position: Position


@dataclass(frozen=True, slots=True)
class JsonArray:
    """An array; ``position`` is that of its ``[``."""

    items: tuple[JsonValue, ...]
    position: Position


@dataclass(frozen=True, slots=True)
class JsonMember:
    """One ``"key": value`` pair of an object; ``key_position`` is that of the key's quote."""

    key: str
    key_position: Position
    value: JsonValue


@dataclass(frozen=True, slots=True)
class JsonObject:
    """An object; ``members`` keeps every pair in source order, duplicate keys included."""

    members: tuple[JsonMember, ...]
    position: Position


JsonValue: TypeAlias = JsonString | JsonNumber | JsonLiteral | JsonArray | JsonObject


_KINDS: dict[type, str] = {
    JsonString: "a string",
    JsonNumber: "a number",
    JsonLiteral: "a literal",
    JsonArray: "an array",
    JsonObject: "an object",
}


def kind(value: JsonValue) -> str:
    """The kind of a value as messages name it, such as "a string" or "an object"."""
    return _KINDS[type(value)]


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


def parse(text: str) -> JsonValue:
    """Parse one JSON document; raise :class:`JsonError` on any deviation from RFC 8259.

    The caller strips a UTF-8 byte order mark first: one left at the start is an error here.
    """
    return _Parser(text).parse_document()


# A run of ordinary string characters, then what ends it: the closing quote, the backslash of
# an escape, or a control character, which RFC 8259 forbids unescaped.
_STRING_CHUNK = re.compile(r'([^"\\\x00-\x1f]*)(["\\\x00-\x1f])')
# ASCII digits only: ``\d`` would also accept other scripts' digits.
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?P<fraction>\.[0-9]+)?(?P<exponent>[eE][-+]?[0-9]+)?")
# The fast path of an object member: a key and a string value without escapes, then either a
# comma and the next key's quote, or the closing brace (group 3).
_PLAIN_MEMBER = re.compile(
    r'"([^"\\\x00-\x1f]*)"[ \t\n\r]*:[ \t\n\r]*"([^"\\\x00-\x1f]*)"[ \t\n\r]*'
    r'(?:,[ \t\n\r]*(?=")|(\}))'
)
# What follows an entry: a comma and the whitespace up to the next entry, or the closer.
_OBJECT_SEPARATOR = re.compile(r"[ \t\n\r]*([,}])[ \t\n\r]*")
_ARRAY_SEPARATOR = re.compile(r"[ \t\n\r]*([,\]])[ \t\n\r]*")
_HEX4 = re.compile(r"[0-9a-fA-F]{4}")
_NOT_WHITESPACE = re.compile(r"[^ \t\n\r]")
_LINE_BREAK = re.compile(r"\r\n?|\n")
_LINE_FEED = re.compile(r"\n")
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
    """One parse of one text: the text, its line index and the current nesting depth."""

    __slots__ = ("_depth", "_handlers", "_line_starts", "_text")

    def __init__(self, text: str) -> None:
        self._text = text
        # A one-character pattern is searched far faster than a character set in a non-ASCII
        # text, and most files have no CR at all.
        line_break = _LINE_BREAK if "\r" in text else _LINE_FEED
        line_starts = [0]
        line_starts.extend(match.end() for match in line_break.finditer(text))
        # A sentinel past the end of the text, so that every line has a next start.
        line_starts.append(len(text) + 1)
        self._line_starts = line_starts
        self._depth = 0
        handlers: dict[str, Callable[[int], tuple[JsonValue, int]]] = dict.fromkeys(
            "-0123456789", self._number
        )
        handlers.update({'"': self._string_node, "{": self._object, "[": self._array})
        self._handlers = handlers

    def parse_document(self) -> JsonValue:
        """Parse the whole text as exactly one value surrounded by optional whitespace."""
        if self._text.startswith("\ufeff"):
            raise self._error("byte order mark (U+FEFF) not allowed at the start of the text", 0)
        pos = self._skip(0)
        value, pos = self._value_parser(pos)(pos)
        pos = self._skip(pos)
        if pos < len(self._text):
            raise self._error("unexpected data after the top-level value", pos)
        return value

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
                # Catalogs are mostly plain keys mapped to plain strings: such a member and
                # the separator after it take one regex. Anything else (escapes, another kind
                # of value, a syntax error) takes the general path, which reports errors.
                plain = _PLAIN_MEMBER.match(text, pos)
                if plain is not None:
                    key, value, closer = plain.group(1, 2, 3)
                    key_position = self._position(pos)
                    value_start = plain.start(2) - 1
                    # The value nearly always sits on its key's line: derive its column then.
                    if value_start < self._line_starts[key_position.line]:
                        column = key_position.column + value_start - pos
                        value_position = Position(key_position.line, column)
                    else:
                        value_position = self._position(value_start)
                    value_node = JsonString(value, value_position)
                    members.append(JsonMember(key, key_position, value_node))
                    pos = plain.end()
                    if closer:
                        break
                    continue
                key_start = pos
                key, pos = self._key_and_colon(pos)
                node, pos = self._value_parser(pos)(pos)
                members.append(JsonMember(key, self._position(key_start), node))
                pos, closed = self._separator(pos, _OBJECT_SEPARATOR, "}", "an object member")
                if closed:
                    break
        self._depth -= 1
        return JsonObject(tuple(members), self._position(start)), pos

    def _array(self, start: int) -> tuple[JsonArray, int]:
        self._enter(start)
        text = self._text
        items: list[JsonValue] = []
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
        return JsonArray(tuple(items), self._position(start)), pos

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

    def _string_node(self, start: int) -> tuple[JsonString, int]:
        value, end = self._string(start)
        return JsonString(value, self._position(start)), end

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
        return JsonNumber(number.group(), self._position(start)), end

    def _literal(self, start: int) -> tuple[JsonLiteral, int]:
        word = _WORD.match(self._text, start)
        if word is not None and word.group() in _LITERALS:
            return JsonLiteral(_LITERALS[word.group()], self._position(start)), word.end()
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
                if not chunks:
                    return content, pos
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
