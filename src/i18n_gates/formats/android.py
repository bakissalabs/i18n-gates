r"""The ``android-strings`` format: Android ``res/values*/strings.xml`` resource files.

One file holds one locale, named by its folder (``values``, ``values-fr``, ``values-b+sr+Latn``).
The reader keeps what a translator translates: ``<string>``, ``<plurals>`` (one plural family)
and ``<string-array>`` (one message per item, ``name[0]``, ``name[1]``…). Other resource types
(colors, dimensions, integer arrays…) hold no text and are ignored, and so are the entries
marked ``translatable="false"``. A value that only points at another resource
(``@string/app_name``) is an alias: present in its locale, but it holds no text to check.

``tools:ignore="MissingTranslation"`` on an entry, or on ``<resources>``, makes its keys
optional in the other locales, as Android lint does. Of several variants of one entry for
different ``product`` values, the ``default`` one is read, else the first.

Values are decoded as aapt2 compiles them, so that the checks see the text the app shows:

- the text of child markup (``<b>``, ``<xliff:g>``…) and of CDATA sections is part of the
  value, in order;
- outside double quotes, every run of whitespace is one space, and the value is trimmed;
- inside double quotes, whitespace is kept; the quotes themselves are not part of the value;
- ``\n`` and ``\t`` are a newline and a tab, ``\uXXXX`` the code point it names, and a
  backslash before any other character keeps that character (``\'``, ``\"``, ``\@``…).

Where aapt2 refuses a value, the reader keeps the text rather than guess: an unescaped
apostrophe is an apostrophe, and a ``\u`` without four hexadecimal digits keeps the ``u``.

The XML is parsed by expat directly, and a DOCTYPE is refused: Android resources never have
one, and it is what entity expansion and external entities need.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import NoReturn, cast
from xml.parsers import expat

from i18n_gates.formats import ParseError, SourceFile, _expat
from i18n_gates.model import (
    LOCATED,
    PLURAL_CATEGORIES,
    Catalog,
    Finding,
    Location,
    Message,
    PluralFamily,
    make_location,
    make_message,
)

_TOOLS_IGNORE = "http://schemas.android.com/tools ignore"
_IGNORED_BY = frozenset({"missingtranslation", "all"})
_ENTRY_KINDS = frozenset({"string", "plurals", "string-array"})
_DEFAULT_PRODUCT = "default"
_CATEGORIES = frozenset(PLURAL_CATEGORIES)

# The whitespace aapt2 collapses: ASCII only, so a no-break space is text.
_SPACES = " \t\n\v\f\r"
_ESCAPES = {"n": "\n", "t": "\t"}
_HEX4 = re.compile(r"[0-9A-Fa-f]{4}")
# A value without any of these, two spaces in a row, or a space at either end decodes to itself,
# which spares most values the slow path. Separate searches: a single pattern with these
# alternatives tries each of them at every character.
_NEEDS_DECODING = re.compile(r'[\\"\t\n\v\f\r]')
# What aapt2 compiles to a reference rather than a string: @null, @empty,
# @[+|*][package:]type/name and ?[package:][type/]name.
_REFERENCE = re.compile(
    r"@(?:null|empty)"
    r"|@[+*]?(?:[\w.]+:)?[\w-]+/[\w.$-]+"
    r"|\?(?:[\w.]+:)?(?:[\w-]+/)?[\w.$-]+"
)


def read(source: SourceFile) -> list[Catalog]:
    """Read an Android string resource file."""
    if source.locale is None:
        raise AssertionError("an android resource file names its locale in its folder")
    parser = _Parser(source)
    parser.parse(source.data)
    catalog = Catalog(source.path, source.locale)
    for entry in _select(parser.entries, catalog):
        _add(catalog, entry, optional=parser.optional or _ignores_missing(entry.attributes))
    return [catalog]


@dataclass(slots=True)
class _Text:
    """The text of a ``<string>`` or of an ``<item>``, as written.

    ``value_location`` is the first character of the value: past the whitespace aapt2 trims
    and past an opening double quote. ``start`` is where the text starts, for a value that is
    only whitespace, or else where it would start: past the start tag of an empty element.
    """

    attributes: dict[str, str]
    location: Location
    value_location: Location | None = None
    start: Location | None = None
    pieces: list[str] = field(default_factory=list)

    def message(self, key: str, *, formatted: bool) -> Message | None:
        """The message this text holds, or ``None`` when it is a reference to a resource."""
        raw = "".join(self.pieces)
        stripped = raw.strip(_SPACES)
        if stripped.startswith(("@", "?")) and _REFERENCE.fullmatch(stripped):
            return None
        where = self.value_location or self.start or self.location
        return make_message((key, _decode(raw), self.location, where, LOCATED, formatted, None))


@dataclass(slots=True)
class _Entry:
    """A ``<string>``, ``<plurals>`` or ``<string-array>`` element and its texts."""

    kind: str
    attributes: dict[str, str]
    location: Location
    texts: list[_Text] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.attributes.get("name", "")

    @property
    def product(self) -> str:
        return self.attributes.get("product") or _DEFAULT_PRODUCT


class _Parser:
    """The expat handlers that gather the entries of a file."""

    def __init__(self, source: SourceFile) -> None:
        self.path = source.path
        self._data = source.data
        # Expat counts a byte order mark as a character of the first line.
        self.bom = source.data.startswith(_expat.BOMS)
        self.entries: list[_Entry] = []
        self.optional = False  # MissingTranslation ignored on <resources>: every key
        self._depth = 0
        self._entry: _Entry | None = None
        self._text: _Text | None = None
        # Where the prolog read so far ends, in expat coordinates: a DOCTYPE starts there.
        self._prolog_end = (1, 1 if self.bom else 0)
        self._expat = expat.ParserCreate(namespace_separator=" ")
        self._expat.StartElementHandler = self._start
        self._expat.EndElementHandler = self._end
        # Set only while a text is open: the whitespace between elements then costs no call.
        self._expat.CharacterDataHandler = None
        self._expat.StartDoctypeDeclHandler = self._doctype
        self._expat.DefaultHandlerExpand = self._prolog

    def parse(self, data: bytes) -> None:
        try:
            self._expat.Parse(data, True)  # noqa: FBT003 - expat takes no keyword
        except expat.ExpatError as error:
            message = f"invalid XML: {expat.ErrorString(error.code)}"
            raise ParseError(
                message, error.lineno, self._column(error.lineno, error.offset)
            ) from error
        except (LookupError, ValueError) as error:
            # pyexpat raises these, outside ExpatError, for an encoding it has no codec for
            # (LookupError) or cannot decode byte by byte, as Shift_JIS (ValueError). Only the
            # XML declaration names an encoding, and it is on line 1.
            raise ParseError(
                f"the declared encoding is not supported ({error}); save the file as UTF-8", 1
            ) from error

    def _column(self, line: int, column: int) -> int:
        """A 1-based column from an expat one, which is 0-based."""
        return column + (0 if self.bom and line == 1 else 1)

    def _here(self) -> Location:
        line = self._expat.CurrentLineNumber
        column = self._expat.CurrentColumnNumber
        return make_location((self.path, line, column if line == 1 and self.bom else column + 1))

    def _prolog(self, data: str) -> None:
        self._prolog_end = _end_of(
            self._expat.CurrentLineNumber, self._expat.CurrentColumnNumber, data
        )

    def _doctype(self, *_: object) -> NoReturn:
        # Expat calls this past the name of the DOCTYPE; it starts where the prolog ended.
        line, column = self._prolog_end
        raise ParseError(
            "a DOCTYPE is not allowed in Android resources", line, self._column(line, column)
        )

    def _start(self, name: str, attributes: dict[str, str]) -> None:
        where = self._here()
        depth = self._depth
        self._depth += 1
        if depth == 0:
            self._expat.DefaultHandlerExpand = None
            if name != "resources":
                raise ParseError(
                    f"the root element is <{_display(name)}>, not <resources>",
                    where.line,
                    where.column,
                )
            self.optional = _ignores_missing(attributes)
        elif depth == 1:
            if name in _ENTRY_KINDS:
                entry = self._entry = _Entry(name, attributes, where)
                self.entries.append(entry)
                if name == "string":
                    self._open_text(entry, attributes, where)
        elif depth == 2 and name == "item":
            current = self._entry
            if current is not None and current.kind != "string":
                self._open_text(current, attributes, where)

    def _open_text(self, entry: _Entry, attributes: dict[str, str], where: Location) -> None:
        self._text = _Text(attributes, where)
        entry.texts.append(self._text)
        self._expat.CharacterDataHandler = self._characters

    def _end(self, _name: str) -> None:
        self._depth -= 1
        if self._depth == 1:
            self._close_text()
            self._entry = None
        elif self._depth == 2 and self._entry is not None and self._entry.kind != "string":
            # An item closes; in a <string>, markup closes and its text goes on.
            self._close_text()

    def _close_text(self) -> None:
        """End the text being read; an empty one is where its text would start, if written."""
        text, self._text = self._text, None
        self._expat.CharacterDataHandler = None
        if text is not None and text.start is None and _expat.at_end_tag(self._expat, self._data):
            text.start = self._here()

    def _characters(self, data: str) -> None:
        text = cast("_Text", self._text)  # the handler is set while a text is open
        if text.value_location is None:
            line = self._expat.CurrentLineNumber
            column = self._column(line, self._expat.CurrentColumnNumber)
            start = make_location((self.path, line, column))
            if text.start is None:
                text.start = start
            # Expat hands every line break as data of its own: what is skipped is on this line.
            skipped = len(data) - len(data.lstrip(_SPACES))
            if skipped < len(data):
                skipped += data[skipped] == '"'
                text.value_location = (
                    make_location((self.path, line, column + skipped)) if skipped else start
                )
        text.pieces.append(data)


def _end_of(line: int, column: int, text: str) -> tuple[int, int]:
    """Where ``text``, written from ``line`` and ``column``, ends."""
    breaks = text.count("\n") + text.count("\r") - text.count("\r\n")
    if not breaks:
        return line, column + len(text)
    return line + breaks, len(text) - 1 - max(text.rfind("\n"), text.rfind("\r"))


def _display(name: str) -> str:
    """An expat name, ``uri local`` when namespaced, as ``{uri}local``."""
    uri, _, local = name.rpartition(" ")
    return f"{{{uri}}}{local}" if uri else local


def _ignores_missing(attributes: dict[str, str]) -> bool:
    """Whether ``tools:ignore`` silences lint's MissingTranslation check."""
    if _TOOLS_IGNORE not in attributes:
        return False
    ids = {part.strip().lower() for part in attributes.get(_TOOLS_IGNORE, "").split(",")}
    return not ids.isdisjoint(_IGNORED_BY)


