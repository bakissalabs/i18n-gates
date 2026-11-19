"""The ``stringsdict`` format: Apple ``.stringsdict`` property lists, one locale per file.

A file holds one locale, named by its folder (``en.lproj/Localizable.stringsdict``). It is a
property list, XML or binary (``xcstringstool compile`` writes either), whose root dictionary
maps each key to an entry:

- ``NSStringLocalizedFormatKey`` is the format string. Each ``%#@name@`` in it substitutes the
  variable ``name``, a dictionary of the entry whose ``NSStringFormatSpecTypeKey`` is
  ``NSStringPluralRuleType`` and whose ``zero`` … ``other`` strings are the plural forms;
  ``NSStringFormatValueTypeKey`` and the other ``NS…`` keys of a variable say nothing to check.
- ``NSStringDeviceSpecificRuleType`` maps devices (``iphone``, ``mac``…) to the value each
  shows, ``NSStringVariableWidthRuleType`` widths (``20``, ``50``…) to the value of each
  width. A variant is a string or, as Xcode compiles a device variant that varies by plural, an
  entry of its own.

The entries map to the model as formats/apple.py names them. A format string that is nothing
but one substitution (``%#@value@``, how Xcode compiles a plain plural) is the plural family
of the key itself. Any other format string is the message of the key, and each variable it
substitutes is the family ``key[name]``. A device variant is ``key[device=iphone]`` and a width
variant ``key[width=20]``; device ``other``, the value of every other device, is the key
itself. Variant keys are optional in the other locales, as a translation that does not vary
shows its default value everywhere; the reader cannot tell the source locale, so every variant
key it reads is optional, and only those of the source catalog matter.

Specifiers are kept as written: Xcode compiles the forms of a String Catalog to ``%1$lld item``,
a hand-written file usually writes ``%d item``, and both are what Foundation formats. A
variable the format string never substitutes is ignored, as Foundation ignores it; a
substituted variable that is not defined, an unknown plural category or a value of the wrong
type is reported and its entry skipped. Of a key written twice in one dictionary, the first
definition is kept and the other reported. A family is located at its variable, a form at its
category key, and its value at its text. A binary property list has no lines: everything read
from one is located at the file.
"""

from __future__ import annotations

from collections.abc import Callable

from i18n_gates.formats import ParseError, SourceFile, apple, plist
from i18n_gates.formats.plist import PDict, PEntry, Position, PString
from i18n_gates.model import PLURAL_CATEGORIES, Catalog, Finding, Location, Message, PluralFamily

_FORMAT = "NSStringLocalizedFormatKey"
_DEVICE_RULE = "NSStringDeviceSpecificRuleType"
_WIDTH_RULE = "NSStringVariableWidthRuleType"
_SPEC_TYPE = "NSStringFormatSpecTypeKey"
_PLURAL_RULE = "NSStringPluralRuleType"
# The prefix of the keys Foundation reserves: in a variable, those say nothing about its forms.
_RESERVED_PREFIX = "NS"
_OTHER_DEVICE = "other"
_CATEGORIES = frozenset(PLURAL_CATEGORIES)


def read(source: SourceFile) -> list[Catalog]:
    """Read a ``.stringsdict`` file."""
    if source.locale is None:
        raise AssertionError("a .stringsdict file names its locale in its folder")
    try:
        root = plist.parse(source.data)
    except plist.PlistError as error:
        raise ParseError(error.message, error.line, error.column) from error
    if not isinstance(root, PDict):
        line, column = root.position or (None, None)
        raise ParseError("the root of a .stringsdict file is not a <dict>", line, column)
    catalog = Catalog(source.path, source.locale)
    _Reader(catalog).read(root)
    return [catalog]


def _device_key(key: str, device: str) -> str:
    return key if device == _OTHER_DEVICE else apple.device_key(key, device)


