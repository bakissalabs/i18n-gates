"""Property lists, XML or binary, read into a tree that keeps where each value is written.

``plistlib`` reads both forms but forgets positions, and keeps the last of two keys written
twice in a dictionary. An XML property list is therefore parsed by expat directly: every node
carries the line and column of its element, a string also those of its text, and a dictionary
keeps all its entries in order, duplicates included, for the reader to report. A binary
property list (``bplist00``) has no lines: it is read by ``plistlib`` and its nodes have no
position.

The XML is hardened as the Android reader's is, with one allowance: a property list written by
Xcode starts with the Apple DOCTYPE, which is accepted as long as it declares nothing. An
internal subset is refused, and with it every entity declaration (the external DTD the DOCTYPE
names is never read); so is a reference to an entity that is not one of the five predefined
ones. They are what entity expansion and external entities need.
"""

from __future__ import annotations

import base64
import datetime
import plistlib
from dataclasses import dataclass, field
from typing import NamedTuple, NoReturn
from xml.parsers import expat

from i18n_gates.formats import _expat

_BINARY_MAGIC = b"bplist00"
_SCALARS = frozenset({"integer", "real", "true", "false", "date", "data"})
_CONTAINERS = frozenset({"dict", "array"})
_TEXT_ELEMENTS = frozenset({"key", "string"}) | _SCALARS
_WHITESPACE = " \t\n\r"


class Position(NamedTuple):
    """A 1-based line and column, the column counting code points."""

    line: int
    column: int


class PlistError(Exception):
    """A property list that cannot be read, with where it stopped."""

    def __init__(self, message: str, line: int | None = None, column: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column


@dataclass(frozen=True, slots=True)
class PString:
    """A ``<string>``: its text, where the element starts and where its text starts.

    ``value_position`` is the position of the first character of the text as written (an
    entity reference included). For an empty ``<string></string>`` it is where the text would
    start, past the start tag; an empty-element ``<string/>`` has no such place, and gives the
    position of the element.
    """

    value: str
    position: Position | None
    value_position: Position | None


@dataclass(frozen=True, slots=True)
class POther:
    """A scalar that is not a string, and its text.

    Its kind is ``integer``, ``real``, ``true``, ``false``, ``date`` or ``data``. Catalogs hold
    none that matters, so only its kind and text are kept.
    """

    kind: str
    text: str
    position: Position | None


@dataclass(frozen=True, slots=True)
class PEntry:
    """A key of a dictionary and its value."""

    key: str
    key_position: Position | None
    value: PNode


@dataclass(frozen=True, slots=True)
class PDict:
    """A ``<dict>``: its entries in the order written, a key written twice included."""

    entries: tuple[PEntry, ...]
    position: Position | None

    def get(self, key: str) -> PNode | None:
        """The value of the first entry named ``key``."""
        for entry in self.entries:
            if entry.key == key:
                return entry.value
        return None


@dataclass(frozen=True, slots=True)
class PArray:
    """An ``<array>`` and its items."""

    items: tuple[PNode, ...]
    position: Position | None


PNode = PString | POther | PDict | PArray


def is_binary(data: bytes) -> bool:
    """Whether ``data`` is a binary property list."""
    return data.startswith(_BINARY_MAGIC)


def parse(data: bytes) -> PNode:
    """Read a property list, XML or binary, and return its root value."""
    if is_binary(data):
        return _parse_binary(data)
    return _XmlParser(data).parse(data)


def _parse_binary(data: bytes) -> PNode:
    try:
        value = plistlib.loads(data, fmt=plistlib.FMT_BINARY)
        return _from_python(value)
    except (plistlib.InvalidFileException, ValueError, TypeError, IndexError, KeyError) as error:
        raise PlistError(f"invalid binary property list: {error}") from error
    except RecursionError as error:
        raise PlistError("invalid binary property list: nested too deeply") from error


def _from_python(value: object) -> PNode:
    """A node from a value ``plistlib`` read, without positions."""
    if isinstance(value, str):
        return PString(value, None, None)
    if isinstance(value, dict):
        return PDict(tuple(PEntry(str(k), None, _from_python(v)) for k, v in value.items()), None)
    if isinstance(value, list):
        return PArray(tuple(_from_python(item) for item in value), None)
    kind, text = _scalar(value)
    return POther(kind, text, None)


def _scalar(value: object) -> tuple[str, str]:
    """The kind of a scalar ``plistlib`` read, and its text as an XML property list writes it."""
    if isinstance(value, bool):
        return ("true" if value else "false"), ""
    if isinstance(value, int):
        return "integer", str(value)
    if isinstance(value, float):
        return "real", repr(value)
    if isinstance(value, datetime.datetime):
        return "date", value.strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, bytes):
        return "data", base64.b64encode(value).decode("ascii")
    # plistlib also reads a null and UID objects, which only keyed archives hold.
    raise PlistError(f"invalid binary property list: unexpected {type(value).__name__}")


