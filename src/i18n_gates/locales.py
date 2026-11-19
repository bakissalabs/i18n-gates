"""Locale tags: validation, canonical form, fallback, Android qualifiers, locales declared in code.

A tag is the subset of BCP 47 that apps use: a language, then optionally a script, a region
and variants. Extensions and private use are rejected. Every function but :func:`normalize`
and :func:`is_locale` takes a tag already normalized.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection

# Two or three letters: four letters are reserved by BCP 47 and five to eight are unused in
# practice, and rejecting them keeps a file named `english.json` from reading as a locale.
_LANGUAGE = re.compile(r"[A-Za-z]{2,3}")
_SCRIPT = re.compile(r"[A-Za-z]{4}")
_REGION = re.compile(r"[A-Za-z]{2}|[0-9]{3}")
_VARIANT = re.compile(r"[A-Za-z0-9]{5,8}|[0-9][A-Za-z0-9]{3}")

# Codes withdrawn from ISO 639 that Android resource folders and old Java locales still use.
_DEPRECATED_LANGUAGES = {"in": "id", "iw": "he", "ji": "yi", "jw": "jv", "mo": "ro"}

# The legacy Android locale qualifier: `-es` or `-es-rMX`. A region in digits (`419`) or a
# script only exists in the `b+` form.
_ANDROID_LANGUAGE = re.compile(r"[A-Za-z]{2,3}")
_ANDROID_REGION = re.compile(r"[rR][A-Za-z]{2}")
# `car` is the UI mode qualifier, not a language: aapt2 makes the same exception.
_ANDROID_UI_MODE_CAR = "car"

_LINE_BREAK = re.compile(r"\r\n|\r|\n")


class LocaleError(ValueError):
    """A locale tag is invalid; the message names the offending subtag.

    ``line`` and ``column`` locate a tag read from a file, ``None`` otherwise.
    """

    def __init__(self, message: str, *, line: int | None = None, column: int | None = None):
        super().__init__(message)
        self.line = line
        self.column = column


@dataclass(frozen=True, slots=True)
class _Subtags:
    """A tag split into its subtags, each in canonical case."""

    language: str
    script: str | None
    region: str | None
    variants: tuple[str, ...]

    def __str__(self) -> str:
        optional = (self.script, self.region)
        return "-".join([self.language, *(part for part in optional if part), *self.variants])


def _parse(tag: str) -> _Subtags:
    """Split and validate ``tag``, accepting ``_`` as a separator and any case."""
    if not tag:
        raise LocaleError("empty locale tag")
    subtags = tag.replace("_", "-").split("-")
    if "" in subtags:
        raise LocaleError(f"empty subtag in {tag!r}")
    first, *rest = subtags
    if not _LANGUAGE.fullmatch(first):
        raise LocaleError(f"invalid language {first!r} in {tag!r}: expected 2 or 3 letters")
    language = first.lower()
    language = _DEPRECATED_LANGUAGES.get(language, language)

    position = 0
    script = region = None
    if position < len(rest) and _SCRIPT.fullmatch(rest[position]):
        script = rest[position].title()
        position += 1
    if position < len(rest) and _REGION.fullmatch(rest[position]):
        region = rest[position].upper()
        position += 1

    variants: list[str] = []
    for subtag in rest[position:]:
        if len(subtag) == 1:
            raise LocaleError(
                f"extension or private use subtag {subtag!r} in {tag!r} is not supported"
            )
        if not _VARIANT.fullmatch(subtag):
            raise LocaleError(f"invalid subtag {subtag!r} in {tag!r}")
        variant = subtag.lower()
        if variant in variants:
            raise LocaleError(f"duplicate variant {subtag!r} in {tag!r}")
        variants.append(variant)
    return _Subtags(language, script, region, tuple(variants))


def normalize(tag: str) -> str:
    """Validate ``tag`` and return its canonical form.

    Case is canonicalized (``zh-hant-tw`` gives ``zh-Hant-TW``), ``_`` becomes ``-``
    (``pt_BR`` gives ``pt-BR``) and deprecated language codes are replaced (``in`` gives
    ``id``). Raise :class:`LocaleError` naming the offending subtag otherwise.
    """
    return str(_parse(tag))


def is_locale(tag: str) -> bool:
    """Whether :func:`normalize` accepts ``tag``."""
    try:
        _parse(tag)
    except LocaleError:
        return False
    return True


def language(tag: str) -> str:
    """Return the language subtag of a normalized tag: ``pt-BR`` gives ``pt``."""
    return tag.split("-", 1)[0]


def lookup_chain(tag: str) -> tuple[str, ...]:
    """Return the truncation fallback of a normalized tag, most specific first.

    ``sr-Latn-RS`` gives ``("sr-Latn-RS", "sr-Latn", "sr")``.
    """
    subtags = tag.split("-")
    return tuple("-".join(subtags[:count]) for count in range(len(subtags), 0, -1))


def resolve(tag: str, available: Collection[str]) -> str | None:
    """Return the first tag of the lookup chain of ``tag`` found in ``available``.

    This is how Android serves a locale: ``es-ES`` falls back on an ``es`` catalog when there
    is no ``es-ES`` one. Return ``None`` when no tag of the chain is available.
    """
    return next((candidate for candidate in lookup_chain(tag) if candidate in available), None)


class AndroidFolder(Enum):
    """What an Android ``values`` folder is when it does not hold a locale catalog.

    ``SOURCE`` is the bare ``values`` folder, which holds the source locale. ``IGNORED`` is a
    configuration variant to skip: ``values-night``, ``values-v21``, and also a locale with
    other qualifiers such as ``values-es-night``.
    """

    SOURCE = "source"
    IGNORED = "ignored"


def from_android_qualifier(qualifiers: str) -> str | AndroidFolder:
    """Read what follows ``values`` in an Android resource folder name.

    Return the normalized tag of a locale folder (``-es-rMX`` gives ``es-MX``, ``-b+sr+Latn``
    gives ``sr-Latn``, ``-in`` gives ``id``), :attr:`AndroidFolder.SOURCE` for ``""``, and
    :attr:`AndroidFolder.IGNORED` for anything else. Android requires the locale to be the
    first qualifier, so a folder whose first qualifier is not a locale holds none. Raise
    :class:`LocaleError` when a ``b+`` qualifier holds an invalid tag: it can only be meant as
    a locale.
    """
    if not qualifiers:
        return AndroidFolder.SOURCE
    if not qualifiers.startswith("-"):
        return AndroidFolder.IGNORED
    first, *rest = qualifiers[1:].split("-")
    if first[:2].lower() == "b+":
        tag = first[2:].replace("+", "-")
    elif _ANDROID_LANGUAGE.fullmatch(first) and first.lower() != _ANDROID_UI_MODE_CAR:
        tag = first
        if rest and _ANDROID_REGION.fullmatch(rest[0]):
            tag = f"{first}-{rest.pop(0)[1:]}"
    else:
        return AndroidFolder.IGNORED
    if rest:
        return AndroidFolder.IGNORED
    return normalize(tag)


def android_qualifier(tag: str) -> str:
    """Return the Android folder qualifier of ``tag``, the inverse of from_android_qualifier.

    The legacy form when it can express the tag (``fr`` gives ``-fr``, ``es-MX`` gives
    ``-es-rMX``), the ``b+`` form otherwise (``sr-Latn`` gives ``-b+sr+Latn``, ``es-419``
    gives ``-b+es+419``).
    """
    subtags = _parse(tag)
    legacy = (
        subtags.script is None
        and not subtags.variants
        and (subtags.region is None or subtags.region.isalpha())
        and subtags.language != _ANDROID_UI_MODE_CAR
    )
    if not legacy:
        return "-b+" + str(subtags).replace("-", "+")
    if subtags.region is None:
        return f"-{subtags.language}"
    return f"-{subtags.language}-r{subtags.region}"


@dataclass(frozen=True, slots=True)
class DeclaredLocale:
    """A locale declared in source code, at the position of its captured text.

    ``line`` and ``column`` are 1-based; the column counts code points.
    """

    tag: str
    line: int
    column: int


def locale_group(pattern: re.Pattern[str]) -> int | str:
    """Return the group of ``pattern`` that captures the locale.

    The group named ``locale`` when there is one, else the only capture group. Raise
    :class:`ValueError` when there is neither.
    """
    if "locale" in pattern.groupindex:
        return "locale"
    if pattern.groups == 1:
        return 1
    raise ValueError(
        "the pattern needs a group named 'locale' or exactly one capture group, "
        f"it has {pattern.groups} groups"
    )


def locales_in_code(text: str, pattern: re.Pattern[str]) -> list[DeclaredLocale]:
    """Return the locales that ``pattern`` captures in ``text``, normalized, in source order.

    A tag captured twice is reported at its first occurrence. A match in which the locale
    group does not take part is skipped. Raise :class:`LocaleError`, with the line and
    column, when a captured value is not a valid tag.
    """
    group = locale_group(pattern)
    # Lines end at LF, CRLF or a lone CR; their starts let bisect turn an offset into a line.
    line_starts = [0, *(match.end() for match in _LINE_BREAK.finditer(text))]
    declared: dict[str, DeclaredLocale] = {}
    for match in pattern.finditer(text):
        value = match.group(group)
        if value is None:
            continue
        offset = match.start(group)
        line = bisect.bisect_right(line_starts, offset)
        column = offset - line_starts[line - 1] + 1
        try:
            tag = normalize(value)
        except LocaleError as error:
            raise LocaleError(str(error), line=line, column=column) from error
        if tag not in declared:
            declared[tag] = DeclaredLocale(tag, line, column)
    return list(declared.values())
