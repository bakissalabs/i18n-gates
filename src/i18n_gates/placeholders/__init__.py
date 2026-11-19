"""The registry of placeholder syntaxes, and the contract every syntax module fulfils.

A syntax names the module that reads it, ``None`` while this version declares it without
reading it yet; the configuration refuses such a syntax with a clear message. A syntax module
exposes ``parse(text: str) -> Parsed``: the placeholders of a value, in order, and the defects
of the syntax itself. The i18n gate compares placeholders by their ``token``, which two
spellings of the same argument share (``%s`` and ``%1$s``; ``{{ .Name }}`` and
``{{.Name}}``), and shows them as ``text``, as written.

A dialect is a syntax a file declares for itself and the configuration never names: gettext
flags each entry with its format (``#, c-format``, ``#, python-format``), and Flutter's
``gen_l10n`` reads ICU with literal apostrophes. A reader names it in ``Message.syntax``.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple, cast


class Placeholder(NamedTuple):
    """An argument of a value, or an action of a template.

    ``token`` is what translations must share with their source; ``text`` is the placeholder
    as written; ``offset`` is its index in the value, in code points.
    """

    token: str
    text: str
    offset: int


class SyntaxIssue(NamedTuple):
    """A defect of the syntax itself, found while reading a value.

    ``rule`` is the ID of the rule that reports it (I103, I104, I105, I106 or I202);
    ``offset`` is where it starts in the value, in code points.
    """

    rule: str
    message: str
    offset: int


class Parsed(NamedTuple):
    """What a syntax reads in a value."""

    placeholders: tuple[Placeholder, ...]
    issues: tuple[SyntaxIssue, ...] = ()

    @property
    def tokens(self) -> frozenset[str]:
        """The distinct tokens of the value."""
        return frozenset(placeholder.token for placeholder in self.placeholders)


Parser = Callable[[str], Parsed]


@dataclass(frozen=True, slots=True)
class Syntax:
    """A placeholder syntax and the module that reads it."""

    name: str
    module: str | None
    summary: str

    @property
    def available(self) -> bool:
        """Whether this version can read the syntax."""
        return self.module is not None

    def load(self) -> Parser:
        """Import the ``parse`` function of the syntax module."""
        if self.module is None:
            raise LookupError(f"placeholder syntax {self.name!r} has no reader")
        return cast("Parser", importlib.import_module(self.module).parse)


SYNTAXES: dict[str, Syntax] = {
    syntax.name: syntax
    for syntax in (
        Syntax(
            "printf",
            module="i18n_gates.placeholders.printf",
            summary="Java and Android printf: %s, %1$d, %.2f, %%",
        ),
        Syntax(
            "apple-printf",
            module="i18n_gates.placeholders.apple_printf",
            summary="Apple format strings: %@, %ld, %lld, %1$@",
        ),
        Syntax(
            "icu",
            module="i18n_gates.placeholders.icu",
            summary="ICU MessageFormat: {name}, plural, select, selectordinal",
        ),
        Syntax(
            "go-template",
            module="i18n_gates.placeholders.go_template",
            summary="Go text/template actions: {{.Name}}, {{if}}…{{end}}",
        ),
        Syntax(
            "i18next",
            module="i18n_gates.placeholders.i18next",
            summary="i18next interpolation: {{name}}, $t(key)",
        ),
        Syntax(
            "python-brace",
            module="i18n_gates.placeholders.python_brace",
            summary="Python str.format fields: {name}",
        ),
    )
}

#: The syntaxes a file declares for one of its values, which the configuration does not offer.
DIALECTS: dict[str, Syntax] = {
    syntax.name: syntax
    for syntax in (
        Syntax(
            "c-printf",
            module="i18n_gates.placeholders.c_printf",
            summary="C printf, as gettext #, c-format reads it: %s, %ld, %1$s, %zu",
        ),
        Syntax(
            "python-percent",
            module="i18n_gates.placeholders.python_percent",
            summary="Python %-formatting, as gettext #, python-format reads it: %(name)s, %d",
        ),
        Syntax(
            "flutter-icu",
            module="i18n_gates.placeholders.flutter_icu",
            summary="ICU as Flutter gen_l10n reads it by default: apostrophes are literal text",
        ),
    )
}


def lookup(name: str) -> Syntax:
    """A syntax or a dialect, by name."""
    return SYNTAXES.get(name) or DIALECTS[name]
