"""Apple format strings: the ``String(format:)`` and ``NSString`` syntax of Foundation.

A specifier is ``%[index$][flags][width][.precision][length]conversion``, with ``%@`` for an
object, and a ``*`` width or precision taking its value from an argument of its own. An
argument resolves to its 1-based index as in printf: ``n$`` names it, otherwise it takes the
next index of a count that ordinary specifiers and their ``*`` advance. The token is that
index, the length and the conversion (``%1$@``, ``%2$ld``): ``%d`` and ``%ld`` read arguments
of different sizes, so a translation that swaps them prints garbage. Conversions that read the
same argument share their spelling: ``%i`` is ``%d``, ``%X`` is ``%x``, ``%D`` is ``%d``.

``%#@name@`` substitutes the variable of a ``.stringsdict`` entry; its token is the
substitution without its index, and it takes an argument like any specifier. ``%%`` is a literal
percent sign. A ``%`` that starts no specifier is printed as it is by Foundation: it is
neither a placeholder nor an issue.
"""

from __future__ import annotations

import re

from i18n_gates.placeholders import Parsed, Placeholder

# Quantifiers are possessive where giving back a digit or a flag can never let the rest match:
# a long run of digits then costs one pass, not a square. `%%` and `%#@name@` come first, so
# that neither reads as a specifier with a `%` or `#` in it.
_PATTERN = (
    r"%%"
    r"|%(?:(?P<variable_index>[0-9]++)\$)?#@(?P<variable>[^\s%@]++)@"
    r"|%(?:(?P<index>[0-9]++)\$)?[-+ #0']*+"
    r"(?P<width>[0-9]++|\*(?:[0-9]++\$)?+)?+"
    r"(?:\.(?P<precision>\*(?:[0-9]++\$)?+|[0-9]*+))?+"
    r"(?P<length>hh|h|ll|l|q|L|z|t|j)?"
    r"(?P<conversion>[@diuxXoOfFeEgGcCsSpaADU])"
)
_SPECIFIER = re.compile(_PATTERN, re.ASCII)
# The same pattern without its groups, which findall then returns whole matches of.
_WRITTEN = re.compile(re.sub(r"\(\?P<\w+>", "(?:", _PATTERN), re.ASCII)

# Synonyms that read the same argument: `q` (quad) is `ll`, and the uppercase forms below only
# change the rendering, or are deprecated spellings of their lowercase.
_LENGTHS = {"q": "ll"}
_CONVERSIONS = {
    "i": "d",
    "D": "d",
    "U": "u",
    "O": "o",
    "X": "x",
    "F": "f",
    "E": "e",
    "G": "g",
    "A": "a",
}


def _index(digits: str) -> str:
    """An explicit index as tokens spell it, without leading zeros."""
    return digits.lstrip("0") or "0"


def specifiers(text: str) -> list[str]:
    """The specifiers of a value as written, in order, ``%%`` included.

    :func:`parse` reads nothing else: two values with the same specifiers have the same
    placeholders, offsets aside, and the same issues, wording and offsets aside.
    """
    return _WRITTEN.findall(text)


def parse(text: str) -> Parsed:
    """Read the Foundation format specifiers of a value."""
    placeholders: list[Placeholder] = []
    ordinary = 0
    for match in _SPECIFIER.finditer(text):
        written = match.group()
        if written == "%%":
            continue
        if match["variable"] is not None:
            if match["variable_index"] is None:
                ordinary += 1
            token = f"%#@{match['variable']}@"
            placeholders.append(Placeholder(token, written, match.start()))
            continue
        # A `*` reads its argument before the value does.
        ordinary += (match["width"] == "*") + (match["precision"] == "*")
        if match["index"] is None:
            ordinary += 1
            index = str(ordinary)
        else:
            index = _index(match["index"])
        length = match["length"] or ""
        length = _LENGTHS.get(length, length)
        conversion = _CONVERSIONS.get(match["conversion"], match["conversion"])
        token = f"%{index}${length}{conversion}"
        placeholders.append(Placeholder(token, written, match.start()))
    return Parsed(tuple(placeholders))
