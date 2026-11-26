r"""The ``po`` format: GNU gettext catalogs (Django, Lingui, GNU projects), one locale per file.

The file is read as ``msgfmt`` reads it (GNU gettext manual, "The Format of PO Files"):

- comments start with ``#``: ``#,`` lines hold the flags, ``#~`` lines an obsolete entry,
  which is ignored with the comments above it; other comments are ignored;
- an entry is an optional ``msgctxt``, a ``msgid``, then either a ``msgstr`` or, after a
  ``msgid_plural``, ``msgstr[0]``, ``msgstr[1]``… in that order; each keyword takes one or
  more quoted strings, which are concatenated;
- strings take the C escapes ``\n \t \r \" \\ \a \b \f \v``, octal ``\ooo`` and hexadecimal
  ``\xhh`` escapes; a line ends at LF, CRLF or a lone CR, and a UTF-8 byte order mark is
  skipped.

The header (the entry whose ``msgid`` is empty, without context) is not a message. Its
``Content-Type`` names the charset the file is decoded with (UTF-8 when it names none, or the
``CHARSET`` of a template), and its ``Plural-Forms`` the plural rule, gettext's
``nplurals=2; plural=(n != 1);`` when it has none or leaves it empty. The header is read
even when fuzzy.

A message is keyed by its ``msgid``, or ``msgctxt|msgid`` with a context; a key written twice
is reported (I004) and its first entry kept. An entry that
gettext would not show is absent: a ``#, fuzzy`` one, or one whose every ``msgstr`` is empty,
for which gettext shows the ``msgid``. That ``msgid`` is the source text, so in the catalog
of the source locale such an entry reads as its ``msgid`` (and ``msgid_plural`` for the plural
forms the rule does not select for 1). A plural entry with some forms empty keeps them empty.

The forms of a plural entry are named after the CLDR categories the ``Plural-Forms`` rule
selects (see :mod:`i18n_gates.formats._plural_forms`); a form message is keyed
``msgid[i]``. The format flags give each value its placeholder syntax: ``c-format``,
``python-format`` and ``python-brace-format``.

``Message.location`` is the ``msgid`` keyword, even when a ``msgctxt`` precedes it, and
``value_location`` the first character of the first non-empty string of the value.
"""

from __future__ import annotations

import codecs
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import NamedTuple

from i18n_gates import files, plurals
from i18n_gates.formats import ParseError, SourceFile
from i18n_gates.formats import _plural_forms as plural_forms
from i18n_gates.model import Catalog, Finding, Location, Message, PluralFamily

_LINE_BREAK = re.compile(r"\r\n|\r|\n")
_SPACES = " \t\f\v"
_KEYWORD = re.compile(r"[A-Za-z_]+")
_INDEX = re.compile(r"[ \t]*\[[ \t]*([0-9]+)[ \t]*\]")
_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_ESCAPE = re.compile(r"\\(?:([0-7]{1,3})|x([0-9A-Fa-f]+)|(.))")
_SIMPLE_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    '"': '"',
    "\\": "\\",
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "v": "\v",
}
_KEYWORDS = frozenset({"msgctxt", "msgid", "msgid_plural", "msgstr"})
_CHARSET = re.compile(r"charset\s*=\s*([^\s;]+)", re.IGNORECASE)
# The charset of a template (`.pot`) not yet filled in: gettext reads it as ASCII, and the
# reader as UTF-8, which reads ASCII the same.
_UNSET_CHARSET = "charset"
# The plural rule of a template not yet filled in, as xgettext writes it: no rule at all.
_UNSET_PLURAL_FORMS = re.compile(r"nplurals\s*=\s*INTEGER\s*;\s*plural\s*=\s*EXPRESSION\s*;?")
_ASCII_PROBE = bytes(range(0x20, 0x7F)) + b"\t\n\r"
_SYNTAX_OF_FLAG = {
    "c-format": "c-printf",
    "python-format": "python-percent",
    "python-brace-format": "python-brace",
}
_FUZZY = "fuzzy"


# ------------------------------------------------------------------------------- the lexer


