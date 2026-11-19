"""The CLDR plural rules: which categories a locale selects, and which of them it requires.

A category is required when its rule selects at least one integer (CLDR gives it ``@integer``
samples): a count is an integer, so a message without that form shows nothing, or the wrong
form, for some count. A category that only decimals select, such as Polish ``other``, is
allowed but not required. The data is generated from the pinned CLDR release by
``tools/gen_cldr.py`` into :mod:`i18n_gates.plurals.cldr`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from i18n_gates import locales
from i18n_gates.plurals import cldr

#: The CLDR release the rules come from, shown with every plural finding.
CLDR_VERSION = cldr.VERSION


class Kind(StrEnum):
    """Cardinal rules pick the form of a count, ordinal rules the form of a rank (1st, 2nd)."""

    CARDINAL = "cardinal"
    ORDINAL = "ordinal"


@dataclass(frozen=True, slots=True)
class Category:
    """A plural category of a locale, its CLDR condition and sample numbers.

    ``condition`` is empty for ``other``, which takes whatever the other rules leave. The
    samples are CLDR's own notation: ``2~4`` is a range, ``1c6`` is 1 000 000 in compact form,
    ``…`` means the list goes on.
    """

    name: str
    condition: str
    integers: str
    decimals: str

    @property
    def required(self) -> bool:
        """Whether some integer selects this category."""
        return bool(self.integers)

    def integer_samples(self) -> tuple[int, ...]:
        """The integer samples, ranges expanded and compact forms written out, in CLDR order."""
        samples: list[int] = []
        for written in self.integers.split(","):
            item = written.strip()
            if not item or item == _AND_SO_ON:
                continue
            low, _, high = item.partition("~")
            first = _integer(low)
            last = _integer(high) if high else first
            samples.extend(range(first, min(last, first + _MAX_RANGE) + 1))
        return tuple(samples)

    def listed_integers(self) -> frozenset[int] | None:
        """Every integer the category selects, when CLDR lists them all (no ``…``)."""
        if not self.integers or _AND_SO_ON in self.integers:
            return None
        return frozenset(self.integer_samples())


_AND_SO_ON = "…"
# CLDR ranges span a few dozen numbers; the cap only guards against a malformed one.
_MAX_RANGE = 1000


def _integer(sample: str) -> int:
    """A CLDR integer sample: ``21`` or the compact ``1c6`` (1 000 000)."""
    digits, _, exponent = sample.partition("c")
    scale: int = 10 ** int(exponent or 0)
    return int(digits) * scale


@dataclass(frozen=True, slots=True)
class PluralRules:
    """The plural rules of a locale: ``locale`` is the CLDR locale the tag resolved to."""

    locale: str
    cardinal: tuple[Category, ...]
    ordinal: tuple[Category, ...]

    def of(self, kind: Kind) -> tuple[Category, ...]:
        """The categories of a kind of rule, in CLDR order."""
        return self.cardinal if kind is Kind.CARDINAL else self.ordinal


def lookup(tag: str) -> PluralRules | None:
    """The CLDR rules of a normalized tag, or ``None`` when CLDR has no rules for it.

    The most specific CLDR locale wins: ``pt-PT`` has rules of its own, in which 0 is
    ``other`` while ``pt`` makes it ``one``; ``pt-BR`` and ``sr-Latn-RS`` fall back on ``pt``
    and ``sr``.
    """
    locale = locales.resolve(tag, cldr.CARDINAL)
    if locale is None:
        return None
    ordinal_locale = locales.resolve(tag, cldr.ORDINAL)
    ordinal = cldr.ORDINAL[ordinal_locale] if ordinal_locale is not None else _ROOT_ORDINAL
    return PluralRules(
        locale,
        tuple(Category(*rule) for rule in cldr.CARDINAL[locale]),
        tuple(Category(*rule) for rule in ordinal),
    )


# A locale CLDR gives no ordinal rules inherits those of the root: every rank is "other".
_ROOT_ORDINAL: tuple[cldr.Rule, ...] = (
    ("other", "", "0~15, 100, 1000, 10000, 100000, 1000000, …", ""),
)
