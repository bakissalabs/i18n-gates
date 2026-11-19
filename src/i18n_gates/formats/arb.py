"""The ``arb`` format: Flutter's Application Resource Bundles, one locale per file.

An ARB file is a flat JSON object. A key that does not start with ``@`` is a message, whose
value is an ICU string: plurals and selects are written inside it, so there is no plural
family. ``@key`` holds the metadata of ``key`` (its description, its ``placeholders``) and
``@@key`` the metadata of the file, such as ``@@locale``.

Values are read as Flutter's ``gen_l10n`` reads them by default (``use-escaping: false``):
apostrophes are literal text, the ``flutter-icu`` dialect. A message whose metadata declares
``placeholders`` must use exactly those: an argument it does not declare (I101) is most likely
a typo that ``gen_l10n`` silently turns into a new parameter, and a declared placeholder the
message never uses (I102) is a parameter the text drops. Without ``placeholders``, ``gen_l10n``
infers them from the text, and so does the gate.
"""

from __future__ import annotations

from i18n_gates import files, jsonpos, locales
from i18n_gates.formats import ParseError, SourceFile
from i18n_gates.model import Catalog, Finding, Location, Message
from i18n_gates.placeholders import flutter_icu

#: The dialect of every message: ICU with literal apostrophes.
SYNTAX = "flutter-icu"

_LOCALE = "@@locale"
_PLACEHOLDERS = "placeholders"


def read(source: SourceFile) -> list[Catalog]:
    """Read an ARB catalog."""
    if source.locale is None:
        raise AssertionError("an arb file names its locale in its path")
    try:
        text = files.decode_utf8(source.data)
    except files.FileReadError as error:
        raise ParseError(error.message, error.line, error.column) from error
    catalog = Catalog(source.path, source.locale)
    if not text.strip():
        # gen_l10n reads a blank file as an empty bundle; the loader reports it as empty.
        return [catalog]
    try:
        document = jsonpos.parse(text)
    except jsonpos.JsonError as error:
        raise ParseError(error.message, error.position.line, error.position.column) from error
    reader = _Reader(catalog, document)
    root = document.root
    if not isinstance(root, jsonpos.JsonObject):
        where = reader.location(document.offset)
        raise ParseError(
            f"an ARB file is a JSON object, not {jsonpos.kind(root)}", where.line, where.column
        )
    metadata: dict[str, jsonpos.JsonMember] = {}
    for key, member in reader.unique(root).items():
        _name, key_at, value, value_at = member
        if key.startswith("@@"):
            if key == _LOCALE:
                reader.check_locale(value, value_at)
        elif key.startswith("@"):
            metadata[key[1:]] = member
        elif isinstance(value, str):
            # The value starts past its opening quote; an empty one where its text would.
            catalog.messages[key] = Message(
                key, value, reader.location(key_at), reader.location(value_at + 1), syntax=SYNTAX
            )
        else:
            reader.malformed(key, value, value_at, "a message is a string")
    for key, (_name, _key_at, value, value_at) in metadata.items():
        reader.check_metadata(key, value, value_at)
    return [catalog]


