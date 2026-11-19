"""Load a configured surface: find its files, read its catalogs, learn the locales it serves.

A file that cannot be read becomes a G001 finding and an empty input a G002 finding, so that
the checks only ever see catalogs that were actually read, and a surface that read nothing
fails instead of passing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from i18n_gates import config, files, locales
from i18n_gates.formats import FORMATS, Format, ParseError, SourceFile
from i18n_gates.gates import Project
from i18n_gates.model import Catalog, Finding, Location, PluralFamily, group_plural_suffixes


@dataclass(frozen=True, slots=True)
class DeclaredLocale:
    """A locale the surface says it serves, and where it says so."""

    tag: str
    location: Location


@dataclass(slots=True)
class Surface:
    """A surface once read: its catalogs by locale and the locales it declares.

    ``declared`` is ``None`` when the configuration lists no locales, in which case the
    catalogs found are the locales served. ``i18n`` holds the settings every surface shares.
    """

    settings: config.Surface
    i18n: config.I18n
    source_locale: str
    format: Format
    catalogs: dict[str, Catalog] = field(default_factory=dict)
    declared: list[DeclaredLocale] | None = None
    findings: list[Finding] = field(default_factory=list)

    @property
    def name(self) -> str:
        """The surface name."""
        return self.settings.name

    @property
    def syntax(self) -> str | None:
        """The placeholder syntax of the surface: configured, or else the format's own."""
        return self.settings.placeholders or self.format.placeholders

    @property
    def source(self) -> Catalog | None:
        """The catalog of the source locale, if it was read."""
        return self.catalogs.get(self.source_locale)

    def served_locales(self) -> list[str]:
        """The locales the surface serves: declared, or else found."""
        if self.declared is not None:
            return sorted({locale.tag for locale in self.declared} | {self.source_locale})
        return sorted(self.catalogs)

    def report(self, finding: Finding) -> None:
        """Record a finding of this surface."""
        self.findings.append(finding)


def load(settings: config.Surface, i18n: config.I18n, project: Project) -> Surface:
    """Read every catalog of a surface."""
    source_locale = settings.source_locale or i18n.source_locale
    if source_locale is None:
        raise AssertionError("the configuration guarantees a source locale")
    surface = Surface(settings, i18n, source_locale, FORMATS[settings.format])
    config_location = Location(project.config_file)
    matched: set[str | None] = set()
    for pattern in settings.files:
        placeholder = files.placeholder_of(pattern)
        for match in files.expand(project.root, pattern):
            try:
                locale = _locale_of(match.token, placeholder, source_locale)
            except locales.LocaleError as error:
                surface.report(
                    Finding(
                        "G001",
                        f"the folder does not name a valid locale: {error}",
                        Location(match.path),
                        surface=surface.name,
                    )
                )
                continue
            if not isinstance(locale, _Skip):
                matched.add(locale)
                _read(surface, project, match.path, locale)
    if not matched:
        patterns = ", ".join(f'"{pattern}"' for pattern in settings.files)
        surface.report(
            Finding(
                "G002",
                f'surface "{surface.name}": no catalog matches {patterns}',
                config_location,
                surface=surface.name,
            )
        )
    elif _lacks_source(matched, surface):
        surface.report(
            Finding(
                "G002",
                f'surface "{surface.name}": no catalog for the source locale {source_locale}',
                config_location,
                surface=surface.name,
                locale=source_locale,
            )
        )
    if surface.format.implicit_plurals:
        _group_plurals(surface)
    if surface.format.plain_is_other:
        _plain_as_other(surface)
    surface.declared = _declared_locales(surface, project)
    return surface


def _lacks_source(matched: set[str | None], surface: Surface) -> bool:
    """Whether the files read hold no catalog of the source locale.

    A multi-locale file names its locales inside: a String Catalog whose ``sourceLanguage``
    is not the configured source locale would otherwise check nothing. A file that could not
    be read at all is reported once, by its G001.
    """
    if None not in matched:
        return surface.source_locale not in matched
    return bool(surface.catalogs) and surface.source_locale not in surface.catalogs


class _Skip:
    """Marks a matched file that is not a catalog."""


_SKIP = _Skip()


