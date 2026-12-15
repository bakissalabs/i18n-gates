"""The configuration: ``i18n-gates.toml``, read with tomllib and validated in full before any read.

The dataclasses below are the single model of the configuration: the validator walks their
type hints and field metadata, and :mod:`i18n_gates.schema` derives the JSON schema from the
same walk, so the two cannot drift apart. A field ``source_locale`` is written
``source-locale`` in TOML; a trailing underscore (``from_``) is dropped.
"""

from __future__ import annotations

import dataclasses
import difflib
import re
import tomllib
import types
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Union, cast, get_args, get_origin, get_type_hints

from i18n_gates import files, locales, rules
from i18n_gates.formats import FORMATS
from i18n_gates.gates import GATES
from i18n_gates.model import PLURAL_CATEGORIES
from i18n_gates.placeholders import SYNTAXES
from i18n_gates.rules import Rule, Severity

CONFIG_FILE = "i18n-gates.toml"
VERSION = 1

#: Extensions of the source files ``constants`` can read without an explicit language.
CONSTANT_LANGUAGES: dict[str, str] = {
    ".go": "go",
    ".swift": "swift",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".dart": "dart",
}


@dataclass(frozen=True, slots=True)
class Issue:
    """One problem in the configuration, at a dotted path such as ``i18n.surfaces[1].format``."""

    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}" if self.path else self.message


class ConfigError(Exception):
    """The configuration cannot be used; ``issues`` lists every problem found."""

    def __init__(self, source: str, issues: list[Issue]) -> None:
        self.source = source
        self.issues = issues
        super().__init__("\n".join(f"{source}: {issue}" for issue in issues))


# --------------------------------------------------------------------------- field metadata


def option(  # noqa: PLR0913 - one keyword per constraint the schema publishes
    doc: str,
    *,
    default: Any = dataclasses.MISSING,
    parse: Callable[[Any], Any] | None = None,
    choices: Callable[[], tuple[Any, ...]] | None = None,
    pattern: str | None = None,
    minimum: float | None = None,
    exclusive_minimum: float | None = None,
    min_items: int | None = None,
    single: bool = False,
    key_parse: Callable[[str], str] | None = None,
    key_doc: str | None = None,
    schema: dict[str, Any] | None = None,
) -> Any:
    """Declare a configuration field.

    ``parse`` validates and may normalize a value, raising ``ValueError`` with the message to
    show; ``choices``, ``pattern`` and the bounds also appear in the JSON schema. ``single``
    lets an array field take a lone item. ``key_parse`` does for table keys what ``parse``
    does for values. ``schema`` adds keywords to the JSON schema for a constraint that
    ``parse`` enforces.
    """
    metadata = {
        "doc": doc,
        "parse": parse,
        "choices": choices,
        "pattern": pattern,
        "minimum": minimum,
        "exclusive_minimum": exclusive_minimum,
        "min_items": min_items,
        "single": single,
        "key_parse": key_parse,
        "key_doc": key_doc,
        "schema": schema,
    }
    if isinstance(default, (dict, list, tuple)) and default:
        raise TypeError("mutable defaults must be empty")
    if isinstance(default, dict):
        return field(default_factory=dict, metadata=metadata)
    return field(default=default, metadata=metadata)


def toml_name(python_name: str) -> str:
    """The TOML key of a dataclass field."""
    return python_name.rstrip("_").replace("_", "-")


# ------------------------------------------------------------------------------ validators


def _locale(value: str) -> str:
    try:
        return locales.normalize(value)
    except locales.LocaleError as error:
        raise ValueError(str(error)) from error


def _pattern(value: str) -> str:
    message = files.validate_pattern(value)
    if message is not None:
        raise ValueError(message)
    return value


def _single_file(value: str) -> str:
    _pattern(value)
    if any(char in value for char in "*?{"):
        raise ValueError("expected a single file, without wildcard or placeholder")
    return value


def _regex(value: str) -> str:
    try:
        re.compile(value)
    except re.error as error:
        raise ValueError(f"invalid regular expression: {error}") from error
    return value


def _locale_regex(value: str) -> str:
    try:
        locales.locale_group(re.compile(value))
    except re.error as error:
        raise ValueError(f"invalid regular expression: {error}") from error
    except ValueError as error:
        raise ValueError(
            "the pattern needs a group named 'locale' or exactly one capture group"
        ) from error
    return value


