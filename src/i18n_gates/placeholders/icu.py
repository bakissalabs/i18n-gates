"""ICU MessageFormat, as ICU4J, FormatJS and next-intl read it.

A recursive-descent reader of arguments (``{name}``, ``{name, number, ::currency/EUR}``) and
of the plural, selectordinal and select blocks whose branches hold nested messages. It runs in
linear time and caps nesting at :data:`MAX_DEPTH` levels, so a hostile value cannot exhaust
the stack.

Apostrophes follow ICU's default mode: ``''`` is a literal apostrophe, and a single ``'``
starts quoted literal text only before ``{``, ``}`` or, inside a plural branch, ``#``;
anywhere else it is a literal apostrophe, so ``it's {name}`` reads ``{name}``. Rich text tags
(``<b>…</b>``) are literal text here: their content is still read.

The first invalid construct stops the reading (I103). A block without an ``other`` branch
(I202) and an apostrophe that quotes an argument out of the message (I106) do not.
"""

from __future__ import annotations

import functools
import re
from typing import Final, NamedTuple, cast

from i18n_gates.placeholders import Parsed, Placeholder, SyntaxIssue

MAX_DEPTH: Final = 64
"""How deep messages may nest in plural and select branches; deeper reads as I103."""

# ICU's Pattern_White_Space, which separates the parts of an argument.
_WHITE_SPACE: Final = "\t\n\v\f\r \x85\u200e\u200f\u2028\u2029"
_SKIP_WHITE_SPACE: Final = re.compile(f"[{_WHITE_SPACE}]*")
_NAME: Final = re.compile(r"\w*")
_SELECTOR: Final = re.compile(f"[^{_WHITE_SPACE}{{}}]*")
# Integers only: FormatJS, hence next-intl, rejects the decimals ICU4J would accept.
_EXACT_MATCH: Final = re.compile(r"=-?[0-9]+")
_OFFSET_VALUE: Final = re.compile(r"-?[0-9]+")
_SYNTAX: Final = re.compile(r"[{}']")

_PLURAL_KINDS: Final = frozenset({"plural", "selectordinal"})
_BLOCK_KINDS: Final = _PLURAL_KINDS | {"select"}
_CLDR_CATEGORIES: Final = frozenset({"zero", "one", "two", "few", "many", "other"})
_OTHER: Final = "other"
_OFFSET: Final = "offset:"


class PluralBlock(NamedTuple):
    """A plural, selectordinal or select block of a message.

    ``selectors`` are its branch keywords in written order, without the ``=n`` exact matches
    that do not depend on the locale; ``offset`` is the index of its opening brace, in code
    points. ``exact`` holds the numbers of the ``=n`` branches, and ``shift`` the ``offset:``
    of a plural, which keywords apply after and exact matches before (``None`` when it is
    too long to concern a count).
    """

    argument: str
    kind: str
    selectors: tuple[str, ...]
    offset: int
    exact: tuple[int, ...] = ()
    shift: int | None = 0


def _number(digits: str) -> int | None:
    """An exact match or an offset; ``None`` for one too long to concern a count."""
    return int(digits) if len(digits) <= _MAX_DIGITS else None


# A count fits in 64 bits; int() of thousands of digits would be slow, then refused.
_MAX_DIGITS: Final = 19


def parse(text: str) -> Parsed:
    """Read the arguments of an ICU message and the defects of its syntax."""
    if _SYNTAX.search(text) is None:
        return _TEXT  # without a brace or an apostrophe, the whole value is text
    return _reading(text)[0]


# What a message without any syntax reads as: most messages of a catalog.
_TEXT: Final = Parsed(())


def plural_blocks(text: str) -> list[PluralBlock]:
    """Return the plural, selectordinal and select blocks of a message, nested ones included.

    The blocks come in written order; an invalid message (I103) has none.
    """
    if _has_no_block(text):
        return []
    return list(_reading(text)[1])