class _Token(NamedTuple):
    """A comment, a keyword, a string, or the end of the file, and where it starts.

    ``kind`` is ``"#"`` for a comment (``text`` is the comment after ``#``), ``"keyword"``
    (``text`` is the keyword, ``form`` the ``n`` of ``msgstr[n]``), ``"string"`` (``text``
    is the decoded string, its position the first character after the quote) or ``"end"``.
    """

    kind: str
    text: str
    line: int
    column: int
    form: int | None = None


def _tokens(text: str) -> Iterator[_Token]:
    lines = _LINE_BREAK.split(text)
    for number, line in enumerate(lines, start=1):
        position = 0
        while True:
            while position < len(line) and line[position] in _SPACES:
                position += 1
            if position == len(line):
                break
            char = line[position]
            if char == "#":
                yield _Token("#", line[position + 1 :], number, position + 1)
                break
            if char == '"':
                token, position = _string(line, number, position)
                yield token
                continue
            keyword = _KEYWORD.match(line, position)
            if keyword is None:
                raise ParseError(f"unexpected character {char!r}", number, position + 1)
            name = keyword[0]
            if name not in _KEYWORDS:
                raise ParseError(f"unknown keyword {name!r}", number, position + 1)
            index = _INDEX.match(line, keyword.end()) if name == "msgstr" else None
            yield _Token(
                "keyword", name, number, position + 1, int(index[1]) if index is not None else None
            )
            position = index.end() if index is not None else keyword.end()
    yield _Token("end", "", len(lines), len(lines[-1]) + 1)


def _string(line: str, number: int, start: int) -> tuple[_Token, int]:
    match = _STRING.match(line, start)
    if match is None:
        raise ParseError("unterminated string: a string ends on its line", number, start + 1)
    raw = match[1]
    value = _unescape(raw, number, start + 2) if "\\" in raw else raw
    return _Token("string", value, number, start + 2), match.end()


def _unescape(raw: str, number: int, column: int) -> str:
    pieces: list[str] = []
    last = 0
    for escape in _ESCAPE.finditer(raw):
        pieces.append(raw[last : escape.start()])
        last = escape.end()
        octal, hexadecimal, other = escape[1], escape[2], escape[3]
        if other is not None:
            if other not in _SIMPLE_ESCAPES:
                raise ParseError(
                    f"invalid escape sequence \\{other}", number, column + escape.start()
                )
            pieces.append(_SIMPLE_ESCAPES[other])
            continue
        code = int(octal, 8) if octal is not None else int(hexadecimal, 16)
        if code > 0x10FFFF:
            raise ParseError(
                f"escape sequence {escape[0]} is out of range", number, column + escape.start()
            )
        pieces.append(chr(code))
    pieces.append(raw[last:])
    return "".join(pieces)


# ------------------------------------------------------------------------------ the parser


@dataclass(slots=True)
class _Field:
    """A keyword and the strings that follow it."""

    keyword: _Token
    strings: list[_Token]

    @property
    def text(self) -> str:
        return "".join(string.text for string in self.strings)

    def value_position(self) -> tuple[int, int]:
        """Where the text starts: its first non-empty string, else its first string."""
        first = next((string for string in self.strings if string.text), self.strings[0])
        return first.line, first.column


@dataclass(slots=True)
class _Entry:
    msgid: _Field
    context: _Field | None = None
    plural: _Field | None = None
    msgstr: list[_Field] = field(default_factory=list)
    flags: frozenset[str] = frozenset()

    @property
    def is_header(self) -> bool:
        return self.context is None and not self.msgid.text

    @property
    def key(self) -> str:
        if self.context is None:
            return self.msgid.text
        return f"{self.context.text}|{self.msgid.text}"


