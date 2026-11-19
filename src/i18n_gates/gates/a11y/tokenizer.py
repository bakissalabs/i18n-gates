r"""A tokenizer for Kotlin and Swift sources, just deep enough for the a11y rules.

A rule must never match inside a comment or a string literal, and a call spans as many lines
as its author likes. The tokenizer therefore drops comments, turns each string literal into a
single token while still reading the code of its interpolations (``"${price(x)}"``,
``"\(price(x))"``), and pairs every bracket so that a rule can jump from ``(`` to its ``)``.
It also reads the suppression comments, ``// i18n-gates: ignore A003 -- reason``.

It is not a parser: it knows nothing of declarations or types. A file it cannot read (an
unterminated string or comment, an unbalanced bracket) raises :class:`LexError` at the
position of the defect, which the gate reports as a parse error.
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, NamedTuple

Language = Literal["kotlin", "swift"]

#: Deeper nesting of interpolations than this is refused rather than recursed into.
MAX_NESTING = 64

_OPENING = {"(": ")", "[": "]", "{": "}"}
_CLOSING = {closer: opener for opener, closer in _OPENING.items()}
# Longest first, so that `...` is not read as `..` then `.`.
_OPERATORS = (
    "...", "..<", "===", "!==",
    "?.", "?:", "::", "->", "==", "!=", "<=", ">=", "&&", "||", "..", "!!", "++", "--",
    "+=", "-=", "*=", "/=", "%=",
)  # fmt: skip
_SYMBOL = re.compile("|".join(map(re.escape, _OPERATORS)) + r"|[\s\S]")
_NAME = re.compile(r"[\w$]+")  # `\w` is `str.isalnum` plus `_`
_NEWLINE = re.compile(r"\r\n|\r|\n")
_NOT_NEWLINE = re.compile(r"[^\r\n]")
_COMMENT_MARK = re.compile(r"/\*|\*/")
_NUMBER = re.compile(
    r"0[xXbBoO][0-9A-Fa-f_]+[A-Za-z]*"  # hex, binary, Swift's octal, Kotlin's `u` and `L`
    r"|(?:[0-9][0-9_]*(?:\.[0-9][0-9_]*)?|\.[0-9][0-9_]*)"  # Kotlin also writes `.5f`
    r"(?:[eE][+-]?[0-9][0-9_]*)?[A-Za-z]*"
)
_DIGIT = re.compile("[0-9]")
_TEMPLATE_NAME = re.compile(r"[^\W\d]\w*")  # a Kotlin identifier, no `$` in it
# Swift keywords after which an operand starts: a `/` there opens a regex, never divides.
_SWIFT_EXPRESSION_KEYWORDS = frozenset(
    ("return", "case", "try", "await", "throw", "in", "if", "guard", "while", "where", "switch")
)
_SEPARATORS = ("(", "[", "{", ",", ":", ";")
_KOTLIN_CHAR = re.compile(r"'(?:\\u[0-9A-Fa-f]{4}|\\.|[^'\\\r\n])'")
_SUPPRESSION = re.compile(r"//\s*i18n-gates:\s*ignore\b(?P<body>.*)")
_SUPPRESSION_BODY = re.compile(
    r"\s+(?P<rules>[A-Za-z]\d{3}(?:\s*,\s*[A-Za-z]\d{3})*)\s*(?:--\s*(?P<reason>.*?))?\s*"
)


class Kind(StrEnum):
    """What a token is."""

    NAME = "name"
    """An identifier or a keyword; a backticked name keeps its backticks."""
    NUMBER = "number"
    STRING = "string"
    """A whole string, character or regex literal, delimiters included."""
    SYMBOL = "symbol"
    """A bracket, a punctuation mark or an operator."""


class Token(NamedTuple):
    """A token, where it starts (1-based line and column, in code points) and its offsets."""

    kind: Kind
    text: str
    line: int
    column: int
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Suppression:
    """A ``// i18n-gates: ignore <rules> -- <reason>`` comment.

    ``line`` is the line it suspends: its own line when it follows code, else the next line
    that holds code. ``reason`` is ``None`` when the comment gives none, in which case it
    suspends nothing.
    """

    line: int
    rules: frozenset[str]
    reason: str | None
    comment_line: int


class LexError(Exception):
    """A source the tokenizer cannot read, at a 1-based line and column."""

    def __init__(self, message: str, line: int, column: int) -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column


@dataclass(frozen=True, slots=True)
class Lexed:
    """A tokenized source.

    ``partner`` maps the index of each bracket token to the index of its pair. ``masked`` is
    the source with comments and the text of string literals blanked out, line breaks kept,
    so that a regular expression can search code at the same offsets as the source.
    """

    source: str
    tokens: tuple[Token, ...]
    partner: dict[int, int]
    suppressions: tuple[Suppression, ...]
    masked: str

    def closing(self, index: int) -> int:
        """The index of the bracket that closes the one at ``index``."""
        return self.partner[index]


def tokenize(source: str, language: Language) -> Lexed:
    """Tokenize a Kotlin or Swift source.

    Raise :class:`LexError` on an unterminated literal or comment, or an unbalanced bracket.
    """
    scanner = _Scanner(source, language)
    scanner.code(0, None, 0)
    tokens = tuple(scanner.tokens)
    return Lexed(
        source=source,
        tokens=tokens,
        partner=_pair_brackets(tokens),
        suppressions=tuple(scanner.suppressions),
        masked=scanner.masked(),
    )


def _pair_brackets(tokens: tuple[Token, ...]) -> dict[int, int]:
    partner: dict[int, int] = {}
    stack: list[int] = []
    for index, token in enumerate(tokens):
        if token.kind is not Kind.SYMBOL:
            continue
        if token.text in _OPENING:
            stack.append(index)
        elif token.text in _CLOSING:
            if not stack or tokens[stack[-1]].text != _CLOSING[token.text]:
                raise LexError(f"unbalanced {token.text!r}", token.line, token.column)
            opener = stack.pop()
            partner[opener] = index
            partner[index] = opener
    if stack:
        token = tokens[stack[-1]]
        raise LexError(f"{token.text!r} is never closed", token.line, token.column)
    return partner


class _Scanner:
    """A single pass over the source; string interpolations recurse into :meth:`code`."""

    def __init__(self, source: str, language: Language) -> None:
        self.source = source
        self.language = language
        self.tokens: list[Token] = []
        self.suppressions: list[Suppression] = []
        self.pending: list[Suppression] = []
        self.blanked: list[tuple[int, int]] = []
        self.code_end = 0  # where the last token read so far ends
        self.expression_start = 0  # where the innermost Swift interpolation read so far starts
        self.line_starts = [0] + [match.end() for match in _NEWLINE.finditer(source)]

    # -------------------------------------------------------------------------- positions

    def position(self, offset: int) -> tuple[int, int]:
        """The 1-based line and column of an offset."""
        line = bisect.bisect_right(self.line_starts, offset)
        return line, offset - self.line_starts[line - 1] + 1

    def error(self, message: str, offset: int) -> LexError:
        return LexError(message, *self.position(offset))

    def emit(self, kind: Kind, start: int, end: int) -> int:
        line, column = self.position(start)
        for suppression in self.pending:
            self.suppressions.append(
                Suppression(line, suppression.rules, suppression.reason, suppression.comment_line)
            )
        self.pending.clear()
        self.tokens.append(Token(kind, self.source[start:end], line, column, start, end))
        self.code_end = end
        return len(self.tokens) - 1

    def finish(self, slot: int, end: int) -> int:
        """Extend the token reserved at ``slot`` to ``end``, once its literal is read.

        A string token is reserved before its body is read, so that the tokens of its
        interpolations follow it, in source order.
        """
        token = self.tokens[slot]
        self.tokens[slot] = token._replace(text=self.source[token.start : end], end=end)
        self.code_end = end
        return end

    def blank(self, start: int, end: int) -> None:
        if start < end:
            self.blanked.append((start, end))

    def masked(self) -> str:
        parts: list[str] = []
        cursor = 0
        for start, end in sorted(self.blanked):
            parts.append(self.source[cursor:start])
            parts.append(_NOT_NEWLINE.sub(" ", self.source[start:end]))
            cursor = end
        parts.append(self.source[cursor:])
        return "".join(parts)

    # ------------------------------------------------------------------------------- code

    def code(self, index: int, stop: str | None, depth: int) -> int:
        """Read code from ``index``; return the offset of the unmatched ``stop`` bracket.

        ``stop`` is ``None`` at the top level, which reads to the end of the source.
        """
        if depth > MAX_NESTING:
            raise self.error("string interpolations are nested too deeply", index)
        source, length = self.source, len(self.source)
        open_brackets = 0
        while index < length:
            char = source[index]
            if char.isspace():
                index += 1
            elif source.startswith("//", index):
                index = self.line_comment(index)
            elif source.startswith("/*", index):
                index = self.block_comment(index)
            elif char == stop and open_brackets == 0:
                return index
            elif char in "\"'#`/$" and (end := self.literal(index, depth)) is not None:
                index = end
            elif (
                char.isalnum()
                or char in "_$"
                or (char == "." and self.language == "kotlin" and _DIGIT.match(source, index + 1))
            ):
                index = self.word(index)
            else:
                if stop is not None and char == _CLOSING[stop]:
                    open_brackets += 1
                elif char == stop:
                    open_brackets -= 1
                index = self.symbol(index)
        if stop is not None:
            raise self.error("unterminated string interpolation", index)
        return index

    def word(self, index: int) -> int:
        """Read a number or a name."""
        source = self.source
        if source[index].isdigit() or source[index] == ".":
            match = _NUMBER.match(source, index)
            end = match.end() if match else index + 1
            self.emit(Kind.NUMBER, index, end)
            return end
        end = _NAME.match(source, index).end()  # type: ignore[union-attr] # `code` saw a name
        self.emit(Kind.NAME, index, end)
        return end

    def symbol(self, index: int) -> int:
        end = _SYMBOL.match(self.source, index).end()  # type: ignore[union-attr] # `[\s\S]`
        self.emit(Kind.SYMBOL, index, end)
        return end

    def line_comment(self, index: int) -> int:
        match = _NEWLINE.search(self.source, index)
        end = match.start() if match else len(self.source)
        self.read_suppression(index, end)
        self.blank(index, end)
        return end

    def block_comment(self, index: int) -> int:
        # Kotlin and Swift both nest block comments.
        depth = 0
        for mark in _COMMENT_MARK.finditer(self.source, index):
            depth += 1 if mark[0] == "/*" else -1
            if depth == 0:
                self.blank(index, mark.end())
                return mark.end()
        raise self.error("unterminated comment", index)

    def read_suppression(self, start: int, end: int) -> None:
        match = _SUPPRESSION.fullmatch(self.source, start, end)
        if match is None:
            return
        body = _SUPPRESSION_BODY.fullmatch(match["body"])
        if body is None:
            return
        rules = frozenset(rule.strip().upper() for rule in body["rules"].split(","))
        line = self.position(start)[0]
        suppression = Suppression(line, rules, body["reason"] or None, line)
        # A multi-line string token starts on an earlier line than the one it ends on.
        if self.tokens and self.position(self.code_end)[0] == line:
            self.suppressions.append(suppression)
        else:
            self.pending.append(suppression)

    # --------------------------------------------------------------------------- literals

    def literal(self, index: int, depth: int) -> int | None:
        """Read the literal that starts at ``index``; ``None`` when none does."""
        char = self.source[index]
        if char == "`":
            return self.backticked(index)
        readers: dict[str, Callable[[int, int], int | None]]
        if self.language == "kotlin":
            readers = {
                '"': self.kotlin_string,
                "$": self.kotlin_string,
                "'": lambda at, _: self.kotlin_char(at),
            }
        else:
            readers = {
                '"': self.swift_string,
                "#": self.swift_string,
                "/": lambda at, _: self.swift_bare_regex(at),
            }
        reader = readers.get(char)
        return reader(index, depth) if reader is not None else None

    def backticked(self, index: int) -> int:
        end = self.source.find("`", index + 1)
        # Searched up to `end` only: up to the next line break costs a long line quadratic time.
        if end == -1 or _NEWLINE.search(self.source, index, end):
            raise self.error("unterminated backticked name", index)
        self.emit(Kind.NAME, index, end + 1)
        return end + 1

    def string_body(  # noqa: PLR0913 - the shape of a string literal, shared by both languages
        self,
        index: int,
        start: int,
        closer: str,
        *,
        multiline: bool,
        escape: str,
        interpolation: str,
        depth: int,
    ) -> int:
        r"""Read the body of a string from ``index`` up to ``closer``; return the end offset.

        ``escape`` starts an escape sequence (``\``, or ``\#`` in a Swift raw string);
        ``interpolation`` follows it to open an interpolated expression in Swift. In Kotlin,
        ``interpolation`` is the run of ``$`` that opens a template, ``$name`` or ``${…}``.
        """
        source, length = self.source, len(self.source)
        segment = index
        while index < length:
            if source.startswith(closer, index):
                if multiline and self.language == "kotlin":
                    # A Kotlin raw string ends with its last three quotes: `"""a""""` is `a"`.
                    while source.startswith('"', index + len(closer)):
                        index += 1
                self.blank(segment, index)
                return index + len(closer)
            char = source[index]
            if char in "\r\n" and not multiline:
                break
            if self.language == "kotlin" and source.startswith(interpolation, index):
                after = index + len(interpolation)
                if source.startswith("{", after):
                    self.blank(segment, index)
                    index = segment = self.code(after + 1, "}", depth + 1) + 1
                    continue
                if name := _TEMPLATE_NAME.match(source, after):
                    # `$name` reads a variable: a rule may want to see it, as in `${…}`.
                    self.blank(segment, index)
                    self.emit(Kind.NAME, after, name.end())
                    index = segment = name.end()
                    continue
            elif escape and source.startswith(escape, index):
                after = index + len(escape)
                if self.language == "swift" and source.startswith(interpolation, after):
                    self.blank(segment, index)
                    self.expression_start = after + 1
                    index = self.code(after + 1, ")", depth + 1) + 1
                    segment = index
                    continue
                # An escaped line break escapes nothing: a one-line string is unterminated there.
                index = after if source.startswith(("\r", "\n"), after) else after + 1
                continue
            index += 1
        raise self.error("unterminated string", start)

    def kotlin_string(self, index: int, depth: int) -> int | None:
        # `$$"…"` opens a template with `$$` only: a lone `$` is text in it.
        opener = index
        while self.source.startswith("$", opener):
            opener += 1
        if not self.source.startswith('"', opener):
            return None
        multiline = self.source.startswith('"""', opener)
        quote = '"""' if multiline else '"'
        # A raw string has no escapes: `\` is a plain character in it.
        slot = self.emit(Kind.STRING, index, index)
        end = self.string_body(
            opener + len(quote),
            index,
            quote,
            multiline=multiline,
            escape="" if multiline else "\\",
            interpolation="$" * max(opener - index, 1),
            depth=depth,
        )
        return self.finish(slot, end)

    def kotlin_char(self, index: int) -> int:
        match = _KOTLIN_CHAR.match(self.source, index)
        if match is None:
            raise self.error("invalid character literal", index)
        self.blank(index + 1, match.end() - 1)
        self.emit(Kind.STRING, index, match.end())
        return match.end()

    def swift_string(self, index: int, depth: int) -> int | None:
        opener = index
        while opener < len(self.source) and self.source[opener] == "#":
            opener += 1
        hashes = opener - index
        if self.source.startswith('"', opener):
            multiline = self.source.startswith('"""', opener)
            quote = '"""' if multiline else '"'
            slot = self.emit(Kind.STRING, index, index)
            end = self.string_body(
                opener + len(quote),
                index,
                quote + "#" * hashes,
                multiline=multiline,
                escape="\\" + "#" * hashes,
                interpolation="(",
                depth=depth,
            )
            if hashes and self.source.startswith("#", end):
                raise self.error("too many '#' characters in closing delimiter", end)
            return self.finish(slot, end)
        if hashes and self.source.startswith("/", opener):
            return self.swift_regex(index, opener + 1, "/" + "#" * hashes)
        return None

    def swift_regex(self, index: int, body: int, closer: str) -> int:
        """Read an extended regex literal, ``#/…/#``, which spans lines when ``#/`` ends one."""
        source = self.source
        newline = _NEWLINE.search(source, body)
        line_end = newline.start() if newline else len(source)
        limit = len(source) if newline and not source[body:line_end].strip() else line_end
        cursor = body
        while cursor < limit:
            if source.startswith(closer, cursor):
                self.blank(body, cursor)
                self.emit(Kind.STRING, index, cursor + len(closer))
                return cursor + len(closer)
            cursor += 2 if source[cursor] == "\\" else 1
        raise self.error("unterminated regex literal", index)

    def swift_bare_regex(self, index: int) -> int | None:
        """Read a bare ``/…/`` regex literal with the rules of Swift's lexer (SE-0354).

        It starts only where an operand may, does not start or end with a space or a tab,
        ends on its line, not on a comment, and balances its parentheses outside character
        classes. Anything else is a division or an operator: `a / b / c`, `reduce(0, /)`.
        """
        if not self.swift_operand_may_start():
            return None
        # Every `/` ends the scan, so a line of divisions is still read in linear time.
        source = self.source
        cursor, parens, classes, blank = index + 1, 0, 0, True
        while cursor < len(source) and source[cursor] not in "\r\n":
            char = source[cursor]
            if char == "/":
                if blank or parens or source.startswith(("/", "*"), cursor + 1):
                    return None
                self.blank(index + 1, cursor)
                self.emit(Kind.STRING, index, cursor + 1)
                return cursor + 1
            if char == "\\" and source[cursor + 1 : cursor + 2] not in ("", "\r", "\n"):
                cursor += 2
                blank = False
                continue
            if classes == 0 and char in "()":
                parens += 1 if char == "(" else -1
                if parens < 0:
                    return None
            elif char == "[":
                classes += 1
            elif char == "]" and classes:
                classes -= 1
            elif cursor == index + 1 and char in " \t":
                return None
            blank = char in " \t"
            cursor += 1
        return None

    def swift_operand_may_start(self) -> bool:
        """Whether an operand, not an infix or postfix operator, may start after the last token."""
        tokens = [token for token in self.tokens[-2:] if token.start >= self.expression_start]
        if not tokens:
            return True
        previous = tokens[-1]
        if _ends_swift_operand(previous):
            return False
        if previous.kind is Kind.NAME or previous.text in _SEPARATORS:
            return True
        # An operator bound to the operand on its left is infix or postfix: `x+/y/`, `x!/2`.
        return not (
            len(tokens) == 2 and tokens[0].end == previous.start and _ends_swift_operand(tokens[0])
        )


def _ends_swift_operand(token: Token) -> bool:
    if token.kind is Kind.NAME:
        return token.text not in _SWIFT_EXPRESSION_KEYWORDS
    return token.kind is not Kind.SYMBOL or token.text in (")", "]", "}")