@dataclass(slots=True)
class _Open:
    """An element being read: its name, position, the text or children gathered so far."""

    name: str
    position: Position
    pieces: list[str] = field(default_factory=list)
    value_position: Position | None = None
    children: list[PNode] = field(default_factory=list)
    # In a dict: the keys read, each waiting for its value.
    keys: list[tuple[str, Position]] = field(default_factory=list)
    entries: list[PEntry] = field(default_factory=list)


class _XmlParser:
    """The expat handlers that build the tree of an XML property list."""

    def __init__(self, data: bytes) -> None:
        # Expat counts a byte order mark as a character of the first line.
        self._bom = data.startswith(_expat.BOMS)
        self._data = data
        self._stack: list[_Open] = []
        self._root: PNode | None = None
        self._expat = expat.ParserCreate()
        self._expat.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
        self._expat.StartElementHandler = self._start
        self._expat.EndElementHandler = self._end
        self._expat.CharacterDataHandler = self._characters
        self._expat.StartDoctypeDeclHandler = self._doctype
        self._expat.SkippedEntityHandler = self._skipped

    def parse(self, data: bytes) -> PNode:
        try:
            self._expat.Parse(data, True)  # noqa: FBT003 - expat takes no keyword
        except expat.ExpatError as error:
            message = f"invalid XML: {expat.ErrorString(error.code)}"
            raise PlistError(
                message, error.lineno, self._column(error.lineno, error.offset)
            ) from error
        except (LookupError, ValueError) as error:
            # pyexpat raises these, outside ExpatError, for an encoding it cannot decode.
            raise PlistError(
                f"the declared encoding is not supported ({error}); save the file as UTF-8", 1
            ) from error
        if self._root is None:
            raise AssertionError("a parsed <plist> always holds a value")
        return self._root

    def _column(self, line: int, column: int) -> int:
        """A 1-based column from an expat one, which is 0-based."""
        return column + (0 if self._bom and line == 1 else 1)

    def _here(self) -> Position:
        line = self._expat.CurrentLineNumber
        return Position(line, self._column(line, self._expat.CurrentColumnNumber))

    def _fail(self, message: str, where: Position | None = None) -> NoReturn:
        where = where or self._here()
        raise PlistError(message, where.line, where.column)

    def _doctype(self, _name: str, _system: str | None, _public: str | None, internal: int) -> None:
        if internal:
            self._fail("a DOCTYPE that declares anything is not allowed in a property list")

    def _skipped(self, name: str, _is_parameter: int) -> NoReturn:
        self._fail(f"the entity reference &{name}; is not allowed in a property list")

    def _start(self, name: str, _attributes: dict[str, str]) -> None:
        where = self._here()
        if not self._stack:
            if name != "plist":
                self._fail(f"the root element is <{name}>, not <plist>", where)
            self._stack.append(_Open(name, where))
            return
        parent = self._stack[-1]
        if parent.name in _TEXT_ELEMENTS:
            self._fail(f"<{parent.name}> cannot hold an element", where)
        if name not in _TEXT_ELEMENTS and name not in _CONTAINERS:
            self._fail(f"unknown property list element <{name}>", where)
        if parent.name == "plist" and (parent.children or name == "key"):
            self._fail("a property list holds a single value", where)
        if parent.name == "array" and name == "key":
            self._fail("an array cannot hold a <key>", where)
        if parent.name == "dict" and (name == "key") == bool(parent.keys):
            expected = "a value" if parent.keys else "a <key>"
            self._fail(f"a dictionary expects {expected} here, not <{name}>", where)
        self._stack.append(_Open(name, where))

    def _end(self, name: str) -> None:
        current = self._stack.pop()
        if name == "plist":
            if not current.children:
                self._fail("the property list holds no value", current.position)
            self._root = current.children[0]
            return
        node: PNode
        if name == "key":
            self._stack[-1].keys.append(("".join(current.pieces), current.position))
            return
        if name == "string":
            value_position = current.value_position
            if value_position is None and _expat.at_end_tag(self._expat, self._data):
                value_position = self._here()  # empty: where its text would start
            node = PString(
                "".join(current.pieces), current.position, value_position or current.position
            )
        elif name == "dict":
            if current.keys:
                key, where = current.keys[0]
                self._fail(f'the key "{key}" has no value', where)
            node = PDict(tuple(current.entries), current.position)
        elif name == "array":
            node = PArray(tuple(current.children), current.position)
        else:
            node = POther(name, "".join(current.pieces).strip(_WHITESPACE), current.position)
        parent = self._stack[-1]
        if parent.name == "dict":
            key, where = parent.keys.pop()
            parent.entries.append(PEntry(key, where, node))
        else:
            parent.children.append(node)

    def _characters(self, data: str) -> None:
        current = self._stack[-1]
        if current.name in _TEXT_ELEMENTS:
            if current.value_position is None:
                current.value_position = self._here()
            current.pieces.append(data)
        elif data.strip(_WHITESPACE):
            # Expat hands every line break as data of its own, so the text starts on this line.
            here = self._here()
            where = Position(here.line, here.column + len(data) - len(data.lstrip(_WHITESPACE)))
            self._fail(f"text is not allowed directly in <{current.name}>", where)