class _Parser:
    """Read the entries of a token stream, one at a time."""

    def __init__(self, text: str) -> None:
        self._tokens = _tokens(text)
        self._next = next(self._tokens)

    def _take(self) -> _Token:
        """Consume a token that is not the end of the file."""
        token = self._next
        self._next = next(self._tokens)
        return token

    def entries(self) -> Iterator[_Entry]:
        while True:
            flags: set[str] = set()
            while self._next.kind == "#":
                comment = self._take().text
                if comment.startswith("~"):
                    flags.clear()  # the comments above an obsolete entry are its own
                elif comment.startswith(","):
                    flags.update(flag.strip() for flag in comment[1:].split(","))
            if self._next.kind == "end":
                return
            yield self._entry(frozenset(flags - {""}))

    def _entry(self, flags: frozenset[str]) -> _Entry:
        context = None
        if self._is_keyword("msgctxt"):
            context = self._field()
        if not self._is_keyword("msgid"):
            raise self._error("expected msgid after msgctxt" if context else "expected msgid")
        entry = _Entry(self._field(), context, flags=flags)
        if self._is_keyword("msgid_plural"):
            entry.plural = self._field()
            while self._is_keyword("msgstr") and self._next.form is not None:
                if self._next.form != len(entry.msgstr):
                    raise self._error(
                        f"msgstr[{self._next.form}] where msgstr[{len(entry.msgstr)}] was expected"
                    )
                entry.msgstr.append(self._field())
            if not entry.msgstr:
                raise self._error("expected msgstr[0] after msgid_plural")
        elif self._is_keyword("msgstr"):
            if self._next.form is not None:
                raise self._error(f"msgstr[{self._next.form}] without msgid_plural")
            entry.msgstr.append(self._field())
        else:
            raise self._error("expected msgstr after msgid")
        return entry

    def _is_keyword(self, name: str) -> bool:
        return self._next.kind == "keyword" and self._next.text == name

    def _field(self) -> _Field:
        keyword = self._take()
        strings: list[_Token] = []
        while self._next.kind == "string":
            strings.append(self._take())
        if not strings:
            label = keyword.text if keyword.form is None else f"msgstr[{keyword.form}]"
            raise self._error(f"expected a quoted string after {label}")
        return _Field(keyword, strings)

    def _error(self, problem: str) -> ParseError:
        token = self._next
        found = {"#": "a comment", "string": "a string", "end": "the end of the file"}.get(
            token.kind, token.text
        )
        return ParseError(f"{problem}, found {found}", token.line, token.column)


# ------------------------------------------------------------------------------ the header


@dataclass(frozen=True, slots=True)
class _HeaderField:
    value: str
    line: int
    column: int


def _header_field(header: _Entry | None, name: str) -> _HeaderField | None:
    """The value of a header field and where it is written, ``None`` when absent."""
    if header is None:
        return None
    prefix = f"{name.lower()}:"
    value = header.msgstr[0]
    for line in value.text.split("\n"):
        if line.lower().startswith(prefix):
            written = next(
                (string for string in value.strings if prefix in string.text.lower()),
                value.keyword,
            )
            return _HeaderField(line[len(prefix) :].strip(), written.line, written.column)
    return None


def _decode(data: bytes) -> str:
    """Decode a catalog with the charset its header declares."""
    body = data.removeprefix(codecs.BOM_UTF8)
    charset = _declared_charset(body)
    if charset is None or charset.value.lower() == _UNSET_CHARSET:
        return _utf8(data)
    name = charset.value
    try:
        compatible = _ASCII_PROBE.decode(name) == _ASCII_PROBE.decode("ascii")
        is_utf8 = codecs.lookup(name).name == "utf-8"
    except LookupError as error:
        raise ParseError(f"unknown charset {name!r}", charset.line, charset.column) from error
    except UnicodeDecodeError:
        compatible = False
        is_utf8 = False
    if not compatible:
        raise ParseError(
            f"charset {name!r} is not ASCII-compatible; save the file as UTF-8",
            charset.line,
            charset.column,
        )
    if is_utf8:
        return _utf8(data)
    try:
        return body.decode(name)
    except UnicodeDecodeError as error:
        valid = body[: error.start].decode(name)
        lines = _LINE_BREAK.split(valid)
        raise ParseError(
            f"invalid {name} byte 0x{body[error.start]:02x}", len(lines), len(lines[-1]) + 1
        ) from error


def _utf8(data: bytes) -> str:
    try:
        return files.decode_utf8(data)
    except files.FileReadError as error:
        raise ParseError(error.message, error.line, error.column) from error