def _is_false(attributes: dict[str, str], name: str) -> bool:
    return attributes.get(name, "").lower() == "false"


def _select(entries: list[_Entry], catalog: Catalog) -> list[_Entry]:
    """The entries to read: named, translatable, one variant per name."""
    seen: dict[tuple[str, str, str], int | None] = {}
    chosen: dict[tuple[str, str], _Entry] = {}
    for entry in entries:
        name = entry.name
        if not name:
            catalog.findings.append(
                Finding(
                    "G001", f"a <{entry.kind}> has no name", entry.location, locale=catalog.locale
                )
            )
            continue
        if _is_false(entry.attributes, "translatable"):
            continue
        variant = (entry.kind, name, entry.product)
        if variant in seen:
            _duplicate(catalog, name, entry.location, seen[variant])
            continue
        seen[variant] = entry.location.line
        # A <string> and a <plurals> of one name are two resources, as in R.string and
        # R.plurals; only variants of one kind compete.
        if (entry.kind, name) not in chosen or entry.product == _DEFAULT_PRODUCT:
            chosen[entry.kind, name] = entry
    return list(chosen.values())


def _add(catalog: Catalog, entry: _Entry, *, optional: bool) -> None:
    formatted = not _is_false(entry.attributes, "formatted")
    if entry.kind == "plurals":
        _add_family(catalog, entry, formatted=formatted, optional=optional)
        return
    for index, text in enumerate(entry.texts):
        key = entry.name if entry.kind == "string" else f"{entry.name}[{index}]"
        message = text.message(key, formatted=formatted)
        if message is None:
            catalog.aliases.add(key)
            continue
        catalog.messages[key] = message
        if optional:
            catalog.optional.add(key)


