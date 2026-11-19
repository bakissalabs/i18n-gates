"""The JSON schema of ``i18n-gates.toml``, derived from the model in :mod:`i18n_gates.config`.

Editors and SchemaStore read the published copy, ``schema/i18n-gates.schema.json``; a test
keeps it identical to what this module generates. Run ``python -m i18n_gates.schema`` to
print it. Checks that JSON schema cannot express (a locale tag, a regular expression that
compiles) stay in the validator, so the schema accepts a little more than the tool.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from collections.abc import Mapping
from typing import Any, Literal, cast, get_args, get_origin

from i18n_gates.config import Config, fields_of, is_union, toml_name

SCHEMA_ID = (
    "https://raw.githubusercontent.com/bakissalabs/i18n-gates/main/schema/i18n-gates.schema.json"
)

_SCALARS: dict[Any, str] = {str: "string", bool: "boolean", int: "integer", float: "number"}


def _type_schema(hint: Any, meta: Mapping[str, Any], definitions: dict[str, Any]) -> dict[str, Any]:
    if is_union(hint):
        return _union_schema(hint, meta, definitions)
    if dataclasses.is_dataclass(hint):
        return _reference(cast("type", hint), definitions)
    origin = get_origin(hint)
    if origin is tuple:
        return _array_schema(get_args(hint)[0], meta, definitions)
    if origin is dict:
        return _mapping_schema(get_args(hint)[1], meta, definitions)
    if origin is Literal:
        allowed = list(get_args(hint))
        return {"const": allowed[0]} if len(allowed) == 1 else {"enum": allowed}
    return _scalar_schema(hint, meta)


def _union_schema(
    hint: Any, meta: Mapping[str, Any], definitions: dict[str, Any]
) -> dict[str, Any]:
    # An optional field is simply not required: TOML has no null.
    options = [arg for arg in get_args(hint) if arg is not type(None)]
    if len(options) == 1:
        return _type_schema(options[0], meta, definitions)
    return {"anyOf": [_type_schema(option, meta, definitions) for option in options]}


def _reference(cls: type, definitions: dict[str, Any]) -> dict[str, Any]:
    name = cls.__name__
    if name not in definitions:
        definitions[name] = {}  # reserves the name before recursing
        definitions[name] = _object_schema(cls, definitions)
    return {"$ref": f"#/$defs/{name}"}


def _mapping_schema(
    value_hint: Any, meta: Mapping[str, Any], definitions: dict[str, Any]
) -> dict[str, Any]:
    mapping: dict[str, Any] = {
        "type": "object",
        "additionalProperties": _type_schema(value_hint, meta, definitions),
    }
    if meta.get("key_doc"):
        mapping["propertyNames"] = {"description": meta["key_doc"]}
    return mapping


def _array_schema(
    item_hint: Any, meta: Mapping[str, Any], definitions: dict[str, Any]
) -> dict[str, Any]:
    items = _type_schema(item_hint, meta, definitions)
    array: dict[str, Any] = {"type": "array", "items": items}
    if meta.get("min_items") is not None:
        array["minItems"] = meta["min_items"]
    return {"anyOf": [items, array]} if meta.get("single") else array


def _scalar_schema(hint: Any, meta: Mapping[str, Any]) -> dict[str, Any]:
    scalar: dict[str, Any] = {"type": _SCALARS[hint], **(meta.get("schema") or {})}
    if meta.get("choices") is not None:
        scalar["enum"] = list(meta["choices"]())
    if meta.get("pattern") is not None:
        scalar["pattern"] = meta["pattern"]
    if meta.get("minimum") is not None:
        scalar["minimum"] = meta["minimum"]
    if meta.get("exclusive_minimum") is not None:
        scalar["exclusiveMinimum"] = meta["exclusive_minimum"]
    return scalar


def _object_schema(cls: type, definitions: dict[str, Any]) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    required: list[str] = []
    for item, hint in fields_of(cls):
        name = toml_name(item.name)
        prop = {"description": item.metadata["doc"]}
        prop.update(_type_schema(hint, item.metadata, definitions))
        default = item.default
        if item.default_factory is not dataclasses.MISSING:
            default = item.default_factory()
        if default is dataclasses.MISSING:
            required.append(name)
        elif default is not None:
            prop["default"] = list(default) if isinstance(default, tuple) else default
        properties[name] = prop
    schema: dict[str, Any] = {
        "type": "object",
        "description": (cls.__doc__ or "").strip(),
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


def generate() -> dict[str, Any]:
    """Build the JSON schema (draft 2020-12) of the configuration."""
    definitions: dict[str, Any] = {}
    root = _object_schema(Config, definitions)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        "title": "i18n-gates configuration",
        **root,
        "$defs": dict(sorted(definitions.items())),
    }


def render() -> str:
    """The schema as published: indented JSON with a final newline."""
    return json.dumps(generate(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    sys.stdout.write(render())
