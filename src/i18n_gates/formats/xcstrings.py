"""The ``xcstrings`` format: Xcode String Catalogs, every locale in one JSON file.

A catalog names its ``sourceLanguage`` and holds its ``strings``: one entry per key, whose
``localizations`` hold a value per locale. The reader returns one catalog per locale, the
source one always, even empty. Xcode writes the key itself as the source value until someone
edits it, so an entry without a source localization reads as the key text, positioned on the
key. An entry marked ``shouldTranslate: false`` is skipped in every locale, and so is an
empty key without any localization.

An entry whose ``extractionState`` is ``stale`` is code that no longer exists: it is reported
once (I403) and not read, since reading it would only add missing keys on strings the app
never shows. In the other locales, a value whose ``state`` is ``new``, ``needs_review`` or
``stale`` was never confirmed by a translator: each model entry it belongs to is reported once
per locale (I403), and the value is still read and checked. States of the source locale are
not reported: Xcode itself writes ``new`` on the substitutions it generates.

A localization is a ``stringUnit``, or ``variations`` by ``plural`` (one plural family) or by
``device`` (each device a ``stringUnit`` or a plural), with optional ``substitutions``. They
map to keys as :mod:`i18n_gates.formats.apple` says: the ``other`` device is the key itself,
another device ``key[device=iphone]``, a substitution the family ``key[items]`` beside the
message that holds the format string, or the key itself when the format string is nothing
but that substitution. Values are those ``xcstringstool compile`` writes, so that the checks
read what the app formats: ``%arg`` in a substitution becomes its specifier (``%1$lld`` for
``argNum`` 1 and ``formatSpecifier`` ``lld``, ``%lld`` without ``argNum``; ``%%arg`` is a
literal), and a substitution token of a known ``argNum`` becomes positional (``%1$#@items@``).

Device variants of the source locale are optional in the others, which show their default
value on that device. A device variant that only a translation has is compared with what the
source shows on that device, its default value: the source catalog gets a copy of it under
the variant key, also optional, instead of the translation reporting an orphan key.

A localization whose shape Xcode would refuse (an object expected and something else found, a
value missing or not a string, an unknown plural category, empty variations) is a G001 at the
defect, and that entry is skipped in that locale only. A member written twice is an I004 and
the first one is read, as everywhere else. Positions: a message is where its locale code,
device name or plural category is written (the entry key for the key text), its value at the
first character inside the quotes; a family is where its locale code, device name or
substitution name is written.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from operator import itemgetter
from typing import NoReturn

from i18n_gates import jsonpos, locales
from i18n_gates.formats import ParseError, SourceFile, apple, json
from i18n_gates.model import (
    PLURAL_CATEGORIES,
    Catalog,
    Finding,
    Location,
    Message,
    PluralFamily,
    make_message,
)

#: The rule this module reports besides G001 and I004, which every reader reports.
RULES = ("I403",)

#: How a finding says each unconfirmed state of a translation.
_FLAGGED = {"new": "is new", "needs_review": "needs review", "stale": "is stale"}
_CATEGORIES = frozenset(PLURAL_CATEGORIES)
_DEFAULT_DEVICE = "other"
# `%%` is a literal percent sign: xcstringstool leaves `%%arg` alone, and so does the reader.
_ARG = re.compile(r"%%|%arg")

_Members = dict[str, jsonpos.JsonMember]
#: A value of the document and its anchor, which an error about it points at.
_Node = tuple[jsonpos.JsonValue, jsonpos.Anchor]
#: The first unconfirmed state of a model entry: the anchor of its value, and the state.
_State = tuple[jsonpos.Anchor, str] | None
# Every localization names its locale: each distinct code is normalized once.
_normalize = functools.cache(locales.normalize)
_NAME = itemgetter(0)


def read(source: SourceFile) -> list[Catalog]:
    """Read a String Catalog: the source locale's catalog first, then the others by tag."""
    if source.locale is not None:
        raise AssertionError("a String Catalog holds every locale")
    document = json.parse(source.data, source.path)
    root = document.root
    if not isinstance(root, tuple):
        kind = jsonpos.kind(root)
        _refuse(document, f"a String Catalog is a JSON object, not {kind}")
    reader = _Reader(source.path, document, _source_locale(document, root))
    fields = reader.unique(root, reader.source, "", None)
    strings = fields.get("strings")
    if strings is None:
        _refuse(document, 'a String Catalog has no "strings"')
    _name, _name_at, entries, entries_at = strings
    if not isinstance(entries, tuple):
        _refuse(document, f'"strings" is {jsonpos.kind(entries)}, not an object', entries_at)
    for key, member in reader.unique(entries, reader.source, "", None).items():
        reader.entry(key, member)
    locale = reader.source.locale
    others = sorted(tag for tag in reader.catalogs if tag != locale)
    return [reader.source, *(reader.catalogs[tag] for tag in others)]


