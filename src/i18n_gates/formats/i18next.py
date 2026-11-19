"""The ``i18next`` format: i18next JSON v4 resources (i18next 21 and later), one locale per file.

The file is read the way i18next resolves it with its default options:

- Nested objects flatten into keys joined by ``.``, the default ``keySeparator``: a flat
  ``"cart.title"`` and ``{"cart": {"title": …}}`` read the same, and a key written both ways
  is reported once flattened, like a key written twice in one object.
- An array is a list of values that i18next resolves by index: ``t("steps.0")`` walks into the
  array like into an object, and ``returnObjects`` or ``joinArrays`` render all of it. Its
  items are therefore read as the keys ``steps.0``, ``steps.1``, and an object in an array as
  ``steps.0.title``. Any other value (a number, ``true``, ``false``, ``null``) is a G001
  finding: i18next never renders it as a translation.
- Plural forms are suffixed keys (``pluralSeparator`` ``_``): ``item_one`` and ``item_other``
  form the cardinal family ``item``, and ``place_ordinal_one`` and ``place_ordinal_two`` the
  ordinal family ``place_ordinal``, as i18next looks them up for ``{count}`` and
  ``{count, ordinal: true}``. A context comes before the suffix (``friend_male_one``), so it
  needs nothing of its own: ``friend_male`` is the family. A key that is also the base of its
  forms (``item`` next to ``item_one``) cannot be both a message and a family, so its forms
  stay plain keys, compared one by one. The v3 suffixes ``_plural`` and ``_0`` name no plural
  form.
- A family has two forms or more. A single form is one only when it is ``other`` and the
  locale needs nothing else: CLDR requires only ``other`` of Japanese, Chinese, Korean or Thai
  cardinals (``item_other``), and of German ordinals (``rank_ordinal_other``). Anywhere else,
  a lone ``reason_other`` or ``step_one`` stays a plain key, since snake_case keys such as
  ``gender_other`` ("Other") are common. The trade-off: in a locale with several categories,
  a plural written with its ``_other`` form only reads as the plain key ``item_other``, so it
  is reported as a missing key and an unknown one (I001, I002) rather than as an incomplete
  family (I201). A locale CLDR does not know keeps a lone form plain.
- Since i18next 21.6, ``t(key, {count: 0})`` looks ``key_zero`` up in every language, before
  the CLDR form, and never for an ordinal. ``item_zero`` is therefore always a form of its
  family, and a cardinal family is marked ``exact_zero``: its ``zero`` form is selected for 0
  in every locale, and is the CLDR ``zero`` category itself in Arabic or Latvian.

Unlike ``json.loads``, a key written twice is reported, not silently replaced by its last value.
"""

from __future__ import annotations

from i18n_gates import files, jsonpos, plurals
from i18n_gates.formats import ParseError, SourceFile
from i18n_gates.model import PLURAL_CATEGORIES, Catalog, Finding, Location, Message, PluralFamily
from i18n_gates.plurals import Kind

_CATEGORIES = frozenset(PLURAL_CATEGORIES)
_ORDINAL = "_ordinal"


def read(source: SourceFile) -> list[Catalog]:
    """Read an i18next JSON catalog."""
    if source.locale is None:
        raise AssertionError("an i18next file names its locale in its path")
    try:
        root = jsonpos.parse(files.decode_utf8(source.data))
    except files.FileReadError as error:
        raise ParseError(error.message, error.line, error.column) from error
    except jsonpos.JsonError as error:
        raise ParseError(error.message, error.position.line, error.position.column) from error
    if not isinstance(root, jsonpos.JsonObject):
        position = root.position
        raise ParseError(
            f"a catalog is a JSON object, not {jsonpos.kind(root)}", position.line, position.column
        )
    catalog = Catalog(source.path, source.locale)
    _object(root, "", catalog)
    _group_plurals(catalog)
    return [catalog]


def _location(path: str, position: jsonpos.Position) -> Location:
    return Location(path, position.line, position.column)


def _object(node: jsonpos.JsonObject, prefix: str, catalog: Catalog) -> None:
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
        _value(member.value, key, where, catalog)


def _value(value: jsonpos.JsonValue, key: str, where: Location, catalog: Catalog) -> None:
    if isinstance(value, jsonpos.JsonObject):
        _object(value, key, catalog)
    elif isinstance(value, jsonpos.JsonArray):
        for index, item in enumerate(value.items):
            _value(item, f"{key}.{index}", _location(catalog.path, item.position), catalog)
    elif isinstance(value, jsonpos.JsonString):
        existing = catalog.messages.get(key)
        if existing is not None:
            # "a.b" written flat and as {"a": {"b": …}} collide once flattened.
            _duplicate(catalog, key, where, existing.location.line)
            return
        catalog.messages[key] = Message(
            key, value.value, where, _location(catalog.path, value.position)
        )
    else:
        catalog.findings.append(
            Finding(
                "G001",
                f'"{key}" is {jsonpos.kind(value)}; a value is a string, an object or an array',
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


def _group_plurals(catalog: Catalog) -> None:
    """Gather ``key_<category>`` and ``key_ordinal_<category>`` messages into families."""
    leaves = set(catalog.messages)
    candidates: dict[str, dict[str, Message]] = {}
    for key, message in catalog.messages.items():
        base, _, category = key.rpartition("_")
        if base and category in _CATEGORIES:
            candidates.setdefault(base, {})[category] = message
    rules = plurals.lookup(catalog.locale)
    for base, forms in candidates.items():
        ordinal = base.endswith(_ORDINAL) and len(base) > len(_ORDINAL)
        if base in leaves or (
            len(forms) < 2
            and not _only_other(forms, rules, Kind.ORDINAL if ordinal else Kind.CARDINAL)
        ):
            continue
        ordered = {category: forms[category] for category in PLURAL_CATEGORIES if category in forms}
        first = min(ordered.values(), key=lambda message: message.location.sort_key())
        catalog.families[base] = PluralFamily(
            base, ordered, first.location, ordinal=ordinal, exact_zero=not ordinal
        )
        for message in ordered.values():
            del catalog.messages[message.key]


def _only_other(forms: dict[str, Message], rules: plurals.PluralRules | None, kind: Kind) -> bool:
    """Whether a single form is ``other`` and the locale requires no other category."""
    if rules is None or "other" not in forms:
        return False
    return [category.name for category in rules.of(kind) if category.required] == ["other"]
