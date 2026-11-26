"""Plural categories: every plural form a locale needs is written, and none it never selects.

I201 compares the forms of each plural family, and of each ICU ``plural``, with the cardinal
categories of the locale; I204 compares each ICU ``selectordinal`` with its ordinal ones; I203
reports a locale whose rules CLDR does not know, in a catalog that has a plural to check.
``[i18n.plurals]`` replaces the required cardinal categories of a language, and teaches the
categories of a locale CLDR does not know.
"""

from __future__ import annotations

import importlib
import operator
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from i18n_gates import locales, plurals
from i18n_gates.gates.i18n.loader import Surface
from i18n_gates.gates.i18n.placeholders import syntax_of
from i18n_gates.model import (
    PLURAL_CATEGORIES,
    Catalog,
    Finding,
    Location,
    Message,
    PluralFamily,
)
from i18n_gates.placeholders import lookup
from i18n_gates.plurals import Kind

#: The rules this module reports.
RULES = ("I201", "I203", "I204")

#: The function a placeholder syntax module defines to expose the selecting arguments of a
#: message, nested ones included: ``plural_blocks(text)`` returns one block per ``plural``,
#: ``selectordinal`` or ``select``. An invalid message gives no block; its syntax rule reports
#: it.
SELECTORS_HOOK = "plural_blocks"


class PluralBlock(Protocol):
    """A selecting argument: its name, ``kind``, and its keyword branches, ``=N`` left out.

    A block may also have ``exact``, the numbers of its ``=N`` branches, and ``shift``, the
    ``offset:`` of an ICU plural: exact matches that select every integer of a category stand
    for it.
    """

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
_SYNTAX = operator.attrgetter("syntax")


@dataclass(frozen=True, slots=True)
class Expected:
    """The categories a locale requires and allows for one kind of rule, and who says so.

    ``listed`` gives, for each category whose integers CLDR lists in full, those integers:
    exact matches that name them all stand for the category (``=1`` is English ``one``).
    """

    required: tuple[str, ...]
    allowed: frozenset[str]
    origin: str
    listed: tuple[tuple[str, frozenset[int]], ...] = ()

    def covered(self, exact: Iterable[int], shift: int | None) -> list[str]:
        """The categories exact matches select in full; keywords apply after the shift."""
        numbers = set(exact)
        if shift is None or not numbers:
            return []
        return [
            name
            for name, integers in self.listed
            if all(integer + shift in numbers for integer in integers)
        ]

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
    listed = tuple(
        (category.name, integers)
        for category in categories
        if (integers := category.listed_integers()) is not None
    )
    configured = locales.resolve(tag, overrides) if kind is Kind.CARDINAL else None
    if configured is not None:
        required = tuple(_ordered(overrides[configured]))
        return Expected(required, allowed | frozenset(required), "[i18n.plurals]", listed)
    if rules is None:
        return None
    required = tuple(category.name for category in categories if category.required)
    return Expected(required, allowed, f"CLDR {plurals.CLDR_VERSION}", listed)


def check(surface: Surface) -> Iterator[Finding]:
    """Check the plural categories of every locale of one surface."""
    overrides = surface.i18n.plurals
    hooks = _Hooks()
    for locale, catalog in sorted(surface.catalogs.items()):
        cardinal = expected(locale, Kind.CARDINAL, overrides)
        if cardinal is None:
            if not _has_plurals(surface, catalog, hooks):
                continue  # without a plural, the rules of the locale have nothing to require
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
        yield from _families(surface, catalog, by_kind)
        yield from _selectors(surface, catalog, hooks, by_kind)


class _Hooks:
    """The plural selectors hook of each placeholder syntax, imported once."""

    def __init__(self) -> None:
        self._hooks: dict[str, PluralSelectors | None] = {}

    def of(self, syntax: str | None) -> PluralSelectors | None:
        if syntax is None:
            return None
        if syntax not in self._hooks:
            module = lookup(syntax).module
            self._hooks[syntax] = (
                getattr(importlib.import_module(module), SELECTORS_HOOK, None)
                if module is not None
                else None
            )
        return self._hooks[syntax]