def _source_locale(document: jsonpos.Document, root: jsonpos.JsonObject) -> str:
    """The normalized ``sourceLanguage``, from its first definition."""
    member = next(
        (member for member in jsonpos.members(root) if member[0] == "sourceLanguage"), None
    )
    if member is None:
        _refuse(document, 'a String Catalog has no "sourceLanguage"')
    _name, _name_at, value, value_at = member
    if not isinstance(value, str):
        _refuse(document, f'"sourceLanguage" is {jsonpos.kind(value)}, not a string', value_at)
    try:
        return locales.normalize(value)
    except locales.LocaleError as error:
        _refuse(document, f'"sourceLanguage" is not a valid locale: {error}', value_at)


def _refuse(document: jsonpos.Document, message: str, at: jsonpos.Anchor | None = None) -> NoReturn:
    """Refuse the file, at an anchor or else at the start of its top-level value."""
    if at is None:
        line, column = document.position(document.offset)
        raise ParseError(message, line, column)
    location = document.location(at)
    raise ParseError(message, location.line, location.column)


@dataclass(slots=True)
class _Built:
    """A model entry read from a localization.

    ``base`` is the key of the default entry a device variant varies (``key`` or
    ``key[items]``), ``None`` for a default entry.
    """

    entry: Message | PluralFamily
    base: str | None
    state: _State


@dataclass(frozen=True, slots=True)
class _Substitution:
    """A substitution: what ``%arg`` compiles to, its ``argNum``, and its plural forms.

    ``name_at`` is the anchor of the substitution's name.
    """

    arg: str
    index: str | None
    plural: _Node
    name_at: jsonpos.Anchor
    path: str


class _MalformedError(Exception):
    """A localization of a shape Xcode refuses: one G001, and the localization is skipped."""

    def __init__(self, message: str, at: jsonpos.Anchor) -> None:
        super().__init__(message)
        self.message = message
        self.at = at


