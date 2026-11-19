"""Python ``str.format`` fields: the ``string.Formatter`` grammar, as CPython reads it.

A field is ``{field_name!conversion:format_spec}``, where only the braces are required:

- ``field_name`` is an argument, then any number of ``.attribute`` and ``[index]``: ``name``,
  ``0``, ``user.name``, ``items[0]``, or nothing at all for automatic numbering; brackets may
  hold any character but ``]``, and a ``{`` is refused anywhere else in the name;
- ``!conversion`` is ``!r``, ``!s`` or ``!a``, and is followed by ``:`` or by the closing brace;
- ``:format_spec`` runs to the brace that closes the field, counting the braces it opens, and
  may itself hold fields (``{price:{width}.2f}``), one level deep.

``{{`` and ``}}`` are literal braces. The token is the argument, the first part of the field
name: ``{name}`` for ``{name.attr}``, ``{name[0]}`` and ``{name!r:>10}``; an index without its
leading zeros, so ``{0}`` and ``{00}`` share it; and automatic fields take the indexes ``0``,
``1``, ... in order, so ``{} {}`` and ``{1} {0}`` read the same arguments. A field nested in a
format spec is an argument too, with a placeholder of its own.

What makes ``str.format`` raise is an I105 issue: a single ``}``, a ``{`` that is never closed,
a ``{`` inside a field name, an unknown conversion, a malformed attribute or index, automatic
and manual numbering mixed, an index too large for Python, and format specs nested more than
one level deep. The format spec itself is left to the type of the argument, which a catalog
does not know.
"""

from __future__ import annotations

import re

from i18n_gates.placeholders import Parsed, Placeholder, SyntaxIssue

# Each pattern consumes a run in one pass: quantifiers are possessive, and every class excludes
# the character that ends the run, so nothing is ever given back.
_BRACE = re.compile(r"[{}]")
# What ends a field name, or opens brackets that it skips as a whole.
_NAME_END = re.compile(r"[{}:!\[]")
# What ends the argument part of a field name, then each attribute or index after it.
_FIRST_END = re.compile(r"[.\[]")
_REST = re.compile(r"\.(?P<attribute>[^.\[]*+)|\[(?P<item>[^\]]*+)\]")

_CONVERSIONS = frozenset("rsa")
# `PY_SSIZE_T_MAX`, the largest index `str.format` reads.
_MAX_INDEX = 2**63 - 1
# Top-level fields, then the fields of their format specs: `str.format` expands no deeper.
_DEPTH = 2

_UNCLOSED = "unclosed '{' in a format string: write '{{' for a literal brace"
_SINGLE = "single '}' in a format string: write '}}' for a literal brace"


def _index(digits: str) -> int | None:
    """The argument a decimal field name indexes, ``None`` when Python refuses it as too large.

    Python reads any Unicode decimal digit, and ignores leading zeros however many there are.
    """
    start = 0
    while start < len(digits) and int(digits[start]) == 0:
        start += 1
    significant = digits[start:]
    # Checking the length first keeps a thousand-digit index from reaching int().
    if len(significant) > len(str(_MAX_INDEX)):
        return None
    value = int(significant or "0")
    return value if value <= _MAX_INDEX else None