def _locale_of(
    token: str | None, placeholder: str | None, source_locale: str
) -> str | _Skip | None:
    """The locale a file path names: ``None`` for a multi-locale file."""
    if token is None:
        return None
    if placeholder == "android":
        # A malformed b+ qualifier raises: such a folder can only be meant as a locale.
        outcome = locales.from_android_qualifier(token)
        if outcome is locales.AndroidFolder.SOURCE:
            return source_locale
        if outcome is locales.AndroidFolder.IGNORED:
            return _SKIP
        return outcome
    try:
        return locales.normalize(token)
    except locales.LocaleError:
        # A file the pattern matches but whose name is not a locale (a schema, an index)
        # is not a catalog; declared locales still catch a misspelled catalog name.
        return _SKIP


def _read(surface: Surface, project: Project, path: str, locale: str | None) -> None:
    try:
        data = files.read_bytes(project.root, path)
        is_source = locale == surface.source_locale
        catalogs = surface.format.load_reader()(SourceFile(path, data, locale, is_source))
    except (files.FileReadError, ParseError) as error:
        surface.report(
            Finding(
                "G001",
                error.message,
                Location(path, error.line, error.column),
                surface=surface.name,
                locale=locale,
            )
        )
        return
    for catalog in catalogs:
        for finding in catalog.findings:
            surface.report(replace(finding, surface=surface.name))
        if catalog.is_empty():
            surface.report(
                Finding(
                    "G002",
                    f"no key in the {catalog.locale} catalog",
                    Location(catalog.path),
                    surface=surface.name,
                    locale=catalog.locale,
                )
            )
        _merge(surface, catalog)


def _merge(surface: Surface, catalog: Catalog) -> None:
    """Add a catalog to its locale, which several files may share."""
    existing = surface.catalogs.get(catalog.locale)
    if existing is None:
        surface.catalogs[catalog.locale] = catalog
        return
    for key, message in catalog.messages.items():
        if key in existing.messages:
            first = existing.messages[key].location
            surface.report(
                Finding(
                    "I004",
                    f'"{key}" is also defined in {first.path} on line {first.line}',
                    message.location,
                    surface=surface.name,
                    locale=catalog.locale,
                    key=key,
                )
            )
        else:
            existing.messages[key] = message
    for key, family in catalog.families.items():
        if key in existing.families:
            first = existing.families[key].location
            surface.report(
                Finding(
                    "I004",
                    f'"{key}" is also defined in {first.path} on line {first.line}',
                    family.location,
                    surface=surface.name,
                    locale=catalog.locale,
                    key=key,
                )
            )
        else:
            existing.families[key] = family
    existing.optional |= catalog.optional
    existing.aliases |= catalog.aliases


def _group_plurals(surface: Surface) -> None:
    source = surface.source
    known: frozenset[str] = frozenset()
    if source is not None:
        group_plural_suffixes(source, frozenset())
        known = frozenset(source.families)
    for locale, catalog in surface.catalogs.items():
        if locale != surface.source_locale:
            group_plural_suffixes(catalog, known)


def _plain_as_other(surface: Surface) -> None:
    """Read a plain translation of a plural source as the ``other`` form of that family."""
    source = surface.source
    if source is None:
        return
    for catalog in surface.catalogs.values():
        if catalog is source:
            continue
        for key in sorted(source.families.keys() & catalog.messages.keys()):
            message = catalog.messages.pop(key)
            catalog.families[key] = PluralFamily(key, {"other": message}, message.location)


def _declared_locales(surface: Surface, project: Project) -> list[DeclaredLocale] | None:
    declared = surface.settings.locales
    if declared is None:
        return None
    if isinstance(declared, tuple):
        where = Location(project.config_file)
        return [DeclaredLocale(tag, where) for tag in declared]
    path = declared.from_
    try:
        text = files.read_text(project.root, path)
    except files.FileReadError as error:
        surface.report(
            Finding(
                "G001",
                f"cannot read the locales of surface {surface.name!r}: {error.message}",
                Location(path, error.line, error.column),
                surface=surface.name,
            )
        )
        return None
    try:
        found = locales.locales_in_code(text, re.compile(declared.pattern))
    except locales.LocaleError as error:
        surface.report(
            Finding(
                "G001",
                f"invalid locale in the locales of surface {surface.name!r}: {error}",
                Location(path, error.line, error.column),
                surface=surface.name,
            )
        )
        return None
    if not found:
        surface.report(
            Finding(
                "G002",
                f"no locale matches the pattern of surface {surface.name!r}",
                Location(path),
                surface=surface.name,
            )
        )
        return None
    return [DeclaredLocale(item.tag, Location(path, item.line, item.column)) for item in found]
