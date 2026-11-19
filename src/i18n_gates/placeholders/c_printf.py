"""C printf, as GNU gettext checks a ``#, c-format`` entry (``format-c-parse.h``).

A directive is ``%[n$][flags][width][.precision][size]conversion``:

- flags are any of ``-+ #0'`` and glibc's ``I`` (outdigits), which gettext accepts in a
  translation;
- width and precision are digits, or ``*`` or ``*m$``: a star reads an ``int`` argument of its
  own, before the value, and is an argument with a token like any other;
- sizes are ``hh h l ll L q j z Z t``, and C23's ``w8``..``w64`` and ``wf8``..``wf64``;
- conversions are ``d i`` (signed), ``u o x X b`` (unsigned), ``e E f F g G a A`` (floating),
  ``c C s S p n``, and ``%`` and glibc's ``m``, which read no argument;
- ``<PRId64>`` and the other ``<inttypes.h>`` macros of ISO C 99, as xgettext writes them into a
  catalog, stand for a size and a conversion together.

The token is the argument and its type as gettext compares them: the 1-based index (``n$``, or
the next of a count that stars and values advance), then the type, spelled once for every
conversion that reads it. ``%d`` and ``%i`` are a signed ``int`` (``%1$d``), ``%u %o %x %X %b``
an unsigned one (``%1$u``), every floating conversion a ``double`` (``%1$f``, ``%1$Lf`` for a
``long double``), ``%C`` and ``%lc`` a wide character, ``%S`` and ``%ls`` a wide string; the
size is part of the type (``%d`` is not ``%ld``), ``q`` and ``L`` spell ``ll``, and ``Z``
spells ``z``. A star reads a signed ``int``. Flags, width and precision change the rendering and
stay out of the token. ``%%`` and ``%m`` are text.

What gettext's ``msgfmt -c`` refuses, and printf reads garbage or crashes on, is an I105 issue:
a ``%`` that starts no directive, a size that does not apply to its conversion (``%hs``,
``%lf``), argument 0, numbered and unnumbered arguments mixed, an argument read with two types,
and numbered arguments that skip one (``%2$s`` without ``%1$``).
"""

from __future__ import annotations

import re
from typing import NamedTuple

from i18n_gates.placeholders import Parsed, Placeholder, SyntaxIssue
from i18n_gates.placeholders.printf import _bare

# Quantifiers are possessive where giving back a digit or a flag can never let the rest match:
# a long run of digits then costs one pass, not a square. A % that starts no directive matches
# alone; the lookahead captures the start of a directive and the character that broke it.
_SIZE = r"hh|h|ll|l|L|q|j|z|Z|t|wf?(?:8|16|32|64)"
_STAR = r"\*(?:[0-9]++\$)?+"
_DIRECTIVE = re.compile(
    r"%(?:(?P<number>[0-9]++)\$)?(?P<flags>[-+ #0'I]*+)"
    r"(?P<width>\*(?:(?P<width_number>[0-9]++)\$)?+|[0-9]++)?+"
    r"(?:\.(?P<precision>\*(?:(?P<precision_number>[0-9]++)\$)?+|[0-9]*+))?+"
    r"(?:<PRI(?P<macro>[diouxX])(?P<width_macro>MAX|PTR|(?:LEAST|FAST)?(?:8|16|32|64))>"
    rf"|(?P<size>{_SIZE})?+(?P<conversion>[%mdiuoxXbeEfFgGaAcCsSpn]))"
    rf"|%(?=(?P<after>(?:[0-9]++\$)?+[-+ #0'I]*+(?:{_STAR}|[0-9]*+)(?:\.(?:{_STAR}|[0-9]*+))?+"
    rf"(?:<[A-Za-z0-9]*+>?|(?:{_SIZE})?+.?)))",
    re.ASCII,
)

_FLOATING = frozenset("eEfFgGaA")
_UNSIGNED = frozenset("uoxXb")
# Spellings of the same size, and the size each `<inttypes.h>` width stands for.
_SIZES = {"q": "ll", "L": "ll", "Z": "z"}
_MACRO_SIZES = {"MAX": "j", **{f"LEAST{n}": f"w{n}" for n in (8, 16, 32, 64)}}
_MACRO_SIZES |= {f"FAST{n}": f"wf{n}" for n in (8, 16, 32, 64)}
# Larger than the count of directives of any value, for an index too long to convert.
_HUGE = 10**18


class _Argument(NamedTuple):
    """An argument a directive reads, as the checks of numbered arguments need it."""

    label: str
    number: int
    type: str
    written: str
    offset: int


