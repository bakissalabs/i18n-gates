"""The registry of placeholder syntaxes.

A syntax names the module that reads it, ``None`` while this version declares it without
reading it yet; the configuration refuses such a syntax with a clear message.
"""

from __future__ import annotations

from dataclasses import dataclass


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


SYNTAXES: dict[str, Syntax] = {
    syntax.name: syntax
    for syntax in (
        Syntax(
            "printf",
            module=None,
            summary="Java and Android printf: %s, %1$d, %.2f, %%",
        ),
        Syntax(
            "apple-printf",
            module=None,
            summary="Apple format strings: %@, %ld, %lld, %1$@",
        ),
        Syntax(
            "icu",
            module=None,
            summary="ICU MessageFormat: {name}, plural, select, selectordinal",
        ),
        Syntax(
            "go-template",
            module=None,
            summary="Go text/template actions: {{.Name}}, {{if}}…{{end}}",
        ),
        Syntax(
            "i18next",
            module=None,
            summary="i18next interpolation: {{name}}, $t(key)",
        ),
        Syntax(
            "python-brace",
            module=None,
            summary="Python str.format fields: {name}",
        ),
    )
}
