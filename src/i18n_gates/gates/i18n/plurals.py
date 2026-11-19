"""Plural categories: every plural form a locale needs is written, and none it never selects.

I201 compares the forms of each plural family, and of each ICU ``plural``, with the cardinal
categories of the locale; I204 compares each ICU ``selectordinal`` with its ordinal ones; I203
reports a locale whose rules CLDR does not know. ``[i18n.plurals]`` replaces the required
cardinal categories of a language, and teaches the categories of a locale CLDR does not know.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from i18n_gates import locales, plurals
from i18n_gates.gates.i18n.loader import Surface
from i18n_gates.model import PLURAL_CATEGORIES, Catalog, Finding, Location, Message
from i18n_gates.placeholders import SYNTAXES
from i18n_gates.plurals import Kind

#: The rules this module reports.
RULES = ("I201", "I203", "I204")

#: The function a placeholder syntax module defines to expose the selecting arguments of a
#: message, nested ones included: ``plural_blocks(text)`` returns one block per ``plural``,
#: ``selectordinal`` or ``select``. An invalid message gives no block; its syntax rule reports
#: it.
SELECTORS_HOOK = "plural_blocks"


class PluralBlock(Protocol):
    """A selecting argument: its name, ``kind``, and its keyword branches, ``=N`` left out."""

    @property
    def argument(self) -> str: ...  # noqa: D102
    @property
    def kind(self) -> str: ...  # noqa: D102
    @property
    def selectors(self) -> Sequence[str]: ...  # noqa: D102


PluralSelectors = Callable[[str], Sequence[PluralBlock]]

_RULE_OF_KIND = {Kind.CARDINAL: "I201", Kind.ORDINAL: "I204"}
_KIND_OF_SELECTOR = {"plural": Kind.CARDINAL, "selectordinal": Kind.ORDINAL}
_ORDER = {category: index for index, category in enumerate(PLURAL_CATEGORIES)}


@dataclass(frozen=True, slots=True)
class Expected:
    """The categories a locale requires and allows for one kind of rule, and who says so."""

    required: tuple[str, ...]
    allowed: frozenset[str]
    origin: str

    def problems(self, written: Iterable[str], locale: str) -> str | None:
        """What to change in a set of written categories, ``None`` when they are right."""
        present = set(written)
        missing = [category for category in self.required if category not in present]
        extra = _ordered(present - self.allowed)
        changes = []
        if missing:
            changes.append(f"add {', '.join(missing)}")
        if extra:
            changes.append(f"remove {', '.join(extra)}, never selected in {locale}")
        return "; ".join(changes) or None


def expected(tag: str, kind: Kind, overrides: dict[str, tuple[str, ...]]) -> Expected | None:
    """The categories of a normalized tag, ``None`` when neither CLDR nor overrides know it.

    An override names the cardinal categories to require for a language instead of the CLDR
    ones; the most specific configured tag wins, as for CLDR (``pt-PT`` before ``pt``). CLDR
    categories it leaves out stay allowed.
    """
    rules = plurals.lookup(tag)
    categories = rules.of(kind) if rules is not None else ()
    allowed = frozenset(category.name for category in categories)
    configured = locales.resolve(tag, overrides) if kind is Kind.CARDINAL else None
    if configured is not None:
        required = tuple(_ordered(overrides[configured]))
        return Expected(required, allowed | frozenset(required), "[i18n.plurals]")
    if rules is None:
        return None
    required = tuple(category.name for category in categories if category.required)
    return Expected(required, allowed, f"CLDR {plurals.CLDR_VERSION}")


def check(surface: Surface) -> Iterator[Finding]:
    """Check the plural categories of every locale of one surface."""
    overrides = surface.i18n.plurals
    selectors = selectors_of(surface)
    for locale, catalog in sorted(surface.catalogs.items()):
        cardinal = expected(locale, Kind.CARDINAL, overrides)
        if cardinal is None:
            yield Finding(
                "I203",
                f"CLDR {plurals.CLDR_VERSION} has no plural rules for {locale}, so its plural "
                "forms cannot be checked; declare its categories in [i18n.plurals]",
                Location(catalog.path),
                surface=surface.name,
                locale=locale,
            )
            continue
        by_kind = {Kind.CARDINAL: cardinal, Kind.ORDINAL: expected(locale, Kind.ORDINAL, overrides)}
        yield from _families(surface, catalog, cardinal)
        if selectors is not None:
            yield from _selectors(surface, catalog, selectors, by_kind)


def selectors_of(surface: Surface) -> PluralSelectors | None:
    """The plural selectors hook of the surface's placeholder syntax, if it has one."""
    name = surface.settings.placeholders or surface.format.placeholders
    module = SYNTAXES[name].module if name is not None else None
    if module is None:
        return None
    hook: PluralSelectors | None = getattr(importlib.import_module(module), SELECTORS_HOOK, None)
    return hook


def _families(surface: Surface, catalog: Catalog, cardinal: Expected) -> Iterator[Finding]:
    for key, family in sorted(catalog.families.items()):
        problems = cardinal.problems(family.forms, catalog.locale)
        if problems is not None:
            yield Finding(
                "I201",
                f'"{key}" has [{", ".join(_ordered(family.forms))}]; {catalog.locale} needs '
                f"[{', '.join(cardinal.required)}] ({cardinal.origin}): {problems}",
                family.location,
                surface=surface.name,
                locale=catalog.locale,
                key=key,
            )


def _selectors(
    surface: Surface,
    catalog: Catalog,
    selectors: PluralSelectors,
    by_kind: dict[Kind, Expected | None],
) -> Iterator[Finding]:
    for message in _messages(catalog):
        for block in selectors(message.value):
            kind = _KIND_OF_SELECTOR.get(block.kind)
            wanted = by_kind[kind] if kind is not None else None
            if kind is None or wanted is None:
                continue
            problems = wanted.problems(block.selectors, catalog.locale)
            if problems is not None:
                yield Finding(
                    _RULE_OF_KIND[kind],
                    f'"{message.key}": {block.kind} {{{block.argument}}} has '
                    f"[{', '.join(_ordered(block.selectors))}]; {catalog.locale} needs "
                    f"[{', '.join(wanted.required)}] ({wanted.origin}): {problems}",
                    message.value_location,
                    surface=surface.name,
                    locale=catalog.locale,
                    key=message.key,
                )


def _messages(catalog: Catalog) -> Iterator[Message]:
    yield from catalog.messages.values()
    for family in catalog.families.values():
        yield from family.forms.values()


def _ordered(categories: Iterable[str]) -> list[str]:
    """Categories in CLDR order, each once; a keyword that is no category comes last."""
    return sorted(set(categories), key=lambda name: (_ORDER.get(name, len(_ORDER)), name))
