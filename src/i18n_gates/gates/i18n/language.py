"""Language rules: text that is grammatical yet wrong for its language.

I301 Romanian written with cedilla letters instead of comma-below letters, I302 a brand name
inflected in a translation.
"""

from __future__ import annotations

import operator
import re
from collections.abc import Iterator

from i18n_gates import config, locales
from i18n_gates.gates.i18n.loader import Surface
from i18n_gates.model import Catalog, Finding, Message

#: The rules this module reports.
RULES = ("I301", "I302")

#: Each cedilla letter and the comma-below letter Romanian writes instead.
CEDILLA_FIXES: dict[str, str] = {
    "\u015f": "\u0219",  # ş → ș
    "\u0163": "\u021b",  # ţ → ț
    "\u015e": "\u0218",  # Ş → Ș
    "\u0162": "\u021a",  # Ţ → Ț
}
_CEDILLA = re.compile(f"[{''.join(CEDILLA_FIXES)}]")
_CEDILLA_TABLE = str.maketrans(CEDILLA_FIXES)
_VALUE = operator.itemgetter(1)


def fix_cedillas(text: str) -> str:
    """Replace every cedilla letter of ``text`` by its comma-below letter."""
    return text.translate(_CEDILLA_TABLE)


def check(surface: Surface) -> Iterator[Finding]:
    """Check the language of the values of one surface."""
    brands = _brand_pattern(surface.i18n)
    glued = _glued_pattern(surface.i18n)
    # A value can only inflect a brand it mentions: a substring test is far cheaper than the
    # pattern, and most values mention none.
    names = tuple({name for name in surface.i18n.brand_names if name})
    source = surface.source
    for locale, catalog in sorted(surface.catalogs.items()):
        romanian = locales.language(locale) == "ro"
        translation = locale != surface.source_locale
        inflecting = brands is not None and translation
        if not romanian and not inflecting:
            continue
        # One search of all the values joined says whether any value needs a closer look: a
        # NUL, which no pattern matches, keeps each match inside one value.
        joined = "\x00".join(_values(catalog))
        if not (romanian and _CEDILLA.search(joined)) and not (
            inflecting and glued is not None and glued.search(joined)
        ):
            continue
        for family_key, message in _messages(catalog):
            if romanian:
                yield from _cedillas(surface, locale, message)
            if (
                brands is not None
                and translation
                and _mentions(message.value, names)
                and brands.search(message.value)
            ):
                source_text = _source_text(source, family_key or message.key)
                yield from _inflections(surface, locale, message, brands, source_text)


def _mentions(value: str, names: tuple[str, ...]) -> bool:
    return any(name in value for name in names)


def _values(catalog: Catalog) -> list[str]:
    """Every value of a catalog, plain and plural, built at C speed."""
    values = list(map(_VALUE, catalog.messages.values()))
    for family in catalog.families.values():
        values.extend(map(_VALUE, family.forms.values()))
    return values


def _messages(catalog: Catalog) -> Iterator[tuple[str | None, Message]]:
    """Every message of a catalog, with the key of its plural family if it is a form."""
    for message in catalog.messages.values():
        yield None, message
    for family in catalog.families.values():
        for form in family.forms.values():
            yield family.key, form


def _cedillas(surface: Surface, locale: str, message: Message) -> Iterator[Finding]:
    found = list(dict.fromkeys(_CEDILLA.findall(message.value)))
    if not found:
        return
    letters = _enumerate(found)
    fixed = ", ".join(CEDILLA_FIXES[letter] for letter in found)
    verb = "takes" if len(found) == 1 else "take"
    yield Finding(
        "I301",
        f'"{message.key}": {letters} {verb} a comma below in Romanian ({fixed}), not a cedilla; '
        "i18n-gates check --fix corrects it",
        message.value_location,
        surface=surface.name,
        locale=locale,
        key=message.key,
    )


def _enumerate(items: list[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} and {items[-1]}"


def _brand_pattern(i18n: config.I18n) -> re.Pattern[str] | None:
    """One regex for every brand name: the brand, at a word start, and the suffix glued to it.

    A hyphen is not a word character, so a compound (``Acme-sovellus``) passes: the common
    noun after it carries the case. English ``'s`` never counts; any other suffix after an
    apostrophe counts only when the configuration forbids it (Turkish ``Acme'yi``).
    """
    names = sorted({name for name in i18n.brand_names if name}, key=len, reverse=True)
    if not names:
        return None
    suffix = r"\w+"
    if i18n.brand_apostrophe == "forbid":
        suffix = r"(?:\w+|['\u2019](?!s(?!\w))\w+)"
    alternatives = "|".join(re.escape(name) for name in names)
    return re.compile(rf"(?<!\w)(?P<brand>{alternatives}){suffix}")


def _glued_pattern(i18n: config.I18n) -> re.Pattern[str] | None:
    """A brand name followed by what may start a suffix: wherever the brand pattern matches.

    Without the brand pattern's lookbehind, it starts with the names themselves, which a
    search finds far faster: it rules out most catalogs at once.
    """
    names = sorted({name for name in i18n.brand_names if name}, key=len, reverse=True)
    if not names:
        return None
    alternatives = "|".join(re.escape(name) for name in names)
    return re.compile(rf"(?:{alternatives})[\w'\u2019]")


def _source_text(source: Catalog | None, key: str) -> str:
    """The source values of an entry, every form of a plural family joined."""
    if source is None:
        return ""
    message = source.messages.get(key)
    if message is not None:
        return message.value
    family = source.families.get(key)
    if family is None:
        return ""
    return "\n".join(form.value for form in family.forms.values())


def _inflections(
    surface: Surface,
    locale: str,
    message: Message,
    brands: re.Pattern[str],
    source_text: str,
) -> Iterator[Finding]:
    names = surface.i18n.brand_names
    reported: set[str] = set()
    for match in brands.finditer(message.value):
        word = match.group()
        # A longer brand name ("Google" for the brand "Go") is no inflection, nor is a word
        # the source itself writes: then it is a name in its own right.
        if word in reported or word in names or _has_word(source_text, word):
            continue
        reported.add(word)
        yield Finding(
            "I302",
            f'"{message.key}": "{word}" inflects the brand name "{match["brand"]}", which is '
            "written the same in every language; let a common noun carry the case",
            message.value_location,
            surface=surface.name,
            locale=locale,
            key=message.key,
        )


def _has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text) is not None
