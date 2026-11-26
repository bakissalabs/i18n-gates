"""The registry of catalog formats.

A format names its reader as ``"module:function"``; ``None`` marks a format this version
declares but cannot read yet, which the configuration refuses with a clear message. A reader
takes a :class:`SourceFile` and returns its catalogs (several for a multi-locale file), or
raises :class:`ParseError` when the file cannot be read at all.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from i18n_gates.model import Catalog


@dataclass(frozen=True, slots=True)
class SourceFile:
    """A file handed to a reader.

    ``data`` is the raw content: each format knows its encodings. ``locale`` is the locale its
    path names, or ``None`` for a multi-locale file. ``is_source`` tells whether that locale is
    the source locale of the surface: a gettext catalog shows its ``msgid`` for an entry it
    does not translate, which is the source text, and a missing translation anywhere else.
    """

    path: str
    data: bytes
    locale: str | None
    is_source: bool = False


class ParseError(Exception):
    """A file that a reader cannot read, with where it stopped."""

    def __init__(self, message: str, line: int | None = None, column: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column


Reader = Callable[[SourceFile], list[Catalog]]


@dataclass(frozen=True, slots=True)
class Format:
    """A catalog format.

    ``multi_locale`` formats hold every locale in one file, so their ``files`` pattern takes no
    locale placeholder. ``implicit_plurals`` formats write plural forms as ``key.<category>``
    keys, which the loader gathers into families. ``placeholders`` is the default argument
    syntax, ``None`` when the format has none of its own. In a ``plain_is_other`` format, a
    message without plural forms is the ``other`` form of its plural (go-i18n): a translation
    that writes only that form of a plural source is read as a family.

    ``template`` is the extension of the files that hold the source text without naming a
    locale (gettext ``.pot``): a pattern of such files takes no placeholder, and the file is
    read as the catalog of the source locale.
    """

    name: str
    reader: str | None
    multi_locale: bool = False
    implicit_plurals: bool = False
    placeholders: str | None = None
    plain_is_other: bool = False
    template: str | None = None

    def is_template(self, pattern: str) -> bool:
        """Whether a ``files`` pattern names templates of this format."""
        return self.template is not None and pattern.endswith(self.template)

    @property
    def available(self) -> bool:
        """Whether this version can read the format."""
        return self.reader is not None

    def load_reader(self) -> Reader:
        """Import the reader function."""
        if self.reader is None:
            raise LookupError(f"format {self.name!r} has no reader")
        module, _, function = self.reader.partition(":")
        return cast("Reader", getattr(importlib.import_module(module), function))


FORMATS: dict[str, Format] = {
    format_.name: format_
    for format_ in (
        Format(
            "json",
            reader="i18n_gates.formats.json:read",
            implicit_plurals=True,
        ),
        Format(
            "android-strings",
            reader="i18n_gates.formats.android:read",
            placeholders="printf",
        ),
        Format(
            "xcstrings",
            reader="i18n_gates.formats.xcstrings:read",
            multi_locale=True,
            placeholders="apple-printf",
        ),
        Format(
            "strings",
            reader="i18n_gates.formats.strings:read",
            placeholders="apple-printf",
        ),
        Format(
            "stringsdict",
            reader="i18n_gates.formats.stringsdict:read",
            placeholders="apple-printf",
        ),
        Format(
            "i18next",
            reader="i18n_gates.formats.i18next:read",
            placeholders="i18next",
        ),
        Format(
            "arb",
            reader="i18n_gates.formats.arb:read",
            placeholders="icu",
        ),
        Format(
            "go-i18n-toml",
            reader="i18n_gates.formats.go_i18n:read",
            placeholders="go-template",
            plain_is_other=True,
        ),
        Format(
            "po",
            reader="i18n_gates.formats.po:read",
            template=".pot",
        ),
    )
}