def _families(
    surface: Surface, catalog: Catalog, by_kind: dict[Kind, Expected | None]
) -> Iterator[Finding]:
    for key, family in sorted(catalog.families.items()):
        kind = Kind.ORDINAL if family.ordinal else Kind.CARDINAL
        wanted = by_kind[kind]
        problems = wanted.problems(_written(family, wanted), catalog.locale) if wanted else None
        if wanted is not None and problems is not None:
            yield Finding(
                _RULE_OF_KIND[kind],
                f'"{key}" has [{", ".join(_ordered(family.forms))}]; {catalog.locale} needs '
                f"[{', '.join(wanted.required)}] ({wanted.origin}): {problems}",
                family.location,
                surface=surface.name,
                locale=catalog.locale,
                key=key,
            )


def _written(family: PluralFamily, wanted: Expected) -> list[str]:
    """The categories a family covers: its forms, and what a ``zero`` exact match stands for."""
    if not family.exact_zero or "zero" not in family.forms or "zero" in wanted.allowed:
        return list(family.forms)
    others = [category for category in family.forms if category != "zero"]
    return [*others, *wanted.covered((0,), 0)]


def _selectors(
    surface: Surface,
    catalog: Catalog,
    hooks: _Hooks,
    by_kind: dict[Kind, Expected | None],
) -> Iterator[Finding]:
    if not any(hooks.of(syntax) for syntax in _syntaxes(surface, catalog)):
        return  # no syntax of the catalog has selectors: printf and the like
    for key, message in _messages(catalog):
        selectors = hooks.of(syntax_of(surface, catalog, key))
        if selectors is None:
            continue
        for block in selectors(message.value):
            kind = _KIND_OF_SELECTOR.get(block.kind)
            wanted = by_kind[kind] if kind is not None else None
            if kind is None or wanted is None:
                continue
            exact: tuple[int, ...] = getattr(block, "exact", ())
            covered = wanted.covered(exact, getattr(block, "shift", 0))
            problems = wanted.problems((*block.selectors, *covered), catalog.locale)
            if problems is not None:
                written = [*_ordered(block.selectors), *(f"={number}" for number in exact)]
                yield Finding(
                    _RULE_OF_KIND[kind],
                    f'"{message.key}": {block.kind} {{{block.argument}}} has '
                    f"[{', '.join(written)}]; {catalog.locale} needs "
                    f"[{', '.join(wanted.required)}] ({wanted.origin}): {problems}",
                    message.value_location,
                    surface=surface.name,
                    locale=catalog.locale,
                    key=message.key,
                )


def _has_plurals(surface: Surface, catalog: Catalog, hooks: _Hooks) -> bool:
    """Whether a catalog has a plural family, or an ICU ``plural`` or ``selectordinal``."""
    if catalog.families:
        return True
    if not any(hooks.of(syntax) for syntax in _syntaxes(surface, catalog)):
        return False
    for key, message in _messages(catalog):
        selectors = hooks.of(syntax_of(surface, catalog, key))
        if selectors is not None and any(
            block.kind in _KIND_OF_SELECTOR for block in selectors(message.value)
        ):
            return True
    return False


def _syntaxes(surface: Surface, catalog: Catalog) -> set[str | None]:
    """Every placeholder syntax the entries of a catalog may have, as ``syntax_of`` says."""
    configured = surface.settings.placeholders
    if configured:
        return {configured}
    declared = set(map(_SYNTAX, catalog.messages.values()))
    for family in catalog.families.values():
        declared.update(map(_SYNTAX, family.forms.values()))
    default = surface.format.placeholders
    return {syntax or default for syntax in declared}


def _messages(catalog: Catalog) -> Iterator[tuple[str, Message]]:
    """Every message of a catalog, with the key of its entry."""
    for key, message in catalog.messages.items():
        yield key, message
    for key, family in catalog.families.items():
        for form in family.forms.values():
            yield key, form


def _ordered(categories: Iterable[str]) -> list[str]:
    """Categories in CLDR order, each once; a keyword that is no category comes last."""
    return sorted(set(categories), key=lambda name: (_ORDER.get(name, len(_ORDER)), name))