class _Reader:
    """Reads the entries of one String Catalog into its catalogs."""

    def __init__(self, path: str, document: jsonpos.Document, source_locale: str) -> None:
        self.path = path
        self.document = document
        self.source = Catalog(path, source_locale)
        self.catalogs = {source_locale: self.source}

    def location(self, at: jsonpos.Anchor, *, inside: bool = False) -> Location:
        """The location of an anchor; ``inside`` moves past the opening quote of a string."""
        return self.document.location(jsonpos.inside(at) if inside else at)

    def first(self, catalog: Catalog, *states: _State) -> _State:
        """The earliest of some states of a catalog's entry, by position in the file.

        The states of the source are never reported, so any of them does: ordering states
        works out their positions.
        """
        found = [state for state in states if state is not None]
        if len(found) < 2 or catalog is self.source:
            return found[0] if found else None
        return min(found, key=lambda state: self.location(state[0]).sort_key())

    def unique(
        self, node: jsonpos.JsonObject, catalog: Catalog, prefix: str, key: str | None
    ) -> _Members:
        """The members of an object by name, the first of each; the others are I004."""
        located = jsonpos.members(node)
        members: _Members = dict(zip(map(_NAME, located), located, strict=True))
        if len(members) == len(located):
            return members  # no member written twice: the common case, built at C speed
        members = {}
        for member in located:
            name = member[0]
            first = members.get(name)
            if first is None:
                members[name] = member
                continue
            what = f"{prefix}.{name}" if prefix else name
            catalog.findings.append(
                Finding(
                    "I004",
                    f'"{what}" is defined twice; the first definition is on line '
                    f"{self.location(first[1]).line}",
                    self.location(member[1]),
                    locale=catalog.locale,
                    key=name if key is None else key,
                )
            )
        return members

    def entry(self, key: str, member: jsonpos.JsonMember) -> None:
        """Read one entry of ``strings`` into every locale it has."""
        source = self.source
        _name, key_at, node, node_at = member
        if not isinstance(node, tuple):
            self._invalid(source, key, f'"{key}" is {jsonpos.kind(node)}, not an object', node_at)
            return
        fields = self.unique(node, source, key, key)
        if _is_false(fields.get("shouldTranslate")):
            return
        if _is_stale(fields.get("extractionState")):
            source.findings.append(
                Finding(
                    "I403",
                    f'"{key}" is stale: no code uses it any more',
                    self.location(key_at),
                    locale=source.locale,
                    key=key,
                )
            )
            return
        localizations = self._localizations(key, fields.get("localizations"))
        if localizations is None or (not key and not localizations):
            return
        self._read_source(key, key_at, localizations.pop(source.locale, None))
        for locale, localization in localizations.items():
            self._read_translation(self._catalog(locale), key, localization)

    def _catalog(self, locale: str) -> Catalog:
        catalog = self.catalogs.get(locale)
        if catalog is None:
            catalog = self.catalogs[locale] = Catalog(self.path, locale)
        return catalog

    def _invalid(self, catalog: Catalog, key: str, message: str, at: jsonpos.Anchor) -> None:
        catalog.findings.append(
            Finding("G001", message, self.location(at), locale=catalog.locale, key=key)
        )

    def _localizations(
        self, key: str, member: jsonpos.JsonMember | None
    ) -> dict[str, jsonpos.JsonMember] | None:
        """The localizations of an entry by normalized locale; ``None`` when unreadable."""
        if member is None:
            return {}
        _name, _name_at, node, node_at = member
        source = self.source
        if not isinstance(node, tuple):
            message = f'"{key}": localizations is {jsonpos.kind(node)}, not an object'
            self._invalid(source, key, message, node_at)
            return None
        found: dict[str, jsonpos.JsonMember] = {}
        prefix = f"{key}.localizations"
        for code, localization in self.unique(node, source, prefix, key).items():
            try:
                locale = _normalize(code)
            except locales.LocaleError as error:
                message = f'"{key}": "{code}" is not a valid locale: {error}'
                self._invalid(source, key, message, localization[1])
                continue
            first = found.get(locale)
            if first is not None:
                # `pt_BR` and `pt-BR` are one locale: Xcode would show one of them.
                source.findings.append(
                    Finding(
                        "I004",
                        f'"{prefix}.{code}" is defined twice; the first definition is on '
                        f"line {self.location(first[1]).line}",
                        self.location(localization[1]),
                        locale=locale,
                        key=key,
                    )
                )
                continue
            found[locale] = localization
        return found

    def _read_source(
        self, key: str, key_at: jsonpos.Anchor, localization: jsonpos.JsonMember | None
    ) -> None:
        source = self.source
        built: list[_Built] = []
        if localization is not None:
            simple = self._simple(source, key, localization)
            if simple is not None:
                source.messages[key] = simple[0]
                return
            read = self._read_localization(source, key, localization)
            if read is None:
                return
            built = read
        for item in built:
            if self._store(source, item.entry) and item.base is not None:
                source.optional.add(item.entry.key)
        if all(item.base is not None for item in built):
            # No source value, or only device variants: Xcode shows the key itself.
            implicit = Message(key, key, key_at, jsonpos.inside(key_at), self.document)
            if self._store(source, implicit) and localization is not None:
                source.optional.add(key)

    def _read_translation(
        self, catalog: Catalog, key: str, localization: jsonpos.JsonMember
    ) -> None:
        simple = self._simple(catalog, key, localization)
        if simple is not None:
            message, state = simple
            catalog.messages[key] = message
            if state is not None:
                self._flag(catalog, key, state)
            return
        built = self._read_localization(catalog, key, localization)
        source = self.source
        for item in built or ():
            entry = item.entry
            if not self._store(catalog, entry):
                continue
            if item.state is not None:
                self._flag(catalog, entry.key, item.state)
            if item.base is not None and not (
                entry.key in source.messages or entry.key in source.families
            ):
                self._fill(entry.key, item.base)

    def _flag(self, catalog: Catalog, key: str, state: tuple[jsonpos.Anchor, str]) -> None:
        """Report a model entry of a translation whose value is unconfirmed (I403)."""
        at, name = state
        catalog.findings.append(
            Finding(
                "I403",
                f'"{key}" {_FLAGGED[name]} in {catalog.locale}',
                self.location(at, inside=True),
                locale=catalog.locale,
                key=key,
            )
        )

    def _simple(
        self, catalog: Catalog, key: str, localization: jsonpos.JsonMember
    ) -> tuple[Message, _State] | None:
        """The message of a localization that is a lone ``stringUnit``, as most are.

        ``None`` for any other shape, or when the catalog already has the key: the general
        reading then reads it, or reports it.
        """
        _code, code_at, node, _node_at = localization
        simple = _simple_unit(node)
        if simple is None or key in catalog.messages or key in catalog.families:
            return None
        value, value_at, state = simple
        message = make_message(
            (key, value, code_at, jsonpos.inside(value_at), self.document, True, None)
        )
        return message, state

    def _read_localization(
        self, catalog: Catalog, key: str, localization: jsonpos.JsonMember
    ) -> list[_Built] | None:
        code, code_at, node, node_at = localization
        reader = _Localization(self, catalog, key, f"localizations.{code}")
        try:
            return reader.read(node, node_at, code_at)
        except _MalformedError as error:
            self._invalid(catalog, key, error.message, error.at)
            return None

    def _store(self, catalog: Catalog, entry: Message | PluralFamily) -> bool:
        """Add an entry to a catalog, unless another entry already has its key (I004)."""
        key = entry.key
        if key in catalog.messages or key in catalog.families:
            # Only an entry named like a variant (`a[device=mac]` beside a varied `a`) can.
            first = catalog.location_of(key).line
            catalog.findings.append(
                Finding(
                    "I004",
                    f'"{key}" is defined twice; the first definition is on line {first}',
                    entry.location,
                    locale=catalog.locale,
                    key=key,
                )
            )
            return False
        if isinstance(entry, Message):
            catalog.messages[key] = entry
        else:
            catalog.families[key] = entry
        return True

    def _fill(self, key: str, base: str) -> None:
        """Give the source a variant only a translation has: the source's default value."""
        source = self.source
        if base in source.messages:
            source.messages[key] = source.messages[base]._replace(key=key)
        elif base in source.families:
            family = source.families[base]
            forms = {
                name: form._replace(key=f"{key}.{name}") for name, form in family.forms.items()
            }
            source.families[key] = PluralFamily(key, forms, family.at, family.positions)
        else:
            return
        source.optional.add(key)