def _add_family(catalog: Catalog, entry: _Entry, *, formatted: bool, optional: bool) -> None:
    name = entry.name
    forms: dict[str, Message] = {}
    lines: dict[str, int | None] = {}
    for text in entry.texts:
        quantity = text.attributes.get("quantity", "")
        if quantity not in _CATEGORIES:
            problem = f'quantity "{quantity}"' if quantity else "no quantity"
            catalog.findings.append(
                Finding(
                    "G001",
                    f'"{name}" has an <item> with {problem}; '
                    f"a quantity is {', '.join(PLURAL_CATEGORIES)}",
                    text.location,
                    locale=catalog.locale,
                    key=name,
                )
            )
            continue
        if quantity in lines:
            _duplicate(catalog, f"{name}.{quantity}", text.location, lines[quantity], key=name)
            continue
        lines[quantity] = text.location.line
        message = text.message(f"{name}.{quantity}", formatted=formatted)
        if message is not None:
            forms[quantity] = message
    if not forms:
        if lines:  # every form points at another resource
            catalog.aliases.add(name)
        return
    ordered = {category: forms[category] for category in PLURAL_CATEGORIES if category in forms}
    catalog.families[name] = PluralFamily(name, ordered, entry.location)
    if optional:
        catalog.optional.add(name)


