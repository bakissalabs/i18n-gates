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

import re
from dataclasses import dataclass
from typing import NoReturn

from i18n_gates import jsonpos, locales
from i18n_gates.formats import ParseError, SourceFile, apple, json
from i18n_gates.model import PLURAL_CATEGORIES, Catalog, Finding, Location, Message, PluralFamily

#: The rule this module reports besides G001 and I004, which every reader reports.
RULES = ("I403",)

#: How a finding says each unconfirmed state of a translation.
_FLAGGED = {"new": "is new", "needs_review": "needs review", "stale": "is stale"}
_CATEGORIES = frozenset(PLURAL_CATEGORIES)
_DEFAULT_DEVICE = "other"
# `%%` is a literal percent sign: xcstringstool leaves `%%arg` alone, and so does the reader.
_ARG = re.compile(r"%%|%arg")

_Members = dict[str, jsonpos.JsonMember]
#: The first unconfirmed state of a model entry: where its value is written, and the state.
_State = tuple[jsonpos.Position, str] | None


def read(source: SourceFile) -> list[Catalog]:
    """Read a String Catalog: the source locale's catalog first, then the others by tag."""
    if source.locale is not None:
        raise AssertionError("a String Catalog holds every locale")
    root = json.parse(source.data)
    if not isinstance(root, jsonpos.JsonObject):
        _refuse(f"a String Catalog is a JSON object, not {jsonpos.kind(root)}", root.position)
    reader = _Reader(source.path, _source_locale(root))
    fields = reader.unique(root, reader.source, "", None)
    strings = fields.get("strings")
    if strings is None:
        _refuse('a String Catalog has no "strings"', root.position)
    if not isinstance(strings.value, jsonpos.JsonObject):
        _refuse(
            f'"strings" is {jsonpos.kind(strings.value)}, not an object', strings.value.position
        )
    for key, member in reader.unique(strings.value, reader.source, "", None).items():
        reader.entry(key, member)
    locale = reader.source.locale
    others = sorted(tag for tag in reader.catalogs if tag != locale)
    return [reader.source, *(reader.catalogs[tag] for tag in others)]


def _source_locale(root: jsonpos.JsonObject) -> str:
    """The normalized ``sourceLanguage``, from its first definition."""
    member = next((member for member in root.members if member.key == "sourceLanguage"), None)
    if member is None:
        _refuse('a String Catalog has no "sourceLanguage"', root.position)
    value = member.value
    if not isinstance(value, jsonpos.JsonString):
        _refuse(f'"sourceLanguage" is {jsonpos.kind(value)}, not a string', value.position)
    try:
        return locales.normalize(value.value)
    except locales.LocaleError as error:
        _refuse(f'"sourceLanguage" is not a valid locale: {error}', value.position)


def _refuse(message: str, position: jsonpos.Position) -> NoReturn:
    raise ParseError(message, position.line, position.column)


def _first(*states: _State) -> _State:
    """The earliest of some states, by position in the file."""
    return min((state for state in states if state is not None), default=None)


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
    """A substitution: what ``%arg`` compiles to, its ``argNum``, and its plural forms."""

    arg: str
    index: str | None
    plural: jsonpos.JsonValue
    position: jsonpos.Position
    path: str


class _MalformedError(Exception):
    """A localization of a shape Xcode refuses: one G001, and the localization is skipped."""

    def __init__(self, message: str, position: jsonpos.Position) -> None:
        super().__init__(message)
        self.message = message
        self.position = position


