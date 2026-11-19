"""The ``json`` format: flat or nested key-to-string bundles, one locale per file.

Nested objects flatten into dotted keys (``{"cart": {"title": …}}`` is ``cart.title``), so a
flat file and a nested one read the same. Plural forms are ``key.<category>`` children, which
the loader gathers into families. Unlike ``json.loads``, a key written twice is reported, not
silently replaced by its last value.
"""

from __future__ import annotations

from i18n_gates import files, jsonpos
from i18n_gates.formats import ParseError, SourceFile
from i18n_gates.model import Catalog, Finding, Location, Message

_KINDS: dict[type, str] = {
    jsonpos.JsonString: "a string",
    jsonpos.JsonObject: "an object",
    jsonpos.JsonNumber: "a number",
    jsonpos.JsonLiteral: "a literal",
    jsonpos.JsonArray: "an array",
}


def read(source: SourceFile) -> list[Catalog]:
    """Read a JSON catalog."""
    if source.locale is None:
        raise AssertionError("a json file names its locale in its path")
    root = parse(source.data)
    if not isinstance(root, jsonpos.JsonObject):
        position = root.position
        raise ParseError(
            f"a catalog is a JSON object, not {kind(root)}", position.line, position.column
        )
    catalog = Catalog(source.path, source.locale)
    _flatten(root, "", catalog)
    return [catalog]


def parse(data: bytes) -> jsonpos.JsonValue:
    """Decode and parse a JSON file with positions; ParseError where it is invalid."""
    try:
        return jsonpos.parse(files.decode_utf8(data))
    except files.FileReadError as error:
        raise ParseError(error.message, error.line, error.column) from error
    except jsonpos.JsonError as error:
        raise ParseError(error.message, error.position.line, error.position.column) from error


def kind(value: jsonpos.JsonValue) -> str:
    """How a message names the type of a JSON value: "a string", "an object" and so on."""
    return _KINDS[type(value)]


def _location(path: str, position: jsonpos.Position) -> Location:
    return Location(path, position.line, position.column)


def _flatten(node: jsonpos.JsonObject, prefix: str, catalog: Catalog) -> None:
    seen: dict[str, int] = {}
    for member in node.members:
        key = f"{prefix}.{member.key}" if prefix else member.key
        where = _location(catalog.path, member.key_position)
        # A runtime keeps one of two members with the same name, so the other one is lost
        # whatever it holds; only the first is read, to report each loss once.
        first_line = seen.get(member.key)
        if first_line is not None:
            _duplicate(catalog, key, where, first_line)
            continue
        seen[member.key] = member.key_position.line
        value = member.value
        if isinstance(value, jsonpos.JsonObject):
            _flatten(value, key, catalog)
        elif isinstance(value, jsonpos.JsonString):
            existing = catalog.messages.get(key)
            if existing is not None:
                # "a.b" written flat and as {"a": {"b": …}} collide once flattened.
                _duplicate(catalog, key, where, existing.location.line)
                continue
            catalog.messages[key] = Message(
                key, value.value, where, _location(catalog.path, value.position)
            )
        else:
            catalog.findings.append(
                Finding(
                    "G001",
                    f'"{key}" is {kind(value)}; a value is a string or an object',
                    _location(catalog.path, value.position),
                    locale=catalog.locale,
                    key=key,
                )
            )


def _duplicate(catalog: Catalog, key: str, where: Location, first_line: int | None) -> None:
    catalog.findings.append(
        Finding(
            "I004",
            f'"{key}" is defined twice; the first definition is on line {first_line}',
            where,
            locale=catalog.locale,
            key=key,
        )
    )
