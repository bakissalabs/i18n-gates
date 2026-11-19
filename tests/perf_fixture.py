"""The performance reference project, generated: 4 surfaces, 13 locales, 2,000 keys each.

The project has the shape of the configuration example of the documentation: an ``ios``
String Catalog holding every locale, ``android`` resource files, a ``backend`` of flat JSON
bundles with Go template placeholders and a ``web`` of nested JSON bundles with ICU messages.
Every surface has the same 13 locales, among them the plural-rich ``pl``, ``cs``, ``ru``,
``uk`` and ``ar``, and 2,000 keys per locale, plural families counted once. Values carry the
placeholders of their syntax, plural families in the form of each format, a brand name, a few
escapes and line breaks.

The project is correct: a check reports nothing. Translations are the source words spelled
with each language's letters, one character for one, so that lengths, placeholders and plural
forms agree by construction. The output is the same on every run and every platform: nothing
depends on the clock, the hash seed or the file system.

``python tests/perf_fixture.py DIR`` writes the project into ``DIR``, for profiling.
"""

from __future__ import annotations

import json
import random
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

from i18n_gates import plurals

#: Keys per locale and surface.
KEYS = 2000

#: Each locale as Apple and Android name it, then as a BCP 47 tag with a region.
LOCALES: tuple[tuple[str, str], ...] = (
    ("en", "en-US"),
    ("ar", "ar-EG"),
    ("cs", "cs-CZ"),
    ("de", "de-DE"),
    ("es", "es-ES"),
    ("fr", "fr-FR"),
    ("it", "it-IT"),
    ("ja", "ja-JP"),
    ("nl", "nl-NL"),
    ("pl", "pl-PL"),
    ("pt-BR", "pt-BR"),
    ("ru", "ru-RU"),
    ("uk", "uk-UA"),
)

BRAND = "Acme"

CONFIG = f"""\
version = 1

[i18n]
source-locale = "en-US"
brand-names = ["{BRAND}"]

[[i18n.surfaces]]
name = "ios"
format = "xcstrings"
files = "ios/Acme/Localizable.xcstrings"
source-locale = "en"

[[i18n.surfaces]]
name = "android"
format = "android-strings"
files = "android/app/src/main/res/values{{android}}/strings.xml"
source-locale = "en"

[[i18n.surfaces]]
name = "backend"
format = "json"
placeholders = "go-template"
files = "backend/i18n/{{locale}}.json"

[[i18n.surfaces]]
name = "web"
format = "json"
placeholders = "icu"
files = "web/messages/{{locale}}.json"
"""

_ASCII = "abcdefghijklmnopqrstuvwxyz"
# The letters each language spells the source words with: a full alphabet for the scripts
# other than Latin, a few accented letters otherwise.
_LETTERS: dict[str, str | dict[str, str]] = {
    "en": {},
    "ar": "ابتثجحخدذرزسشصضطظعغفقكلمنه",
    "cs": {"a": "á", "c": "č", "e": "ě", "i": "í", "r": "ř", "s": "š", "u": "ů", "z": "ž"},
    "de": {"a": "ä", "o": "ö", "u": "ü"},
    "es": {"a": "á", "e": "é", "i": "í", "n": "ñ", "o": "ó", "u": "ú"},
    "fr": {"a": "à", "c": "ç", "e": "é", "i": "î", "o": "ô", "u": "û"},
    "it": {"a": "à", "e": "è", "i": "ì", "o": "ò", "u": "ù"},
    "ja": "アイウエオカキクケコサシスセソタチツテトナニヌネノハ",
    "nl": {"e": "ë", "i": "ï", "o": "ö"},
    "pl": {"a": "ą", "c": "ć", "e": "ę", "l": "ł", "n": "ń", "o": "ó", "s": "ś", "z": "ż"},
    "pt": {"a": "ã", "c": "ç", "e": "ê", "i": "í", "o": "õ", "u": "ú"},
    "ru": "абцдефгхийклмнопярстувшхыз",
    "uk": "абцдефгхіїклмнопярстувшхиз",
}

_WORDS = (
    "account", "add", "address", "amount", "back", "balance", "basket", "billing", "cancel",
    "card", "change", "choose", "close", "code", "confirm", "contact", "continue", "copy",
    "create", "delete", "delivery", "details", "discount", "done", "download", "edit", "email",
    "error", "export", "file", "filter", "folder", "help", "history", "invite", "item", "language",
    "later", "link", "list", "load", "message", "more", "name", "new", "next", "notification",
    "open", "order", "page", "password", "payment", "photo", "plan", "price", "privacy",
    "profile", "receipt", "refresh", "remove", "reply", "report", "retry", "save", "search",
    "security", "select", "send", "settings", "share", "sign", "status", "subscription",
    "summary", "support", "team", "total", "try", "update", "upload", "user", "view", "wallet",
)  # fmt: skip

