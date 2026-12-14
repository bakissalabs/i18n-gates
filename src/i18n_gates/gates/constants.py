"""The constants gate: values that must be identical across languages are.

A set names sources, each one a group of files that declare values: Go ``const``, Swift
``static let`` and raw values of a ``String`` enum, Kotlin ``const val``, TypeScript and
JavaScript ``export const``, Dart ``const``, or the first group of a free regular expression.
Only the values are compared: names, order and comments are free.

A declaration counts when its value is a single string literal written on one line, without
interpolation; a comment may follow it. The files are tokenized rather than matched line by
line, so that a value cited in a comment is not read and a trailing comment does not hide a
declaration.

C001 reports a value missing from a source, at a declaration of another source (the line an
addition touches) or at the configuration when only ``expected`` names it. C002 reports a value
that only one source declares, or that ``expected`` does not list, at its declaration. A source
that matches no file or declares nothing is a G002 finding, a file that cannot be read a G001
finding, and either keeps the source out of the comparison rather than reporting every value
as missing.
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal, cast

from i18n_gates import config, files
from i18n_gates.gates import Project
from i18n_gates.model import Finding, Location

#: The rules this gate reports.
RULES = ("G001", "G002", "C001", "C002")

Language = Literal["go", "swift", "kotlin", "typescript", "javascript", "dart"]
Kind = Literal["name", "string", "punct", "newline", "other"]


@dataclass(frozen=True, slots=True)
class Token:
    """A token of a source file.

    ``text`` is the identifier, the punctuation character, or the decoded value of a string.
    ``literal`` is false for a string whose value is not known without running the code: one
    with interpolation, or written over several lines.
    """

    kind: Kind
    text: str
    line: int
    column: int
    literal: bool = True


class SourceError(Exception):
    """A source file the tokenizer cannot read, such as an unterminated string."""

    def __init__(self, message: str, line: int, column: int) -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column


class _Unclosed(Exception):  # noqa: N818 - a control-flow signal, not an error
    """A single-line literal that its line does not close.

    Its opening character is read as punctuation instead: JSX text such as ``<p>don't</p>``,
    or a division taken for a regular expression, then costs one line, not the whole file.
    """


@dataclass(frozen=True, slots=True)
class Declared:
    """A value declared in a file, at the 1-based line and column of its literal."""

    value: str
    line: int
    column: int


# ------------------------------------------------------------------------------- tokenizer

_SIMPLE_ESCAPES = {
    "0": "\0",
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "a": "\a",
}
_HEX_DIGITS = {"x": 2, "u": 4, "U": 8}
_OCTAL = re.compile(r"[0-7]{1,3}")
#: After these, a ``/`` in JavaScript starts a regular expression rather than a division.
_REGEX_AFTER_PUNCT = frozenset("(,=:[!&|?{};+-*%<>~^")
_REGEX_AFTER_WORD = frozenset(
    ("return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw",
     "yield", "await")
)  # fmt: skip


def _is_name_start(char: str) -> bool:
    return char.isalpha() or char in "_$"


def _is_name_part(char: str) -> bool:
    return char.isalnum() or char in "_$"


class _Tokenizer:
    """Tokens of one file: names, strings, punctuation and newlines; comments are skipped."""

    def __init__(self, text: str, language: Language) -> None:
        self.text = text
        self.language = language
        self.web = language in ("typescript", "javascript")
        self.position = 0
        self.line = 1
        self.line_start = 0
        self.tokens: list[Token] = []

    # Positions -------------------------------------------------------------------------

    def column(self, index: int) -> int:
        return index - self.line_start + 1

    def advance_to(self, end: int) -> None:
        """Move to ``end``, counting the newlines passed."""
        newlines = self.text.count("\n", self.position, end)
        if newlines:
            self.line += newlines
            self.line_start = self.text.rindex("\n", self.position, end) + 1
        self.position = end

    def error(self, message: str, index: int) -> SourceError:
        line = self.line + self.text.count("\n", self.position, index)
        start = self.text.rfind("\n", 0, index) + 1
        return SourceError(message, line, index - start + 1)

    def emit(self, kind: Kind, text: str, start: int, end: int, *, literal: bool = True) -> None:
        self.tokens.append(Token(kind, text, self.line, self.column(start), literal))
        self.advance_to(end)

    # The loop --------------------------------------------------------------------------

    def run(self) -> list[Token]:
        text = self.text
        while self.position < len(text):
            start = self.position
            char = text[start]
            if char == "\n":
                self.emit("newline", "\n", start, start + 1)
            elif char.isspace():
                self.position += 1
            elif text.startswith("//", start):
                end = text.find("\n", start)
                self.position = len(text) if end < 0 else end
            elif text.startswith("/*", start):
                self.block_comment(start)
            elif _is_name_start(char):
                self.name(start)
            elif char.isdigit():
                end = start + 1
                while end < len(text) and (_is_name_part(text[end]) or text[end] == "."):
                    end += 1
                self.emit("other", text[start:end], start, end)
            else:
                self.symbol(start, char)
        return self.tokens

    def block_comment(self, start: int) -> None:
        nested = self.language in ("swift", "kotlin", "dart")
        depth, index = 0, start
        while index < len(self.text):
            if self.text.startswith("/*", index) and (nested or depth == 0):
                depth, index = depth + 1, index + 2
            elif self.text.startswith("*/", index):
                depth, index = depth - 1, index + 2
                if depth == 0:
                    if "\n" in self.text[start:index]:
                        self.tokens.append(Token("newline", "\n", self.line, self.column(start)))
                    self.advance_to(index)
                    return
            else:
                index += 1
        raise self.error("unterminated comment", start)

    def name(self, start: int) -> None:
        text = self.text
        end = start + 1
        while end < len(text) and _is_name_part(text[end]):
            end += 1
        word = text[start:end]
        if self.language == "dart" and word == "r" and end < len(text) and text[end] in "'\"":
            try:
                self.string(start, end, text[end], raw=True)
            except _Unclosed:
                self.emit("name", word, start, end)
        else:
            self.emit("name", word, start, end)

    def symbol(self, start: int, char: str) -> None:
        try:
            self.literal(start, char)
        except _Unclosed:
            self.emit("punct", char, start, start + 1)

    def literal(self, start: int, char: str) -> None:
        """Read the literal or punctuation that ``char`` opens."""
        text, language = self.text, self.language
        if char == '"' or (char == "'" and language in ("typescript", "javascript", "dart")):
            self.string(start, start, char, raw=False)
            return
        if char == "'":  # a Go rune or a Kotlin character
            end = self.character_end(start)
            self.emit("other", text[start:end], start, end)
            return
        if char == "`":
            if language == "go":
                self.string(start, start, "`", raw=True)
            elif self.web:
                self.string(start, start, "`", raw=False)
            else:  # a quoted identifier in Swift and Kotlin
                end = text.find("`", start + 1)
                if end < 0 or "\n" in text[start:end]:
                    raise _Unclosed
                self.emit("name", text[start + 1 : end], start, end + 1)
            return
        if char == "#" and language == "swift":
            hashes = len(text) - start - len(text[start:].lstrip("#"))
            if text.startswith('"', start + hashes):
                self.string(start, start + hashes, '"', raw=True, hashes=hashes)
                return
        if char == "/" and self.web and self.regex_allowed():
            self.regex(start)
            return
        self.emit("punct", char, start, start + 1)

    def regex_allowed(self) -> bool:
        previous = next((t for t in reversed(self.tokens) if t.kind != "newline"), None)
        if previous is None:
            return True
        if previous.kind == "punct":
            return previous.text in _REGEX_AFTER_PUNCT
        return previous.kind == "name" and previous.text in _REGEX_AFTER_WORD

    def regex(self, start: int) -> None:
        text, index, in_class = self.text, start + 1, False
        while index < len(text) and text[index] != "\n":
            char = text[index]
            if char == "\\":
                index += 2
                continue
            if char == "[":
                in_class = True
            elif char == "]":
                in_class = False
            elif char == "/" and not in_class:
                index += 1
                while index < len(text) and _is_name_part(text[index]):
                    index += 1
                self.emit("other", text[start:index], start, index)
                return
            index += 1
        raise _Unclosed

    def character_end(self, start: int) -> int:
        """The end of the character literal at ``start``."""
        text, index = self.text, start + 1
        while index < len(text) and text[index] not in "'\n":
            index += 2 if text[index] == "\\" else 1
        if index >= len(text) or text[index] != "'":
            raise _Unclosed
        return index + 1

    # Strings ---------------------------------------------------------------------------

    def string(self, start: int, quote_at: int, quote: str, *, raw: bool, hashes: int = 0) -> None:
        """Read the string whose opening quote is at ``quote_at``; ``start`` is its prefix."""
        value, end, literal = self.scan_string(
            quote_at, quote, raw=raw, hashes=hashes, opened_at=start
        )
        literal = literal and "\n" not in self.text[start:end]
        self.emit("string", value, start, end, literal=literal)

    def scan_string(
        self, quote_at: int, quote: str, *, raw: bool, hashes: int = 0, opened_at: int = -1
    ) -> tuple[str, int, bool]:
        """Return the value, the end and whether it is a literal, for the string at ``quote_at``.

        ``opened_at`` is where the literal starts, prefix included, for an error.
        """
        text = self.text
        triple = (
            self.language in ("swift", "kotlin", "dart")
            and quote in "'\""
            and text.startswith(quote * 3, quote_at)
        )
        delimiter = quote * 3 if triple else quote
        closing = delimiter + "#" * hashes
        multiline = triple or quote == "`"
        raw = raw or (triple and self.language == "kotlin")
        index = quote_at + len(delimiter)
        parts: list[str | bytes] = []
        literal = not triple
        escape = "\\" + "#" * hashes
        while True:
            if index >= len(text) or (text[index] == "\n" and not multiline):
                if not multiline:
                    raise _Unclosed
                raise self.error("unterminated string", opened_at if opened_at >= 0 else quote_at)
            if text.startswith(closing, index):
                end = index + len(closing)
                if triple and self.language == "kotlin":
                    # A raw string closes with the last three quotes of a run.
                    while text.startswith('"', end):
                        end += 1
                value, plain = _assemble(parts)
                return value, end, literal and plain
            char = text[index]
            if text.startswith(escape, index) and (not raw or hashes):
                index += len(escape)
                decoded, index, plain = self.escape(index)
                parts.append(decoded)
                literal = literal and plain
            elif char == "$" and self.interpolates(index, quote, raw=raw):
                index = self.skip_interpolation(index + 1)
                literal = False
            else:
                parts.append(char)
                index += 1

    def interpolates(self, index: int, quote: str, *, raw: bool) -> bool:
        """Whether the ``$`` at ``index`` starts an interpolation."""
        following = self.text[index + 1 : index + 2]
        if self.web:
            return quote == "`" and following == "{"
        if self.language == "kotlin":
            return following == "{" or following.isalpha() or following == "_"
        if self.language == "dart" and not raw:
            return following == "{" or (following != "" and _is_name_start(following))
        return False

    def escape(self, index: int) -> tuple[str | bytes, int, bool]:
        """Decode the escape whose letter is at ``index``: value, end and whether it is plain."""
        text = self.text
        if index >= len(text):
            return "", index, False
        letter = text[index]
        if letter == "(" and self.language == "swift":
            return "", self.skip_interpolation(index), False
        if letter in _HEX_DIGITS:
            return self.code_point(index)
        octal = _OCTAL.match(text, index) if self.language == "go" else None
        if octal is not None:  # a byte, as `\x` in Go
            return bytes([int(octal.group(), 8) & 0xFF]), octal.end(), True
        return _SIMPLE_ESCAPES.get(letter, letter), index + 1, letter != "\n"

    def code_point(self, index: int) -> tuple[str | bytes, int, bool]:
        r"""Decode ``\x…``, ``\u…``, ``\U…`` or ``\u{…}``, whose letter is at ``index``."""
        text = self.text
        if text.startswith("{", index + 1):
            end = text.find("}", index)
            digits = text[index + 2 : end] if end > 0 else ""
            end += 1
        else:
            end = index + 1 + _HEX_DIGITS[text[index]]
            digits = text[index + 1 : end]
        try:
            number = int(digits, 16)
            if text[index] == "x" and self.language == "go":
                return bytes([number]), end, True  # Go strings are bytes
            return chr(number), end, True
        except (ValueError, OverflowError):
            return "", index + 1, False

    def skip_interpolation(self, index: int) -> int:
        """Skip an interpolation starting at ``index``: ``{…}``, ``(…)`` or a bare name."""
        text = self.text
        if index >= len(text) or text[index] not in "({":
            while index < len(text) and _is_name_part(text[index]):
                index += 1
            return index
        opening = text[index]
        closing = ")" if opening == "(" else "}"
        depth = 0
        while index < len(text):
            char = text[index]
            if char == opening:
                depth += 1
            elif char == closing:
                depth -= 1
                if depth == 0:
                    return index + 1
            elif char == '"' or (char in "'`" and (self.web or self.language == "dart")):
                index = self.scan_string(index, char, raw=False)[1]
                continue
            elif char == "'" and self.language == "kotlin":
                index = self.character_end(index)
                continue
            index += 1
        return index


def _assemble(parts: list[str | bytes]) -> tuple[str, bool]:
    r"""Join the pieces of a string value; whether it is a valid text.

    Bytes come from Go escapes and are decoded as UTF-8 with the text around them; UTF-16
    surrogate pairs, as in ``"😀"``, are combined.
    """
    strings = [part for part in parts if isinstance(part, str)]
    if len(strings) == len(parts):
        value = "".join(strings)
    else:
        pieces = (p if isinstance(p, bytes) else p.encode("utf-8", "surrogatepass") for p in parts)
        try:
            value = b"".join(pieces).decode("utf-8")
        except UnicodeDecodeError:
            return "", False
    if any("\ud800" <= char <= "\udfff" for char in value):
        try:
            value = value.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
        except UnicodeDecodeError:
            return value, False
    return value, True


def tokenize(text: str, language: Language) -> list[Token]:
    """Tokenize source code; raise :class:`SourceError` on an unterminated multi-line literal.

    A single-line literal that its line does not close is read as punctuation.
    """
    normalized = text.removeprefix("\N{BYTE ORDER MARK}")
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    return _Tokenizer(normalized, language).run()


# ---------------------------------------------------------------------------- declarations

_OPENING = frozenset("([{<")
_CLOSING = frozenset(")]}>")
_ENDS = frozenset(";)}")
#: Punctuation that, starting the next line, continues an expression in Swift, Kotlin and
#: JavaScript: ``"a"`` followed by ``.uppercased()`` on the next line is not a literal value.
_CONTINUES = frozenset(".+-*/%&|^?<>=")


@dataclass(frozen=True, slots=True)
class _Form:
    """How a language writes ``name [: type] = "value"``.

    ``newline_ends``: a newline ends the declaration (every language but Dart).
    ``continues``: punctuation that continues it when it starts the next line.
    ``conversion``: ``Type("value")`` counts, and with ``label`` ``Type(rawValue: "value")``.
    ``no_call``: a parenthesis before ``=`` disqualifies it, as in a Dart constructor whose
    initializer list assigns a field.
    """

    newline_ends: bool = True
    continues: frozenset[str] = frozenset()
    conversion: bool = False
    label: bool = False
    no_call: bool = False


_GO = _Form(conversion=True)
_SWIFT = _Form(continues=_CONTINUES, conversion=True, label=True)
_KOTLIN = _Form(continues=_CONTINUES)
_WEB = _Form(continues=_CONTINUES | {"(", "["})
_DART = _Form(newline_ends=False, no_call=True)


def _skip_newlines(tokens: list[Token], index: int) -> int:
    while index < len(tokens) and tokens[index].kind == "newline":
        index += 1
    return index


def _conversion(tokens: list[Token], index: int, form: _Form) -> int:
    """The index of the string in ``Type("value")`` (or ``a.Type``) at ``tokens[index]``."""
    while _punct(tokens, index + 1, ".") and index + 2 < len(tokens):
        index += 2
    if tokens[index].kind != "name" or not _punct(tokens, index + 1, "("):
        return index
    index += 2
    if form.label and _words(tokens, index, "rawValue") and _punct(tokens, index + 1, ":"):
        index += 2
    return index


def _value_of(tokens: list[Token], equals: int, form: _Form) -> Token | None:
    """The string literal assigned at ``tokens[equals]``, when it is the whole expression."""
    index = _skip_newlines(tokens, equals + 1)
    converted = form.conversion and index < len(tokens) and tokens[index].kind == "name"
    if converted:
        index = _conversion(tokens, index, form)
    if index >= len(tokens) or tokens[index].kind != "string" or not tokens[index].literal:
        return None
    value = tokens[index]
    index += 1
    if converted:
        if not _punct(tokens, index, ")"):
            return None
        index += 1
    if _words(tokens, index, "as", "const"):
        index += 2  # TypeScript `as const`
    return value if _ends(tokens, index, form) else None


def _ends(tokens: list[Token], index: int, form: _Form) -> bool:
    """Whether the declaration ends at ``tokens[index]``, after its value."""
    if index >= len(tokens):
        return True
    after = tokens[index]
    if after.kind == "newline" and form.newline_ends:
        return not _punct(tokens, _skip_newlines(tokens, index), *form.continues)
    return after.kind == "punct" and after.text in _ENDS


def _declaration(tokens: list[Token], start: int, form: _Form) -> Token | None:
    """The value of ``name [: type] = "value"`` starting at ``tokens[start]``, if it is one."""
    if start >= len(tokens) or tokens[start].kind != "name":
        return None
    depth = 0
    for index in range(start + 1, len(tokens)):
        token = tokens[index]
        if token.kind == "newline" and form.newline_ends and depth == 0:
            return None
        if token.kind != "punct":
            continue
        if token.text in _OPENING:
            depth += 1
        elif token.text in _CLOSING:
            depth -= 1
        elif depth == 0 and token.text == "=":
            return _value_of(tokens, index, form)
        if depth < 0 or (depth == 0 and token.text in ",;") or (form.no_call and token.text == "("):
            return None
    return None


def _words(tokens: list[Token], index: int, *words: str) -> bool:
    """Whether the names ``words`` follow one another from ``tokens[index]``."""
    end = index + len(words)
    return end <= len(tokens) and all(
        token.kind == "name" and token.text == word
        for token, word in zip(tokens[index:end], words, strict=True)
    )


def _punct(tokens: list[Token], index: int, *texts: str) -> bool:
    """Whether ``tokens[index]`` is one of the punctuation characters ``texts``."""
    return index < len(tokens) and tokens[index].kind == "punct" and tokens[index].text in texts


def _go(tokens: list[Token]) -> Iterator[Token]:
    for index in range(len(tokens)):
        if not _words(tokens, index, "const"):
            continue
        if not _punct(tokens, index + 1, "("):
            found = _declaration(tokens, index + 1, _GO)
            if found is not None:
                yield found
            continue
        # A `const ( … )` block: one specification per line.
        depth = 0
        for position in range(index + 1, len(tokens)):
            item = tokens[position]
            if item.kind == "punct" and item.text in "([{":
                depth += 1
            elif item.kind == "punct" and item.text in ")]}":
                depth -= 1
                if depth == 0:
                    break
            previous = tokens[position - 1]
            starts_spec = previous.kind == "newline" or _punct(tokens, position - 1, "(", ";")
            if depth == 1 and item.kind == "name" and starts_spec:
                found = _declaration(tokens, position, _GO)
                if found is not None:
                    yield found


def _kotlin(tokens: list[Token]) -> Iterator[Token]:
    for index in range(len(tokens)):
        if _words(tokens, index, "const", "val"):
            found = _declaration(tokens, index + 2, _KOTLIN)
            if found is not None:
                yield found


def _web(tokens: list[Token]) -> Iterator[Token]:
    for index in range(len(tokens)):
        if _words(tokens, index, "export", "const"):
            found = _declaration(tokens, index + 2, _WEB)
            if found is not None:
                yield found


def _dart(tokens: list[Token]) -> Iterator[Token]:
    for index in range(len(tokens)):
        if _words(tokens, index, "const"):
            found = _declaration(tokens, index + 1, _DART)
            if found is not None:
                yield found


def _swift_raw_type_is_string(tokens: list[Token], index: int) -> bool:
    """Whether the enum declared at ``tokens[index]`` (its name) has ``String`` raw values."""
    index += 1
    if _punct(tokens, index, "<"):  # generic parameters
        depth = 0
        while index < len(tokens):
            depth += {"<": 1, ">": -1}.get(tokens[index].text, 0)
            index += 1
            if depth == 0:
                break
    if not _punct(tokens, index, ":"):
        return False
    index += 1
    if _words(tokens, index, "Swift") and _punct(tokens, index + 1, "."):
        index += 2
    return _words(tokens, index, "String")


def _swift_cases(tokens: list[Token], index: int) -> Iterator[Token]:
    """Raw values of ``case a = "x", b`` from the token after ``case``; ``b`` is ``"b"``."""
    while index < len(tokens) and tokens[index].kind == "name":
        name = tokens[index]
        index += 1
        if _punct(tokens, index, "="):
            index = _skip_newlines(tokens, index + 1)
            if index >= len(tokens) or tokens[index].kind != "string":
                return
            if tokens[index].literal:
                yield tokens[index]
            index += 1
        elif _punct(tokens, index, "("):
            return  # associated values: not a raw-value enum
        else:
            yield Token("string", name.text, name.line, name.column)
        if not _punct(tokens, index, ","):
            return
        index = _skip_newlines(tokens, index + 1)


def _swift(tokens: list[Token]) -> Iterator[Token]:
    scopes: list[bool] = []  # for each open brace: whether it is the body of a String enum
    string_enum = False
    for index in range(len(tokens)):
        if _punct(tokens, index, "{"):
            scopes.append(string_enum)
            string_enum = False
        elif _punct(tokens, index, "}"):
            if scopes:
                scopes.pop()
        elif _words(tokens, index, "enum"):
            string_enum = _swift_raw_type_is_string(tokens, index + 1)
        elif _words(tokens, index, "case") and scopes and scopes[-1]:
            yield from _swift_cases(tokens, index + 1)
        elif _words(tokens, index, "static", "let"):
            found = _declaration(tokens, index + 2, _SWIFT)
            if found is not None:
                yield found


_RECOGNIZERS = {
    "go": _go,
    "swift": _swift,
    "kotlin": _kotlin,
    "typescript": _web,
    "javascript": _web,
    "dart": _dart,
}


def declared_values(text: str, language: Language) -> list[Declared]:
    """The values that source code in ``language`` declares, in file order."""
    tokens = tokenize(text, language)
    found = [Declared(t.text, t.line, t.column) for t in _RECOGNIZERS[language](tokens)]
    return sorted(found, key=lambda item: (item.line, item.column))


def matched_values(text: str, pattern: re.Pattern[str]) -> list[Declared]:
    """The non-empty values that the first group of ``pattern`` (else the match) captures.

    ``^`` and ``$`` match at each line; nothing is skipped, comments included.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    line_starts = [0] + [match.end() for match in re.finditer("\n", normalized)]
    group = 1 if pattern.groups else 0
    found: list[Declared] = []
    for match in pattern.finditer(normalized):
        value = match.group(group)
        if not value:
            continue
        start = match.start(group)
        line = bisect.bisect_right(line_starts, start)
        found.append(Declared(value, line, start - line_starts[line - 1] + 1))
    return found