def _rule_id(value: str) -> str:
    rule = rules.find(value)
    if rule is None:
        hint = rules.suggest(value)
        raise ValueError(f"unknown rule {value!r}" + (f"; did you mean {hint!r}?" if hint else ""))
    return rule.id


def _version(value: int) -> int:
    if value != VERSION:
        raise ValueError(f"unsupported version {value}; this release reads version {VERSION}")
    return value


def _format_names() -> tuple[str, ...]:
    return tuple(FORMATS)


def _syntax_names() -> tuple[str, ...]:
    return tuple(SYNTAXES)


def _plural_categories() -> tuple[str, ...]:
    return PLURAL_CATEGORIES


# ---------------------------------------------------------------------------------- model

_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
_KEY_PATTERNS = "Key patterns: '*' matches any run of characters, '?' one character."


@dataclass(frozen=True, slots=True, kw_only=True)
class LocalesFrom:
    """Read the locales of a surface from its source code."""

    from_: str = option(
        "File that declares the locales, relative to the configuration.", parse=_single_file
    )
    pattern: str = option(
        "Regular expression matching each locale, with one capture group or a group named "
        "'locale'.",
        parse=_locale_regex,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Partial:
    """Keys that only some locales translate: other locales omit them all or none."""

    keys: tuple[str, ...] = option(_KEY_PATTERNS, single=True, min_items=1)
    locales: tuple[str, ...] = option(
        "Locales that translate these keys.", parse=_locale, min_items=1
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Ignore:
    """Suspend a rule for some keys or locales."""

    rule: str = option("Rule ID, such as I001.", parse=_rule_id)
    keys: tuple[str, ...] | None = option(
        _KEY_PATTERNS + " Every key when omitted.", default=None, single=True, min_items=1
    )
    locales: tuple[str, ...] | None = option(
        "Locales concerned; every locale when omitted.", default=None, parse=_locale, min_items=1
    )
    reason: str | None = option("Why the rule is suspended.", default=None)


@dataclass(frozen=True, slots=True, kw_only=True)
class Surface:
    """A set of catalogs in one format: an app, a backend, a website."""

    name: str = option("Unique name of the surface, shown in the output.", pattern=_NAME)
    format: str = option("Catalog format.", choices=_format_names)
    files: tuple[str, ...] = option(
        "Catalog files, relative to the configuration: '*', '**', and the placeholder "
        "{locale} (or {android} for an Android resource folder qualifier). A gettext template "
        "(.pot) takes no placeholder: it is read as the source locale.",
        parse=_pattern,
        single=True,
        min_items=1,
    )
    placeholders: str | None = option(
        "Placeholder syntax; defaults to the format's own.", default=None, choices=_syntax_names
    )
    source_locale: str | None = option(
        "Source locale of this surface; defaults to i18n.source-locale.",
        default=None,
        parse=_locale,
    )
    locales: tuple[str, ...] | LocalesFrom | None = option(
        "Locales the surface serves: a list, or read from code; defaults to the catalogs found. "
        "A file whose name is neither one of them nor a locale CLDR knows is then not read.",
        default=None,
        parse=_locale,
    )
    partial: tuple[Partial, ...] = option("Keys translated by some locales only.", default=())
    ignore: tuple[Ignore, ...] = option("Rules suspended on this surface.", default=())


@dataclass(frozen=True, slots=True, kw_only=True)
class I18n:
    """The i18n gate: every locale of every surface is complete and safe to display."""

    source_locale: str | None = option(
        "Locale every other locale is compared with.", default=None, parse=_locale
    )
    surfaces: tuple[Surface, ...] = option("The catalogs to check.", min_items=1)
    brand_names: tuple[str, ...] = option(
        "Names written identically in every language, never inflected (I302).", default=()
    )
    brand_apostrophe: Literal["allow", "forbid"] = option(
        "Whether a suffix after an apostrophe, as in Turkish, inflects a brand name (I302).",
        default="allow",
    )
    same_locales: bool = option(
        "Require every surface to serve the same locales (I005).", default=False
    )
    plurals: dict[str, tuple[str, ...]] = option(
        "Plural categories to require for a language instead of the CLDR ones (I201), or for "
        "a locale CLDR does not know (I203).",
        default={},
        choices=_plural_categories,
        key_parse=_locale,
        key_doc="A locale.",
    )
    length_ratio: float = option(
        "Longest translation, as a multiple of the source length (I401).",
        default=1.6,
        exclusive_minimum=1,
    )
    length_ratio_min_length: int = option(
        "Source length under which I401 does not apply.", default=12, minimum=0
    )
    untranslated_allow: tuple[str, ...] = option(
        "Values allowed to stay identical to the source (I402).", default=()
    )
    ignore: tuple[Ignore, ...] = option("Rules suspended on every surface.", default=())


@dataclass(frozen=True, slots=True, kw_only=True)
class ConstantSource:
    """Source files that declare the values of a set."""

    name: str = option("Name of the source, shown in the output.", pattern=_NAME)
    files: tuple[str, ...] = option(
        "Source files, relative to the configuration.", parse=_pattern, single=True, min_items=1
    )
    language: Literal["go", "swift", "kotlin", "typescript", "javascript", "dart"] | None = option(
        "Language of the files; inferred from their extension.", default=None
    )
    pattern: str | None = option(
        "Regular expression whose first group is a value, instead of a language.",
        default=None,
        parse=_regex,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ConstantSet:
    """Values that must be identical across sources."""

    name: str = option("Name of the set, shown in the output.", pattern=_NAME)
    sources: tuple[ConstantSource, ...] = option("Where the values are declared.", min_items=1)
    expected: tuple[str, ...] | None = option(
        "Values every source must declare; otherwise every source declares the same set.",
        default=None,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Constants:
    """The constants gate: values that must be identical across languages are."""

    sets: tuple[ConstantSet, ...] = option("The sets of values to compare.", min_items=1)


@dataclass(frozen=True, slots=True, kw_only=True)
class TitleOverlay:
    """Header titles that must not be laid over the controls of their row (A007)."""

    markers: tuple[str, ...] = option(
        "Names of the views that mark a header title, such as a caption view the title "
        "always carries.",
        single=True,
        min_items=1,
    )
    container: str | None = option(
        "Name of the view that lays a header row out, shown in the message as the fix.",
        default=None,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class A11y:
    """The a11y gate: SwiftUI and Compose patterns that break large text or screen readers."""

    compose: tuple[str, ...] = option(
        "Jetpack Compose source directories or files.", default=(), parse=_pattern, single=True
    )
    swiftui: tuple[str, ...] = option(
        "SwiftUI source directories or files.", default=(), parse=_pattern, single=True
    )
    numeric_text: tuple[str, ...] = option(
        "Regular expressions of calls that produce numeric text (A001).",
        default=(),
        parse=_regex,
    )
    numeric_hero: tuple[str, ...] = option(
        "Regular expressions that mark a Compose text as the hero amount of a screen, searched "
        "in the whole call: it must shrink with autoSize before it ends with an ellipsis (A001).",
        default=(),
        parse=_regex,
    )
    numeric_style: tuple[str, ...] = option(
        "Regular expressions of the text styles of amounts, searched in the style argument of a "
        "Compose text: a text in such a style is numeric (A001).",
        default=(),
        parse=_regex,
    )
    interactive_composables: tuple[str, ...] = option(
        "Names of the composables of the project that are actions, given their action as a "
        "trailing lambda (A003).",
        default=(),
    )
    fixed_metrics: tuple[str, ...] = option(
        "Regular expressions of values that never scale with the text, such as density tokens: "
        "a SwiftUI width (A005) or a Compose height (A002) that matches one is fixed.",
        default=(),
        parse=_regex,
    )
    title_overlay: TitleOverlay | None = option(
        "The header titles A007 looks for; without it, A007 reports nothing.", default=None
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Config:
    """An i18n-gates configuration, version 1."""

    version: int = option(
        "Configuration format version.", parse=_version, schema={"const": VERSION}
    )
    i18n: I18n | None = option("The i18n gate.", default=None)
    constants: Constants | None = option("The constants gate.", default=None)
    a11y: A11y | None = option("The a11y gate.", default=None)
    rules: dict[str, Literal["error", "warn", "off"]] = option(
        "Severity of rules by ID: error, warn or off.",
        default={},
        key_parse=_rule_id,
        key_doc="A rule ID.",
    )

    def configured_gates(self) -> list[str]:
        """The gates this configuration declares, in registry order."""
        return [name for name in GATES if getattr(self, name) is not None]

    def severity_of(self, rule: Rule) -> Severity:
        """The severity of a rule once the ``[rules]`` table is applied."""
        configured = self.rules.get(rule.id)
        if configured is None:
            return rule.severity
        return Severity.WARNING if configured == "warn" else Severity(configured)


# ------------------------------------------------------------------------------- the walk


class _Invalid:
    """Marks a value that failed validation; its issue is already recorded."""


INVALID = _Invalid()


#: TOML kinds by Python type; ``bool`` comes before ``int``, its base class.
_KINDS: tuple[tuple[type, str], ...] = (
    (bool, "a boolean"),
    (int, "an integer"),
    (float, "a float"),
    (str, "a string"),
    (list, "an array"),
    (dict, "a table"),
)


def kind_of(value: object) -> str:
    """The TOML kind of a parsed value, for messages."""
    return next((kind for type_, kind in _KINDS if isinstance(value, type_)), "a date or time")


def expected_kind(hint: Any) -> str:
    """The TOML kind a type hint expects, for messages and union dispatch."""
    origin = get_origin(hint)
    if dataclasses.is_dataclass(hint) or origin is dict:
        return "a table"
    if origin is tuple:
        return "an array"
    if origin is Literal:
        return kind_of(get_args(hint)[0])
    return {str: "a string", bool: "a boolean", int: "an integer", float: "a number"}[hint]


def is_union(hint: Any) -> bool:
    """Whether a type hint is ``A | B``."""
    return get_origin(hint) in (Union, types.UnionType)


def fields_of(cls: type) -> list[tuple[dataclasses.Field[Any], Any]]:
    """The fields of a model dataclass with their resolved type hints."""
    hints = get_type_hints(cls)
    return [(item, hints[item.name]) for item in dataclasses.fields(cls)]


def _suggestion(value: str, candidates: list[str]) -> str:
    match = difflib.get_close_matches(value, candidates, n=1, cutoff=0.6)
    return f"; did you mean {match[0]!r}?" if match else ""


class _Walker:
    def __init__(self) -> None:
        self.issues: list[Issue] = []

    def fail(self, path: str, message: str) -> _Invalid:
        self.issues.append(Issue(path, message))
        return INVALID

    def value(self, value: object, hint: Any, meta: Mapping[str, Any], path: str) -> object:
        if is_union(hint):
            options = [arg for arg in get_args(hint) if arg is not type(None)]
            for option_hint in options:
                if self._accepts(value, option_hint, meta):
                    return self.value(value, option_hint, meta, path)
            wanted = " or ".join(expected_kind(option_hint) for option_hint in options)
            return self.fail(path, f"expected {wanted}, got {kind_of(value)}")
        if dataclasses.is_dataclass(hint):
            return self.table(value, cast("type", hint), path)
        origin = get_origin(hint)
        if origin is tuple:
            return self.array(value, get_args(hint)[0], meta, path)
        if origin is dict:
            return self.mapping(value, get_args(hint)[1], meta, path)
        return self.scalar(value, hint, meta, path)

    @staticmethod
    def _accepts(value: object, hint: Any, meta: Mapping[str, Any]) -> bool:
        wanted = expected_kind(hint)
        if wanted == "a number":
            return kind_of(value) in ("a float", "an integer")
        if wanted == "an array" and meta["single"]:
            return kind_of(value) in ("an array", expected_kind(get_args(hint)[0]))
        return kind_of(value) == wanted

    def table(self, value: object, cls: type, path: str) -> object:
        if not isinstance(value, dict):
            return self.fail(path, f"expected a table, got {kind_of(value)}")
        known = {toml_name(item.name): (item, hint) for item, hint in fields_of(cls)}
        prefix = f"{path}." if path else ""
        arguments: dict[str, object] = {}
        valid = True
        for key, child in value.items():
            if key not in known:
                self.fail(f"{prefix}{key}", "unknown key" + _suggestion(key, list(known)))
                valid = False
                continue
            item, hint = known[key]
            converted = self.value(child, hint, item.metadata, f"{prefix}{key}")
            valid = valid and converted is not INVALID
            arguments[item.name] = converted
        for key, (item, _hint) in known.items():
            required = (
                item.default is dataclasses.MISSING and item.default_factory is dataclasses.MISSING
            )
            if required and key not in value:
                self.fail(path, f"missing required key {key!r}")
                valid = False
        return cls(**arguments) if valid else INVALID

    def array(self, value: object, item_hint: Any, meta: Mapping[str, Any], path: str) -> object:
        if not isinstance(value, list):
            if not meta["single"]:
                return self.fail(path, f"expected an array, got {kind_of(value)}")
            if not self._accepts(value, item_hint, meta):
                wanted = expected_kind(item_hint)
                return self.fail(path, f"expected {wanted} or an array, got {kind_of(value)}")
            value = [value]
        items = cast("list[object]", value)
        if meta["min_items"] is not None and len(items) < meta["min_items"]:
            return self.fail(path, f"expected at least {meta['min_items']} item(s)")
        converted = [
            self.value(item, item_hint, meta, f"{path}[{index}]")
            for index, item in enumerate(items)
        ]
        return INVALID if INVALID in converted else tuple(converted)

    def mapping(self, value: object, value_hint: Any, meta: Mapping[str, Any], path: str) -> object:
        if not isinstance(value, dict):
            return self.fail(path, f"expected a table, got {kind_of(value)}")
        result: dict[str, object] = {}
        for key, child in cast("dict[str, object]", value).items():
            child_path = f"{path}.{key}"
            name = key
            if meta["key_parse"] is not None:
                try:
                    name = meta["key_parse"](key)
                except ValueError as error:
                    self.fail(child_path, str(error))
                    continue
            result[name] = self.value(child, value_hint, {**meta, "key_parse": None}, child_path)
        if len(result) < len(value) or INVALID in result.values():
            return INVALID
        return result

    def scalar(self, value: object, hint: Any, meta: Mapping[str, Any], path: str) -> object:
        if get_origin(hint) is Literal:
            return self.literal(value, get_args(hint), path)
        if not self._accepts(value, hint, meta):
            return self.fail(path, f"expected {expected_kind(hint)}, got {kind_of(value)}")
        if hint is float:
            value = float(cast("float", value))
        return self._constrain(value, meta, path)

    def literal(self, value: object, allowed: tuple[object, ...], path: str) -> object:
        if value in allowed and type(value) is type(allowed[0]):
            return value
        names = ", ".join(repr(item) for item in allowed)
        hint_text = (
            _suggestion(value, [str(item) for item in allowed]) if isinstance(value, str) else ""
        )
        return self.fail(path, f"expected one of {names}, got {value!r}{hint_text}")

    def _constrain(self, value: object, meta: Mapping[str, Any], path: str) -> object:
        violation = _violation(value, meta)
        if violation is not None:
            return self.fail(path, violation)
        if meta["parse"] is None:
            return value
        try:
            return meta["parse"](value)
        except ValueError as error:
            return self.fail(path, str(error))


def _violation(value: object, meta: Mapping[str, Any]) -> str | None:
    """The message for a value outside the constraints the schema also publishes."""
    if meta["choices"] is not None:
        allowed = meta["choices"]()
        if value not in allowed:
            hint = _suggestion(cast("str", value), list(allowed))
            return f"unknown value {value!r} (expected {', '.join(allowed)}){hint}"
    if meta["pattern"] is not None and not re.fullmatch(meta["pattern"], cast("str", value)):
        return f"invalid value {value!r}: use letters, digits, '.', '-', '_'"
    number = cast("float", value)
    if meta["minimum"] is not None and number < meta["minimum"]:
        return f"must be at least {meta['minimum']}"
    if meta["exclusive_minimum"] is not None and number <= meta["exclusive_minimum"]:
        return f"must be greater than {meta['exclusive_minimum']}"
    return None


# --------------------------------------------------------------------------- cross-checks


def _check_i18n(i18n: I18n, issues: list[Issue]) -> None:
    seen: set[str] = set()
    for index, surface in enumerate(i18n.surfaces):
        path = f"i18n.surfaces[{index}]"
        if surface.name in seen:
            issues.append(Issue(f"{path}.name", f"duplicate surface name {surface.name!r}"))
        seen.add(surface.name)
        if surface.source_locale is None and i18n.source_locale is None:
            issues.append(Issue(path, "no source locale: set i18n.source-locale or this surface's"))
        format_ = FORMATS[surface.format]
        if not format_.available:
            available = ", ".join(name for name, item in FORMATS.items() if item.available)
            issues.append(
                Issue(
                    f"{path}.format",
                    f"format {surface.format!r} is not supported by this version "
                    f"(supported: {available})",
                )
            )
        if surface.placeholders is not None and not SYNTAXES[surface.placeholders].available:
            available = ", ".join(name for name, item in SYNTAXES.items() if item.available)
            issues.append(
                Issue(
                    f"{path}.placeholders",
                    f"placeholder syntax {surface.placeholders!r} is not supported by this "
                    f"version (supported: {available or 'none yet'})",
                )
            )
        for position, pattern in enumerate(surface.files):
            placeholder = files.placeholder_of(pattern)
            if format_.multi_locale and placeholder is not None:
                issues.append(
                    Issue(
                        f"{path}.files[{position}]",
                        f"a {surface.format} file holds every locale: remove {{{placeholder}}}",
                    )
                )
            elif (
                not format_.multi_locale
                and placeholder is None
                # A template holds the source locale, which its path never names.
                and not format_.is_template(pattern)
            ):
                issues.append(
                    Issue(
                        f"{path}.files[{position}]",
                        "add {locale} (or {android}) where the path names the locale",
                    )
                )


def _check_constants(constants: Constants, issues: list[Issue]) -> None:
    names: set[str] = set()
    for index, constant_set in enumerate(constants.sets):
        path = f"constants.sets[{index}]"
        if constant_set.name in names:
            issues.append(Issue(f"{path}.name", f"duplicate set name {constant_set.name!r}"))
        names.add(constant_set.name)
        if constant_set.expected is None and len(constant_set.sources) < 2:
            issues.append(
                Issue(f"{path}.sources", "compare at least two sources, or set 'expected'")
            )
        source_names: set[str] = set()
        for position, source in enumerate(constant_set.sources):
            source_path = f"{path}.sources[{position}]"
            if source.name in source_names:
                issues.append(Issue(f"{source_path}.name", f"duplicate source {source.name!r}"))
            source_names.add(source.name)
            if source.language is not None and source.pattern is not None:
                issues.append(Issue(source_path, "set language or pattern, not both"))
            if source.language is not None or source.pattern is not None:
                continue
            issues.extend(
                Issue(
                    source_path,
                    f"cannot infer the language of {pattern!r}: set language or pattern",
                )
                for pattern in source.files
                if Path(pattern).suffix not in CONSTANT_LANGUAGES
            )


def _check(config: Config) -> list[Issue]:
    issues: list[Issue] = []
    gates = config.configured_gates()
    if not gates:
        names = ", ".join(f"[{name}]" for name in GATES)
        issues.append(Issue("", f"nothing to check: add one of {names}"))
    issues.extend(
        Issue(name, f"the {name} gate is not supported by this version")
        for name in gates
        if not GATES[name].available
    )
    if config.i18n is not None:
        _check_i18n(config.i18n, issues)
    if config.constants is not None:
        _check_constants(config.constants, issues)
    if config.a11y is not None and not config.a11y.compose and not config.a11y.swiftui:
        issues.append(Issue("a11y", "set compose, swiftui or both"))
    return issues


# ---------------------------------------------------------------------------------- entry


def parse(text: str, source: str = CONFIG_FILE) -> Config:
    """Validate a configuration given as TOML text; ``source`` names it in messages."""
    try:
        document = tomllib.loads(text.removeprefix("﻿"))
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(source, [Issue("", f"invalid TOML: {error}")]) from error
    if "version" not in document:
        raise ConfigError(source, [Issue("", f"missing 'version = {VERSION}' at the top")])
    walker = _Walker()
    config = walker.value(document, Config, {}, "")
    if not isinstance(config, Config):
        raise ConfigError(source, walker.issues)
    issues = _check(config)
    if issues:
        raise ConfigError(source, issues)
    return config


def load(path: Path) -> Config:
    """Read and validate a configuration file."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ConfigError(
            str(path), [Issue("", "not found; create it or pass --config")]
        ) from error
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(str(path), [Issue("", f"cannot read: {error}")]) from error
    return parse(text, str(path))
