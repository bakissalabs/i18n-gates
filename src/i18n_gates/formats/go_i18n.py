"""The ``go-i18n-toml`` format: TOML message files of Go's ``nicksnyder/go-i18n`` v2.

One file holds one locale, named by its path. ``goi18n merge`` writes two per locale:
``active.fr.toml``, the messages the application loads, and ``translate.fr.toml``, those left
to translate, which hold the source text until translated; a surface checks the active files.
Messages are read the way go-i18n's ``ParseMessageFileBytes`` reads them:

- a table whose keys are all message fields is one message; the fields are ``id``,
  ``description``, ``hash``, ``leftdelim``, ``rightdelim``, the plural forms ``zero``, ``one``,
  ``two``, ``few``, ``many`` and ``other``, and ``translation`` (go-i18n v1), matched without
  regard to case (``translation`` only in lowercase);
- ``key = "text"`` is a message whose ``other`` form is the text;
- any other table nests: the ids of its messages are prefixed with its key and a dot, so
  ``[cart]`` then ``title = "Cart"`` is the message ``cart.title``, as is ``"cart.title" =
  "Cart"``;
- an ``id`` field names the message instead of its key, still under the keys of the tables
  that nest it.

A message with a ``zero``, ``one``, ``two``, ``few`` or ``many`` form is a plural family of the
forms it writes; one with ``other`` alone is a plain message. ``description`` and ``hash`` are
not text. A message with no form at all is left out: go-i18n drops it too.

A table that mixes message fields with other keys (``[cart]`` with both ``other`` and
``title``) is a file go-i18n refuses whole, and so does this reader. A value that is not a
string where a message or a field is expected is reported, and only that value is left out.

A message with its own ``leftdelim`` or ``rightdelim`` delimits its template actions with
something else than ``{{ }}``, which the go-template syntax does not read: its placeholders
are not checked (``formatted`` is false) rather than misread.

Positions come from a scanner of the TOML text, since ``tomllib`` gives none: a message is at
its table header or its key, a value at the first character of its text. Where the scanner
cannot follow (a construct it does not know), a position falls back to the nearest enclosing
table, else to the whole file.
"""

from __future__ import annotations

import contextlib
import datetime
import re
import tomllib
from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Any

from i18n_gates import files
from i18n_gates.formats import ParseError, SourceFile
from i18n_gates.model import PLURAL_CATEGORIES, Catalog, Finding, Location, Message, PluralFamily

KeyPath = tuple[str, ...]

_FORMS = frozenset(PLURAL_CATEGORIES)
_TRANSLATION = "translation"
_RESERVED = _FORMS | {"id", "description", "hash", "leftdelim", "rightdelim", _TRANSLATION}
_DELIMITERS = {"leftdelim": "{{", "rightdelim": "}}"}

# Python 3.11 to 3.13 only give the position of a TOML error in its message.
_ERROR_AT = re.compile(r" \(at (?:line (\d+), column (\d+)|end of document)\)\Z")


def read(source: SourceFile) -> list[Catalog]:
    """Read a go-i18n TOML message file."""
    if source.locale is None:
        raise AssertionError("a go-i18n message file names its locale in its path")
    try:
        text = files.decode_utf8(source.data)
    except files.FileReadError as error:
        raise ParseError(error.message, error.line, error.column) from error
    # tomllib does the same, and a valid file has no other carriage return: columns hold.
    text = text.replace("\r\n", "\n")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise _parse_error(error, text) from error
    reader = _Reader(Catalog(source.path, source.locale), _scan(source.path, text))
    reader.read(data)
    return [reader.finish()]


def _parse_error(error: tomllib.TOMLDecodeError, text: str) -> ParseError:
    """A ParseError at the position tomllib reports, on every supported Python."""
    message = str(error)
    line: int | None = getattr(error, "lineno", None)
    column: int | None = getattr(error, "colno", None)
    match = _ERROR_AT.search(message)
    if match is not None:
        message = message[: match.start()]
        if line is None:
            if match[1] is not None:
                line, column = int(match[1]), int(match[2])
            else:  # the end of the document
                line = text.count("\n") + 1
                column = len(text) - text.rfind("\n")
    return ParseError(f"invalid TOML: {message[:1].lower()}{message[1:]}", line, column)