def _duplicate(
    catalog: Catalog, what: str, where: Location, first_line: int | None, key: str | None = None
) -> None:
    catalog.findings.append(
        Finding(
            "I004",
            f'"{what}" is defined twice; the first definition is on line {first_line}',
            where,
            locale=catalog.locale,
            key=key or what,
        )
    )


def _decode(raw: str) -> str:
    """The string aapt2 compiles from the text of a value."""
    if not (_NEEDS_DECODING.search(raw) or "  " in raw or raw.startswith(" ") or raw.endswith(" ")):
        return raw
    out: list[str] = []
    quoted = False
    # Unquoted whitespace is written only once a character follows it, which trims the end;
    # none is written before the first character, which trims the start.
    space = False
    surrogates = False
    index, end = 0, len(raw)
    while index < end:
        char = raw[index]
        index += 1
        if char == '"':
            quoted = not quoted
            continue
        if not quoted and char in _SPACES:
            space = bool(out)
            continue
        if char == "\\":
            if index == end:
                break
            char = raw[index]
            index += 1
            if char == "u" and _HEX4.fullmatch(raw, index, index + 4):
                code = int(raw[index : index + 4], 16)
                index += 4
                surrogates = surrogates or 0xD800 <= code <= 0xDFFF
                char = chr(code)
            else:
                char = _ESCAPES.get(char, char)
        if space:
            out.append(" ")
            space = False
        out.append(char)
    text = "".join(out)
    if surrogates:
        # Java spells a character beyond U+FFFF as two escaped halves (\uD83D\uDE00): pair
        # them, and replace a lone half, which no text can hold.
        text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return text