class _Localization:
    """Reads one localization of an entry into model entries, or raises _MalformedError.

    A node of the document comes with its offset (``node``, ``node_at``), which an error
    about it points at.
    """

    def __init__(self, reader: _Reader, catalog: Catalog, key: str, path: str) -> None:
        self.reader = reader
        self.catalog = catalog
        self.key = key
        self.path = path
        self.built: list[_Built] = []
        self.substitutions: _Members = {}
        self._parsed: dict[str, _Substitution] = {}

    def read(
        self, node: jsonpos.JsonValue, node_at: jsonpos.Anchor, where: jsonpos.Anchor
    ) -> list[_Built]:
        fields = self._object(node, node_at, self.path)
        substitutions = fields.get("substitutions")
        if substitutions is not None:
            path = f"{self.path}.substitutions"
            self.substitutions = self._object(substitutions[2], substitutions[3], path)
        kind, content = self._content(fields, self.path, node_at)
        if kind == "stringUnit":
            self._format(self.key, None, content, where, f"{self.path}.stringUnit")
        else:
            self._variations(*content, where, f"{self.path}.variations")
        return self.built

    def _fail(self, problem: str, at: jsonpos.Anchor) -> NoReturn:
        raise _MalformedError(f'"{self.key}" in {self.catalog.locale}: {problem}', at)

    def _object(self, node: jsonpos.JsonValue, node_at: jsonpos.Anchor, path: str) -> _Members:
        if not isinstance(node, tuple):
            self._fail(f"{path} is {jsonpos.kind(node)}, not an object", node_at)
        return self.reader.unique(node, self.catalog, f"{self.key}.{path}", self.key)

    def _content(self, fields: _Members, path: str, at: jsonpos.Anchor) -> tuple[str, _Node]:
        """The ``stringUnit`` or the ``variations`` of a localization or of a device."""
        unit, variations = fields.get("stringUnit"), fields.get("variations")
        if unit is None:
            if variations is None:
                self._fail(f"{path} has neither a stringUnit nor variations", at)
            return "variations", (variations[2], variations[3])
        if variations is not None:
            self._fail(f"{path} has both a stringUnit and variations", variations[1])
        return "stringUnit", (unit[2], unit[3])

    def _variations(
        self, node: jsonpos.JsonValue, node_at: jsonpos.Anchor, where: jsonpos.Anchor, path: str
    ) -> None:
        kinds = self._object(node, node_at, path)
        plural, device = kinds.get("plural"), kinds.get("device")
        if plural is not None and device is not None:
            self._fail(f"{path} varies by both plural and device", device[1])
        if plural is not None:
            family, state = self._family(self.key, (plural[2], plural[3]), where, f"{path}.plural")
            self._add(family, None, state)
        elif device is not None:
            self._devices(device[2], device[3], f"{path}.device")
        else:
            self._fail(f"{path} has no plural or device variation", node_at)

    def _devices(self, node: jsonpos.JsonValue, node_at: jsonpos.Anchor, path: str) -> None:
        devices = self._object(node, node_at, path)
        if not devices:
            self._fail(f"{path} is empty", node_at)
        for name, (_name, name_at, value, value_at) in devices.items():
            key, base = self.key, None
            if name != _DEFAULT_DEVICE:
                key, base = apple.device_key(self.key, name), self.key
            device_path = f"{path}.{name}"
            fields = self._object(value, value_at, device_path)
            kind, content = self._content(fields, device_path, value_at)
            if kind == "stringUnit":
                self._format(key, base, content, name_at, f"{device_path}.stringUnit")
                continue
            variations_path = f"{device_path}.variations"
            plural = self._object(*content, variations_path).get("plural")
            if plural is None:
                self._fail(f"{variations_path} has no plural variation", content[1])
            family, state = self._family(
                key, (plural[2], plural[3]), name_at, f"{variations_path}.plural"
            )
            self._add(family, base, state)

    def _format(
        self, key: str, base: str | None, unit: _Node, where: jsonpos.Anchor, path: str
    ) -> None:
        """A format string: a message and the families of its substitutions."""
        value, value_at, state = self._unit(*unit, path)
        substitutions = self.substitutions
        lone = apple.lone_substitution(value) if substitutions else None
        if lone is not None and lone in substitutions:
            sub = self._substitution(lone)
            family, forms_state = self._family(key, sub.plural, where, sub.path, sub)
            self._add(family, base, self.reader.first(self.catalog, state, forms_state))
            return
        reader = self.reader
        # Without substitutions, a value compiles to itself.
        compiled = apple.SUBSTITUTION.sub(self._positional, value) if substitutions else value
        message = Message(key, compiled, where, jsonpos.inside(value_at), reader.document)
        self._add(message, base, state)
        if not substitutions:
            return
        for name in apple.substitutions(value):
            if name not in substitutions:
                continue
            sub = self._substitution(name)
            family, forms_state = self._family(
                apple.substitution_key(key, name),
                sub.plural,
                sub.name_at,
                sub.path,
                sub,
            )
            variant = None if base is None else apple.substitution_key(base, name)
            self._add(family, variant, forms_state)

    def _positional(self, match: re.Match[str]) -> str:
        """A substitution token as xcstringstool compiles it: with its ``argNum``, if any."""
        written, name = match[0], match["name"]
        if not written.startswith("%#") or name not in self.substitutions:
            return written
        index = self._substitution(name).index
        return f"%{index}$#@{name}@" if index else written

    def _substitution(self, name: str) -> _Substitution:
        parsed = self._parsed.get(name)
        if parsed is not None:
            return parsed
        _name, name_at, node, node_at = self.substitutions[name]
        path = f"{self.path}.substitutions.{name}"
        fields = self._object(node, node_at, path)
        index = None
        arg_num = fields.get("argNum")
        if arg_num is not None:
            number, number_at = arg_num[2], arg_num[3]
            if not (isinstance(number, jsonpos.JsonNumber) and number.text.isdigit()) or (
                int(number.text) == 0
            ):
                self._fail(f"{path}.argNum is not a positive integer", number_at)
            index = str(int(number.text))
        specifier = fields.get("formatSpecifier")
        if specifier is None:
            self._fail(f"{path} has no formatSpecifier", node_at)
        spec, spec_at = specifier[2], specifier[3]
        if not isinstance(spec, str):
            self._fail(f"{path}.formatSpecifier is {jsonpos.kind(spec)}, not a string", spec_at)
        variations = fields.get("variations")
        if variations is None:
            self._fail(f"{path} has no variations", node_at)
        plural = self._object(variations[2], variations[3], f"{path}.variations").get("plural")
        if plural is None:
            self._fail(f"{path}.variations has no plural variation", variations[3])
        arg = f"%{index}${spec}" if index else f"%{spec}"
        parsed = _Substitution(
            arg, index, (plural[2], plural[3]), name_at, f"{path}.variations.plural"
        )
        self._parsed[name] = parsed
        return parsed

    def _family(
        self,
        key: str,
        forms_node: _Node,
        where: jsonpos.Anchor,
        path: str,
        substitution: _Substitution | None = None,
    ) -> tuple[PluralFamily, _State]:
        members = self._object(*forms_node, path)
        if not members:
            self._fail(f"{path} is empty", forms_node[1])
        reader = self.reader
        forms: dict[str, Message] = {}
        state: _State = None
        for category, (_name, category_at, value, value_at) in members.items():
            if category not in _CATEGORIES:
                self._fail(
                    f'{path} has the category "{category}"; a category is '
                    f"{', '.join(PLURAL_CATEGORIES)}",
                    category_at,
                )
            simple = _simple_unit(value)
            if simple is not None:
                text, text_at, form_state = simple
            else:
                form_path = f"{path}.{category}"
                unit = self._object(value, value_at, form_path).get("stringUnit")
                if unit is None:
                    self._fail(f"{form_path} has no stringUnit", value_at)
                text, text_at, form_state = self._unit(unit[2], unit[3], f"{form_path}.stringUnit")
            if substitution is not None:
                text = _compile_arg(text, substitution.arg)
            forms[category] = make_message(
                (
                    f"{key}.{category}",
                    text,
                    category_at,
                    jsonpos.inside(text_at),
                    reader.document,
                    True,
                    None,
                )
            )
            if form_state is not None:
                state = reader.first(self.catalog, state, form_state)
        ordered = {category: forms[category] for category in PLURAL_CATEGORIES if category in forms}
        return PluralFamily(key, ordered, where, reader.document), state

    def _unit(
        self, node: jsonpos.JsonValue, node_at: jsonpos.Anchor, path: str
    ) -> tuple[str, jsonpos.Anchor, _State]:
        """The value of a ``stringUnit``, where it is written, and its state if unconfirmed."""
        fields = self._object(node, node_at, path)
        value = fields.get("value")
        if value is None:
            self._fail(f"{path} has no value", node_at)
        text, text_at = value[2], value[3]
        if not isinstance(text, str):
            self._fail(f"{path}.value is {jsonpos.kind(text)}, not a string", text_at)
        state: _State = None
        written = fields.get("state")
        if written is not None:
            name, name_at = written[2], written[3]
            if not isinstance(name, str):
                self._fail(f"{path}.state is {jsonpos.kind(name)}, not a string", name_at)
            if name in _FLAGGED:
                state = (name_at, name)
        return text, text_at, state

    def _add(self, entry: Message | PluralFamily, base: str | None, state: _State) -> None:
        self.built.append(_Built(entry, base, state))