class _Reader:
    """Reads the fields of one value, keeping the numbering state ``str.format`` keeps."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.placeholders: list[Placeholder] = []
        self.issues: list[SyntaxIssue] = []
        self.automatic = 0
        self.numbering: str | None = None

    def issue(self, message: str, offset: int) -> None:
        self.issues.append(SyntaxIssue("I105", message, offset))

    def markup(self, start: int, end: int, depth: int) -> None:
        """Read the literal text and the fields of ``text[start:end]``."""
        text = self.text
        position = start
        while (brace := _BRACE.search(text, position, end)) is not None:
            at = brace.start()
            if at + 1 < end and text[at + 1] == text[at]:
                position = at + 2
            elif text[at] == "}":
                self.issue(_SINGLE, at)
                position = at + 1
            else:
                position = self.field(at, end, depth)

    def field(self, at: int, end: int, depth: int) -> int:
        """Read the field that opens at ``at``; return where the literal text resumes."""
        text = self.text
        position = self._name_end(at + 1, end)
        if position is None:
            self.issue(_UNCLOSED, at)
            return end
        if text[position] == "{":
            found = text[at : position + 1]
            message = f"unexpected '{{' in the name of a format field (found '{found}')"
            self.issue(message + ": write '{{' for a literal brace", at)
            return position  # the inner brace opens the next field
        name = text[at + 1 : position]
        conversion = None
        if text[position] == "!":
            if position + 2 >= end:
                self.issue(_UNCLOSED, at)
                return end
            conversion = text[position + 1]
            position += 2
        after = text[position]
        spec_start = spec_end = position
        nested = False
        if after != "}":
            spec_start = position + 1 if after == ":" else position
            closed = self._spec_end(spec_start, end)
            if closed is None:
                self.issue(_UNCLOSED, at)
                return end
            spec_end, nested = closed
        written = text[at : spec_end + 1]
        self._name(name, written, at)
        if conversion is not None:
            self._conversion(conversion, after, written, at)
        if nested:
            if depth <= 1:
                message = f"'{written}' nests format specs more than one level deep"
                self.issue(message, at)
            else:
                self.markup(spec_start, spec_end, depth - 1)
        return spec_end + 1

    def _name_end(self, start: int, end: int) -> int | None:
        """Where the field name that starts at ``start`` ends, ``None`` if the value ends first.

        The name ends at ``}``, ``:``, ``!`` or ``{``; brackets are skipped as a whole.
        """
        position = start
        while (stop := _NAME_END.search(self.text, position, end)) is not None:
            if stop.group() != "[":
                return stop.start()
            close = self.text.find("]", stop.end(), end)
            if close < 0:
                return None
            position = close + 1
        return None

    def _spec_end(self, start: int, end: int) -> tuple[int, bool] | None:
        """Where the format spec that starts at ``start`` closes, and whether it holds fields."""
        opened = 1
        nested = False
        position = start
        while (brace := _BRACE.search(self.text, position, end)) is not None:
            position = brace.end()
            if brace.group() == "{":
                opened += 1
                nested = True
            else:
                opened -= 1
                if opened == 0:
                    return brace.start(), nested
        return None

    def _name(self, name: str, written: str, at: int) -> None:
        """Record the argument of a field, and the defects of its attributes and indexes."""
        first_end = _FIRST_END.search(name)
        first = name if first_end is None else name[: first_end.start()]
        token = self._argument(first, written, at)
        if token is not None:
            self.placeholders.append(Placeholder(token, written, at))
        rest = name[len(first) :]
        position = 0
        while position < len(rest):
            part = _REST.match(rest, position)
            if part is None:
                message = f"'{written}' follows ']' with a character other than '.' or '['"
                self.issue(message, at)
                return
            if not (part["attribute"] or part["item"]):
                self.issue(f"'{written}' has an empty attribute or index", at)
                return
            position = part.end()

    def _argument(self, first: str, written: str, at: int) -> str | None:
        """The token of a field's argument, checking the numbering ``str.format`` enforces."""
        if not first:
            if self.numbering == "manual":
                message = f"'{written}' is numbered automatically after a field numbered by hand"
                self.issue(message + ": Python refuses to mix both", at)
            self.numbering = self.numbering or "automatic"
            self.automatic += 1
            return f"{{{self.automatic - 1}}}"
        if not first.isdecimal():
            return f"{{{first}}}"
        index = _index(first)
        if index is None:
            self.issue(f"'{written}' has an index larger than Python reads", at)
            return None
        if self.numbering == "automatic":
            message = f"'{written}' is numbered by hand after a field numbered automatically"
            self.issue(message + ": Python refuses to mix both", at)
        self.numbering = self.numbering or "manual"
        return f"{{{index}}}"

    def _conversion(self, conversion: str, after: str, written: str, at: int) -> None:
        if after not in ":}":
            message = f"'{written}' follows '!{conversion}' with '{after}' where Python expects"
            self.issue(message + " ':' or '}'", at)
        elif conversion not in _CONVERSIONS:
            message = f"'{written}' has an unknown conversion '!{conversion}'"
            self.issue(message + ": Python knows !r, !s and !a", at)


def parse(text: str) -> Parsed:
    """Read the ``str.format`` fields of a value."""
    reader = _Reader(text)
    reader.markup(0, len(text), _DEPTH)
    return Parsed(tuple(reader.placeholders), tuple(reader.issues))
