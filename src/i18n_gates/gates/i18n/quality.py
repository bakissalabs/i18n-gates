"""Translation quality: each translation compared with its source value, key by key.

I401 a translation much longer than its source, I402 a translation identical to its source,
I404 leading or trailing whitespace that differs from the source.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import NamedTuple

from i18n_gates import locales
from i18n_gates.gates.i18n.loader import Surface
from i18n_gates.model import Catalog, Finding, Message, PluralFamily
from i18n_gates.placeholders import SYNTAXES, Parser, icu

#: The rules this module reports.
RULES = ("I401", "I402", "I404")

_TIMES = "\N{MULTIPLICATION SIGN}"


class _Pair(NamedTuple):
    """A translated value and the source values it is compared with.

    ``measure`` is what I401 measures the value against, ``source`` what the other rules
    compare it with; they differ for a plural category the source lacks.
    """

    value: Message
    measure: Message
    source: Message


@dataclass(frozen=True, slots=True)
class _Translation:
    """A translation catalog, with what every comparison of its values needs."""

    surface: Surface
    catalog: Catalog
    parse: Parser | None
    #: False when the translation shares the source's language: en-GB may rightly keep most of
    #: en-US word for word.
    other_language: bool

    def finding(self, rule: str, message: str, value: Message) -> Finding:
        return Finding(
            rule,
            message,
            value.value_location,
            surface=self.surface.name,
            locale=self.catalog.locale,
            key=value.key,
        )


def check(surface: Surface) -> Iterator[Finding]:
    """Compare every translation of one surface with its source catalog."""
    source = surface.source
    if source is None:
        return
    syntax = surface.syntax
    parse = SYNTAXES[syntax].load() if syntax is not None else None
    source_language = locales.language(surface.source_locale)
    for locale, catalog in sorted(surface.catalogs.items()):
        if locale == surface.source_locale:
            continue
        translation = _Translation(
            surface, catalog, parse, locales.language(locale) != source_language
        )
        for pair in _pairs(source, catalog):
            # A blank value on either side is an I003; measuring or comparing it adds nothing.
            if all(message.value.strip() for message in pair):
                yield from _length_ratio(translation, pair)
                yield from _untranslated(translation, pair)
                yield from _edge_whitespace(translation, pair)


def _pairs(source: Catalog, catalog: Catalog) -> Iterator[_Pair]:
    """Each translated value with its source counterparts.

    A key that is plain on one side and a plural family on the other has no counterpart.
    """
    for key in sorted(catalog.messages.keys() & source.messages.keys()):
        yield _Pair(catalog.messages[key], source.messages[key], source.messages[key])
    for key in sorted(catalog.families.keys() & source.families.keys()):
        family = source.families[key]
        for category, value in catalog.families[key].forms.items():
            same = family.forms.get(category)
            if same is not None:
                yield _Pair(value, same, same)
            else:
                longest = _longest(family)
                yield _Pair(value, longest, family.forms.get("other") or longest)


def _longest(family: PluralFamily) -> Message:
    """The longest form of a family: a category the source lacks may need all of that room."""
    return max(family.forms.values(), key=lambda message: len(message.value))


def _length_ratio(translation: _Translation, pair: _Pair) -> Iterator[Finding]:
    """I401: a translation longer than ``length-ratio`` times its source."""
    i18n = translation.surface.i18n
    measured, reference = len(pair.value.value), len(pair.measure.value)
    if reference < i18n.length_ratio_min_length or measured <= i18n.length_ratio * reference:
        return
    if translation.surface.syntax == "icu" and icu.plural_blocks(pair.value.value):
        # An ICU plural or select holds every branch at once, and a language with more plural
        # categories writes more of them: its length says nothing about what fits on screen.
        return
    # Rounded up to a tenth, so that the ratio shown never reads as the limit itself.
    tenths = -(-measured * 10 // reference)
    yield translation.finding(
        "I401",
        f'"{pair.value.key}" is {tenths // 10}.{tenths % 10}{_TIMES} its source ({measured} '
        f"characters for {reference}): check that it fits on screen",
        pair.value,
    )


def _untranslated(translation: _Translation, pair: _Pair) -> Iterator[Finding]:
    """I402: a translation identical to its source, outside the allowed exceptions."""
    i18n = translation.surface.i18n
    value = pair.value.value
    if (
        translation.other_language
        and value == pair.source.value
        and value not in i18n.untranslated_allow
        and value not in i18n.brand_names
        and _has_letter(value, translation.parse)
    ):
        yield translation.finding(
            "I402",
            f'"{pair.value.key}" is identical to its source '
            f"({translation.surface.source_locale}); translate it or add it to "
            "untranslated-allow",
            pair.value,
        )


def _has_letter(value: str, parse: Parser | None) -> bool:
    """Whether a value has a letter outside its placeholders: ``{count}`` alone has none."""
    if parse is not None:
        text = list(value)
        for placeholder in parse(value).placeholders:
            end = placeholder.offset + len(placeholder.text)
            text[placeholder.offset : end] = " " * (end - placeholder.offset)
        value = "".join(text)
    return any(character.isalpha() for character in value)


def _edge_whitespace(translation: _Translation, pair: _Pair) -> Iterator[Finding]:
    """I404: leading or trailing whitespace that differs from the source's, exactly."""
    value, source = pair.value.value, pair.source.value
    edges = []
    leading, source_leading = _leading(value), _leading(source)
    if leading != source_leading:
        edges.append(
            f"starts with {_show(leading)} where its source starts with {_show(source_leading)}"
        )
    trailing, source_trailing = _trailing(value), _trailing(source)
    if trailing != source_trailing:
        edges.append(
            f"ends with {_show(trailing)} where its source ends with {_show(source_trailing)}"
        )
    if edges:
        yield translation.finding(
            "I404",
            f'"{pair.value.key}" {" and ".join(edges)}: a trace of concatenation',
            pair.value,
        )


def _leading(value: str) -> str:
    return value[: len(value) - len(value.lstrip())]


def _trailing(value: str) -> str:
    return value[len(value.rstrip()) :]


def _show(run: str) -> str:
    r"""A whitespace run in double quotes, every character escaped: ``"\n"``, ``"\xa0"``."""
    return f'"{repr(run)[1:-1]}"'
