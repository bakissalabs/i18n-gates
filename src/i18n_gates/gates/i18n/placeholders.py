"""Placeholders: every translation passes the arguments of its source, and only those.

I101 an invented argument, I102 a lost one, and the defects of the syntax itself: I103 invalid
ICU, I104 an unbalanced Go template, I105 a format string its runtime refuses (a bare ``%`` in
an Android string, a C directive, Python ``%`` or ``{}`` formatting), I106 an ICU apostrophe
that quotes an argument out, I202 an ICU plural or select without ``other``.

A translation may drop an argument only in a plural form: Polish writes the number in its
``few`` form where English says "Last day" in ``one``. A plural family therefore compares the
union of its forms with the union of the source forms, never one form with ``other`` (a
source language without ``other``, such as Polish, would then compare nothing).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from i18n_gates.gates.i18n.loader import Surface
from i18n_gates.model import Catalog, Finding, Message
from i18n_gates.placeholders import Parsed, Parser, lookup

#: The rules this module reports.
RULES = ("I101", "I102", "I103", "I104", "I105", "I106", "I202")

#: A value read as no placeholder at all: not a format string.
_VERBATIM = Parsed(())

#: The printf syntaxes, in which "50% off" is text rather than an argument.
_PRINTF = frozenset({"printf", "c-printf", "python-percent"})


@dataclass(frozen=True, slots=True)
class _Form:
    """A message of an entry and what its syntax reads in it."""

    message: Message
    parsed: Parsed

    @property
    def valid(self) -> bool:
        """Whether the value could be read to its end (no I103 cut the reading short)."""
        return all(issue.rule != "I103" for issue in self.parsed.issues)


class _Reader:
    """Parses each distinct value once: catalogs repeat the same values across keys."""

    def __init__(self, parse: Parser, *, printf: bool) -> None:
        self._parse = parse
        self._printf = printf
        self._cache: dict[str, Parsed] = {}

    def entry(self, catalog: Catalog, key: str, *, formatted: bool) -> list[_Form]:
        """The forms of a plain message (one) or of a plural family (several)."""
        if key in catalog.messages:
            messages = [catalog.messages[key]]
        else:
            messages = list(catalog.families[key].forms.values())
        return [
            _Form(message, self.read(message.value) if formatted else _VERBATIM)
            for message in messages
        ]

    def read(self, value: str) -> Parsed:
        parsed = self._cache.get(value)
        if parsed is None:
            parsed = self._parse(value)
            if (
                self._printf
                and parsed.placeholders
                and all(placeholder.text[1] == " " for placeholder in parsed.placeholders)
            ):
                # "100% sure" and "50% off" parse as "% s" and "% o", a space flag: that is how
                # a percentage is written, never how an argument is. A value whose only
                # specifiers look like that is text; one real specifier makes them arguments.
                parsed = Parsed((), parsed.issues)
            self._cache[value] = parsed
        return parsed


def check(surface: Surface) -> Iterator[Finding]:
    """Check the placeholders of one surface, entry by entry, in the syntax of each entry."""
    readers: dict[str, _Reader] = {}
    source = surface.source
    for locale, catalog in sorted(surface.catalogs.items()):
        for key in sorted(catalog.keys):
            counterpart = None
            if source is not None and catalog is not source and key in source.keys:
                counterpart = source
            # A translation is read in the syntax of its source, so that both sides compare.
            syntax = syntax_of(surface, counterpart or catalog, key)
            if syntax is None:
                continue
            reader = readers.get(syntax)
            if reader is None:
                reader = readers[syntax] = _Reader(lookup(syntax).load(), printf=syntax in _PRINTF)
            formatted = _formatted(catalog, key) and (
                counterpart is None or _formatted(counterpart, key)
            )
            forms = reader.entry(catalog, key, formatted=formatted)
            expected = (
                reader.entry(counterpart, key, formatted=formatted)
                if counterpart is not None
                else None
            )
            # A bare % only crashes a string that is actually formatted, which Android does
            # when the string, or the source it translates, takes arguments; "100%" alone is
            # plain text. A gettext format flag says the value is formatted.
            format_string = syntax != "printf" or any(
                form.parsed.placeholders for form in (*forms, *(expected or ()))
            )
            yield from _syntax_issues(surface, locale, key, forms, format_string=format_string)
            if expected is not None:
                yield from _compare(surface, locale, key, forms, expected)


def syntax_of(surface: Surface, catalog: Catalog, key: str) -> str | None:
    """The placeholder syntax of an entry.

    A syntax the configuration names applies to every entry; otherwise the one the file
    declares for the entry, and else the format's own.
    """
    if key in catalog.messages:
        declared = catalog.messages[key].syntax
    else:
        declared = next(iter(catalog.families[key].forms.values())).syntax
    return surface.settings.placeholders or declared or surface.format.placeholders


def _formatted(catalog: Catalog, key: str) -> bool:
    if key in catalog.messages:
        return catalog.messages[key].formatted
    return all(message.formatted for message in catalog.families[key].forms.values())


def _syntax_issues(
    surface: Surface, locale: str, key: str, forms: list[_Form], *, format_string: bool
) -> Iterator[Finding]:
    for form in forms:
        for issue in form.parsed.issues:
            if issue.rule == "I105" and not format_string:
                continue
            yield Finding(
                issue.rule,
                f'"{form.message.key}": {issue.message}',
                form.message.value_location,
                surface=surface.name,
                locale=locale,
                key=key,
            )


def _compare(
    surface: Surface, locale: str, key: str, forms: list[_Form], expected: list[_Form]
) -> Iterator[Finding]:
    if not all(form.valid for form in (*forms, *expected)):
        return  # an unreadable value is reported as such; its arguments are unknown
    wanted = {p.token: p.text for form in expected for p in form.parsed.placeholders}
    for form in forms:
        unknown = _texts(form.parsed, set(form.parsed.tokens) - wanted.keys())
        if unknown:
            yield Finding(
                "I101",
                f'"{form.message.key}" has {unknown}, which its source does not have',
                form.message.value_location,
                surface=surface.name,
                locale=locale,
                key=key,
            )
    found = set().union(*(form.parsed.tokens for form in forms))
    lost = sorted(wanted.keys() - found)
    if lost:
        where = min((form.message for form in forms), key=lambda m: m.location.sort_key())
        named = ", ".join(wanted[token] for token in lost)
        yield Finding(
            "I102",
            f'"{key}" lost {named} of its source',
            where.value_location,
            surface=surface.name,
            locale=locale,
            key=key,
        )


def _texts(parsed: Parsed, tokens: set[str]) -> str:
    """The placeholders of ``tokens`` as written, in order of appearance, each once."""
    named: dict[str, str] = {}
    for placeholder in parsed.placeholders:
        if placeholder.token in tokens:
            named.setdefault(placeholder.token, placeholder.text)
    return ", ".join(named.values())