def _size_issue(match: re.Match[str]) -> str | None:
    """Why the size of a directive does not apply to its conversion, if it does not."""
    size, conversion = match["size"], match["conversion"]
    if size is None or conversion in "%mpnCSdiuoxXb":
        return None
    if conversion in "cs" and size == "l":
        return None
    if conversion in _FLOATING and size in ("ll", "L", "q"):
        return None
    return f"'{match.group()}' gives the size '{size}' to %{conversion}, which takes no such size"


def _type(match: re.Match[str]) -> str:
    """The type of the value a directive reads, as tokens spell it; ``""`` for none."""
    macro = match["macro"]
    if macro is not None:
        base = "d" if macro in "di" else "u"
        width = match["width_macro"]
        return _MACRO_SIZES[width] + base if width in _MACRO_SIZES else f"<PRI{base}{width}>"
    conversion = match["conversion"]
    size = match["size"] or ""
    size = _SIZES.get(size, size)
    if conversion in "%m":
        return ""
    if conversion in _FLOATING:
        prefix, base = ("L" if size else ""), "f"
    elif conversion in "cCsS":
        wide = size == "l" or conversion.isupper()
        prefix, base = ("l" if wide else ""), conversion.lower()
    elif conversion == "p":
        prefix, base = "", "p"
    else:
        prefix, base = size, "u" if conversion in _UNSIGNED else conversion.replace("i", "d")
    return prefix + base


class _Reader:
    """Reads the directives of one value, numbering the arguments as printf does."""

    def __init__(self) -> None:
        self.placeholders: list[Placeholder] = []
        self.issues: list[SyntaxIssue] = []
        self.numbered: list[_Argument] = []
        self.sequential = 0
        self.numbering: str | None = None
        self.mixed = False

    def issue(self, message: str, offset: int) -> None:
        self.issues.append(SyntaxIssue("I105", message, offset))

    def directive(self, match: re.Match[str]) -> None:
        written, offset = match.group(), match.start()
        problem = _size_issue(match)
        if problem is not None:
            self.issue(problem, offset)
            return
        explicit = [match["width_number"], match["precision_number"], match["number"]]
        if any(digits is not None and not digits.strip("0") for digits in explicit):
            self.issue(f"'{written}' names argument 0: arguments are numbered from 1", offset)
            return
        value = _type(match)
        # A star reads its `int` before the value does.
        reads = [(match["width"], explicit[0]), (match["precision"], explicit[1])]
        for star, digits in reads:
            if star is not None and star.startswith("*"):
                self.argument(digits, "d", written, offset)
        if value:
            self.argument(explicit[2], value, written, offset)

    def argument(self, digits: str | None, type_: str, written: str, offset: int) -> None:
        if digits is None:
            numbering = "unnumbered"
            self.sequential += 1
            index = str(self.sequential)
        else:
            numbering = "numbered"
            index = digits.lstrip("0")
            # Checking the length first keeps a thousand-digit index from reaching int().
            number = int(index) if len(index) < len(str(_HUGE)) else _HUGE
            self.numbered.append(_Argument(index, number, type_, written, offset))
        if self.numbering is None:
            self.numbering = numbering
        elif numbering != self.numbering and not self.mixed:
            self.mixed = True
            if numbering == "numbered":
                message = f"'{written}' numbers its argument after a directive that does not"
            else:
                message = f"'{written}' takes the next argument after a directive numbering its own"
            self.issue(message + ": C printf cannot mix both", offset)
        self.placeholders.append(Placeholder(f"%{index}${type_}", written, offset))

    def check_numbered(self) -> None:
        """Every numbered argument has one type, and none up to the highest is skipped."""
        if self.mixed:
            return  # the arguments have no consistent numbering to check
        first: dict[str, _Argument] = {}
        conflicting: set[str] = set()
        for argument in self.numbered:
            earlier = first.setdefault(argument.label, argument)
            if earlier.type != argument.type and argument.label not in conflicting:
                conflicting.add(argument.label)
                message = (
                    f"'{argument.written}' reads argument {argument.label} with another type"
                    f" than '{earlier.written}'"
                )
                self.issue(message, argument.offset)
        read = {argument.number for argument in self.numbered}
        missing = 1
        while missing in read:
            missing += 1
        skipping = next((a for a in self.numbered if a.number > missing), None)
        if skipping is not None:
            message = (
                f"'{skipping.written}' reads argument {skipping.label}, but no directive reads"
                f" argument {missing}: numbered arguments must all be read up to the highest"
            )
            self.issue(message, skipping.offset)


def parse(text: str) -> Parsed:
    """Read the C printf directives of a value, as gettext's ``c-format`` does."""
    reader = _Reader()
    for match in _DIRECTIVE.finditer(text):
        if match["after"] is not None:
            reader.issues.append(_bare(text, match.start(), match["after"]))
        else:
            reader.directive(match)
    reader.check_numbered()
    issues = sorted(reader.issues, key=lambda issue: issue.offset)
    return Parsed(tuple(reader.placeholders), tuple(issues))
