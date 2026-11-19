"""Java and Android printf: the ``java.util.Formatter`` syntax.

A specifier is ``%[argument_index$|<][flags][width][.precision]conversion``. Each argument
resolves to its 1-based index the way ``Formatter`` does: ``n$`` names it, ``<`` reuses the
previous one, and an ordinary specifier takes the next index of a count that only ordinary
specifiers advance. The token is that index and the lowercased conversion (``%1$s``, ``%2$tY``),
so ``%s %d`` and ``%2$d … %1$s`` share their tokens while ``%1$s`` and ``%1$d`` do not; flags,
width and precision change the rendering, not the argument, and stay out of the token. ``%%``
and ``%n`` are text, not arguments.

A ``%`` that does not start a valid specifier makes ``String.format`` throw: it is an I105
issue, and a specifier that cannot name its argument is one too.
"""

from __future__ import annotations

import re

from i18n_gates.placeholders import Parsed, Placeholder, SyntaxIssue

# The pattern of `java.util.Formatter`. Quantifiers are possessive where giving back a digit or
# a flag can never let the rest match: a long run of digits then costs one pass, not a square.
# A % that starts no specifier matches alone; the lookahead captures what follows it, the start
# of a specifier and the character that broke it, to quote in its message.
_PATTERN = (
    r"%(?:(?P<index>[0-9]++)\$)?(?P<flags>[-#+ 0,(<]*+)(?P<width>[0-9]++)?"
    r"(?P<precision>\.[0-9]++)?+"
    r"(?P<date>[tT])?(?P<conversion>[a-zA-Z%])"
    r"|%(?=(?P<after>(?:[0-9]++\$)?+[-#+ 0,(<]*+[0-9]*+(?:\.[0-9]++)?+.?))"
)
_SPECIFIER = re.compile(_PATTERN, re.ASCII)
# The same pattern without its groups, which findall then returns whole matches of.
_WRITTEN = re.compile(re.sub(r"\(\?P<\w+>", "(?:", _PATTERN), re.ASCII)

_ARGUMENTS = frozenset("bBhHsScCdoxXeEfgGaA")
_DATE_TIME = frozenset("HIklMSLNpzZsQBbhAaCYyjmdeRTrDFc")
_MAX_INDEX = 2**31 - 1

_BARE = "bare % in a formatted string: write %% for a literal percent sign"


def _bare(text: str, offset: int, after: str) -> SyntaxIssue:
    """The issue of a % that starts no specifier, quoting what follows it."""
    fragment = "%" + after
    if offset + len(fragment) == len(text):
        detail = f"the value ends with '{fragment}'"
    else:
        detail = f"found '{fragment}'"
    return SyntaxIssue("I105", f"{_BARE} ({detail})", offset)


def _conversion(match: re.Match[str]) -> str | None:
    """The conversion as tokens spell it, ``""`` for text, ``None`` for one Formatter refuses."""
    conversion = match["conversion"]
    if match["date"] is not None:
        return "t" + conversion if conversion in _DATE_TIME else None
    if conversion in "%n":
        # Formatter pads a literal percent sign and nothing else, and refuses any other flag or
        # a precision: `50 % %s` throws, where the translator meant a percent sign.
        flags, width = match["flags"], match["width"]
        padded = conversion == "%" and flags == "-" and width is not None
        plain = flags == "" and (width is None or conversion == "%")
        return "" if (plain or padded) and match["precision"] is None else None
    if conversion in _ARGUMENTS:
        return conversion.lower()
    return None


def _explicit_index(digits: str) -> int | None:
    """The argument an ``n$`` names, ``None`` when ``Formatter`` refuses the index."""
    digits = digits.lstrip("0")
    # Checking the length first keeps a thousand-digit index from reaching int().
    if not digits or len(digits) > 10 or int(digits) > _MAX_INDEX:
        return None
    return int(digits)


def specifiers(text: str) -> list[str]:
    """The specifiers of a value as written, in order, ``%%`` included.

    :func:`parse` reads nothing else: two values with the same specifiers have the same
    placeholders, offsets aside, and the same issues, wording and offsets aside.
    """
    return _WRITTEN.findall(text)


def parse(text: str) -> Parsed:
    """Read the ``java.util.Formatter`` specifiers of a value."""
    placeholders: list[Placeholder] = []
    issues: list[SyntaxIssue] = []
    ordinary = 0
    previous: int | None = None
    for match in _SPECIFIER.finditer(text):
        offset = match.start()
        if match["after"] is not None:
            issues.append(_bare(text, offset, match["after"]))
            continue
        written = match.group()
        conversion = _conversion(match)
        if conversion is None:
            issues.append(SyntaxIssue("I105", f"{_BARE} (found '{written}')", offset))
            continue
        if not conversion:
            continue
        if "<" in match["flags"]:
            if previous is None:
                message = f"'{written}' reuses the previous argument, and none precedes it"
                issues.append(SyntaxIssue("I105", message, offset))
                continue
            index = previous
        elif match["index"] is not None:
            explicit = _explicit_index(match["index"])
            if explicit is None:
                message = f"'{written}' names no argument: indexes run from 1 to {_MAX_INDEX}"
                issues.append(SyntaxIssue("I105", message, offset))
                continue
            index = explicit
        else:
            ordinary += 1
            index = ordinary
        previous = index
        placeholders.append(Placeholder(f"%{index}${conversion}", written, offset))
    return Parsed(tuple(placeholders), tuple(issues))
