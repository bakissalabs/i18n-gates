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

import importlib
from collections.abc import Callable, Iterator, Set
from typing import NamedTuple, cast

from i18n_gates.gates.i18n.loader import Surface
from i18n_gates.model import Catalog, Finding, Message
from i18n_gates.placeholders import Parsed, Parser, lookup

#: The rules this module reports.
RULES = ("I101", "I102", "I103", "I104", "I105", "I106", "I202")

#: The printf syntaxes, in which "50% off" is text rather than an argument.
_PRINTF = frozenset({"printf", "c-printf", "python-percent"})


class _Read(NamedTuple):
    """What a syntax reads in a value, with what every comparison of it needs.

    ``valid`` says whether the value could be read to its end (no I103 cut the reading short).
    """

    parsed: Parsed
    tokens: frozenset[str]
    valid: bool


#: A value read as no placeholder at all: not a format string, or plain text.
_VERBATIM = _Read(Parsed(()), frozenset(), valid=True)


def _summary(parsed: Parsed) -> _Read:
    if not parsed.placeholders and not parsed.issues:
        return _VERBATIM
    return _Read(
        parsed,
        frozenset(placeholder.token for placeholder in parsed.placeholders),
        all(issue.rule != "I103" for issue in parsed.issues),
    )


#: A message of an entry and what its syntax reads in it.
_Form = tuple[Message, _Read]


class _Expected(NamedTuple):
    """The forms of a source entry, and the arguments a translation of it must pass."""

    forms: list[_Form]
    #: Each token of the source forms, and how the source writes it.
    wanted: dict[str, str]
    tokens: frozenset[str]
    valid: bool


class _Reader:
    """Parses each distinct value once: catalogs repeat the same values across keys.

    The source entries are read once too, for all the locales that translate them. A syntax
    whose module tells the specifiers of a value (``specifiers(text)``) reads the same in
    every value that writes the same specifiers: the translations of one key, in every
    locale. Such a value is parsed only for the first of them, and the others share what it
    read when it has no issue, whose wording may depend on the rest of the value; the
    offsets of its placeholders are then those of the first value, which no comparison uses.
    """

    def __init__(self, syntax: str) -> None:
        self._parse: Parser = lookup(syntax).load()
        self._printf = syntax in _PRINTF
        module = importlib.import_module(cast("str", lookup(syntax).module))
        self._specifiers: Callable[[str], list[str]] | None = getattr(module, "specifiers", None)
        #: What :meth:`read` returned for each value, which a caller may look up first.
        self.cache: dict[str, _Read] = {}
        self._by_specifiers: dict[tuple[str, ...], _Read] = {}
        self._expected: dict[tuple[str, bool], _Expected] = {}

    def entry(self, catalog: Catalog, key: str, *, formatted: bool) -> list[_Form]:
        """The forms of a plain message (one) or of a plural family (several)."""
        message = catalog.messages.get(key)
        messages = [message] if message is not None else catalog.families[key].forms.values()
        if not formatted:
            return [(message, _VERBATIM) for message in messages]
        read = self.read
        return [(message, read(message.value)) for message in messages]

    def expected(self, source: Catalog, key: str, *, formatted: bool) -> _Expected:
        """The forms of a source entry and the arguments they pass."""
        found = self._expected.get((key, formatted))
        if found is None:
            forms = self.entry(source, key, formatted=formatted)
            wanted = {
                placeholder.token: placeholder.text
                for _message, read in forms
                for placeholder in read.parsed.placeholders
            }
            valid = all(read.valid for _message, read in forms)
            found = _Expected(forms, wanted, frozenset(wanted), valid)
            self._expected[key, formatted] = found
        return found

    def read(self, value: str) -> _Read:
        read = self.cache.get(value)
        if read is not None:
            return read
        if self._specifiers is None:
            read = self.cache[value] = self._read(value)
            return read
        written = tuple(self._specifiers(value))
        read = self._by_specifiers.get(written)
        if read is None:
            read = self._read(value)
            if not read.parsed.issues:
                self._by_specifiers[written] = read
        self.cache[value] = read
        return read

    def _read(self, value: str) -> _Read:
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
        return _summary(parsed)


class _Readers(dict[str, "_Reader"]):
    """The reader of each syntax, made on first use."""

    def __missing__(self, syntax: str) -> _Reader:
        reader = self[syntax] = _Reader(syntax)
        return reader


