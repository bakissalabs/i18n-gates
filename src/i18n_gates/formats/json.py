"""The ``json`` format: flat or nested key-to-string bundles, one locale per file.

Nested objects flatten into dotted keys (``{"cart": {"title": …}}`` is ``cart.title``), so a
flat file and a nested one read the same. Plural forms are ``key.<category>`` children, which
the loader gathers into families. Unlike ``json.loads``, a key written twice is reported, not
silently replaced by its last value.
"""

from __future__ import annotations

from i18n_gates import files, jsonpos
from i18n_gates.formats import ParseError, SourceFile
from i18n_gates.model import Catalog, Finding, Location, make_message


def read(source: SourceFile) -> list[Catalog]:
    """Read a JSON catalog."""
    if source.locale is None:
        raise AssertionError("a json file names its locale in its path")
    document = parse(source.data, source.path)
    root = document.root
    if not isinstance(root, tuple):
        position = document.position(document.offset)
        raise ParseError(
            f"a catalog is a JSON object, not {jsonpos.kind(root)}", position.line, position.column
        )
    catalog = Catalog(source.path, source.locale)
    _flatten(root, "", catalog, document, 1)
    return [catalog]


def parse(data: bytes, path: str) -> jsonpos.Document:
    """Decode and parse the JSON file at ``path``; ParseError where it is invalid."""
    try:
        return jsonpos.parse(files.decode_utf8(data), path)
    except files.FileReadError as error:
        raise ParseError(error.message, error.line, error.column) from error
    except jsonpos.JsonError as error:
        raise ParseError(error.message, error.position.line, error.position.column) from error


def refuse(error: jsonpos.JsonError) -> ParseError:
    """The ParseError of a JSON error a reader finds in a parsed document."""
    return ParseError(error.message, error.position.line, error.position.column)


def _flatten(
    node: jsonpos.JsonObject, prefix: str, catalog: Catalog, document: jsonpos.Document, depth: int
) -> None:
    messages = catalog.messages
    # A runtime keeps one of two members with the same name, so the other one is lost
    # whatever it holds; only the first is read, to report each loss once.
    seen: dict[str, int] | None = None if len(dict(node)) == len(node) else {}
    slot = -2
    for name, value in node:
        slot += 2
        key = f"{prefix}.{name}" if prefix else name
        if seen is not None:
            first = seen.get(name)
            if first is not None:
                _duplicate(catalog, key, document, (node, slot, 0), (node, first, 0))
                continue
            seen[name] = slot
        if isinstance(value, str):
            existing = messages.get(key)
            if existing is not None:
                # "a.b" written flat and as {"a": {"b": …}} collide once flattened.
                _duplicate(catalog, key, document, (node, slot, 0), existing.at)
                continue
            # The value starts past its opening quote; an empty one where its text would.
            messages[key] = make_message(
                (key, value, (node, slot, 0), (node, slot + 1, 1), document, True, None)
            )
        elif isinstance(value, tuple):
            if depth == jsonpos.MAX_DEPTH:
                raise refuse(jsonpos.too_deep(document, (node, slot + 1, 0)))
            _flatten(value, key, catalog, document, depth + 1)
        else:
            catalog.findings.append(
                Finding(
                    "G001",
                    f'"{key}" is {jsonpos.kind(value)}; a value is a string or an object',
                    document.location((node, slot + 1, 0)),
                    locale=catalog.locale,
                    key=key,
                )
            )


def _duplicate(
    catalog: Catalog, key: str, document: jsonpos.Document, at: object, first: object
) -> None:
    where: Location = document.location(at)
    catalog.findings.append(
        Finding(
            "I004",
            f'"{key}" is defined twice; the first definition is on line '
            f"{document.location(first).line}",
            where,
            locale=catalog.locale,
            key=key,
        )
    )