class _Reader:
    """Reads the entries of one String Catalog into its catalogs."""

    def __init__(self, path: str, source_locale: str) -> None:
        self.path = path
        self.source = Catalog(path, source_locale)
        self.catalogs = {source_locale: self.source}

    def location(self, position: jsonpos.Position, *, inside: bool = False) -> Location:
        """A location from a position; ``inside`` moves past the opening quote of a string."""
        return Location(self.path, position.line, position.column + inside)

    def unique(
        self, node: jsonpos.JsonObject, catalog: Catalog, prefix: str, key: str | None
    ) -> _Members:
        """The members of an object by name, the first of each; the others are I004."""
        members: _Members = {}
        for member in node.members:
            first = members.get(member.key)
            if first is None:
                members[member.key] = member
                continue
            what = f"{prefix}.{member.key}" if prefix else member.key
            catalog.findings.append(
                Finding(
                    "I004",
                    f'"{what}" is defined twice; the first definition is on line '
                    f"{first.key_position.line}",
                    self.location(member.key_position),
                    locale=catalog.locale,
                    key=member.key if key is None else key,
                )
            )
        return members

    def entry(self, key: str, member: jsonpos.JsonMember) -> None:
        """Read one entry of ``strings`` into every locale it has."""
        source = self.source
        node = member.value
        if not isinstance(node, jsonpos.JsonObject):
            self._invalid(
                source, key, f'"{key}" is {jsonpos.kind(node)}, not an object', node.position
            )
            return
        fields = self.unique(node, source, key, key)
        if _is_false(fields.get("shouldTranslate")):
            return
        if _is_stale(fields.get("extractionState")):
            source.findings.append(
                Finding(
                    "I403",
                    f'"{key}" is stale: no code uses it any more',
                    self.location(member.key_position),
                    locale=source.locale,
                    key=key,
                )
            )
            return
        localizations = self._localizations(key, fields.get("localizations"))
        if localizations is None or (not key and not localizations):
            return
        self._read_source(key, member, localizations.pop(source.locale, None))
        for locale, localization in localizations.items():
            self._read_translation(self._catalog(locale), key, localization)

    def _catalog(self, locale: str) -> Catalog:
        catalog = self.catalogs.get(locale)
        if catalog is None:
            catalog = self.catalogs[locale] = Catalog(self.path, locale)
        return catalog

    def _invalid(
        self,
        catalog: Catalog,
        key: str,
        message: str,
        position: jsonpos.Position,
    ) -> None:
        catalog.findings.append(
            Finding("G001", message, self.location(position), locale=catalog.locale, key=key)
        )

    def _localizations(
        self, key: str, member: jsonpos.JsonMember | None
    ) -> dict[str, jsonpos.JsonMember] | None:
        """The localizations of an entry by normalized locale; ``None`` when unreadable."""
        if member is None:
            return {}
        node = member.value
        source = self.source
        if not isinstance(node, jsonpos.JsonObject):
            message = f'"{key}": localizations is {jsonpos.kind(node)}, not an object'
            self._invalid(source, key, message, node.position)
            return None
        found: dict[str, jsonpos.JsonMember] = {}
        prefix = f"{key}.localizations"
        for code, localization in self.unique(node, source, prefix, key).items():
            try:
                locale = locales.normalize(code)
            except locales.LocaleError as error:
                message = f'"{key}": "{code}" is not a valid locale: {error}'
                self._invalid(source, key, message, localization.key_position)
                continue
            first = found.get(locale)
            if first is not None:
                # `pt_BR` and `pt-BR` are one locale: Xcode would show one of them.
                source.findings.append(
                    Finding(
                        "I004",
                        f'"{prefix}.{code}" is defined twice; the first definition is on '
                        f"line {first.key_position.line}",
                        self.location(localization.key_position),
                        locale=locale,
                        key=key,
                    )
                )
                continue
            found[locale] = localization
        return found

    def _read_source(
        self, key: str, member: jsonpos.JsonMember, localization: jsonpos.JsonMember | None
    ) -> None:
        source = self.source
        built: list[_Built] = []
        if localization is not None:
            read = self._read_localization(source, key, localization)
            if read is None:
                return
            built = read
        for item in built:
            if self._store(source, item.entry) and item.base is not None:
                source.optional.add(item.entry.key)
        if all(item.base is not None for item in built):
            # No source value, or only device variants: Xcode shows the key itself.
            where = member.key_position
            implicit = Message(key, key, self.location(where), self.location(where, inside=True))
            if self._store(source, implicit) and localization is not None:
                source.optional.add(key)

    def _read_translation(
        self, catalog: Catalog, key: str, localization: jsonpos.JsonMember
    ) -> None:
        built = self._read_localization(catalog, key, localization)
        for item in built or ():
            entry = item.entry
            if not self._store(catalog, entry):
                continue
            if item.state is not None:
                position, state = item.state
                catalog.findings.append(
                    Finding(
                        "I403",
                        f'"{entry.key}" {_FLAGGED[state]} in {catalog.locale}',
                        self.location(position, inside=True),
                        locale=catalog.locale,
                        key=entry.key,
                    )
                )
            if item.base is not None and entry.key not in self.source.keys:
                self._fill(entry.key, item.base)

    def _read_localization(
        self, catalog: Catalog, key: str, localization: jsonpos.JsonMember
    ) -> list[_Built] | None:
        reader = _Localization(self, catalog, key, f"localizations.{localization.key}")
        try:
            return reader.read(localization.value, localization.key_position)
        except _MalformedError as error:
            self._invalid(catalog, key, error.message, error.position)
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
            source.families[key] = PluralFamily(key, forms, family.location)
        else:
            return
        source.optional.add(key)


