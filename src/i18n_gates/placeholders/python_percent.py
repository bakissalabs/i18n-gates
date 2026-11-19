"""Python ``%``-formatting, the dialect of a gettext ``#, python-format`` entry.

A specifier is ``%[(key)][flags][width][.precision][length]conversion``, as CPython reads it
(``unicode_format_arg_parse``) and gettext checks it (``format-python.c``):

- ``(key)`` names an entry of the mapping the value is formatted with; it holds any character,
  parentheses included as long as they balance: ``%(total (net))s`` reads ``total (net)``;
- flags are any of ``-+ #0``; width and precision are digits, or ``*``, which reads an ``int``
  of its own from the tuple, before the value;
- a length ``h``, ``l`` or ``L`` is read and ignored, one letter only;
- conversions are ``s r a`` (any object, through ``str``, ``repr`` or ``ascii``), ``d i u o x
  X`` (a number), ``e E f F g G`` (a float) and ``c`` (a character); ``%%`` is a literal
  percent sign, and only when nothing stands between its two signs.

The token is the argument and the type gettext's ``msgfmt -c`` compares, so that a catalog this
gate accepts also compiles: the key (``%(name)s``), or for an unnamed specifier its position in
the tuple (``%1$d``, which a star advances too). gettext types ``s r a`` alike, ``d i u o x X``
alike, the floating conversions alike and ``c`` apart, and refuses a translation that changes
the type of an argument: ``%(count)d`` and ``%(count)s`` are different tokens. An unnamed
``%.0s`` reads its argument and prints nothing: a plural form that leaves the number out of a
tuple still has to consume it, and gettext lets that ``%.0s`` stand for any type. It takes its
position and is no placeholder.

What makes the ``%`` operator raise is an I105 issue: a ``%`` that starts no specifier (``100%``,
``%y``, ``%5%``), a key that is never closed, a ``*`` after a key, and named and unnamed
specifiers mixed, since Python formats a value with either a mapping or a tuple.
"""

from __future__ import annotations

import re

from i18n_gates.placeholders import Parsed, Placeholder, SyntaxIssue
from i18n_gates.placeholders.printf import _bare

# What follows a `%` and its key. Quantifiers are possessive where giving back a digit or a flag
# can never let the rest match: a long run of digits then costs one pass, not a square. When no
# specifier follows, the empty lookahead matches instead, and captures the start of a specifier
# and the character that broke it, to quote in its message.
_SPECIFIER = re.compile(
    r"(?P<flags>[-+ #0]*+)(?P<width>\*|[0-9]++)?+(?:\.(?P<precision>\*|[0-9]*+))?+"
    r"[hlL]?+(?P<conversion>[sradiuoxXeEfFgGc])"
    r"|(?=(?P<after>[-+ #0]*+(?:\*|[0-9]*+)(?:\.(?:\*|[0-9]*+))?+[hlL]?+.?))",
    re.ASCII,
)
_PARENTHESIS = re.compile(r"[()]")

# The types gettext tells apart, each spelled by one conversion.
_TYPES = {
    **dict.fromkeys("sra", "s"),
    **dict.fromkeys("diuoxX", "d"),
    **dict.fromkeys("eEfFgG", "f"),
    "c": "c",
}
_BOTH = ": Python formats a value with a mapping or with a tuple, never both"


def _key_end(text: str, start: int) -> int | None:
    """The ``)`` that closes the key opened before ``start``, balancing parentheses."""
    depth = 1
    for parenthesis in _PARENTHESIS.finditer(text, start):
        depth += 1 if parenthesis.group() == "(" else -1
        if depth == 0:
            return parenthesis.start()
    return None


class _Reader:
    """Reads the specifiers of one value, counting the positions of the tuple."""

    def __init__(self) -> None:
        self.placeholders: list[Placeholder] = []
        self.issues: list[SyntaxIssue] = []
        self.position = 0
        self.named: bool | None = None
        self.mixed = False

    def issue(self, message: str, offset: int) -> None:
        self.issues.append(SyntaxIssue("I105", message, offset))

    def specifier(self, key: str | None, match: re.Match[str], written: str, at: int) -> None:
        conversion, precision = match["conversion"], match["precision"]
        stars = (match["width"] == "*") + (precision == "*")
        token = _TYPES[conversion]
        self.mode(named=key is not None, written=written, at=at)
        if key is not None:
            if stars:
                message = f"'{written}' reads a width or precision from '*' after a mapping key"
                self.issue(message + _BOTH, at)
            self.placeholders.append(Placeholder(f"%({key}){token}", written, at))
            return
        # A star reads its `int` before the value does.
        for _ in range(stars):
            self.position += 1
            self.placeholders.append(Placeholder(f"%{self.position}$d", written, at))
        self.position += 1
        # `%.0s` reads its argument and prints nothing: it only fills a position of the tuple.
        if not (conversion in "sra" and precision and not precision.strip("0")):
            self.placeholders.append(Placeholder(f"%{self.position}${token}", written, at))

    def mode(self, *, named: bool, written: str, at: int) -> None:
        """Note whether a specifier is named, reporting the first that breaks the mode."""
        if self.named is None:
            self.named = named
        elif named != self.named and not self.mixed:
            self.mixed = True
            if named:
                message = f"'{written}' has a mapping key after a specifier without one"
            else:
                message = f"'{written}' has no mapping key after a specifier with one"
            self.issue(message + _BOTH, at)


def parse(text: str) -> Parsed:
    """Read the ``%``-formatting specifiers of a value."""
    reader = _Reader()
    position = 0
    while (at := text.find("%", position)) >= 0:
        position = at + 1
        if text.startswith("%", position):
            position += 1
            continue
        key = None
        if text.startswith("(", position):
            close = _key_end(text, position + 1)
            if close is None:
                # Everything after is inside the key: there is nothing more to read.
                message = "'%(' opens a mapping key that no ')' closes"
                reader.issue(message + ": write %% for a literal percent sign", at)
                break
            key = text[position + 1 : close]
            position = close + 1
        # The lookahead alternative matches where no specifier does: the first match is here.
        match = next(_SPECIFIER.finditer(text, position))
        if match["after"] is not None:
            # Python reads the character that breaks the specifier as its conversion.
            fragment = text[at + 1 : position] + match["after"]
            reader.issues.append(_bare(text, at, fragment))
            position = at + 1 + len(fragment)
            continue
        position = match.end()
        reader.specifier(key, match, text[at:position], at)
    return Parsed(tuple(reader.placeholders), tuple(reader.issues))
