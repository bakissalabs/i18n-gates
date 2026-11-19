"""i18next interpolation and nesting: ``{{name}}``, ``{{- name}}``, ``$t(key)``.

Values are read the way i18next's ``Interpolator`` (v21 and later, default options) reads them:

- ``{{(.+?)}}`` is an interpolation, and ``{{-(.+?)}}`` an unescaped one, matched first. The
  match stops at the first ``}}`` and never crosses a line break, since JavaScript's ``.`` stops
  there. The argument is the text inside, trimmed, up to the first ``,`` (the format separator):
  ``{{ name }}``, ``{{- name}}`` and ``{{name, uppercase}}`` all pass ``name``, which is the
  token; a dotted ``{{user.name}}`` keeps its path. An empty name passes nothing.
- ``$t(key)``, ``$t(key, uppercase)`` and ``$t(key, {"count": {{n}}})`` nest the value of
  another key, whose name is the token ``$t(key)``. The body follows i18next's nesting regexp:
  plain characters, quoted strings, and one level of parentheses. The key ends at the first
  ``,`` when the body holds no ``{…}`` options, and before ``, {`` when it does. An
  interpolation inside the options is an argument of the value too: i18next fills it in before
  it nests.

i18next renders anything else as text: a ``{{`` without its ``}}`` is not an error, and the
argument it loses is reported as missing anyway. The syntax therefore reports no issue.
"""

from __future__ import annotations

import re

from i18n_gates.placeholders import Parsed, Placeholder

# JavaScript's "." matches anything but these line terminators.
_ANY = r"[^\n\r\u2028\u2029]"
_UNESCAPED = re.compile(r"\{\{-(" + _ANY + r"+?)\}\}")
_INTERPOLATION = re.compile(r"\{\{(" + _ANY + r"+?)\}\}")
# i18next's nesting regexp: each alternative starts with a different character, so there is
# one way to split a body and no exponential backtracking on an unclosed $t(.
_NESTING = re.compile(
    r"""\$t\(((?:[^()"']|"[^"]*"|'[^']*'|\((?:[^()"']|"[^"]*"|'[^']*')*\))*?)\)"""
)
_OPTIONS = re.compile(r"\{.*\}", re.DOTALL)
_OPTIONS_START = re.compile(r",[ ]*\{")


def parse(text: str) -> Parsed:
    """Read the interpolations and nestings of an i18next value."""
    placeholders: list[Placeholder] = []
    # The unescaped pass runs first and replaces what it reads; the escaped pass then reads
    # the rest. A match that would span an unescaped value names an argument that depends on
    # that value at runtime, which is no argument of the text.
    unescaped: list[tuple[int, int]] = []
    masked = list(text)
    for match in _UNESCAPED.finditer(text):
        _interpolation(text, match, placeholders)
        start, end = match.span()
        unescaped.append((start, end))
        masked[start:end] = " " * (end - start)
    for match in _INTERPOLATION.finditer("".join(masked)):
        if not any(start < match.end() and match.start() < end for start, end in unescaped):
            _interpolation(text, match, placeholders)
    for match in _NESTING.finditer(text):
        key = _nested_key(match[1])
        if key:
            placeholders.append(Placeholder(f"$t({key})", match[0], match.start()))
    placeholders.sort(key=lambda placeholder: placeholder.offset)
    return Parsed(tuple(placeholders))


def _interpolation(text: str, match: re.Match[str], placeholders: list[Placeholder]) -> None:
    name = match[1].strip().partition(",")[0].strip()
    if name:
        written = text[match.start() : match.end()]
        placeholders.append(Placeholder(name, written, match.start()))


def _nested_key(body: str) -> str:
    """The key a nesting body names, as ``Interpolator.nest`` splits it."""
    if _OPTIONS.search(body):
        options_end = body.rfind("}") + 1
        return _OPTIONS_START.split(body[:options_end], maxsplit=1)[0].strip()
    return body.partition(",")[0].strip()