class _Localization:
    """Reads one localization of an entry into model entries, or raises _MalformedError."""

    def __init__(self, reader: _Reader, catalog: Catalog, key: str, path: str) -> None:
        self.reader = reader
        self.catalog = catalog
        self.key = key
        self.path = path
        self.built: list[_Built] = []
        self.substitutions: _Members = {}
        self._parsed: dict[str, _Substitution] = {}

    def read(self, node: jsonpos.JsonValue, where: jsonpos.Position) -> list[_Built]:
        fields = self._object(node, self.path)
        substitutions = fields.get("substitutions")
        if substitutions is not None:
            self.substitutions = self._object(substitutions.value, f"{self.path}.substitutions")
        kind, content = self._content(fields, self.path, node.position)
        if kind == "stringUnit":
            self._format(self.key, None, content, where, f"{self.path}.stringUnit")
        else:
            self._variations(content, where, f"{self.path}.variations")
        return self.built

    def _fail(self, problem: str, position: jsonpos.Position) -> NoReturn:
        raise _MalformedError(f'"{self.key}" in {self.catalog.locale}: {problem}', position)

    def _object(self, node: jsonpos.JsonValue, path: str) -> _Members:
        if not isinstance(node, jsonpos.JsonObject):
            self._fail(f"{path} is {jsonpos.kind(node)}, not an object", node.position)
        return self.reader.unique(node, self.catalog, f"{self.key}.{path}", self.key)

    def _content(
        self, fields: _Members, path: str, position: jsonpos.Position
    ) -> tuple[str, jsonpos.JsonValue]:
        """The ``stringUnit`` or the ``variations`` of a localization or of a device."""
        unit, variations = fields.get("stringUnit"), fields.get("variations")
        if unit is None:
            if variations is None:
                self._fail(f"{path} has neither a stringUnit nor variations", position)
            return "variations", variations.value
        if variations is not None:
            self._fail(f"{path} has both a stringUnit and variations", variations.key_position)
        return "stringUnit", unit.value

    def _variations(self, node: jsonpos.JsonValue, where: jsonpos.Position, path: str) -> None:
        kinds = self._object(node, path)
        plural, device = kinds.get("plural"), kinds.get("device")
        if plural is not None and device is not None:
            self._fail(f"{path} varies by both plural and device", device.key_position)
        if plural is not None:
            family, state = self._family(self.key, plural.value, where, f"{path}.plural")
            self._add(family, None, state)
        elif device is not None:
            self._devices(device.value, f"{path}.device")
        else:
            self._fail(f"{path} has no plural or device variation", node.position)

    def _devices(self, node: jsonpos.JsonValue, path: str) -> None:
        devices = self._object(node, path)
        if not devices:
            self._fail(f"{path} is empty", node.position)
        for name, member in devices.items():
            key, base = self.key, None
            if name != _DEFAULT_DEVICE:
                key, base = apple.device_key(self.key, name), self.key
            device_path = f"{path}.{name}"
            fields = self._object(member.value, device_path)
            kind, content = self._content(fields, device_path, member.value.position)
            if kind == "stringUnit":
                self._format(key, base, content, member.key_position, f"{device_path}.stringUnit")
                continue
            variations_path = f"{device_path}.variations"
            plural = self._object(content, variations_path).get("plural")
            if plural is None:
                self._fail(f"{variations_path} has no plural variation", content.position)
            family, state = self._family(
                key, plural.value, member.key_position, f"{variations_path}.plural"
            )
            self._add(family, base, state)

    def _format(
        self,
        key: str,
        base: str | None,
        node: jsonpos.JsonValue,
        where: jsonpos.Position,
        path: str,
    ) -> None:
        """A format string: a message and the families of its substitutions."""
        value, position, state = self._unit(node, path)
        lone = apple.lone_substitution(value)
        if lone is not None and lone in self.substitutions:
            substitution = self._substitution(lone)
            family, forms_state = self._family(
                key, substitution.plural, where, substitution.path, substitution
            )
            self._add(family, base, _first(state, forms_state))
            return
        reader = self.reader
        compiled = apple.SUBSTITUTION.sub(self._positional, value)
        message = Message(
            key, compiled, reader.location(where), reader.location(position, inside=True)
        )
        self._add(message, base, state)
        for name in apple.substitutions(value):
            if name not in self.substitutions:
                continue
            substitution = self._substitution(name)
            family, forms_state = self._family(
                apple.substitution_key(key, name),
                substitution.plural,
                substitution.position,
                substitution.path,
                substitution,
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
        member = self.substitutions[name]
        path = f"{self.path}.substitutions.{name}"
        fields = self._object(member.value, path)
        index = None
        arg_num = fields.get("argNum")
        if arg_num is not None:
            number = arg_num.value
            if not (isinstance(number, jsonpos.JsonNumber) and number.text.isdigit()) or (
                int(number.text) == 0
            ):
                self._fail(f"{path}.argNum is not a positive integer", number.position)
            index = str(int(number.text))
        specifier = fields.get("formatSpecifier")
        if specifier is None:
            self._fail(f"{path} has no formatSpecifier", member.value.position)
        if not isinstance(specifier.value, jsonpos.JsonString):
            kind = jsonpos.kind(specifier.value)
            self._fail(f"{path}.formatSpecifier is {kind}, not a string", specifier.value.position)
        variations = fields.get("variations")
        if variations is None:
            self._fail(f"{path} has no variations", member.value.position)
        plural = self._object(variations.value, f"{path}.variations").get("plural")
        if plural is None:
            self._fail(f"{path}.variations has no plural variation", variations.value.position)
        spec = specifier.value.value
        arg = f"%{index}${spec}" if index else f"%{spec}"
        parsed = _Substitution(
            arg, index, plural.value, member.key_position, f"{path}.variations.plural"
        )
        self._parsed[name] = parsed
        return parsed

    def _family(
        self,
        key: str,
        node: jsonpos.JsonValue,
        where: jsonpos.Position,
        path: str,
        substitution: _Substitution | None = None,
    ) -> tuple[PluralFamily, _State]:
        members = self._object(node, path)
        if not members:
            self._fail(f"{path} is empty", node.position)
        reader = self.reader
        forms: dict[str, Message] = {}
        state: _State = None
        for category, member in members.items():
            if category not in _CATEGORIES:
                self._fail(
                    f'{path} has the category "{category}"; a category is '
                    f"{', '.join(PLURAL_CATEGORIES)}",
                    member.key_position,
                )
            form_path = f"{path}.{category}"
            unit = self._object(member.value, form_path).get("stringUnit")
            if unit is None:
                self._fail(f"{form_path} has no stringUnit", member.value.position)
            value, position, form_state = self._unit(unit.value, f"{form_path}.stringUnit")
            if substitution is not None:
                value = _compile_arg(value, substitution.arg)
            forms[category] = Message(
                f"{key}.{category}",
                value,
                reader.location(member.key_position),
                reader.location(position, inside=True),
            )
            state = _first(state, form_state)
        ordered = {category: forms[category] for category in PLURAL_CATEGORIES if category in forms}
        return PluralFamily(key, ordered, reader.location(where)), state

    def _unit(self, node: jsonpos.JsonValue, path: str) -> tuple[str, jsonpos.Position, _State]:
        """The value of a ``stringUnit``, where it is written, and its state if unconfirmed."""
        fields = self._object(node, path)
        value = fields.get("value")
        if value is None:
            self._fail(f"{path} has no value", node.position)
        if not isinstance(value.value, jsonpos.JsonString):
            self._fail(
                f"{path}.value is {jsonpos.kind(value.value)}, not a string", value.value.position
            )
        state: _State = None
        written = fields.get("state")
        if written is not None:
            if not isinstance(written.value, jsonpos.JsonString):
                kind = jsonpos.kind(written.value)
                self._fail(f"{path}.state is {kind}, not a string", written.value.position)
            if written.value.value in _FLAGGED:
                state = (written.value.position, written.value.value)
        return value.value.value, value.value.position, state

    def _add(self, entry: Message | PluralFamily, base: str | None, state: _State) -> None:
        self.built.append(_Built(entry, base, state))


def _compile_arg(value: str, arg: str) -> str:
    """A substitution form with ``%arg`` replaced by the substitution's specifier."""
    return _ARG.sub(lambda match: match[0] if match[0] == "%%" else arg, value)


def _is_false(member: jsonpos.JsonMember | None) -> bool:
    return (
        member is not None
        and isinstance(member.value, jsonpos.JsonLiteral)
        and member.value.value is False
    )


def _is_stale(member: jsonpos.JsonMember | None) -> bool:
    return (
        member is not None
        and isinstance(member.value, jsonpos.JsonString)
        and member.value.value == "stale"
    )