_SECTIONS = (
    "account", "auth", "billing", "cart", "chat", "checkout", "common", "errors", "feed",
    "files", "home", "inbox", "onboarding", "orders", "payments", "profile", "search",
    "settings", "support", "team",
)  # fmt: skip


def _table(locale: str) -> dict[int, str]:
    letters = _LETTERS[locale.split("-", maxsplit=1)[0]]
    pairs = dict(zip(_ASCII, letters, strict=True)) if isinstance(letters, str) else letters
    table = {ord(ascii_): letter for ascii_, letter in pairs.items()}
    table.update({ord(ascii_.upper()): letter.upper() for ascii_, letter in pairs.items()})
    return table


# A value is a list of pieces: text, which each language spells its own way, and the other
# pieces, which every syntax writes its own way and every language keeps.
_NAME, _COUNT, _BRAND, _AMPERSAND, _BREAK = "name", "count", "brand", "ampersand", "break"
_Piece = str | tuple[str]


@dataclass(frozen=True, slots=True)
class _Entry:
    """One key: plain pieces, or plural forms by category (each with the count)."""

    section: str
    name: str
    pieces: tuple[_Piece, ...]
    plural: bool


def _entries() -> list[_Entry]:
    rng = random.Random(20261119)  # noqa: S311 - test data, not secrets
    entries: list[_Entry] = []
    for index in range(KEYS):
        section = _SECTIONS[index % len(_SECTIONS)]
        name = f"{rng.choice(_WORDS)}_{index // len(_SECTIONS):03d}"
        words = [rng.choice(_WORDS) for _ in range(rng.randint(2, 9))]
        pieces: list[_Piece] = [" ".join(words).capitalize()]
        plural = index % 9 == 4
        if plural:
            pieces = [(_COUNT,), " ", *pieces]
        elif index % 3 == 1:
            pieces += [" ", (_NAME,)]
            if index % 2:
                pieces += [" ", rng.choice(_WORDS), " ", (_COUNT,)]
        if index % 23 == 0:
            pieces += [" ", (_BRAND,)]
        if index % 31 == 5:
            pieces += [" ", (_AMPERSAND,), " ", rng.choice(_WORDS)]
        if index % 47 == 7 and not plural:
            pieces += [(_BREAK,), rng.choice(_WORDS).capitalize()]
        entries.append(_Entry(section, name, tuple(pieces), plural))
    return entries


def _categories(tag: str) -> tuple[str, ...]:
    rules = plurals.lookup(tag)
    if rules is None:
        raise AssertionError(f"CLDR has no plural rules for {tag}")
    return tuple(category.name for category in rules.cardinal)


@dataclass(frozen=True, slots=True)
class _Syntax:
    """How a syntax writes the pieces that are not text."""

    name: str
    count: str
    ampersand: str = "&"
    line_break: str = "\n"


_APPLE = _Syntax("%@", "%lld")
_ANDROID = _Syntax("%1$s", "%2$d", line_break="\\n")
_GO = _Syntax("{{.Name}}", "{{.Count}}")
_ICU = _Syntax("{name}", "{count, number}")


def _render(pieces: tuple[_Piece, ...], table: dict[int, str], syntax: _Syntax) -> str:
    out: list[str] = []
    for piece in pieces:
        if isinstance(piece, str):
            out.append(piece.translate(table))
        else:
            out.append(
                {
                    _NAME: syntax.name,
                    _COUNT: syntax.count,
                    _BRAND: BRAND,
                    _AMPERSAND: syntax.ampersand,
                    _BREAK: syntax.line_break,
                }[piece[0]]
            )
    return "".join(out)


def _forms(entry: _Entry, tag: str, syntax: _Syntax) -> Iterator[tuple[str, str]]:
    """Each plural category of a locale and its value: ``one`` singular, the others plural."""
    table = _table(tag)
    for category in _categories(tag):
        pieces = entry.pieces
        if category == "one":
            first = pieces[2]
            assert isinstance(first, str)
            words = first.split(" ")
            pieces = (*pieces[:2], " ".join([*words[:-1], words[-1].removesuffix("s")]))
            pieces += entry.pieces[3:]
        yield category, _render(pieces, table, syntax)