@functools.lru_cache(maxsize=1 << 15)
def _reading(text: str) -> tuple[Parsed, tuple[PluralBlock, ...]]:
    """What :func:`parse` and :func:`plural_blocks` return, read once for both.

    The placeholder check and the plural check read the same values, and a plural message
    is the costliest of all to read.
    """
    reader = _Reader(text)
    parsed = reader.read()
    return parsed, tuple(_blocks(reader, parsed))


def blocks_of(reader: _Reader) -> list[PluralBlock]:
    """The blocks a reader finds in its message, in written order; none if it is invalid."""
    if _has_no_block(reader.text):
        return []
    return _blocks(reader, reader.read())


def _blocks(reader: _Reader, parsed: Parsed) -> list[PluralBlock]:
    """The blocks of a message once read, in written order; none if it is invalid."""
    if any(issue.rule == "I103" for issue in parsed.issues):
        return []
    return sorted(reader.blocks, key=lambda block: block.offset)


def _has_no_block(text: str) -> bool:
    """Whether a message lacks the keyword of every block: plural, select, selectordinal."""
    return "plural" not in text and "select" not in text


class _InvalidMessageError(Exception):
    """The message breaks ICU syntax: reading stops at the first such defect."""

    def __init__(self, offset: int, message: str) -> None:
        super().__init__(message)
        self.issue = SyntaxIssue("I103", f"ICU: {message}", offset)


def _end(pattern: re.Pattern[str], text: str, pos: int) -> int:
    """The index where a run of ``pattern`` starting at ``pos`` ends.

    Every pattern given here matches the empty string, so a match always exists.
    """
    return cast("re.Match[str]", pattern.match(text, pos)).end()


