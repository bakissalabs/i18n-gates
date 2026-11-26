"""The format-independent model: every reader returns catalogs, every gate returns findings."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, NamedTuple, cast

from i18n_gates.rules import BY_ID, Severity

if TYPE_CHECKING:
    from collections.abc import Callable

#: The CLDR plural categories, in CLDR order.
PLURAL_CATEGORIES: tuple[str, ...] = ("zero", "one", "two", "few", "many", "other")
_CATEGORIES = frozenset(PLURAL_CATEGORIES)
_SUFFIXES = tuple(f".{category}" for category in PLURAL_CATEGORIES)


class Location(NamedTuple):
    """A position in a file.

    ``path`` has ``/`` separators, so that the output is the same on every platform. A gate
    writes it relative to the folder of the configuration, and the runner rebases it on the
    repository root. ``line`` and ``column`` are 1-based; the column counts code points.
    They are ``None`` when the defect concerns a whole file. A named tuple rather than a
    dataclass: readers build two per message, and tuples build several times faster.
    """

    path: str
    line: int | None = None
    column: int | None = None

    def __str__(self) -> str:
        if self.line is None:
            return self.path
        if self.column is None:
            return f"{self.path}:{self.line}"
        return f"{self.path}:{self.line}:{self.column}"

    def sort_key(self) -> tuple[str, int, int]:
        """Order by path, then line, then column; a whole-file location comes first."""
        return (self.path, self.line or 0, self.column or 0)


@dataclass(frozen=True, slots=True)
class Finding:
    """A defect reported by a rule.

    ``surface``, ``locale`` and ``key`` identify the defect independently of its line, which
    lets a baseline survive edits elsewhere in the file. ``anchor`` completes that identity
    where they are not enough: the source a constant is missing from, or a stable name for an
    accessibility site. It is part of the fingerprint only, never of the reports.
    """

    rule: str
    message: str
    location: Location
    surface: str | None = None
    locale: str | None = None
    key: str | None = None
    severity: Severity = field(default=Severity.ERROR)
    anchor: str | None = None

    def __post_init__(self) -> None:
        if self.rule not in BY_ID:
            raise ValueError(f"unknown rule {self.rule!r}")

    def sort_key(self) -> tuple[str, int, int, str, str, str, str, str, str, str]:
        """Order findings by file, position, rule and message, then by everything else.

        The tail breaks the ties of two findings that differ only in their identity or
        severity, so that the order never depends on the hash seed.
        """
        path, line, column = self.location.sort_key()
        return (
            path,
            line,
            column,
            self.rule,
            self.message,
            self.surface or "",
            self.locale or "",
            self.key or "",
            self.anchor or "",
            self.severity.value,
        )


class Message(NamedTuple):
    """A translatable string: its key, value, and where both are written.

    ``value_location`` is the first character of the value as written, in every format: past
    an opening quote, and past the whitespace a format trims. An empty value is where its text
    would start, just after its opening quote or start tag.

    ``formatted`` is false for a value its platform never formats (Android
    ``formatted="false"``): its ``%`` signs are literal text, not placeholders. ``syntax``
    names the placeholder syntax the file declares for this value, a gettext ``#, c-format``
    flag for instance; ``None`` leaves it to the surface.
    """

    key: str
    value: str
    location: Location
    value_location: Location
    formatted: bool = True
    syntax: str | None = None


#: ``make_location((path, line, column))`` is ``Location(path, line, column)``, and
#: ``make_message((key, value, location, value_location, formatted, syntax))`` is that
#: ``Message``, every field given: built at C speed, where a call of the class runs a Python
#: ``__new__`` that costs twice as much. Readers build a message and two locations per value.
make_location = cast(
    "Callable[[tuple[str, int | None, int | None]], Location]", partial(tuple.__new__, Location)
)
make_message = cast(
    "Callable[[tuple[str, str, Location, Location, bool, str | None]], Message]",
    partial(tuple.__new__, Message),
)


@dataclass(frozen=True, slots=True)
class PluralFamily:
    """The forms of a pluralized message, by CLDR category, under one key.

    An ``ordinal`` family picks its form by rank (1st, 2nd) rather than by count. A form a
    reader cannot name after a category keeps a name of its own (gettext ``msgstr[3]``), which
    the plural check reports as a form the locale never selects. With ``exact_zero``, the
    ``zero`` form is also chosen for a count of 0 in every locale (i18next), like an ICU ``=0``.
    """

    key: str
    forms: dict[str, Message]
    location: Location
    ordinal: bool = False
    exact_zero: bool = False


@dataclass(slots=True)
class Catalog:
    """The messages of one locale read from one file.

    ``findings`` holds what the reader found while reading (a duplicate key, a value of the
    wrong type); the loader attaches the surface to them. ``optional`` names the entries that
    other locales may leave untranslated (Android ``tools:ignore="MissingTranslation"``); it
    only matters in the source catalog. ``aliases`` names the entries that point at another
    resource instead of holding text (Android ``@string/brand``): they are present, but there
    is no text to check.
    """

    path: str
    locale: str
    messages: dict[str, Message] = field(default_factory=dict)
    families: dict[str, PluralFamily] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    optional: set[str] = field(default_factory=set)
    aliases: set[str] = field(default_factory=set)

    @property
    def keys(self) -> set[str]:
        """Every entry of the catalog: plain keys and plural family keys.

        A new set at every access: a loop keeps it in a variable rather than test ``in`` it.
        """
        return self.messages.keys() | self.families.keys()

    def location_of(self, key: str) -> Location:
        """Where an entry is written, plain or plural."""
        if key in self.messages:
            return self.messages[key].location
        return self.families[key].location

    def is_empty(self) -> bool:
        """Whether the catalog has no entry at all."""
        return not self.messages and not self.families


def group_plural_suffixes(catalog: Catalog, known_families: frozenset[str]) -> None:
    """Gather ``key.<category>`` messages into plural families, in place.

    ``a.one`` and ``a.other`` form the family ``a`` when every child of ``a`` is a leaf named
    after a CLDR category and there are at least two of them. ``other`` is not required:
    Polish has no ``other`` form for integers, and requiring it reads a correct Polish catalog
    as dozens of orphan keys. A family of the source locale (``known_families``) is a family
    in every locale whatever its children, so that a locale with a single form reads as an
    incomplete family rather than as an orphan key.
    """
    candidates: dict[str, dict[str, Message]] = {}
    messages = catalog.messages
    for key in [key for key in messages if key.endswith(_SUFFIXES)]:
        base, _, suffix = key.rpartition(".")
        if base:
            candidates.setdefault(base, {})[suffix] = messages[key]
    if not candidates:
        return
    # The keys under a base are contiguous once sorted: a base qualifies when its forms are
    # all of them, without another child or a deeper descendant.
    ordered_keys = sorted(messages)
    disqualified = {
        base
        for base, forms in candidates.items()
        if base in messages
        or bisect_left(ordered_keys, base + "/") - bisect_left(ordered_keys, base + ".")
        != len(forms)
    }

    for base, forms in candidates.items():
        known = base in known_families
        if not known and (base in disqualified or len(forms) < 2):
            continue
        ordered = {category: forms[category] for category in PLURAL_CATEGORIES if category in forms}
        first = min(ordered.values(), key=lambda message: message.location.sort_key())
        catalog.families[base] = PluralFamily(base, ordered, first.location)
        for category in ordered:
            del catalog.messages[f"{base}.{category}"]