def _xcstrings(entries: list[_Entry]) -> str:
    strings: dict[str, object] = {}
    for index, entry in enumerate(entries):
        localizations: dict[str, object] = {}
        for code, _tag in LOCALES:
            if entry.plural:
                forms = {
                    category: {"stringUnit": {"state": "translated", "value": value}}
                    for category, value in _forms(entry, code, _APPLE)
                }
                if index % 2:
                    localizations[code] = {"variations": {"plural": forms}}
                else:
                    for form in forms.values():
                        unit = form["stringUnit"]
                        unit["value"] = unit["value"].replace("%lld", "%arg")
                    localizations[code] = {
                        "stringUnit": {"state": "translated", "value": "%#@items@"},
                        "substitutions": {
                            "items": {
                                "argNum": 1,
                                "formatSpecifier": "lld",
                                "variations": {"plural": forms},
                            }
                        },
                    }
                continue
            value = _render(entry.pieces, _table(code), _APPLE)
            unit = {"state": "translated", "value": value}
            if index % 50 == 3:
                localizations[code] = {
                    "variations": {
                        "device": {"iphone": {"stringUnit": unit}, "other": {"stringUnit": unit}}
                    }
                }
            else:
                localizations[code] = {"stringUnit": unit}
        item: dict[str, object] = {"localizations": localizations}
        if index % 7 == 0:
            item["comment"] = f"Shown on the {entry.section} screen."
        strings[f"{entry.section}.{entry.name}"] = item
    catalog = {"sourceLanguage": "en", "strings": strings, "version": "1.0"}
    return json.dumps(
        catalog, ensure_ascii=False, indent=2, separators=(",", " : "), sort_keys=True
    )


def _android(entries: list[_Entry], code: str) -> str:
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<resources>"]
    if code == "en":
        lines.append(f'    <string name="app_name" translatable="false">{BRAND}</string>')
    table = _table(code)
    for index, entry in enumerate(entries):
        name = f"{entry.section}_{entry.name}"
        if entry.plural:
            lines.append(f'    <plurals name="{name}">')
            lines.extend(
                f'        <item quantity="{category}">{escape(value)}</item>'.replace("%2$d", "%d")
                for category, value in _forms(entry, code, _ANDROID)
            )
            lines.append("    </plurals>")
        elif index % 97 == 11:
            lines.append(f'    <string-array name="{name}">')
            words = _render(entry.pieces[:1], table, _ANDROID).split(" ")
            lines.extend(f"        <item>{escape(word)}</item>" for word in words)
            lines.append("    </string-array>")
        else:
            value = _render(entry.pieces, table, _ANDROID)
            if index % 13 == 2:
                lines.append(f"    <!-- {entry.section} -->")
            lines.append(f'    <string name="{name}">{escape(value)}</string>')
    lines.append("</resources>")
    return "\n".join(lines) + "\n"


def _backend(entries: list[_Entry], tag: str) -> str:
    bundle: dict[str, str] = {}
    for entry in entries:
        key = f"{entry.section}.{entry.name}"
        if entry.plural:
            for category, value in _forms(entry, tag, _GO):
                bundle[f"{key}.{category}"] = value
        else:
            bundle[key] = _render(entry.pieces, _table(tag), _GO)
    return json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"


def _web(entries: list[_Entry], tag: str) -> str:
    bundle: dict[str, dict[str, dict[str, str]]] = {}
    for index, entry in enumerate(entries):
        group = bundle.setdefault(entry.section, {}).setdefault(f"group{index % 10}", {})
        if entry.plural:
            branches = " ".join(
                f"{category} {{{value}}}"
                for category, value in _forms(entry, tag, _Syntax("{name}", "#"))
            )
            group[entry.name] = f"{{count, plural, {branches}}}"
        else:
            group[entry.name] = _render(entry.pieces, _table(tag), _ICU)
    return json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"


def write(root: Path) -> Path:
    """Write the project into ``root``, an empty or missing directory; return its configuration."""
    entries = _entries()
    files: dict[str, str] = {
        "i18n-gates.toml": CONFIG,
        "ios/Acme/Localizable.xcstrings": _xcstrings(entries),
    }
    for code, tag in LOCALES:
        qualifier = "" if code == "en" else "-" + code.replace("-", "-r")
        files[f"android/app/src/main/res/values{qualifier}/strings.xml"] = _android(entries, code)
        files[f"backend/i18n/{tag}.json"] = _backend(entries, tag)
        files[f"web/messages/{tag}.json"] = _web(entries, tag)
    for path, text in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    return root / "i18n-gates.toml"


if __name__ == "__main__":
    write(Path(sys.argv[1]))
