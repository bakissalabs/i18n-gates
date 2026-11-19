"""Reading calls, arguments, closures and modifier chains from a token stream.

The a11y rules look at a handful of shapes common to Compose and SwiftUI: a call and its
arguments, the closures that follow it, and the chain of ``.modifier(…)`` calls applied to a
view. This module finds them on the tokens of :mod:`.tokenizer`, using the bracket pairs, so
that a shape spans any number of lines and never starts inside a string or a comment.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from functools import cached_property
from typing import NamedTuple

from i18n_gates.gates.a11y.tokenizer import Kind, Language, Lexed, Token
from i18n_gates.model import Finding, Location

_OPENERS = frozenset("([{")
_CLOSERS = frozenset(")]}")
_DOTS = frozenset((".", "?."))
# An escape in a string literal, dropped before deciding whether it holds a word.
_ESCAPE = re.compile(r"\\u\{[0-9A-Fa-f]+\}|\\u[0-9A-Fa-f]{4}|\\.")
_OPERATORS = frozenset(("+", "-", "*", "/", "(", ")"))
# Keywords followed by the name they declare, in Kotlin or Swift.
_DECLARING = frozenset(
    ("fun", "func", "class", "struct", "enum", "object", "interface", "protocol", "extension",
     "actor", "val", "var", "let")
)  # fmt: skip
# Keywords that declare themselves, without a name.
_SELF_NAMED = frozenset(("init", "deinit", "constructor", "subscript"))
# After these, a keyword is a member (`x.let { … }`) or a binding in a condition (`if let`).
_NOT_DECLARING_AFTER = frozenset((".", "?.", "::", "if", "guard", "while", "case", "catch", ","))
# A line that ends with one of these, or starts with one of the next ones, continues the line
# before it: the declaration it started is still being written.
_CONTINUES_AFTER = frozenset(
    ("(", "[", "<", "=", ":", ",", ".", "?.", "->", "?:", "&&", "||", "+", "-", "*", "/", "@")
)
_CONTINUES_BEFORE = frozenset(("{", ".", "?.", ":", "=", "->", "?:", "&&", "||", "where"))


class Argument(NamedTuple):
    """An argument of a call: its label, if any, and its value as a range of token indices.

    ``start`` is the first token of the value and ``end`` the index just past its last one,
    so a value is ``tokens[start:end]``. ``first`` is the first token of the whole argument,
    its label included.
    """

    label: str | None
    start: int
    end: int
    first: int


class Link(NamedTuple):
    """One ``.name(…) { … }`` call of a modifier chain, by token index.

    ``paren`` is the opening parenthesis, ``None`` for a property or a call written with a
    trailing closure only; ``closures`` are the opening braces of its trailing closures.
    """

    name: int
    paren: int | None
    closures: tuple[int, ...]


class Source:
    """A tokenized source file, with the lookups the rules share."""

    def __init__(self, path: str, lexed: Lexed, language: Language) -> None:
        self.path = path
        self.lexed = lexed
        self.language = language
        self.tokens: tuple[Token, ...] = lexed.tokens
        self.partner = lexed.partner
        self.label_mark = "=" if language == "kotlin" else ":"
        self.parent = _parents(self.tokens)

    # ------------------------------------------------------------------------- lookups

    def text(self, index: int) -> str:
        """The text of a token, ``""`` outside the file."""
        if 0 <= index < len(self.tokens):
            return self.tokens[index].text
        return ""

    def is_name(self, index: int) -> bool:
        """Whether the token at ``index`` is a name."""
        return 0 <= index < len(self.tokens) and self.tokens[index].kind is Kind.NAME

    def finding(self, rule: str, message: str, index: int) -> Finding:
        """A finding at the token ``index``, anchored to its site (see :meth:`site`)."""
        token = self.tokens[index]
        location = Location(self.path, token.line, token.column)
        return Finding(rule, message, location, anchor=self.site(index))

    # ------------------------------------------------------------------------ identity

    def site(self, index: int) -> str:
        """A name for the token ``index`` that survives edits elsewhere in the file.

        The path of the declarations around it (``Card.body``, ``PriceRow``), then its tokens
        through the parentheses and trailing blocks of its call, joined by single spaces:
        neither a line number nor the layout of the code enters it, so that a baseline keeps
        knowing the finding when lines are added above it or the call is reformatted.
        Renaming a declaration or editing the call makes it another site.
        """
        end = index
        while self.text(end + 1) in ("(", "{"):
            end = self.partner[end + 1]
        call = " ".join(self.texts(index, end + 1))
        return f"{self.declaration(index)}: {call}"

    def declaration(self, index: int) -> str:
        """The dotted names of the declarations whose body holds the token ``index``."""
        names: list[str] = []
        enclosing = self.parent[index]
        while enclosing is not None:
            name = self.bodies.get(enclosing)
            if name is not None:
                names.append(name)
            enclosing = self.parent[enclosing]
        return ".".join(reversed(names))

    @cached_property
    def bodies(self) -> dict[int, str]:
        """For each ``{`` that opens the body of a declaration, the name declared.

        A declaration keyword (``fun``, ``struct``, ``var``…) followed by a name opens the
        next brace at its own bracket level, unless a line ends in between without a sign
        that the declaration goes on (``var x = 0`` then ``Button {`` on the next line).
        """
        bodies: dict[int, str] = {}
        pending: dict[int | None, str] = {}  # by bracket level: the name awaiting its body
        last: dict[int | None, Token] = {}  # by bracket level: the last token read
        for index, token in enumerate(self.tokens):
            level = self.parent[index]
            name = pending.get(level)
            before = last.get(level)
            if name is not None:
                if token.text == "{":
                    bodies[index] = name
                    del pending[level]
                elif (
                    before is not None
                    and token.line > before.line
                    and before.text not in _CONTINUES_AFTER
                    and token.text not in _CONTINUES_BEFORE
                ):
                    del pending[level]
            last[level] = token
            declared = self._declared_name(index) if token.kind is Kind.NAME else None
            if declared is not None:
                pending[level] = declared
        return bodies

    def _declared_name(self, index: int) -> str | None:
        """The name a declaration keyword at ``index`` declares, if it is one."""
        keyword = self.text(index)
        if self.text(index - 1) in _NOT_DECLARING_AFTER:
            return None
        if keyword in _SELF_NAMED:
            return keyword
        if keyword not in _DECLARING:
            return None
        cursor = index + 1
        if self.text(cursor) == "<":  # Kotlin's `fun <T> name`
            depth = 0
            while cursor < len(self.tokens):
                depth += {"<": 1, ">": -1}.get(self.text(cursor), 0)
                cursor += 1
                if depth == 0:
                    break
        name = self.text(cursor)
        if not self.is_name(cursor) or name in _DECLARING or name in _SELF_NAMED:
            return None  # `enum class`, `companion object {`, `val (a, b) =`
        parts = [name]
        while self.text(cursor + 1) == "." and self.is_name(cursor + 2):  # `fun Modifier.x`
            cursor += 2
            parts.append(self.text(cursor))
        return ".".join(parts)

    def texts(self, start: int, end: int) -> tuple[str, ...]:
        """The texts of the tokens ``start`` to ``end`` (exclusive)."""
        return tuple(token.text for token in self.tokens[start:end])

    def code(self, start: int, end: int) -> str:
        """The masked source of the tokens ``start`` to ``end`` (exclusive).

        Comments and the text of string literals are blanked, so a regular expression run on
        it only ever matches code. The range is not empty.
        """
        return self.lexed.masked[self.tokens[start].start : self.tokens[end - 1].end]

    def excerpt(self, start: int, end: int) -> str:
        """The source of the tokens ``start`` to ``end`` (exclusive), on one line, for a message.

        The range is not empty.
        """
        text = self.lexed.source[self.tokens[start].start : self.tokens[end - 1].end]
        return " ".join(text.split())

    # --------------------------------------------------------------------------- calls

    def arguments(self, paren: int) -> list[Argument]:
        """The arguments of the call whose ``(`` is at ``paren``, split at top-level commas."""
        close = self.partner[paren]
        arguments: list[Argument] = []
        first = index = paren + 1
        while index <= close:
            text = self.text(index)
            if index == close or text == ",":
                if first < index:
                    arguments.append(self._argument(first, index))
                first = index + 1
            elif text in _OPENERS:
                index = self.partner[index]
            index += 1
        return arguments

    def _argument(self, first: int, end: int) -> Argument:
        if self.is_name(first) and self.text(first + 1) == self.label_mark and first + 2 < end:
            return Argument(self.text(first), first + 2, end, first)
        return Argument(None, first, end, first)

    def closures_after(self, index: int) -> list[tuple[str | None, int]]:
        """The trailing closures right after the token ``index``, with their labels.

        Swift writes several: ``Button { … } label: { … }``; the first has no label.
        """
        closures: list[tuple[str | None, int]] = []
        cursor = index + 1
        if self.text(cursor) != "{":
            return closures
        closures.append((None, cursor))
        cursor = self.partner[cursor] + 1
        while (
            self.language == "swift"
            and self.is_name(cursor)
            and self.text(cursor + 1) == ":"
            and self.text(cursor + 2) == "{"
        ):
            closures.append((self.text(cursor), cursor + 2))
            cursor = self.partner[cursor + 2] + 1
        return closures

    def chain_after(self, index: int) -> list[Link]:
        """The modifier calls chained after the expression that ends at ``index``."""
        links: list[Link] = []
        cursor = index + 1
        while self.text(cursor) in _DOTS and self.is_name(cursor + 1):
            name = cursor + 1
            cursor = name + 1
            paren = None
            if self.text(cursor) == "(":
                paren = cursor
                cursor = self.partner[cursor] + 1
            closures = []
            while self.text(cursor) == "{":
                closures.append(cursor)
                cursor = self.partner[cursor] + 1
            links.append(Link(name, paren, tuple(closures)))
        return links

    def chain_root(self, dot: int) -> int:
        """The first token of the expression a ``.`` at ``dot`` applies to.

        ``Image(systemName: "x").resizable().font(…)``: from the ``.`` before ``font``, the
        ``Image`` token. A parenthesized receiver, ``(a ?: b).x``, starts at its ``(``.
        """
        cursor = dot - 1
        while True:
            if self.text(cursor) in _CLOSERS:
                opener = self.partner[cursor]
                if not (self.is_name(opener - 1) or self.text(opener - 1) in _CLOSERS):
                    return opener
                cursor = opener - 1
            elif self.is_name(cursor) and self.text(cursor - 1) in _DOTS:
                cursor -= 2
            else:
                return cursor

    def expression_end(self, root: int) -> int:
        """The last token of the receiver that starts at ``root``: its call and closures."""
        cursor = self.partner[root] if self.text(root) in _OPENERS else root
        while self.text(cursor + 1) in ("(", "{"):
            cursor = self.partner[cursor + 1]
        return cursor

    def link_end(self, link: Link) -> int:
        """The last token of a chain link."""
        if link.closures:
            return self.partner[link.closures[-1]]
        if link.paren is not None:
            return self.partner[link.paren]
        return link.name

    def enclosing_call(self, index: int) -> int | None:
        """The ``(`` of the call whose argument list directly holds the token ``index``."""
        paren = self.parent[index]
        if paren is None or self.text(paren) != "(" or not self.is_name(paren - 1):
            return None
        return paren

    def direct_calls(self, brace: int, *, control: bool) -> Iterator[int]:
        """The names called at the top level of the block whose ``{`` is at ``brace``.

        Arguments and nested closures are skipped: their calls belong to another view. With
        ``control``, the blocks of Kotlin's ``if``, ``else`` and ``when`` are entered, since
        their content is still a direct child.
        """
        close = self.partner[brace]
        index = brace + 1
        while index < close:
            text = self.text(index)
            if text in ("(", "["):
                index = self.partner[index]
            elif text == "{":
                if not (control and self._is_control_block(index)):
                    index = self.partner[index]
            elif self.is_name(index) and self.text(index + 1) in ("(", "{"):
                yield index
            index += 1

    def _is_control_block(self, brace: int) -> bool:
        before = self.text(brace - 1)
        if before in ("else", "->", "when", "try", "finally"):
            return True
        if before == ")":
            keyword = self.text(self.partner[brace - 1] - 1)
            return keyword in ("if", "when", "for", "while")
        return False

    def is_glyph(self, start: int, end: int) -> bool:
        """Whether a value is a single string literal holding no letter nor digit.

        Such a text is an emoji, a bullet or an icon-font glyph: a picture sized on purpose,
        not words that a larger font must keep readable.
        """
        if end != start + 1 or self.tokens[start].kind is not Kind.STRING:
            return False
        body = _ESCAPE.sub("", self.tokens[start].text.strip("\"#'"))
        return not any(character.isalnum() for character in body)

    def is_literal_number(self, start: int, end: int) -> bool:
        """Whether a value is made of number literals and arithmetic only: ``44``, ``40 + 4``."""
        texts = self.texts(start, end)
        return bool(texts) and all(
            token.kind is Kind.NUMBER or token.text in _OPERATORS
            for token in self.tokens[start:end]
        )


def _parents(tokens: tuple[Token, ...]) -> list[int | None]:
    """For each token, the index of the innermost bracket that encloses it."""
    parents: list[int | None] = []
    stack: list[int] = []
    for index, token in enumerate(tokens):
        if token.kind is Kind.SYMBOL and token.text in _CLOSERS and stack:
            stack.pop()
        parents.append(stack[-1] if stack else None)
        if token.kind is Kind.SYMBOL and token.text in _OPENERS:
            stack.append(index)
    return parents


def preview_ranges(source: Source) -> list[tuple[int, int]]:
    """The token ranges of preview code, which is never shipped.

    Kotlin: the body of a function annotated ``@Preview`` (or a multipreview annotation such
    as ``@PreviewLightDark``). Swift: a ``#Preview { … }`` block, and the body of a type
    conforming to ``PreviewProvider``.
    """
    ranges: list[tuple[int, int]] = []
    tokens = source.tokens
    for index, token in enumerate(tokens):
        if token.kind is not Kind.NAME or "Preview" not in token.text:
            continue
        before = source.text(index - 1)
        if source.language == "kotlin":
            if before == "@" and token.text != "PreviewParameter":
                body = _annotated_function_body(source, index)
                if body is not None:
                    ranges.append((body, source.partner[body]))
        elif (before == "#" and token.text == "Preview") or (
            token.text == "PreviewProvider" and before in (":", ",")
        ):
            body = _next_brace(source, index + 1)
            if body is not None:
                ranges.append((body, source.partner[body]))
    return ranges


_KOTLIN_MODIFIERS = frozenset(("private", "internal", "public", "protected"))


def _annotated_function_body(source: Source, annotation: int) -> int | None:
    """The ``{`` of the function an annotation at ``annotation`` applies to, if it is one."""
    cursor = annotation + 1
    while True:
        if source.text(cursor) == "(":
            cursor = source.partner[cursor] + 1
        elif source.text(cursor) == "@" and source.is_name(cursor + 1):
            cursor += 2
        elif source.text(cursor) in _KOTLIN_MODIFIERS:
            cursor += 1
        else:
            break
    if source.text(cursor) != "fun":
        return None
    return _next_brace(source, cursor + 1)


def _next_brace(source: Source, start: int) -> int | None:
    """The next ``{`` from ``start``, skipping parenthesized groups."""
    cursor = start
    while cursor < len(source.tokens):
        text = source.text(cursor)
        if text == "{":
            return cursor
        if text == "(":
            cursor = source.partner[cursor]
        elif text in _CLOSERS:
            return None
        cursor += 1
    return None
