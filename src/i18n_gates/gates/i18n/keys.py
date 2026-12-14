"""Key parity: every locale has exactly the keys of the source locale.

I001 missing and I002 orphan keys, I003 empty values, I005 locales declared but not found (or
found but not declared), I006 partial namespaces. I004 duplicates are found while reading.
"""

from __future__ import annotations

import operator
from collections.abc import Iterator

from i18n_gates import config, files, locales
from i18n_gates.gates.i18n.loader import Surface
from i18n_gates.gates.i18n.patterns import KeyPattern
from i18n_gates.model import Catalog, Finding, Location

#: The rules this module and the loader report.
RULES = ("G001", "G002", "I001", "I002", "I003", "I004", "I005", "I006")

#: How many missing keys an I006 message names before eliding the rest.
_NAMED_KEYS = 3
_VALUE = operator.itemgetter(1)


def check(surface: Surface) -> Iterator[Finding]:
    """Check the keys and values of one surface."""
    yield from _empty_values(surface)
    yield from _declared_locales(surface)
    source = surface.source
    if source is None:
        return
    partials = [
        (KeyPattern(spec.keys), frozenset(spec.locales)) for spec in surface.settings.partial
    ]
    for locale, catalog in sorted(surface.catalogs.items()):
        if locale != surface.source_locale:
            yield from _parity(surface, source, catalog, partials)


def check_same_locales(surfaces: list[Surface], config_file: str) -> Iterator[Finding]:
    """I005 across surfaces: every surface serves the locales any other one serves.

    Tags compare the way catalogs resolve: ``es`` serves ``es-ES``, and a surface serving
    ``es-ES`` serves ``es``.
    """
    served = {surface.name: set(surface.served_locales()) for surface in surfaces}
    for surface in surfaces:
        own = served[surface.name]
        for locale in sorted(set().union(*served.values()) - own):
            if _serves(own, locale):
                continue
            others = ", ".join(sorted(name for name, tags in served.items() if locale in tags))
            yield Finding(
                "I005",
                f'surface "{surface.name}" does not serve {locale}, which {others} serves',
                Location(config_file),
                surface=surface.name,
                locale=locale,
            )


def _serves(tags: set[str], locale: str) -> bool:
    return locales.resolve(locale, tags) is not None or any(
        locale in locales.lookup_chain(tag) for tag in tags
    )


def _parity(
    surface: Surface,
    source: Catalog,
    catalog: Catalog,
    partials: list[tuple[KeyPattern, frozenset[str]]],
) -> Iterator[Finding]:
    locale = catalog.locale
    present = catalog.keys
    source_keys = source.keys
    optional: set[str] = set(source.optional)
    for pattern, translating in partials:
        if locale in translating:
            continue
        keys = sorted(key for key in source_keys if pattern.matches(key))
        optional.update(keys)
        yield from _partial(surface, catalog, pattern, keys, present)
    for key in sorted(source_keys - present - catalog.aliases - optional):
        yield Finding(
            "I001",
            f'"{key}" is missing from {locale} ({surface.shown(catalog.path)})',
            source.place_of(key),
            surface=surface.name,
            locale=locale,
            key=key,
        )
    for key in sorted(present - source_keys - source.aliases):
        yield Finding(
            "I002",
            f'"{key}" is not in the source locale {source.locale}',
            catalog.place_of(key),
            surface=surface.name,
            locale=locale,
            key=key,
        )


def _partial(
    surface: Surface, catalog: Catalog, pattern: KeyPattern, keys: list[str], present: set[str]
) -> Iterator[Finding]:
    """I006: a locale outside a partial namespace omits all of its keys or none."""
    translated = [key for key in keys if key in present]
    if not translated or len(translated) == len(keys):
        return
    missing = [key for key in keys if key not in present]
    named = ", ".join(f'"{key}"' for key in missing[:_NAMED_KEYS])
    more = f" and {len(missing) - _NAMED_KEYS} more" if len(missing) > _NAMED_KEYS else ""
    first = min((catalog.location_of(key) for key in translated), key=Location.sort_key)
    yield Finding(
        "I006",
        f"{pattern} is partly translated in {catalog.locale} ({len(translated)} of "
        f"{len(keys)} keys): translate all or none; missing {named}{more}",
        first,
        surface=surface.name,
        locale=catalog.locale,
        key=", ".join(pattern.patterns),
    )


def _empty_values(surface: Surface) -> Iterator[Finding]:
    for locale, catalog in sorted(surface.catalogs.items()):
        messages = list(catalog.messages.values())
        for family in catalog.families.values():
            messages.extend(family.forms.values())
        if "" not in map(str.strip, map(_VALUE, messages)):
            continue  # no blank value: tested at C speed, the common case
        for message in messages:
            if not message.value.strip():
                yield Finding(
                    "I003",
                    f'"{message.key}" is empty',
                    message.value_place,
                    surface=surface.name,
                    locale=locale,
                    key=message.key,
                )


def _declared_locales(surface: Surface) -> Iterator[Finding]:
    """I005: the locales a surface declares and the catalogs it has are the same."""
    if surface.declared is None:
        return
    found = surface.catalogs.keys()
    served: set[str] = {surface.source_locale}
    for declared in surface.declared:
        catalog_locale = locales.resolve(declared.tag, found)
        if catalog_locale is not None:
            served.add(catalog_locale)
            continue
        if declared.tag == surface.source_locale:
            continue  # its absence is already a G002
        yield Finding(
            "I005",
            f"{declared.tag} is declared but has no catalog "
            f"(expected {surface.shown(_expected_path(surface.settings, declared.tag))})",
            declared.location,
            surface=surface.name,
            locale=declared.tag,
        )
    origin = _declaration_origin(surface)
    for locale in sorted(found - served):
        catalog = surface.catalogs[locale]
        yield Finding(
            "I005",
            f"the {locale} catalog serves no locale declared in {origin}",
            Location(catalog.path),
            surface=surface.name,
            locale=locale,
        )


def _expected_path(settings: config.Surface, tag: str) -> str:
    pattern = settings.files[0]
    if files.placeholder_of(pattern) == "android":
        return pattern.replace("{android}", locales.android_qualifier(tag))
    return pattern.replace("{locale}", tag)


def _declaration_origin(surface: Surface) -> str:
    declared = surface.settings.locales
    if isinstance(declared, config.LocalesFrom):
        return surface.shown(declared.from_)
    return "the configuration"