class _Reader:
    """Adds the entries of a root dictionary to a catalog."""

    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog

    def read(self, root: PDict) -> None:
        for entry in self._unique(root, lambda name: name):
            if isinstance(entry.value, PDict):
                self._entry(entry.key, entry.value, entry.key_position, optional=False)
            else:
                self._problem(f'"{entry.key}" is not a <dict>', entry.key_position, entry.key)

    def _entry(self, key: str, node: PDict, where: Position | None, *, optional: bool) -> None:
        """Read an entry: its format string, its variables and its variants."""
        fields = {field.key: field for field in self._unique(node, f"{key}.{{}}".format, key)}
        rules = [
            (fields[name], name_of)
            for name, name_of in ((_DEVICE_RULE, _device_key), (_WIDTH_RULE, apple.width_key))
            if name in fields
        ]
        if _FORMAT not in fields and not rules:
            self._problem(f'"{key}" has no {_FORMAT}, {_DEVICE_RULE} or {_WIDTH_RULE}', where, key)
            return
        if _FORMAT in fields:
            self._format(key, fields[_FORMAT], fields, where, optional=optional)
        for rule, name_of in rules:
            self._variants(key, rule, name_of, optional=optional)

    def _format(
        self,
        key: str,
        field: PEntry,
        fields: dict[str, PEntry],
        where: Position | None,
        *,
        optional: bool,
    ) -> None:
        """Read a format string and the variables it substitutes."""
        text = field.value
        if not isinstance(text, PString):
            self._problem(f'the {_FORMAT} of "{key}" is not a <string>', field.key_position, key)
            return
        lone = apple.lone_substitution(text.value)
        if lone is None:
            message = Message(
                key, text.value, self._location(where), self._location(text.value_position)
            )
            self._add_message(message, optional=optional)
        for name in apple.substitutions(text.value):
            if name not in fields:
                self._problem(
                    f'"{key}" substitutes %#@{name}@, but defines no variable "{name}"',
                    text.value_position,
                    key,
                )
                continue
            family = key if lone is not None else apple.substitution_key(key, name)
            self._variable(family, fields[name], optional=optional)

    def _variable(self, family: str, field: PEntry, *, optional: bool) -> None:
        """Read a plural variable into the family ``family``."""
        node = field.value
        if not isinstance(node, PDict):
            self._problem(f'"{family}" is not a <dict>', field.key_position, family)
            return
        entries = self._unique(node, f"{family}.{{}}".format, family)
        spec = node.get(_SPEC_TYPE)
        if not isinstance(spec, PString) or spec.value != _PLURAL_RULE:
            found = f'"{spec.value}"' if isinstance(spec, PString) else "missing"
            self._problem(
                f'"{family}" has the {_SPEC_TYPE} {found}; a variable is {_PLURAL_RULE}',
                field.key_position,
                family,
            )
            return
        forms: dict[str, Message] = {}
        for entry in entries:
            category, value = entry.key, entry.value
            if category in _CATEGORIES:
                if isinstance(value, PString):
                    forms[category] = Message(
                        f"{family}.{category}",
                        value.value,
                        self._location(entry.key_position),
                        self._location(value.value_position),
                    )
                else:
                    self._problem(
                        f'"{family}.{category}" is not a <string>', entry.key_position, family
                    )
            elif not category.startswith(_RESERVED_PREFIX):
                self._problem(
                    f'"{family}" has the plural category "{category}"; '
                    f"a category is {', '.join(PLURAL_CATEGORIES)}",
                    entry.key_position,
                    family,
                )
        if not forms:
            return
        ordered = {category: forms[category] for category in PLURAL_CATEGORIES if category in forms}
        location = self._location(field.key_position)
        if self._claim(family, location):
            self.catalog.families[family] = PluralFamily(family, ordered, location)
            if optional:
                self.catalog.optional.add(family)

    def _variants(
        self, key: str, field: PEntry, name_of: Callable[[str, str], str], *, optional: bool
    ) -> None:
        """Read the device or width variants of an entry."""
        node = field.value
        if not isinstance(node, PDict):
            self._problem(f'the {field.key} of "{key}" is not a <dict>', field.key_position, key)
            return
        for entry in self._unique(node, lambda name: name_of(key, name)):
            variant = name_of(key, entry.key)
            value = entry.value
            is_optional = optional or variant != key
            if isinstance(value, PString):
                message = Message(
                    variant,
                    value.value,
                    self._location(entry.key_position),
                    self._location(value.value_position),
                )
                self._add_message(message, optional=is_optional)
            elif isinstance(value, PDict):
                self._entry(variant, value, entry.key_position, optional=is_optional)
            else:
                self._problem(
                    f'"{variant}" is neither a <string> nor a <dict>', entry.key_position, variant
                )

    def _add_message(self, message: Message, *, optional: bool) -> None:
        if self._claim(message.key, message.location):
            self.catalog.messages[message.key] = message
            if optional:
                self.catalog.optional.add(message.key)

    def _claim(self, key: str, location: Location) -> bool:
        """Whether ``key`` is still free; a key read twice is reported, the first one kept.

        Only distinct spellings meet here, as a device ``other`` and a format string of one
        entry: a key written twice in one dictionary is reported by :meth:`_unique`.
        """
        catalog = self.catalog
        if key not in catalog.messages and key not in catalog.families:
            return True
        self._duplicate(key, location, catalog.location_of(key).line, key)
        return False

    def _unique(
        self, node: PDict, what: Callable[[str], str], key: str | None = None
    ) -> list[PEntry]:
        """The entries of a dictionary, the first of a key written twice, the others reported.

        ``what`` names an entry in the report, ``key`` is the catalog key it concerns (by
        default, its name).
        """
        first: dict[str, Position | None] = {}
        unique: list[PEntry] = []
        for entry in node.entries:
            if entry.key in first:
                first_line = self._location(first[entry.key]).line
                self._duplicate(
                    what(entry.key), self._location(entry.key_position), first_line, key
                )
                continue
            first[entry.key] = entry.key_position
            unique.append(entry)
        return unique

    def _location(self, position: Position | None) -> Location:
        if position is None:
            return Location(self.catalog.path)
        return Location(self.catalog.path, position.line, position.column)

    def _problem(self, message: str, where: Position | None, key: str) -> None:
        catalog = self.catalog
        catalog.findings.append(
            Finding("G001", message, self._location(where), locale=catalog.locale, key=key)
        )

    def _duplicate(
        self, what: str, where: Location, first_line: int | None, key: str | None
    ) -> None:
        catalog = self.catalog
        catalog.findings.append(
            Finding(
                "I004",
                f'"{what}" is defined twice; the first definition is on line {first_line}',
                where,
                locale=catalog.locale,
                key=key or what,
            )
        )
