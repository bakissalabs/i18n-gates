"""Translation quality: each translation compared with its source value, key by key.

I401 a translation much longer than its source, I402 a translation identical to its source,
I404 leading or trailing whitespace that differs from the source.
"""

from __future__ import annotations

import operator
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import compress, repeat
from typing import NamedTuple

from i18n_gates import locales
from i18n_gates.gates.i18n.loader import Surface
from i18n_gates.model import Catalog, Finding, Message, PluralFamily
from i18n_gates.placeholders import SYNTAXES, Parser, icu

#: The rules this module reports.
RULES = ("I401", "I402", "I404")

_TIMES = "\N{MULTIPLICATION SIGN}"
_VALUE = operator.itemgetter(1)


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
        for pair in _pairs(source, catalog, surface.i18n.length_ratio):
            yield from _compare(translation, pair)


def _compare(translation: _Translation, pair: _Pair) -> Iterator[Finding]:
    """Compare one translated value with its source values."""
    value, measure, source_value = pair.value.value, pair.measure.value, pair.source.value
    # A blank value on either side is an I003; measuring or comparing it adds nothing.
    if _blank(value) or _blank(measure) or _blank(source_value):
        return
    i18n = translation.surface.i18n
    # Each rule runs only when its quick test says it may report: most pairs pass all.
    # I401 is a longer translation than length-ratio allows, its source long enough.
    if len(measure) >= i18n.length_ratio_min_length and len(value) > i18n.length_ratio * len(
        measure
    ):
        yield from _length_ratio(translation, pair)
    if translation.other_language and value == source_value:
        yield from _untranslated(translation, pair)
    if _edged(value) or _edged(source_value):
        yield from _edge_whitespace(translation, pair)


def _blank(value: str) -> bool:
    """Whether a value is empty or only whitespace: ``not value.strip()``, without a copy."""
    return not value or value.isspace()


def _edged(value: str) -> bool:
    """Whether a value starts or ends with whitespace, which ``strip()`` would remove."""
    return value[:1].isspace() or value[-1:].isspace()


def _pairs(source: Catalog, catalog: Catalog, ratio: float) -> Iterator[_Pair]:
    """Each translated value with its source counterparts, when a rule may report on them.

    A key that is plain on one side and a plural family on the other has no counterpart.
    """
    keys = sorted(catalog.messages.keys() & source.messages.keys())
    if keys:
        # A getter of several keys returns a tuple of their values, at C speed; the first key,
        # repeated last, makes them several even for one key, and no index reaches it.
        pick = operator.itemgetter(*keys, keys[0])
        sources = pick(source.messages)
        yield from _worth_comparing(len(keys), pick(catalog.messages), sources, sources, ratio)
    values: list[Message] = []
    measures: list[Message] = []
    references: list[Message] = []
    for key in sorted(catalog.families.keys() & source.families.keys()):
        family = source.families[key]
        for category, value in catalog.families[key].forms.items():
            same = family.forms.get(category)
            values.append(value)
            if same is not None:
                measures.append(same)
                references.append(same)
            else:
                longest = _longest(family)
                measures.append(longest)
                references.append(family.forms.get("other") or longest)
    yield from _worth_comparing(len(values), values, measures, references, ratio)


def _worth_comparing(
    count: int,
    values: Sequence[Message],
    measures: Sequence[Message],
    sources: Sequence[Message],
    ratio: float,
) -> Iterator[_Pair]:
    """The pairs, of the first ``count``, that a quick test of all of them at once keeps.

    The tests run over every value at C speed, and keep the pairs a rule may report on: a
    translation longer than the ratio allows (the minimum length is checked later), one
    identical to its source, and, should any value be blank or edged with whitespace, all.
    """
    indexes: Iterable[int] = range(count)
    texts = list(map(_VALUE, values))
    source_texts = list(map(_VALUE, sources))
    measure_texts = source_texts if measures is sources else list(map(_VALUE, measures))
    if _trimmed(texts) and _trimmed(source_texts) and _trimmed(measure_texts):
        longer = map(operator.mul, repeat(ratio), map(len, measure_texts))
        flagged = set(compress(indexes, map(operator.gt, map(len, texts), longer)))
        flagged.update(compress(indexes, map(operator.eq, texts, source_texts)))
        indexes = sorted(flagged)
    for index in indexes:
        yield _Pair(values[index], measures[index], sources[index])


def _trimmed(values: list[str]) -> bool:
    """Whether no value is blank or edged with whitespace, tested at C speed.

    ``strip()`` returns a value without edge whitespace as it is, so the stripped list equals
    the original one exactly when no value had any; an empty value strips to itself.
    """
    return "" not in values and list(map(str.strip, values)) == values


def _longest(family: PluralFamily) -> Message:
    """The longest form of a family: a category the source lacks may need all of that room."""
    return max(family.forms.values(), key=lambda message: len(message.value))


def _length_ratio(translation: _Translation, pair: _Pair) -> Iterator[Finding]:
    """I401: a translation longer than ``length-ratio`` times its source.

    The caller has compared the lengths already: this only words the finding, or finds an ICU
    plural or select that excuses the length.
    """
    measured, reference = len(pair.value.value), len(pair.measure.value)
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