def _declared_charset(body: bytes) -> _HeaderField | None:
    """The charset of the header, read before the file is decoded.

    The bytes are read as Latin-1, which maps every byte to a character, so the ASCII text of
    the header reads the same in any ASCII-compatible charset. A file this cannot parse is
    decoded as UTF-8, whose parse then reports the error at its right column.
    """
    try:
        header = next(
            (entry for entry in _Parser(body.decode("latin-1")).entries() if entry.is_header), None
        )
    except ParseError:
        return None
    content_type = _header_field(header, "Content-Type")
    if content_type is None:
        return None
    match = _CHARSET.search(content_type.value)
    if match is None:
        return None
    return _HeaderField(match[1], content_type.line, content_type.column)


class _Rule(NamedTuple):
    """The plural rule of a catalog and the name of each of its forms."""

    forms: plural_forms.PluralForms
    names: tuple[str, ...]

    def name(self, index: int) -> str:
        """The name of a form: a ``msgstr[i]`` the rule never picks keeps that name."""
        return self.names[index] if index < len(self.names) else f"msgstr[{index}]"


def _plural_rule(header: _Entry | None, locale: str) -> _Rule:
    rules = plurals.lookup(locale)
    written = _header_field(header, "Plural-Forms")
    forms = plural_forms.DEFAULT
    # Lingui writes an empty `Plural-Forms:`, which gettext reads as no rule at all, and a
    # template leaves xgettext's placeholders in it.
    if (
        written is not None
        and written.value
        and not _UNSET_PLURAL_FORMS.fullmatch(written.value.strip())
    ):
        try:
            forms = plural_forms.parse(written.value)
            plural_forms.check(
                forms, [*plural_forms.CHECKED_COUNTS, *plural_forms.samples_of(rules)]
            )
        except plural_forms.PluralFormsError as error:
            raise ParseError(str(error), written.line, written.column) from error
    return _Rule(forms, plural_forms.form_names(forms, rules))


# ----------------------------------------------------------------------------- the catalog


def read(source: SourceFile) -> list[Catalog]:
    """Read a gettext PO catalog."""
    if source.locale is None:
        raise AssertionError("a po file names its locale in its path")
    entries = list(_Parser(_decode(source.data)).entries())
    header = next((entry for entry in entries if entry.is_header), None)
    rule = _plural_rule(header, source.locale)
    catalog = Catalog(source.path, source.locale)
    seen: dict[str, int] = {}
    for entry in entries:
        key = entry.key
        where = Location(source.path, entry.msgid.keyword.line, entry.msgid.keyword.column)
        first_line = seen.get(key)
        if first_line is not None:
            catalog.findings.append(
                Finding(
                    "I004",
                    f'"{key}" is defined twice; the first definition is on line {first_line}',
                    where,
                    locale=catalog.locale,
                    key=key,
                )
            )
            continue
        seen[key] = entry.msgid.keyword.line
        if entry is header:
            continue
        _add(catalog, entry, where, rule, is_source=source.is_source)
    return [catalog]


def _add(
    catalog: Catalog,
    entry: _Entry,
    where: Location,
    rule: _Rule,
    *,
    is_source: bool,
) -> None:
    syntax = next(
        (_SYNTAX_OF_FLAG[flag] for flag in sorted(entry.flags) if flag in _SYNTAX_OF_FLAG), None
    )
    shown = _FUZZY not in entry.flags and any(value.text for value in entry.msgstr)
    if not shown and not is_source:
        return  # gettext shows the msgid: the translation is missing
    # In the source locale, the msgid gettext shows is the source text itself.
    values = entry.msgstr if shown else _source_values(entry, rule.forms)

    def message(key: str, value: _Field) -> Message:
        line, column = value.value_position()
        return Message(key, value.text, where, Location(catalog.path, line, column), syntax=syntax)

    key = entry.key
    if entry.plural is None:
        catalog.messages[key] = message(key, values[0])
        return
    family = {
        rule.name(index): message(f"{key}[{index}]", value) for index, value in enumerate(values)
    }
    catalog.families[key] = PluralFamily(key, family, where)


def _source_values(entry: _Entry, forms: plural_forms.PluralForms) -> list[_Field]:
    """The values gettext shows for an untranslated entry: ``msgid`` for 1, else the plural."""
    if entry.plural is None:
        return [entry.msgid]
    singular = forms.index(1)
    return [entry.msgid if index == singular else entry.plural for index in range(forms.nplurals)]