# Checked in order: a bool is an int, and a datetime a date.
_KINDS: tuple[tuple[type, str], ...] = (
    (bool, "a boolean"),
    (int, "an integer"),
    (float, "a float"),
    (datetime.datetime, "a date-time"),
    (datetime.date, "a date"),
    (datetime.time, "a time"),
    (list, "an array"),
)


def _kind(value: object) -> str:
    """How a TOML value that is no string is named in a finding."""
    return next((name for type_, name in _KINDS if isinstance(value, type_)), "a table")


def _is_field(name: str, value: object) -> bool:
    """Whether a key of a table is a message field rather than a nested message.

    go-i18n counts a reserved name as a field only when it holds a string (``translation``,
    whatever it holds). A reserved name holding a number is a field written wrong here, so
    that it is reported as such; a table under a reserved name still nests.
    """
    if name == _TRANSLATION:
        return True
    return name.lower() in _RESERVED and not isinstance(value, dict)


@dataclass(slots=True)
class _Fields:
    """The fields of one message, as they are read."""

    key: str
    forms: dict[str, Message] = field(default_factory=dict)
    message_id: str = ""
    custom_delimiters: bool = False


class _Reader:
    """Turns the tables tomllib read into the messages go-i18n reads from them."""

    def __init__(self, catalog: Catalog, positions: _Positions) -> None:
        self.catalog = catalog
        self.positions = positions
        self.entries: list[Message | PluralFamily] = []

    def read(self, root: dict[str, Any]) -> None:
        fields = [name for name, value in root.items() if _is_field(name, value)]
        if fields and len(fields) == len(root):
            self._root_message(root)
        else:
            self._nest(root, (), "")

    def _root_message(self, root: dict[str, Any]) -> None:
        """A file whose top level is a single message: go-i18n names it by its ``id`` only."""
        fields = self._fields(root, (), "")
        if fields.message_id:
            self._message(fields, (), fields.message_id)
            return
        names = ", ".join(root)
        self._finding(
            "G001",
            f"the file holds the fields of a single message ({names}) and no id; "
            "go-i18n reads it as one message without a name",
            Location(self.catalog.path),
            None,
        )

    def _nest(self, table: dict[str, Any], path: KeyPath, prefix: str) -> None:
        fields = [name for name, value in table.items() if _is_field(name, value)]
        if fields:
            others = [name for name in table if name not in fields]
            place = f'"{prefix}"' if prefix else "the top level"
            at = self.positions.key(path or (fields[0],))
            raise ParseError(
                f"{place} mixes message fields ({', '.join(fields)}) with other keys "
                f"({', '.join(others)}); go-i18n refuses the file",
                at.line,
                at.column,
            )
        for name, value in table.items():
            child = (*path, name)
            key = f"{prefix}.{name}" if prefix else name
            if isinstance(value, str):
                where = self.positions.key(child)
                self.entries.append(Message(key, value, where, self.positions.value(child)))
            elif not isinstance(value, dict):
                self._finding(
                    "G001",
                    f'"{key}" is {_kind(value)}; a message is a string or a table',
                    self.positions.value(child),
                    key,
                )
            elif value and all(_is_field(name, item) for name, item in value.items()):
                fields_ = self._fields(value, child, key)
                message_id = fields_.message_id or name
                self._message(fields_, child, f"{prefix}.{message_id}" if prefix else message_id)
            else:
                self._nest(value, child, key)

    def _fields(self, table: dict[str, Any], path: KeyPath, key: str) -> _Fields:
        """Read the fields of a message table, reporting those that hold no string."""
        fields = _Fields(key)
        delimiters: dict[str, str] = {}
        for name, value in table.items():
            child = (*path, name)
            if name == _TRANSLATION:
                self._translation(fields, value, child)
                continue
            if not isinstance(value, str):
                self._wrong_field(fields, name, value, child)
                continue
            lowered = name.lower()
            if lowered in _FORMS:
                self._form(fields, lowered, value, child)
            elif lowered == "id":
                fields.message_id = value
            elif lowered in _DELIMITERS:
                delimiters[lowered] = value
        fields.custom_delimiters = any(
            (delimiters.get(name) or default) != default for name, default in _DELIMITERS.items()
        )
        return fields

    def _translation(self, fields: _Fields, value: object, path: KeyPath) -> None:
        """go-i18n v1's ``translation``: the ``other`` text, or a table of forms."""
        if isinstance(value, str):
            self._form(fields, "other", value, path)
            return
        if not isinstance(value, dict):
            self._wrong_field(fields, _TRANSLATION, value, path)
            return
        for name, item in value.items():
            child = (*path, name)
            if not isinstance(item, str):
                self._wrong_field(fields, f"{_TRANSLATION}.{name}", item, child)
            elif name.lower() in _FORMS:
                self._form(fields, name.lower(), item, child)

    def _wrong_field(self, fields: _Fields, name: str, value: object, path: KeyPath) -> None:
        self._finding(
            "G001",
            f'"{fields.key}": {name} is {_kind(value)}; a message field is a string',
            self.positions.value(path),
            fields.key,
        )

    def _form(self, fields: _Fields, category: str, value: str, path: KeyPath) -> None:
        where = self.positions.key(path)
        first = fields.forms.get(category)
        if first is not None:
            # "other" and "Other" are two TOML keys but one go-i18n field: either one wins.
            self._finding(
                "I004",
                f'"{fields.key}" has its {category} form twice; the first one is '
                f"{_on_line(first.location)}",
                where,
                fields.key,
            )
            return
        fields.forms[category] = Message(
            f"{fields.key}.{category}", value, where, self.positions.value(path)
        )

    def _message(self, fields: _Fields, path: KeyPath, key: str) -> None:
        forms = fields.forms
        if not forms:
            return
        where = (
            self.positions.key(path)
            if path
            else min((form.location for form in forms.values()), key=Location.sort_key)
        )
        formatted = not fields.custom_delimiters
        if forms.keys() == {"other"}:
            other = forms["other"]
            self.entries.append(
                Message(key, other.value, where, other.value_location, formatted=formatted)
            )
            return
        ordered = {
            category: forms[category]._replace(key=f"{key}.{category}", formatted=formatted)
            for category in PLURAL_CATEGORIES
            if category in forms
        }
        self.entries.append(PluralFamily(key, ordered, where))

    def _finding(self, rule: str, message: str, where: Location, key: str | None) -> None:
        self.catalog.findings.append(
            Finding(rule, message, where, locale=self.catalog.locale, key=key)
        )

    def finish(self) -> Catalog:
        """Add the messages read to the catalog in file order, reporting an id read twice."""
        catalog = self.catalog
        firsts: dict[str, Location] = {}
        for entry in sorted(self.entries, key=lambda entry: entry.location.sort_key()):
            first = firsts.get(entry.key)
            if first is not None:
                # "a.b" written flat and as [a] b = …, or two messages with one id: go-i18n
                # keeps one of them, the other is lost.
                self._finding(
                    "I004",
                    f'"{entry.key}" is defined twice; the first definition is {_on_line(first)}',
                    entry.location,
                    entry.key,
                )
                continue
            firsts[entry.key] = entry.location
            if isinstance(entry, PluralFamily):
                catalog.families[entry.key] = entry
            else:
                catalog.messages[entry.key] = entry
        return catalog