class _Reader:
    """One reading of one message: what it found so far, and where it stands."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.placeholders: list[Placeholder] = []
        self.issues: list[SyntaxIssue] = []
        self.blocks: list[PluralBlock] = []

    def read(self) -> Parsed:
        """Read the whole message."""
        try:
            self.message(0, 0, None, None)
        except _InvalidMessageError as error:
            self.issues.append(error.issue)
        return Parsed(
            tuple(self.placeholders),
            tuple(sorted(self.issues, key=lambda issue: issue.offset)),
        )

    def at(self, pos: int) -> str:
        """The character at ``pos``, or ``""`` past the end."""
        return self.text[pos : pos + 1]

    def skip_white_space(self, pos: int) -> int:
        return _end(_SKIP_WHITE_SPACE, self.text, pos)

    def where(self, offset: int) -> str:
        """The column of ``offset``, and its line once the value spans several."""
        line = self.text.count("\n", 0, offset)
        column = offset - self.text.rfind("\n", 0, offset)
        return f"column {column}" if line == 0 else f"line {line + 1}, column {column}"

    def unclosed_brace(self, offset: int) -> _InvalidMessageError:
        return _InvalidMessageError(offset, f"unclosed brace opened at {self.where(offset)}")

    def unclosed_quote(self, offset: int) -> _InvalidMessageError:
        return _InvalidMessageError(
            offset,
            f"unclosed quote at {self.where(offset)} swallows the rest of the message; "
            "write '' for a literal apostrophe",
        )

    def unexpected(self, char: str, after: str, offset: int) -> _InvalidMessageError:
        return _InvalidMessageError(
            offset, f"unexpected {char!r} after {after} at {self.where(offset)}"
        )

    def message(self, pos: int, depth: int, opening: int | None, parent: str | None) -> int:
        """Read a message from ``pos``: return the index of its closing brace.

        ``opening`` is the index of the brace that opened a nested message, ``None`` at the
        top level, which ends with the text; ``parent`` is the kind of the enclosing block.
        """
        text = self.text
        while (found := _SYNTAX.search(text, pos)) is not None:
            pos = found.start()
            char = text[pos]
            if char == "'":
                pos = self.apostrophe(pos, opening, in_plural=parent in _PLURAL_KINDS)
            elif char == "{":
                pos = self.argument(pos, depth)
            elif opening is not None:
                return pos
            else:
                # ICU4J and FormatJS print a stray brace at the top level, but it is always a
                # typo of the translator.
                raise _InvalidMessageError(
                    pos, f"closing brace at {self.where(pos)} has no opening brace"
                )
        if opening is not None:
            raise self.unclosed_brace(opening)
        return len(text)

    def apostrophe(self, pos: int, opening: int | None, *, in_plural: bool) -> int:
        """Read an apostrophe at ``pos``: return the index after it or after its quote."""
        text = self.text
        following = self.at(pos + 1)
        if following == "'":
            return pos + 2
        if not (following in {"{", "}"} or (following == "#" and in_plural)):
            return pos + 1
        # Glued to a word, a quote before a brace is an elision (`l'{app}`, `dell'{app}`) that
        # ICU turns into literal text; after a space or at the start (`'{literal}'`) it is the
        # deliberate ICU escape.
        quotes_brace = following == "{" and pos > 0 and text[pos - 1].isalpha()
        if quotes_brace:
            name_start = self.skip_white_space(pos + 2)
            name = text[name_start : _end(_NAME, text, name_start)]
            shown = f"{{{name}}}" if name else "{"
            self.issues.append(
                SyntaxIssue(
                    "I106",
                    f"ICU: the apostrophe before {shown} quotes it out of the message; "
                    "write \u2019 (U+2019) or ''",
                    pos,
                )
            )
        search = pos + 2
        while (closing := text.find("'", search)) >= 0:
            if self.at(closing + 1) != "'":
                return closing + 1
            search = closing + 2
        if opening is None and quotes_brace:
            # I106 already names the cause; the rest of the value is literal text, as ICU
            # prints it.
            return len(text)
        raise self.unclosed_quote(pos)

    def argument(self, start: int, depth: int) -> int:
        """Read the argument whose brace is at ``start``: return the index after it."""
        text = self.text
        name_start = self.skip_white_space(start + 1)
        name_end = _end(_NAME, text, name_start)
        name = text[name_start:name_end]
        pos = self.skip_white_space(name_end)
        char = self.at(pos)
        if not char:
            raise self.unclosed_brace(start)
        if not name:
            if char in {"}", ","}:
                raise _InvalidMessageError(start, f"empty argument name at {self.where(start)}")
            raise _InvalidMessageError(
                name_start, f"invalid argument name at {self.where(name_start)}"
            )
        if char == "}":
            self.placeholders.append(Placeholder(name, text[start : pos + 1], start))
            return pos + 1
        if char != ",":
            raise self.unexpected(char, f'argument name "{name}"', pos)
        kind_start = self.skip_white_space(pos + 1)
        kind_end = _end(_NAME, text, kind_start)
        kind = text[kind_start:kind_end]
        pos = self.skip_white_space(kind_end)
        char = self.at(pos)
        if not char:
            raise self.unclosed_brace(start)
        if not kind:
            raise _InvalidMessageError(
                kind_start, f"missing argument type at {self.where(kind_start)}"
            )
        if char == "}":
            if kind in _BLOCK_KINDS:
                raise _InvalidMessageError(start, f"{{{name}, {kind}}} has no branch")
            self.placeholders.append(Placeholder(name, text[start : pos + 1], start))
            return pos + 1
        if char != ",":
            raise self.unexpected(char, f'argument type "{kind}"', pos)
        if kind in _BLOCK_KINDS:
            # The whole block as written would bury the argument in its branches.
            self.placeholders.append(Placeholder(name, f"{{{name}}}", start))
            return self.block(start, name, kind, pos + 1, depth)
        style_end = self.style(pos + 1, start)
        if not text[pos + 1 : style_end].strip(_WHITE_SPACE):
            raise _InvalidMessageError(
                pos, f"empty argument style after the comma at {self.where(pos)}"
            )
        self.placeholders.append(Placeholder(name, text[start : style_end + 1], start))
        return style_end + 1

    def style(self, pos: int, start: int) -> int:
        """Skip the style of the argument opened at ``start``: return its closing brace.

        A style is opaque (a number pattern, a skeleton, a custom formatter's text); only its
        braces and its quotes, where every apostrophe quotes, decide where it ends.
        """
        text = self.text
        depth = 0
        while (found := _SYNTAX.search(text, pos)) is not None:
            pos = found.start()
            char = text[pos]
            if char == "'":
                closing = text.find("'", pos + 1)
                if closing < 0:
                    raise self.unclosed_quote(pos)
                pos = closing + 1
            elif char == "{":
                depth += 1
                pos += 1
            elif depth:
                depth -= 1
                pos += 1
            else:
                return pos
        raise self.unclosed_brace(start)

    def block(self, start: int, name: str, kind: str, pos: int, depth: int) -> int:
        """Read the branches of a block, from after its second comma: return the index after it."""
        text = self.text
        label = f"{{{name}, {kind}}}"
        selectors: list[str] = []
        seen: set[str] = set()
        shift: int | None = 0
        pos = self.skip_white_space(pos)
        if kind in _PLURAL_KINDS and text.startswith(_OFFSET, pos):
            value = _OFFSET_VALUE.match(text, self.skip_white_space(pos + len(_OFFSET)))
            if value is None:
                raise _InvalidMessageError(pos, f"invalid plural offset at {self.where(pos)}")
            shift = _number(value.group())
            pos = value.end()
        while True:
            pos = self.skip_white_space(pos)
            char = self.at(pos)
            if not char:
                raise self.unclosed_brace(start)
            if char == "}":
                break
            selector_start = pos
            pos = _end(_SELECTOR, text, pos)
            selector = text[selector_start:pos]
            self.check_selector(selector, selector_start, kind, label, seen)
            pos = self.skip_white_space(pos)
            char = self.at(pos)
            if not char:
                raise self.unclosed_brace(start)
            if char != "{":
                raise _InvalidMessageError(
                    pos, f'selector "{selector}" is not followed by {{message}}'
                )
            if depth >= MAX_DEPTH:
                raise _InvalidMessageError(pos, f"messages nest deeper than {MAX_DEPTH} levels")
            selectors.append(selector)
            seen.add(selector)
            pos = self.message(pos + 1, depth + 1, pos, kind) + 1
        if not selectors:
            raise _InvalidMessageError(start, f"{label} has no branch")
        if _OTHER not in seen:
            self.issues.append(
                SyntaxIssue(
                    "I202", f'ICU: {label} has no "other" branch, which ICU requires', start
                )
            )
        keywords = tuple(selector for selector in selectors if not selector.startswith("="))
        exact: tuple[int, ...] = ()
        if kind in _PLURAL_KINDS:
            numbers = (_number(selector[1:]) for selector in selectors if selector[0] == "=")
            exact = tuple(number for number in numbers if number is not None)
        self.blocks.append(PluralBlock(name, kind, keywords, start, exact, shift))
        return pos + 1

    def check_selector(
        self, selector: str, offset: int, kind: str, label: str, seen: set[str]
    ) -> None:
        """Raise when a branch selector is missing, invalid for its block, or repeated."""
        if not selector:
            raise _InvalidMessageError(
                offset, f"missing selector before {{message}} at {self.where(offset)}"
            )
        if kind in _PLURAL_KINDS:
            if selector not in _CLDR_CATEGORIES and not _EXACT_MATCH.fullmatch(selector):
                raise _InvalidMessageError(
                    offset,
                    f'{kind} selector "{selector}" is none of zero, one, two, few, many, '
                    "other or =n",
                )
        elif not _NAME.fullmatch(selector):
            raise _InvalidMessageError(offset, f'select selector "{selector}" is not an identifier')
        if selector in seen:
            raise _InvalidMessageError(offset, f'duplicate selector "{selector}" in {label}')
