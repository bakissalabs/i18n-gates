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

_KINDS: dict[type, str] = {
    jsonpos.JsonString: "a string",
    jsonpos.JsonNumber: "a number",
    jsonpos.JsonLiteral: "a literal",
    jsonpos.JsonArray: "an array",
    jsonpos.JsonObject: "an object",
}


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
        root = jsonpos.parse(text)
    except jsonpos.JsonError as error:
        raise ParseError(error.message, error.position.line, error.position.column) from error
    if not isinstance(root, jsonpos.JsonObject):
        position = root.position
        raise ParseError(
            f"an ARB file is a JSON object, not {_KINDS[type(root)]}",
            position.line,
            position.column,
        )
    metadata: dict[str, jsonpos.JsonMember] = {}
    for key, member in _unique(root, catalog).items():
        if key.startswith("@@"):
            if key == _LOCALE:
                _check_locale(member.value, catalog)
        elif key.startswith("@"):
            metadata[key[1:]] = member
        elif isinstance(member.value, jsonpos.JsonString):
            catalog.messages[key] = Message(
                key,
                member.value.value,
                _location(catalog, member.key_position),
                _location(catalog, member.value.position),
                syntax=SYNTAX,
            )
        else:
            _malformed(catalog, key, member.value, "a message is a string")
    for key, member in metadata.items():
        _check_metadata(catalog, key, member.value)
    return [catalog]


def _location(catalog: Catalog, position: jsonpos.Position) -> Location:
    return Location(catalog.path, position.line, position.column)


def _unique(
    node: jsonpos.JsonObject, catalog: Catalog, owner: str | None = None, within: str = ""
) -> dict[str, jsonpos.JsonMember]:
    """The members of an object by key, reporting every key written twice (I004).

    A runtime keeps one of two members with the same name, so the other one is lost whatever
    it holds; only the first is read, to report each loss once. In metadata, ``owner`` is the
    key of the message and ``within`` names the object; both are left out at the top level.
    """
    members: dict[str, jsonpos.JsonMember] = {}
    for member in node.members:
        first = members.get(member.key)
        if first is None:
            members[member.key] = member
            continue
        where = f" in {within}" if within else ""
        catalog.findings.append(
            Finding(
                "I004",
                f'"{member.key}" is defined twice{where}; the first definition is on line '
                f"{first.key_position.line}",
                _location(catalog, member.key_position),
                locale=catalog.locale,
                key=member.key if owner is None else owner,
            )
        )
    return members


def _malformed(
    catalog: Catalog, key: str, value: jsonpos.JsonValue, expectation: str, name: str = ""
) -> None:
    """Report a value of the wrong type (G001).

    ``key`` is the entry it belongs to; ``name`` shows the value, the key itself by default.
    """
    catalog.findings.append(
        Finding(
            "G001",
            f'"{name or key}" is {_KINDS[type(value)]}; {expectation}',
            _location(catalog, value.position),
            locale=catalog.locale,
            key=key,
        )
    )


def _check_locale(value: jsonpos.JsonValue, catalog: Catalog) -> None:
    """Compare ``@@locale`` with the locale the path names.

    ``gen_l10n`` refuses a file whose ``@@locale`` and name disagree, and takes ``@@locale``
    when the name holds no locale: either way the file does not serve the locale its path
    says.
    """
    if not isinstance(value, jsonpos.JsonString):
        _malformed(catalog, _LOCALE, value, "it is a locale tag string")
        return
    where = _location(catalog, value.position)
    try:
        declared = locales.normalize(value.value)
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


def _check_metadata(catalog: Catalog, key: str, value: jsonpos.JsonValue) -> None:
    """Check the shape of ``@key`` and, where it declares placeholders, their use."""
    name = f"@{key}"
    if not isinstance(value, jsonpos.JsonObject):
        _malformed(catalog, key, value, "metadata is an object", name)
        return
    placeholders = _unique(value, catalog, key, f'"{name}"').get(_PLACEHOLDERS)
    if placeholders is None:
        return
    name = f"{name}.{_PLACEHOLDERS}"
    if not isinstance(placeholders.value, jsonpos.JsonObject):
        _malformed(catalog, key, placeholders.value, "it is an object", name)
        return
    declared = _unique(placeholders.value, catalog, key, f'"{name}"')
    for placeholder, member in declared.items():
        if not isinstance(member.value, jsonpos.JsonObject):
            _malformed(
                catalog, key, member.value, "a placeholder is an object", f"{name}.{placeholder}"
            )
    message = catalog.messages.get(key)
    # gen_l10n reads metadata only for its message; without one, there is nothing to compare.
    if message is not None:
        _compare(catalog, message, declared)


def _compare(catalog: Catalog, message: Message, declared: dict[str, jsonpos.JsonMember]) -> None:
    """Report the arguments a message uses but does not declare, and the reverse."""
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
    for name, member in declared.items():
        if name not in used:
            catalog.findings.append(
                Finding(
                    "I102",
                    f'"{message.key}": the placeholder {{{name}}} declared in "@{message.key}" '
                    "is not used by the message",
                    _location(catalog, member.key_position),
                    locale=catalog.locale,
                    key=message.key,
                )
            )