def check(surface: Surface) -> Iterator[Finding]:
    """Check the placeholders of one surface, entry by entry, in the syntax of each entry."""
    readers = _Readers()
    source = surface.source
    # Built once: the property builds a new set at every access.
    source_keys = source.keys if source is not None else set()
    source_messages = source.messages if source is not None else {}
    configured = surface.settings.placeholders
    default = surface.format.placeholders
    for locale, catalog in sorted(surface.catalogs.items()):
        translation = catalog is not source
        messages = catalog.messages
        for key in sorted(catalog.keys):
            # The common case first, settled without building the forms of the entry: a plain
            # message whose counterpart, if any, is plain too, and that passes exactly the
            # arguments of that counterpart, or has no defect when it has none.
            message = messages.get(key)
            if message is not None:
                counterpart = source_messages.get(key) if translation else None
                if counterpart is not None or key not in source_keys or not translation:
                    syntax = configured or (counterpart or message).syntax or default
                    if syntax is None:
                        continue
                    if not message.formatted or (
                        counterpart is not None and not counterpart.formatted
                    ):
                        continue  # verbatim on both sides: nothing to read, nothing to compare
                    reader = readers[syntax]
                    cache = reader.cache
                    read = cache.get(message.value) or reader.read(message.value)
                    if not read.parsed.issues:
                        if counterpart is None:
                            continue
                        wanted = cache.get(counterpart.value) or reader.read(counterpart.value)
                        if read.valid and wanted.valid and read.tokens == wanted.tokens:
                            continue
            counterpart_catalog = source if translation and key in source_keys else None
            yield from _entry(surface, readers, locale, catalog, key, counterpart_catalog)


def _entry(  # noqa: PLR0913, PLR0917 - the state of the loop, passed along
    surface: Surface,
    readers: _Readers,
    locale: str,
    catalog: Catalog,
    key: str,
    counterpart: Catalog | None,
) -> Iterator[Finding]:
    """Check one entry, plain or plural, against its counterpart in the source, if any."""
    # A translation is read in the syntax of its source, so that both sides compare.
    syntax = syntax_of(surface, counterpart or catalog, key)
    if syntax is None:
        return
    reader = readers[syntax]
    formatted = _formatted(catalog, key) and (counterpart is None or _formatted(counterpart, key))
    forms = reader.entry(catalog, key, formatted=formatted)
    expected = (
        reader.expected(counterpart, key, formatted=formatted) if counterpart is not None else None
    )
    if len(forms) == 1:
        ((_message, read),) = forms
        if not read.parsed.issues:
            # One value that passes exactly the arguments of its source, or a source value
            # without defects.
            if expected is None or (
                read.valid and expected.valid and read.tokens == expected.tokens
            ):
                return
            yield from _compare(surface, locale, key, forms, expected)
            return
    if any(read.parsed.issues for _message, read in forms):
        # A bare % only crashes a string that is actually formatted, which Android does
        # when the string, or the source it translates, takes arguments; "100%" alone
        # is plain text. A gettext format flag says the value is formatted.
        format_string = (
            syntax != "printf"
            or any(read.parsed.placeholders for _message, read in forms)
            or (expected is not None and bool(expected.wanted))
        )
        yield from _syntax_issues(surface, locale, key, forms, format_string=format_string)
    if expected is not None:
        yield from _compare(surface, locale, key, forms, expected)


def syntax_of(surface: Surface, catalog: Catalog, key: str) -> str | None:
    """The placeholder syntax of an entry.

    A syntax the configuration names applies to every entry; otherwise the one the file
    declares for the entry, and else the format's own.
    """
    configured = surface.settings.placeholders
    if configured:
        return configured
    message = catalog.messages.get(key)
    if message is not None:
        declared = message.syntax
    else:
        declared = next(iter(catalog.families[key].forms.values())).syntax
    return declared or surface.format.placeholders


def _formatted(catalog: Catalog, key: str) -> bool:
    message = catalog.messages.get(key)
    if message is not None:
        return message.formatted
    return all(message.formatted for message in catalog.families[key].forms.values())


def _syntax_issues(
    surface: Surface, locale: str, key: str, forms: list[_Form], *, format_string: bool
) -> Iterator[Finding]:
    for message, read in forms:
        for issue in read.parsed.issues:
            if issue.rule == "I105" and not format_string:
                continue
            yield Finding(
                issue.rule,
                f'"{message.key}": {issue.message}',
                message.value_location,
                surface=surface.name,
                locale=locale,
                key=key,
            )


def _compare(
    surface: Surface, locale: str, key: str, forms: list[_Form], expected: _Expected
) -> Iterator[Finding]:
    if not expected.valid or not all(read.valid for _message, read in forms):
        return  # an unreadable value is reported as such; its arguments are unknown
    wanted = expected.wanted
    found: set[str] = set()
    for message, read in forms:
        found |= read.tokens
        unknown = _texts(read.parsed, read.tokens - wanted.keys())
        if unknown:
            yield Finding(
                "I101",
                f'"{message.key}" has {unknown}, which its source does not have',
                message.value_location,
                surface=surface.name,
                locale=locale,
                key=key,
            )
    lost = sorted(wanted.keys() - found)
    if lost:
        where = min((message for message, _read in forms), key=lambda m: m.location.sort_key())
        named = ", ".join(wanted[token] for token in lost)
        yield Finding(
            "I102",
            f'"{key}" lost {named} of its source',
            where.value_location,
            surface=surface.name,
            locale=locale,
            key=key,
        )


def _texts(parsed: Parsed, tokens: Set[str]) -> str:
    """The placeholders of ``tokens`` as written, in order of appearance, each once."""
    if not tokens:
        return ""
    named: dict[str, str] = {}
    for placeholder in parsed.placeholders:
        if placeholder.token in tokens:
            named.setdefault(placeholder.token, placeholder.text)
    return ", ".join(named.values())