def _simple_unit(node: jsonpos.JsonValue) -> tuple[str, jsonpos.Anchor, _State] | None:
    """The value, anchor and flagged state of a localization that is a lone ``stringUnit``.

    The unit holds a string ``value`` and maybe a string ``state``, each written once; any
    other shape is ``None``, left to the general reading, which reports what is wrong.
    """
    if not isinstance(node, tuple) or len(node) != 1:
        return None
    name, unit = node[0]
    if name != "stringUnit" or not isinstance(unit, tuple):
        return None
    value: str | None = None
    value_slot = 0
    state: _State = None
    seen_state = False
    slot = -1
    for field, content in unit:
        slot += 2
        if not isinstance(content, str):
            return None
        if field == "value" and value is None:
            value, value_slot = content, slot
        elif field == "state" and not seen_state:
            seen_state = True
            if content in _FLAGGED:
                state = ((unit, slot, 0), content)
        else:
            return None
    if value is None:
        return None
    return value, (unit, value_slot, 0), state


def _compile_arg(value: str, arg: str) -> str:
    """A substitution form with ``%arg`` replaced by the substitution's specifier."""
    return _ARG.sub(lambda match: match[0] if match[0] == "%%" else arg, value)


def _is_false(member: jsonpos.JsonMember | None) -> bool:
    return member is not None and member[2] is False


def _is_stale(member: jsonpos.JsonMember | None) -> bool:
    return member is not None and member[2] == "stale"