# ------------------------------------------------------------------------------------ gate


@dataclass(slots=True)
class _Source:
    """A source once read: the first declaration of each value, and whether it read fully."""

    name: str
    values: dict[str, Location] = field(default_factory=dict)
    complete: bool = True


def run(settings: config.Config, project: Project) -> list[Finding]:
    """Run the constants gate."""
    constants = settings.constants
    if constants is None:
        raise AssertionError("the runner only starts configured gates")
    findings: list[Finding] = []
    for constant_set in constants.sets:
        findings.extend(_Set(constant_set, project).check())
    return findings


def _language_of(source: config.ConstantSource, path: str) -> Language:
    if source.language is not None:
        return source.language
    language = config.CONSTANT_LANGUAGES.get(PurePosixPath(path).suffix)
    if language is None:
        raise AssertionError("the configuration guarantees a language")
    return cast("Language", language)


def _names(sources: list[_Source]) -> str:
    return ", ".join(f'"{source.name}"' for source in sources)


class _Set:
    """One set of constants: read its sources, then compare their values."""

    def __init__(self, settings: config.ConstantSet, project: Project) -> None:
        self.settings = settings
        self.name = settings.name
        self.project = project
        self.config_location = Location(project.config_file)
        self.findings: list[Finding] = []

    def report(
        self, rule: str, message: str, location: Location, value: str | None, source: str
    ) -> None:
        """Record a finding; ``source`` names the source it concerns, which the message cites.

        The source is the finding's anchor: two sources missing one value are two findings.
        """
        finding = Finding(rule, message, location, surface=self.name, key=value, anchor=source)
        self.findings.append(finding)

    def check(self) -> list[Finding]:
        sources = [self.read(source) for source in self.settings.sources]
        complete = [source for source in sources if source.complete]
        if self.settings.expected is not None:
            self.compare_with_expected(complete, dict.fromkeys(self.settings.expected))
        elif len(complete) >= 2:
            self.compare(complete)
        return self.findings

    def read(self, settings: config.ConstantSource) -> _Source:
        """Read the files of a source; report what cannot be read, or what declares nothing."""
        source = _Source(settings.name)
        where = f'set "{self.name}": source "{settings.name}"'
        pattern = re.compile(settings.pattern, re.MULTILINE) if settings.pattern else None
        root = self.project.root
        paths = sorted(
            {match.path for item in settings.files for match in files.expand(root, item)}
        )
        for path in paths:
            try:
                text = files.read_text(root, path)
                declared = (
                    matched_values(text, pattern)
                    if pattern is not None
                    else declared_values(text, _language_of(settings, path))
                )
            except (files.FileReadError, SourceError) as error:
                location = Location(path, error.line, error.column)
                self.report("G001", f"{where}: {error.message}", location, None, source.name)
                source.complete = False
                continue
            for item in declared:
                source.values.setdefault(item.value, Location(path, item.line, item.column))
        if not paths:
            listed = ", ".join(f'"{item}"' for item in settings.files)
            message = f"{where}: no file matches {listed}"
            self.report("G002", message, self.config_location, None, source.name)
            source.complete = False
        elif source.complete and not source.values:
            shown = ", ".join(map(self.project.shown, paths))
            message = f"{where}: no value declared in {shown}"
            self.report("G002", message, self.config_location, None, source.name)
            source.complete = False
        return source

    def compare_with_expected(self, sources: list[_Source], expected: dict[str, None]) -> None:
        """C001 for each expected value a source lacks, C002 for each value not expected."""
        for value in expected:
            declaring = next((source for source in sources if value in source.values), None)
            if declaring is None:
                location, origin = self.config_location, "expected by the configuration"
            else:
                location, origin = declaring.values[value], f'declared here by "{declaring.name}"'
            for source in sources:
                if value not in source.values:
                    message = (
                        f'"{value}" is missing from source "{source.name}" (set "{self.name}"); '
                        f"{origin}"
                    )
                    self.report("C001", message, location, value, source.name)
        for source in sources:
            for value, location in source.values.items():
                if value not in expected:
                    message = (
                        f'"{value}" is not an expected value of set "{self.name}" '
                        f'(declared by source "{source.name}")'
                    )
                    self.report("C002", message, location, value, source.name)

    def compare(self, sources: list[_Source]) -> None:
        """Without ``expected``: every source declares the values any other one declares.

        A value that a single source declares is that source's extra value (C002); a value
        that several sources declare is missing from each of the others (C001).
        """
        for value in sorted({value for source in sources for value in source.values}):
            having = [source for source in sources if value in source.values]
            lacking = [source for source in sources if value not in source.values]
            if not lacking:
                continue
            first = having[0]
            location = first.values[value]
            if len(having) == 1:
                message = (
                    f'"{value}" is declared only by source "{first.name}" (set "{self.name}"); '
                    f"missing from {_names(lacking)}"
                )
                self.report("C002", message, location, value, first.name)
                continue
            for source in lacking:
                message = (
                    f'"{value}" is missing from source "{source.name}" (set "{self.name}"); '
                    f'declared here by "{first.name}"'
                )
                self.report("C001", message, location, value, source.name)