def _on_line(location: Location) -> str:
    return "earlier in the file" if location.line is None else f"on line {location.line}"


# --- Positions ------------------------------------------------------------------------------


@dataclass(slots=True)
class _Positions:
    """Where the keys and the string values of a file are, by their path of TOML keys."""

    path: str
    line_starts: list[int]
    keys: dict[KeyPath, int] = field(default_factory=dict)
    values: dict[KeyPath, int] = field(default_factory=dict)

    def _location(self, offset: int) -> Location:
        line = bisect_right(self.line_starts, offset)
        return Location(self.path, line, offset - self.line_starts[line - 1] + 1)

    def key(self, path: KeyPath) -> Location:
        """Where a key is written, else its nearest enclosing table, else the whole file."""
        while path:
            offset = self.keys.get(path)
            if offset is not None:
                return self._location(offset)
            path = path[:-1]
        return Location(self.path)

    def value(self, path: KeyPath) -> Location:
        """Where the text of a string value starts, else where its key is."""
        offset = self.values.get(path)
        return self._location(offset) if offset is not None else self.key(path)


class _LostError(Exception):
    """The scanner met something it does not follow: it stops, keeping what it found."""


_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
# A number, a boolean or a date; a date-time may separate its date and time with a space.
_SCALAR = re.compile(r"\d{4}-\d{2}-\d{2}[ Tt]\d[^\s,\]}#]*|[^\s,\]}#]+")
_BLANKS = " \t"