class _Reader:
    """Checks the members of one ARB document into its catalog."""

    def __init__(self, catalog: Catalog, document: jsonpos.Document) -> None:
        self.catalog = catalog
        self.document = document

    def location(self, offset: int) -> Location:
        line, column = self.document.position(offset)
        return Location(self.catalog.path, line, column)

    def unique(
        self, node: jsonpos.JsonObject, owner: str | None = None, within: str = ""
    ) -> dict[str, jsonpos.JsonMember]:
        """The members of an object by key, reporting every key written twice (I004).

        A runtime keeps one of two members with the same name, so the other one is lost
        whatever it holds; only the first is read, to report each loss once. In metadata,
        ``owner`` is the key of the message and ``within`` names the object; both are left out
        at the top level.
        """
        catalog = self.catalog
        members: dict[str, jsonpos.JsonMember] = {}
        for member in node:
            key, key_at = member[0], member[1]
            first = members.get(key)
            if first is None:
                members[key] = member
                continue
            where = f" in {within}" if within else ""
            catalog.findings.append(
                Finding(
                    "I004",
                    f'"{key}" is defined twice{where}; the first definition is on line '
                    f"{self.location(first[1]).line}",
                    self.location(key_at),
                    locale=catalog.locale,
                    key=key if owner is None else owner,
                )
            )
        return members

    def malformed(
        self, key: str, value: jsonpos.JsonValue, value_at: int, expectation: str, name: str = ""
    ) -> None:
        """Report a value of the wrong type (G001).

        ``key`` is the entry it belongs to; ``name`` shows the value, the key itself by default.
        """
        self.catalog.findings.append(
            Finding(
                "G001",
                f'"{name or key}" is {jsonpos.kind(value)}; {expectation}',
                self.location(value_at),
                locale=self.catalog.locale,
                key=key,
            )
        )

    def check_locale(self, value: jsonpos.JsonValue, value_at: int) -> None:
        """Compare ``@@locale`` with the locale the path names.

        ``gen_l10n`` refuses a file whose ``@@locale`` and name disagree, and takes
        ``@@locale`` when the name holds no locale: either way the file does not serve the
        locale its path says.
        """
        catalog = self.catalog
        if not isinstance(value, str):
            self.malformed(_LOCALE, value, value_at, "it is a locale tag string")
            return
        where = self.location(value_at)
        try:
            declared = locales.normalize(value)
        except locales.LocaleError as error:
            catalog.findings.append(
                Finding("G001", f'"{_LOCALE}": {error}', where, locale=catalog.locale, key=_LOCALE)
            )
            return
        if declared != catalog.locale:
            catalog.findings.append(
                Finding(
                    "I005",
                    f'"{_LOCALE}" is {declared} but the path names {catalog.locale}',
                    where,
                    locale=catalog.locale,
                    key=_LOCALE,
                )
            )

    def check_metadata(self, key: str, value: jsonpos.JsonValue, value_at: int) -> None:
        """Check the shape of ``@key`` and, where it declares placeholders, their use."""
        name = f"@{key}"
        if not isinstance(value, jsonpos.JsonObject):
            self.malformed(key, value, value_at, "metadata is an object", name)
            return
        placeholders = self.unique(value, key, f'"{name}"').get(_PLACEHOLDERS)
        if placeholders is None:
            return
        name = f"{name}.{_PLACEHOLDERS}"
        _placeholders, _at, node, node_at = placeholders
        if not isinstance(node, jsonpos.JsonObject):
            self.malformed(key, node, node_at, "it is an object", name)
            return
        declared = self.unique(node, key, f'"{name}"')
        for placeholder, (_name, _key_at, item, item_at) in declared.items():
            if not isinstance(item, jsonpos.JsonObject):
                self.malformed(
                    key, item, item_at, "a placeholder is an object", f"{name}.{placeholder}"
                )
        message = self.catalog.messages.get(key)
        # gen_l10n reads metadata only for its message; without one, there is nothing to compare.
        if message is not None:
            self.compare(message, declared)

    def compare(self, message: Message, declared: dict[str, jsonpos.JsonMember]) -> None:
        """Report the arguments a message uses but does not declare, and the reverse."""
        catalog = self.catalog
        parsed = flutter_icu.parse(message.value)
        if any(issue.rule == "I103" for issue in parsed.issues):
            # The arguments after the defect are unknown; I103 reports the message itself.
            return
        used = list(dict.fromkeys(placeholder.token for placeholder in parsed.placeholders))
        for name in used:
            if name not in declared:
                catalog.findings.append(
                    Finding(
                        "I101",
                        f'"{message.key}": {{{name}}} is not among the placeholders declared in '
                        f'"@{message.key}"',
                        message.value_location,
                        locale=catalog.locale,
                        key=message.key,
                    )
                )
        for name, (_name, key_at, _value, _value_at) in declared.items():
            if name not in used:
                catalog.findings.append(
                    Finding(
                        "I102",
                        f'"{message.key}": the placeholder {{{name}}} declared in '
                        f'"@{message.key}" is not used by the message',
                        self.location(key_at),
                        locale=catalog.locale,
                        key=message.key,
                    )
                )