def _scan(path: str, text: str) -> _Positions:
    """The positions of the keys and string values of a valid TOML text."""
    line_starts = [0, *(index + 1 for index, char in enumerate(text) if char == "\n")]
    scanner = _Scanner(text, _Positions(path, line_starts))
    with contextlib.suppress(_LostError):
        scanner.scan()
    return scanner.positions


class _Scanner:
    """A reader of TOML statements that only keeps where things are.

    The text is valid TOML, which tomllib checked first; the scanner raises :class:`_LostError`
    rather than guess on anything it does not expect. Keys under an array of tables
    (``[[name]]``) are not recorded: they repeat for each element.
    """

    def __init__(self, text: str, positions: _Positions) -> None:
        self.text = text
        self.positions = positions
        self.pos = 0
        self.implicit: set[KeyPath] = set()
        self.arrays: set[KeyPath] = set()

    def peek(self, length: int = 1) -> str:
        return self.text[self.pos : self.pos + length]

    def expect(self, token: str) -> None:
        if not self.text.startswith(token, self.pos):
            raise _LostError
        self.pos += len(token)

    def skip(self, *, newlines: bool) -> None:
        """Skip blanks and, with ``newlines``, line breaks and comments."""
        text = self.text
        while self.pos < len(text):
            char = text[self.pos]
            if char in _BLANKS or (newlines and char == "\n"):
                self.pos += 1
            elif newlines and char == "#":
                end = text.find("\n", self.pos)
                self.pos = len(text) if end < 0 else end
            else:
                return

    def scan(self) -> None:
        table: KeyPath | None = ()
        while True:
            self.skip(newlines=True)
            if self.pos >= len(self.text):
                return
            if self.peek() == "[":
                table = self.header()
            else:
                self.key_value(table)
            self.end_of_line()

    def end_of_line(self) -> None:
        self.skip(newlines=False)
        if self.peek() == "#":
            end = self.text.find("\n", self.pos)
            self.pos = len(self.text) if end < 0 else end
        if self.pos < len(self.text):
            self.expect("\n")

    def record(self, path: KeyPath | None, offset: int, *, explicit: bool) -> None:
        if path is None or any(path[:size] in self.arrays for size in range(1, len(path))):
            return
        keys = self.positions.keys
        if path not in keys or (explicit and path in self.implicit):
            keys[path] = offset
            if explicit:
                self.implicit.discard(path)
            else:
                self.implicit.add(path)

    def record_key(
        self, base: KeyPath | None, segments: list[tuple[str, int]], start: int
    ) -> KeyPath:
        """Record a dotted key under ``base``: its tables implicitly, itself explicitly."""
        names = tuple(name for name, _ in segments)
        if base is not None:
            for size, (_, offset) in enumerate(segments[:-1], start=1):
                self.record((*base, *names[:size]), offset, explicit=False)
            self.record((*base, *names), start, explicit=True)
        return names

    def header(self) -> KeyPath | None:
        """Read ``[table]`` or ``[[array]]``; return the table its keys belong to."""
        array = self.peek(2) == "[["
        self.pos += 2 if array else 1
        self.skip(newlines=False)
        start = self.pos
        segments = self.key()
        names = self.record_key((), segments, start)
        self.expect("]]" if array else "]")
        if array:
            self.arrays.add(names)
            return None
        if any(names[:size] in self.arrays for size in range(1, len(names) + 1)):
            return None
        return names

    def key_value(self, table: KeyPath | None) -> None:
        start = self.pos
        segments = self.key()
        names = self.record_key(table, segments, start)
        self.skip(newlines=False)
        self.expect("=")
        self.skip(newlines=False)
        self.value(None if table is None else (*table, *names))

    def key(self) -> list[tuple[str, int]]:
        """Read a dotted key: each of its names and where it starts."""
        segments: list[tuple[str, int]] = []
        while True:
            self.skip(newlines=False)
            start = self.pos
            char = self.peek()
            if char == '"':
                end = self.basic_string_end()
                segments.append((_decode_quoted_key(self.text[start:end]), start))
            elif char == "'":
                end = self.literal_string_end()
                segments.append((self.text[start + 1 : end - 1], start))
            else:
                match = _BARE_KEY.match(self.text, start)
                if match is None:
                    raise _LostError
                end = match.end()
                segments.append((match.group(), start))
            self.pos = end
            self.skip(newlines=False)
            if self.peek() != ".":
                return segments
            self.pos += 1

    def basic_string_end(self) -> int:
        """The index past a one-line basic string that starts at the current position."""
        text = self.text
        position = self.pos + 1
        while position < len(text) and text[position] != "\n":
            if text[position] == "\\":
                position += 2
            elif text[position] == '"':
                return position + 1
            else:
                position += 1
        raise _LostError

    def literal_string_end(self) -> int:
        end = self.text.find("'", self.pos + 1)
        newline = self.text.find("\n", self.pos + 1)
        if end < 0 or 0 <= newline < end:
            raise _LostError
        return end + 1

    def multiline_end(self, quote: str) -> int:
        """The index past a multi-line string whose opening delimiter is at the position."""
        text = self.text
        delimiter = quote * 3
        position = self.pos + 3
        while position < len(text):
            if quote == '"' and text[position] == "\\":
                position += 2
            elif text.startswith(delimiter, position):
                # Up to two quotes before the closing delimiter belong to the text.
                extra = 0
                while extra < 2 and text.startswith(quote, position + 3 + extra):
                    extra += 1
                return position + 3 + extra
            else:
                position += 1
        raise _LostError

    def value(self, path: KeyPath | None) -> None:
        """Skip a value, recording where the text of a string starts."""
        start = self.pos
        char = self.peek()
        if self.peek(3) in {'"""', "'''"}:
            content = start + 3
            if self.text.startswith("\n", content):
                content += 1  # TOML trims a line break right after the delimiter
            self.pos = self.multiline_end(char)
        elif char == '"':
            content, self.pos = start + 1, self.basic_string_end()
        elif char == "'":
            content, self.pos = start + 1, self.literal_string_end()
        else:
            # Not a string: its first character, for a finding about its type.
            if path is not None:
                self.positions.values.setdefault(path, start)
            if char == "{":
                self.inline_table(path)
            elif char == "[":
                self.array()
            else:
                match = _SCALAR.match(self.text, start)
                if match is None:
                    raise _LostError
                self.pos = match.end()
            return
        if path is not None:
            self.positions.values.setdefault(path, content)

    def inline_table(self, path: KeyPath | None) -> None:
        self.pos += 1
        self.skip(newlines=True)
        if self.peek() == "}":
            self.pos += 1
            return
        while True:
            self.skip(newlines=True)
            self.key_value(path)
            self.skip(newlines=True)
            if self.peek() == ",":
                self.pos += 1
                self.skip(newlines=True)
                if self.peek() == "}":  # a trailing comma, which TOML 1.1 allows
                    self.pos += 1
                    return
                continue
            self.expect("}")
            return

    def array(self) -> None:
        self.pos += 1
        while True:
            self.skip(newlines=True)
            if self.peek() == "]":
                self.pos += 1
                return
            self.value(None)
            self.skip(newlines=True)
            if self.peek() == ",":
                self.pos += 1
            else:
                self.expect("]")
                return


def _decode_quoted_key(written: str) -> str:
    """The name a quoted key stands for, its escapes decoded as tomllib decodes them."""
    if "\\" not in written:
        return written[1:-1]
    try:
        decoded: str = tomllib.loads(f"k = {written}")["k"]
    except tomllib.TOMLDecodeError as error:
        raise _LostError from error
    return decoded
