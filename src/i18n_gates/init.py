"""``i18n-gates init``: find the catalogs of a project and write a commented configuration.

The project is walked once, in name order. The walk never enters a hidden directory nor one of
:data:`SKIPPED_DIRECTORIES` (dependencies, build output), never follows a symbolic link to a
directory, skips a file whose symbolic link resolves outside the root, and reads no file over
:data:`files.MAX_FILE_SIZE`. A file whose path follows a known layout gives a ``files``
pattern, and the files that share a pattern form one surface:

=====================================  ================  ======================================
Path                                   Format            ``files``
=====================================  ================  ======================================
``X.xcstrings``                        xcstrings         the file itself
``D/fr.lproj/T.strings``               strings           ``D/{locale}.lproj/T.strings``
``D/fr.lproj/T.stringsdict``           stringsdict       ``D/{locale}.lproj/T.stringsdict``
``D/values-fr/strings.xml``            android-strings   ``D/values{android}/strings.xml``
``D/app_fr.arb``                       arb               ``D/app_{locale}.arb``
``D/active.fr.toml``, ``D/fr.toml``    go-i18n-toml      ``D/active.{locale}.toml``…
``D/fr/LC_MESSAGES/N.po``              po                ``D/{locale}/LC_MESSAGES/N.po``
``D/fr.po``, ``D/fr/N.po``             po                ``D/{locale}.po``, ``D/{locale}/N.po``
``D/fr.json``, ``D/fr/N.json``         json or i18next   ``D/{locale}.json``, ``D/{locale}/N.json``
=====================================  ================  ======================================

A layout that only a file name or a folder name gives (``fr.json``, ``fr/N.json``, ``fr.toml``,
``fr.po``, ``fr/N.po``) needs two locales CLDR knows, so that ``data/us.json`` alone is not
taken for a catalog. The locales of a surface are then those the check itself will read: the
pattern is expanded by :func:`files.expand`. A file it matches whose name is not a locale CLDR
knows (``app.json`` beside ``en.json``) is left out, and the configuration lists the locales so
that the check leaves it out too. A gettext surface without a catalog of the source locale
takes its template (``D/N.pot`` beside ``D/{locale}/…/N.po``, or the one ``.pot`` beside
``D/{locale}.po``) as the source catalog. Flutter's ``l10n.yaml`` names the template of its
``arb-dir``. JSON values tell the syntax: ``{{.Name}}`` is a Go template, ``{{name}}`` or a
``_one`` key i18next, ``{name}`` ICU; without any, ``messages/`` is taken for next-intl (ICU)
and ``D/{locale}/N.json`` for i18next, each said to be a guess.

The source locale comes from the catalogs when they say it, and the most common answer wins
(the smallest tag on a tie); a surface whose catalogs say otherwise sets its own. Without any,
it is the locale found in the most surfaces, English first, and the configuration says it is a
guess. The configuration is rendered in surface order (by pattern), so that the same project
always gives the same bytes.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import textwrap
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import NamedTuple, TextIO

from i18n_gates import config, files, locales, plurals, rules
from i18n_gates.formats import ParseError, SourceFile, po

#: Folders never walked, besides hidden ones: dependencies and build output.
SKIPPED_DIRECTORIES = frozenset(
    {
        "Carthage",
        "DerivedData",
        "Pods",
        "__pycache__",
        "bower_components",
        "build",
        "dist",
        "node_modules",
        "site-packages",
        "target",
        "vendor",
        "venv",
    }
)

_REPOSITORY = rules.DOCS_URL.partition("/blob/")[0]
SCHEMA_URL = f"{_REPOSITORY}/blob/main/schema/i18n-gates.schema.json"
RULES_URL = f"{_REPOSITORY}/tree/main/docs/rules"

#: What ``init`` recognizes, for the message shown when it finds nothing.
KNOWN_LAYOUTS = (
    "*.xcstrings, *.lproj/*.strings and *.stringsdict, res/values*/strings.xml, *.arb, "
    "messages/<locale>.json, locales/<locale>/<namespace>.json, <locale>.json, "
    "active.<locale>.toml, <locale>/LC_MESSAGES/*.po and <locale>.po"
)

# Characters a path cannot hold to become a pattern: wildcards, braces, a backslash.
_UNSAFE_PATH = re.compile(r"[*?{}\\]")
_ACTIVE = re.compile(r"active\.(?P<token>[^.]+)")
_NAME_CHARACTERS = re.compile(r"[^a-z0-9._-]+")
_NAME_START = re.compile(r"^[^a-z0-9]+")
# A folder that names nothing about the app, skipped when naming a surface.
_GENERIC_FOLDERS = frozenset(
    {
        "app",
        "assets",
        "conf",
        "i18n",
        "l10n",
        "lang",
        "languages",
        "lib",
        "locale",
        "locales",
        "main",
        "messages",
        "public",
        "res",
        "resources",
        "src",
        "static",
        "translations",
    }
)
_GO_TEMPLATE = re.compile(r"\{\{-?\s*(?:\.|if\b|range\b|with\b|end\b)")
_I18NEXT_VALUE = re.compile(r"\{\{\s*[\w.-]+\s*(?:,[^{}]*)?\}\}|\$t\(")
_I18NEXT_PLURAL_KEY = re.compile(r"_(?:zero|one|two|few|many|other)$")
_ICU_ARGUMENT = re.compile(r"\{\s*[A-Za-z_][\w-]*\s*(?:,\s*[a-z]+\s*[,}]|\})")
_LINGUI = re.compile(r"X-Generator:\s*@lingui")
_COMPOSABLE = re.compile(r"@Composable\b")
_SWIFTUI = re.compile(r"^[ \t]*import[ \t]+SwiftUI\b", re.MULTILINE)
_YAML_SETTING = re.compile(r"^(arb-dir|template-arb-file)[ \t]*:[ \t]*(.*?)[ \t]*(?:#.*)?$")
_WIDTH = 99


class InitError(Exception):
    """``init`` cannot write a configuration; the message says why."""


@dataclass(frozen=True, slots=True)
class _Layout:
    """How a kind of catalog set is configured and described."""

    format: str
    family: str
    description: str


_LAYOUTS: dict[str, _Layout] = {
    "xcstrings": _Layout(
        "xcstrings", "ios", "A String Catalog (Xcode 15 and later): every locale in one file."
    ),
    "strings": _Layout(
        "strings", "ios", "Apple .strings tables, one <locale>.lproj folder per locale."
    ),
    "stringsdict": _Layout(
        "stringsdict", "ios", "Apple .stringsdict plurals, one <locale>.lproj folder per locale."
    ),
    "android": _Layout(
        "android-strings",
        "android",
        "Android string resources: values/ holds the source locale, values-<locale>/ each "
        "translation; other folders (values-night…) are left out.",
    ),
    "arb": _Layout("arb", "flutter", "Flutter ARB bundles (gen_l10n), one file per locale."),
    "toml": _Layout(
        "go-i18n-toml",
        "go",
        "go-i18n message files, one per locale; translate.<locale>.toml files are left out.",
    ),
    "po": _Layout("po", "gettext", "gettext catalogs, one per locale."),
    "json": _Layout("json", "web", "JSON message bundles, one file per locale."),
    "i18next": _Layout("i18next", "web", "i18next resources, one file per locale."),
}


class Fact(NamedTuple):
    """A source locale that the catalogs of a surface state, and where they state it."""

    locale: str
    reason: str


@dataclass(slots=True)
class Surface:
    """A catalog set found by :func:`detect`.

    ``locales`` are those the check will read, sorted; for Android, the ``values-<locale>``
    folders only, ``has_default`` telling whether ``values/`` exists. ``left_out`` are the files
    the pattern matches whose name is not a locale CLDR knows. ``template`` is the gettext
    template that holds the source text when no catalog does. ``source_locale`` is set when the
    surface needs its own, with ``source_note`` saying why.
    """

    kind: str
    pattern: str
    matched: list[files.MatchedFile]
    locales: tuple[str, ...]
    has_default: bool = False
    placeholders: str | None = None
    placeholders_note: str | None = None
    fact: Fact | None = None
    discriminator: str | None = None
    name: str = ""
    source_locale: str | None = None
    source_note: str | None = None
    left_out: tuple[str, ...] = ()
    template: str | None = None

    @property
    def layout(self) -> _Layout:
        """How the surface is configured."""
        return _LAYOUTS[self.kind]

    @property
    def patterns(self) -> tuple[str, ...]:
        """The ``files`` patterns: the catalogs, then the template that stands for the source."""
        return (self.pattern,) if self.template is None else (self.pattern, self.template)

    def serves(self, locale: str) -> bool:
        """Whether ``locale`` can be the source locale of this surface."""
        if (self.kind == "android" and self.has_default) or self.template is not None:
            return True
        if self.kind == "xcstrings" and self.fact is None:
            return True
        return locale in self.locales

    def tagged(self) -> list[tuple[str, files.MatchedFile]]:
        """The files whose path names one of the locales, with that locale."""
        return [
            (tag, match)
            for match in self.matched
            if (tag := _normalized(match.token or "")) is not None and tag in self.locales
        ]

    def shown_locales(self, source: str) -> list[str]:
        """The locales to list in the configuration, the source one included."""
        if (self.kind == "android" and self.has_default) or self.template is not None:
            return sorted({*self.locales, source})
        return list(self.locales)


@dataclass(frozen=True, slots=True)
class Detection:
    """What :func:`detect` found."""

    surfaces: tuple[Surface, ...]
    source_locale: str
    source_note: str
    compose: tuple[str, ...] = ()
    swiftui: tuple[str, ...] = ()


@dataclass(slots=True)
class _Project:
    """The walked files of a project, with the parsed JSON files cached."""

    root: Path
    paths: list[str]
    known: frozenset[str] = frozenset()
    json_cache: dict[str, object] = field(default_factory=dict)

    def text(self, path: str) -> str | None:
        """The text of a file, or ``None`` when it cannot be read."""
        try:
            return files.read_text(self.root, path)
        except files.FileReadError:
            return None

    def json(self, path: str) -> object:
        """The parsed JSON of a file, or ``None`` when it cannot be read."""
        if path not in self.json_cache:
            text = self.text(path)
            try:
                self.json_cache[path] = None if text is None else json.loads(text)
            except ValueError:
                self.json_cache[path] = None
        return self.json_cache[path]


# ------------------------------------------------------------------------------------ walk


def _walk(root: Path) -> list[str]:
    """The regular files below ``root``, relative with ``/``, in name order."""
    real_root = Path(os.path.realpath(root))
    found: list[str] = []

    def visit(directory: Path, prefix: str) -> None:
        try:
            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name)
        except OSError:
            return
        for entry in entries:
            path = f"{prefix}{entry.name}"
            if entry.is_dir(follow_symlinks=False):
                if not entry.name.startswith(".") and entry.name not in SKIPPED_DIRECTORIES:
                    visit(Path(entry.path), f"{path}/")
            elif entry.is_file() and _confined(entry, real_root):
                found.append(path)

    visit(root, "")
    return found


def _confined(entry: os.DirEntry[str], real_root: Path) -> bool:
    """Whether a file, its symbolic link followed, lies inside the root."""
    if not entry.is_symlink():
        return True
    return Path(os.path.realpath(entry.path)).is_relative_to(real_root)


# ---------------------------------------------------------------------------- classification


def _normalized(token: str) -> str | None:
    try:
        return locales.normalize(token)
    except locales.LocaleError:
        return None


def _known_locale(token: str) -> str | None:
    """The normalized tag of ``token`` when CLDR has plural rules for it."""
    tag = _normalized(token)
    return tag if tag is not None and plurals.lookup(tag) is not None else None


def _join(directory: PurePosixPath, *names: str) -> str:
    return str(PurePosixPath(directory, *names))


class _Candidate(NamedTuple):
    """A file of a known layout: the pattern it would share, and the locale it names."""

    kind: str
    pattern: str
    locale: str | None
    generic: bool


def _classify(path: str) -> _Candidate | None:  # noqa: PLR0911 - one return per layout
    """The layout ``path`` follows, if any; ``.arb`` files are grouped apart."""
    file = PurePosixPath(path)
    parent = file.parent
    if file.suffix == ".xcstrings":
        return _Candidate("xcstrings", path, None, generic=False)
    if file.suffix in {".strings", ".stringsdict"} and parent.suffix == ".lproj":
        pattern = _join(parent.parent, "{locale}.lproj", file.name)
        return _Candidate(file.suffix[1:], pattern, _normalized(parent.stem), generic=False)
    if file.name == "strings.xml" and parent.name.startswith("values"):
        pattern = _join(parent.parent, "values{android}", file.name)
        return _Candidate("android", pattern, _android_locale(parent.name[6:]), generic=False)
    if file.suffix == ".po" and parent.name == "LC_MESSAGES":
        pattern = _join(parent.parent.parent, "{locale}", "LC_MESSAGES", file.name)
        return _Candidate("po", pattern, _normalized(parent.parent.name), generic=False)
    if file.suffix in {".toml", ".json"}:
        kind = file.suffix[1:]
        active = _ACTIVE.fullmatch(file.stem)
        if active is not None:
            pattern = _join(parent, f"active.{{locale}}{file.suffix}")
            return _Candidate(kind, pattern, _known_locale(active["token"]), generic=False)
        if kind == "toml" or _known_locale(file.stem) is not None:
            pattern = _join(parent, f"{{locale}}{file.suffix}")
            return _Candidate(kind, pattern, _known_locale(file.stem), generic=True)
    if file.suffix in {".po", ".json"}:
        if file.suffix == ".po" and _known_locale(file.stem) is not None:
            pattern = _join(parent, "{locale}.po")
            return _Candidate("po", pattern, _known_locale(file.stem), generic=True)
        pattern = _join(parent.parent, "{locale}", file.name)
        return _Candidate(file.suffix[1:], pattern, _known_locale(parent.name), generic=True)
    return None


def _android_locale(qualifiers: str) -> str | None:
    """The locale of a ``values`` folder, ``""`` for ``values/``, ``None`` when it holds none."""
    try:
        outcome = locales.from_android_qualifier(qualifiers)
    except locales.LocaleError:
        return None
    if outcome is locales.AndroidFolder.SOURCE:
        return ""
    return outcome if isinstance(outcome, str) else None


def _arb_candidates(project: _Project, paths: list[str]) -> list[_Candidate]:
    """The ``.arb`` files of one folder, under the prefix they share (``app_`` in ``app_en``)."""
    prefix = _arb_prefix(project, paths)
    directory = PurePosixPath(paths[0]).parent
    pattern = _join(directory, f"{prefix}{{locale}}.arb")
    return [
        _Candidate(
            "arb", pattern, _known_locale(PurePosixPath(path).stem[len(prefix) :]), generic=False
        )
        for path in paths
        if PurePosixPath(path).stem.startswith(prefix)
    ]


def _arb_prefix(project: _Project, paths: list[str]) -> str:
    """The file name prefix of a folder of ARB files: by their ``@@locale``, else in common."""
    stems = [PurePosixPath(path).stem for path in paths]
    declared: set[str] = set()
    for path, stem in zip(paths, stems, strict=True):
        tag = _arb_locale(project, path)
        if tag is not None:
            declared.update(stem[:start] for start in _suffix_starts(stem, tag))
    if len(declared) == 1:
        return declared.pop()
    common = _common_prefix(stems)
    return common[: max(common.rfind("_"), common.rfind("-")) + 1]


def _suffix_starts(stem: str, tag: str) -> list[int]:
    """Where the longest suffix of ``stem`` naming ``tag`` starts, if one does."""
    return next(([start] for start in range(len(stem)) if _normalized(stem[start:]) == tag), [])


def _arb_locale(project: _Project, path: str) -> str | None:
    """The ``@@locale`` an ARB file declares, normalized."""
    document = project.json(path)
    value = document.get("@@locale") if isinstance(document, dict) else None
    return _normalized(value) if isinstance(value, str) else None


# ------------------------------------------------------------------------------- surfaces


def _candidates(project: _Project) -> dict[tuple[str, str], list[_Candidate]]:
    groups: dict[tuple[str, str], list[_Candidate]] = {}
    arb_folders: dict[str, list[str]] = {}
    for path in project.paths:
        if _UNSAFE_PATH.search(path):
            continue
        if path.endswith(".arb"):
            arb_folders.setdefault(str(PurePosixPath(path).parent), []).append(path)
            continue
        candidate = _classify(path)
        if candidate is not None:
            groups.setdefault((candidate.kind, candidate.pattern), []).append(candidate)
    for paths in arb_folders.values():
        for candidate in _arb_candidates(project, paths):
            groups.setdefault((candidate.kind, candidate.pattern), []).append(candidate)
    return groups


def _surfaces(project: _Project) -> list[Surface]:
    surfaces: list[Surface] = []
    for (kind, pattern), candidates in sorted(_candidates(project).items(), key=_by_pattern):
        named = {candidate.locale for candidate in candidates if candidate.locale is not None}
        minimum = 2 if any(candidate.generic for candidate in candidates) else 1
        if kind != "xcstrings" and len(named) < minimum:
            continue
        surfaces.append(_surface(project, kind, pattern))
    return surfaces


def _by_pattern(item: tuple[tuple[str, str], list[_Candidate]]) -> tuple[str, str]:
    (kind, pattern), _candidates = item
    return pattern, kind


def _surface(project: _Project, kind: str, pattern: str) -> Surface:
    """Read what a catalog set says about itself."""
    matched = files.expand(project.root, pattern)
    if kind == "xcstrings":
        return _xcstrings(project, pattern, matched)
    found: set[str] = set()
    left_out: list[str] = []
    has_default = False
    for match in matched:
        token = match.token or ""
        tag = _android_locale(token) if kind == "android" else _known_locale(token)
        if tag == "":
            has_default = True
        elif tag is not None:
            found.add(tag)
        elif kind != "android" and _normalized(token) is not None:
            left_out.append(match.path)  # a name the check would read as a locale
    surface = Surface(
        kind,
        pattern,
        matched,
        tuple(sorted(found)),
        has_default=has_default,
        left_out=tuple(left_out),
    )
    surface.discriminator = _discriminator(surface)
    if kind == "arb":
        surface.fact = _arb_fact(project, surface)
    elif kind == "po":
        _gettext(project, surface)
    elif kind == "toml":
        surface.fact = _go_i18n_fact(project, surface)
    elif kind == "json":
        _json_syntax(project, surface)
    return surface


def _discriminator(surface: Surface) -> str | None:
    """What tells this catalog set apart from another of the same folder: its table name."""
    last = PurePosixPath(surface.pattern)
    if surface.kind == "arb":
        return last.stem.replace("{locale}", "").strip("_-") or None
    if surface.kind in {"strings", "stringsdict", "xcstrings"} or (
        surface.kind in {"json", "po"} and last.parent.name in {"{locale}", "LC_MESSAGES"}
    ):
        return last.stem
    return None


def _xcstrings(project: _Project, pattern: str, matched: list[files.MatchedFile]) -> Surface:
    document = project.json(pattern) if matched else None
    surface = Surface("xcstrings", pattern, matched, ())
    surface.discriminator = PurePosixPath(pattern).stem
    if not isinstance(document, dict):
        return surface
    found: set[str] = set()
    source = document.get("sourceLanguage")
    tag = _normalized(source) if isinstance(source, str) else None
    if tag is not None:
        found.add(tag)
        surface.fact = Fact(tag, f"the sourceLanguage of {pattern}")
    strings = document.get("strings")
    for entry in strings.values() if isinstance(strings, dict) else ():
        localizations = entry.get("localizations") if isinstance(entry, dict) else None
        if isinstance(localizations, dict):
            found.update(filter(None, map(_normalized, localizations)))
    surface.locales = tuple(sorted(found))
    return surface


def _arb_fact(project: _Project, surface: Surface) -> Fact | None:
    """The template of a Flutter project: named by ``l10n.yaml``, else the one with metadata."""
    by_path = {match.path: match for match in surface.matched}
    directory = str(PurePosixPath(surface.pattern).parent)
    settings = _flutter_settings(project).get(directory)
    if settings is not None:
        template, origin = settings
        match = by_path.get(_join(PurePosixPath(directory), template))
        tag = None
        if match is not None:
            tag = _arb_locale(project, match.path) or _normalized(match.token or "")
        if tag is not None:
            return Fact(tag, f"the template-arb-file of {origin}")
    counts = Counter(
        {(tag, match.path): _metadata_count(project, match.path) for tag, match in surface.tagged()}
    )
    ranked = counts.most_common(2)
    if ranked[0][1] == 0 or (len(ranked) > 1 and ranked[1][1] == ranked[0][1]):
        return None
    (tag, path), _count = ranked[0]
    return Fact(tag, f"{path}, the only file with @key metadata, as a gen_l10n template")


def _metadata_count(project: _Project, path: str) -> int:
    document = project.json(path)
    if not isinstance(document, dict):
        return 0
    return sum(key.startswith("@") and not key.startswith("@@") for key in document)


def _flutter_settings(project: _Project) -> dict[str, tuple[str, str]]:
    """The ``arb-dir`` and ``template-arb-file`` of each ``l10n.yaml``, by ``arb-dir``."""
    settings: dict[str, tuple[str, str]] = {}
    for path in project.paths:
        if PurePosixPath(path).name != "l10n.yaml":
            continue
        values = {"arb-dir": "lib/l10n", "template-arb-file": "app_en.arb"}
        for line in (project.text(path) or "").splitlines():
            match = _YAML_SETTING.match(line)
            if match is not None and match[2]:
                values[match[1]] = match[2].strip("'\"")
        base = PurePosixPath(path).parent
        directory = posixpath.normpath(_join(base, values["arb-dir"]))
        if directory != ".." and not directory.startswith("../"):
            settings.setdefault(directory, (values["template-arb-file"], path))
    return settings


def _gettext(project: _Project, surface: Surface) -> None:
    """Lingui's ICU syntax, and the source catalog: the one file that translates nothing."""
    texts = {match.path: project.text(match.path) for match in surface.matched}
    if any(text is not None and _LINGUI.search(text) for text in texts.values()):
        surface.placeholders = "icu"
        surface.placeholders_note = (
            "Lingui wrote these catalogs (X-Generator), and its messages are ICU MessageFormat."
        )
    untranslated = [
        (tag, match.path)
        for tag, match in surface.tagged()
        if _translates_nothing(project, match.path, tag)
    ]
    if len(untranslated) == 1:
        tag, path = untranslated[0]
        surface.fact = Fact(tag, f"{path}, the only catalog that translates nothing")
    else:
        surface.template = _template(project, surface.pattern)


def _template(project: _Project, pattern: str) -> str | None:
    """The gettext template of a catalog set: ``D/N.pot``, else the one ``.pot`` in ``D/``.

    ``D`` is the folder that holds the locales, and ``N`` the name of the catalogs.
    """
    head, _, tail = pattern.partition("{locale}")
    directory = PurePosixPath(head) if head.endswith("/") else PurePosixPath(head).parent
    named = _join(directory, f"{PurePosixPath(tail).stem}.pot")
    if tail.startswith("/") and named in project.known:
        return named if not _UNSAFE_PATH.search(named) else None
    beside = [
        path
        for path in project.paths
        if path.endswith(".pot") and PurePosixPath(path).parent == directory
    ]
    if len(beside) == 1 and not _UNSAFE_PATH.search(beside[0]):
        return beside[0]
    return None


def _translates_nothing(project: _Project, path: str, tag: str) -> bool:
    """Whether every entry of a gettext catalog is empty or its own ``msgid``."""
    try:
        data = files.read_bytes(project.root, path)
        catalogs = po.read(SourceFile(path, data, tag))
    except (files.FileReadError, ParseError):
        return False
    return all(
        not catalog.families
        and all(
            message.value == message.key.rpartition("|")[2] for message in catalog.messages.values()
        )
        for catalog in catalogs
    )


def _go_i18n_fact(project: _Project, surface: Surface) -> Fact | None:
    """The source of ``goi18n merge`` files: the locale without a ``translate.*.toml``."""
    if not surface.pattern.endswith("active.{locale}.toml"):
        return None
    directory = surface.pattern.removesuffix("active.{locale}.toml")
    tagged = surface.tagged()
    sources = [
        (tag, match.path)
        for tag, match in tagged
        if f"{directory}translate.{match.token}.toml" not in project.known
    ]
    if len(sources) != 1 or len(tagged) == 1:
        return None
    tag, path = sources[0]
    return Fact(tag, f"{path}: every other locale has a translate file, as goi18n merge writes")


def _json_syntax(project: _Project, surface: Surface) -> None:
    """Tell i18next resources and the placeholder syntax of JSON bundles from their values.

    The namespaces of ``D/{locale}/N.json`` are read together: one namespace without any
    placeholder is still written like the others.
    """
    folder = PurePosixPath(surface.pattern).parent
    nested = folder.name == "{locale}"
    matched = surface.matched
    if nested:
        siblings = files.expand(project.root, _join(folder, "*.json"))
        matched = [match for match in siblings if _normalized(match.token or "") is not None]
    keys: list[str] = []
    values: list[str] = []
    for match in matched:
        _strings(project.json(match.path), "", keys, values)
    subject = f"The values of {folder}/*.json" if nested else "The values"
    if any(_GO_TEMPLATE.search(value) for value in values):
        surface.placeholders = "go-template"
        surface.placeholders_note = f"{subject} hold Go template actions, such as {{{{.Name}}}}."
    elif any(_I18NEXT_VALUE.search(value) for value in values) or any(
        _I18NEXT_PLURAL_KEY.search(key) for key in keys
    ):
        surface.kind = "i18next"
        surface.placeholders_note = (
            f"{subject} hold i18next interpolations, such as {{{{name}}}}, or plural keys (_one)."
        )
    elif any(_ICU_ARGUMENT.search(value) for value in values):
        surface.placeholders = "icu"
        surface.placeholders_note = f"{subject} hold ICU arguments, such as {{name}}."
    elif nested:
        surface.kind = "i18next"
        surface.placeholders_note = (
            "A guess from the layout, locales/<locale>/<namespace>.json, which i18next uses: "
            'no value has a placeholder to tell. Set format = "json" if it is not i18next.'
        )
    elif folder.name == "messages":
        surface.placeholders = "icu"
        surface.placeholders_note = (
            "A guess from the layout, messages/<locale>.json, which next-intl uses with ICU "
            "MessageFormat: no value has a placeholder to tell."
        )
    else:
        surface.placeholders_note = (
            "No value has a placeholder this command recognizes, so placeholders are not "
            "compared: set placeholders (icu, printf, python-brace…) if they have some."
        )


def _strings(value: object, prefix: str, keys: list[str], values: list[str]) -> None:
    """Gather the keys and string values of a JSON document, flattened."""
    if isinstance(value, dict):
        for key, child in value.items():
            keys.append(f"{prefix}{key}")
            _strings(child, f"{prefix}{key}.", keys, values)
    elif isinstance(value, list):
        for child in value:
            _strings(child, prefix, keys, values)
    elif isinstance(value, str):
        values.append(value)


# ----------------------------------------------------------------------------------- names


def _clean_name(text: str) -> str:
    return _NAME_START.sub("", _NAME_CHARACTERS.sub("-", text.lower()))


def _base_name(surface: Surface) -> str:
    """The first folder of the pattern that names something, else the platform."""
    for segment in PurePosixPath(surface.pattern).parts[:-1]:
        if "{" in segment:
            break
        name = _clean_name(segment)
        if name and name not in _GENERIC_FOLDERS:
            return name
    return surface.layout.family


def _name(surfaces: list[Surface]) -> None:
    """Give each surface a unique, readable name: its folder, then its table, then its format."""
    levels: list[list[str]] = [[], [], []]
    for surface in surfaces:
        base = _base_name(surface)
        short = surface.layout.format.removesuffix("-strings").removesuffix("-toml")
        table = _clean_name(surface.discriminator or "")
        levels[0].append(base)
        levels[1].append(f"{base}-{table}" if table else f"{base}-{short}")
        levels[2].append(f"{base}-{table}-{short}" if table else f"{base}-{short}")
    seen: Counter[str] = Counter()
    for index, surface in enumerate(surfaces):
        name = next(
            (level[index] for level in levels if level.count(level[index]) == 1), levels[2][index]
        )
        seen[name] += 1
        surface.name = name if seen[name] == 1 else f"{name}-{seen[name]}"


# --------------------------------------------------------------------------- source locale


def _resolve_sources(surfaces: list[Surface]) -> tuple[str, str]:
    """Choose the source locale, and set it on each surface that needs its own."""
    facts = [surface.fact for surface in surfaces if surface.fact is not None]
    if facts:
        counts = Counter(fact.locale for fact in facts)
        source = max(sorted(counts), key=lambda tag: counts[tag])
        reasons = sorted({fact.reason for fact in facts if fact.locale == source})
        note = f"Read from {'; '.join(reasons)}."
        if len(counts) > 1:
            note += (
                " Other catalogs name another source locale: the most common one is used here, "
                "and each surface that differs sets its own."
            )
    else:
        source, why = _guess(surfaces)
        note = (
            f"A guess: no catalog names its source locale, and {source} is {why}. Check it: "
            "every other locale is compared with it."
        )
    for surface in surfaces:
        if surface.fact is not None:
            if surface.fact.locale != source:
                surface.source_locale = surface.fact.locale
                surface.source_note = f"Read from {surface.fact.reason}."
        elif not surface.serves(source):
            surface.source_locale = _closest(surface, source)
            surface.source_note = (
                f"A guess: this surface has no {source} catalog, the source locale of the others."
            )
        if surface.template is not None and (surface.source_locale or source) in surface.locales:
            surface.template = None  # the source locale has a catalog of its own
    return source, note


def _guess(surfaces: list[Surface]) -> tuple[str, str]:
    """The locale most surfaces have, English first, then the smallest tag; else English.

    The translations of an Android ``values/`` folder, or of a gettext template, are left out:
    the folder or the template holds the source.
    """
    counts = Counter(
        tag
        for surface in surfaces
        if (surface.kind != "android" or not surface.has_default) and surface.template is None
        for tag in surface.locales
    )
    if not counts:
        return "en", "the default, since the catalogs found do not name it"
    best = min(counts, key=lambda tag: (-counts[tag], tag.partition("-")[0] != "en", tag))
    return best, "the locale found in the most surfaces, English first"


def _closest(surface: Surface, source: str) -> str:
    """The locale of a surface nearest to ``source``: same language, else the usual guess."""
    language = source.partition("-")[0]
    same = [tag for tag in surface.locales if tag.partition("-")[0] == language]
    return same[0] if same else _guess([surface])[0]


# -------------------------------------------------------------------------- UI source roots


def _ui_roots(project: _Project) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The folders that hold Compose code (``@Composable``) and SwiftUI code (``import``)."""
    compose: list[str] = []
    swiftui: list[str] = []
    for path in project.paths:
        if path.endswith(".kt"):
            if _matches(project, path, _COMPOSABLE):
                compose.append(path)
        elif path.endswith(".swift") and _matches(project, path, _SWIFTUI):
            swiftui.append(path)
    return _roots(compose), _roots(swiftui)


def _matches(project: _Project, path: str, pattern: re.Pattern[str]) -> bool:
    text = project.text(path)
    return text is not None and pattern.search(text) is not None


def _roots(paths: list[str]) -> tuple[str, ...]:
    """One folder per top-level folder: the deepest that holds every file under it."""
    folders: dict[str, list[str]] = {}
    for path in paths:
        parts = PurePosixPath(path).parts
        if len(parts) == 1:
            folders[path] = [path]
        else:
            folders.setdefault(parts[0], []).append(str(PurePosixPath(path).parent))
    return tuple(sorted(posixpath.commonpath(group) for group in folders.values()))


# ------------------------------------------------------------------------------- rendering


def detect(root: Path) -> Detection | None:
    """Find the catalogs below ``root``; ``None`` when there is none."""
    paths = _walk(root)
    project = _Project(root, paths, frozenset(paths))
    surfaces = _surfaces(project)
    if not surfaces:
        return None
    _name(surfaces)
    source, note = _resolve_sources(surfaces)
    compose, swiftui = _ui_roots(project)
    return Detection(tuple(surfaces), source, note, compose, swiftui)


def _toml(value: str | tuple[str, ...]) -> str:
    """A TOML string, or an array of strings when there are several."""
    if isinstance(value, tuple):
        if len(value) == 1:
            return _toml(value[0])
        return "[" + ", ".join(_toml(item) for item in value) + "]"
    # A JSON string is a TOML basic string, but for DEL, which TOML wants escaped.
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def _comment(text: str) -> list[str]:
    return textwrap.wrap(
        text, _WIDTH, initial_indent="# ", subsequent_indent="# ", break_on_hyphens=False
    )


def render(detection: Detection) -> str:
    """The commented configuration of a detection."""
    lines = [
        "# i18n-gates configuration, written by `i18n-gates init` from the catalogs it found:",
        "# review it, then run `i18n-gates check`. Every key is described by the JSON schema,",
        f"# {SCHEMA_URL}",
        "# and every rule by `i18n-gates explain <ID>`, or at",
        f"# {RULES_URL}",
        "version = 1",
        "",
        "[i18n]",
        *_comment(detection.source_note),
        f"source-locale = {_toml(detection.source_locale)}",
    ]
    for surface in detection.surfaces:
        source = surface.source_locale or detection.source_locale
        shown = surface.shown_locales(source)
        lines.extend(("", *_comment(f"{surface.layout.description} Locales: {', '.join(shown)}.")))
        if surface.template is not None:
            lines.extend(
                _comment(
                    f"The template {surface.template} holds the source text: no catalog holds "
                    f"{source}, so the check reads the template as {source}."
                )
            )
        lines.extend(
            (
                "[[i18n.surfaces]]",
                f"name = {_toml(surface.name)}",
                f"format = {_toml(surface.layout.format)}",
                f"files = {_toml(surface.patterns)}",
            )
        )
        if surface.left_out:
            names = ", ".join(surface.left_out)
            verb, pronoun = ("is", "it") if len(surface.left_out) == 1 else ("are", "them")
            lines.extend(
                _comment(
                    f"{names} {verb} not named after a locale CLDR knows: listing the locales "
                    f"leaves {pronoun} out."
                )
            )
            lines.append(f"locales = [{', '.join(map(_toml, shown))}]")
        if surface.placeholders_note is not None:
            lines.extend(_comment(surface.placeholders_note))
        if surface.placeholders is not None:
            lines.append(f"placeholders = {_toml(surface.placeholders)}")
        if surface.source_locale is not None:
            lines.extend(_comment(surface.source_note or ""))
            lines.append(f"source-locale = {_toml(surface.source_locale)}")
    lines.extend(("", *_examples(detection)))
    text = "\n".join(lines) + "\n"
    config.parse(text)  # a configuration init writes always loads
    return text


def _examples(detection: Detection) -> list[str]:
    """The other gates and the rule severities, commented out."""
    lines = [
        "# The gates below are off until you uncomment them.",
        "#",
        "# constants: values that must be identical across the languages of the codebase,",
        "# such as error codes (Go, Swift, Kotlin, TypeScript, JavaScript, Dart).",
        "# [[constants.sets]]",
        '# name = "error-codes"',
        "# sources = [",
        '#   { name = "backend", files = "backend/errors/*.go" },',
        '#   { name = "ios", files = "ios/App/ServerError.swift" },',
        "# ]",
        "#",
        "# a11y: SwiftUI and Compose patterns that break large text or screen readers.",
    ]
    found = [
        f"{label} code in {', '.join(roots)}"
        for label, roots in (
            ("Compose", detection.compose),
            ("SwiftUI", detection.swiftui),
        )
        if roots
    ]
    lines.extend(_comment(f"Found {' and '.join(found)}." if found else "For example:"))
    lines.append("# [a11y]")
    compose = detection.compose or (() if detection.swiftui else ("android/app/src/main/java",))
    swiftui = detection.swiftui or (() if detection.compose else ("ios/App",))
    if compose:
        lines.append(f"# compose = {_toml(compose)}")
    if swiftui:
        lines.append(f"# swiftui = {_toml(swiftui)}")
    lines.extend(
        (
            "#",
            '# The severity of a rule, by ID: "error", "warn" or "off".',
            "# [rules]",
            '# I402 = "warn"',
        )
    )
    return lines


# ------------------------------------------------------------------------------------- run


def run(root: Path, *, force: bool, out: TextIO) -> Path:
    """Detect the catalogs below ``root``, write the configuration, and return its path.

    Raise :class:`InitError` when ``root`` is not a folder, when a configuration exists and
    ``force`` is false, when no catalog is found, or when the file cannot be written.
    """
    if not root.is_dir():
        raise InitError(f"{root} is not a directory")
    path = root / config.CONFIG_FILE
    exists = path.is_symlink() or path.exists()
    if exists and not force:
        raise InitError(f"{path} already exists: edit it, or pass --force to replace it")
    detection = detect(root)
    if detection is None:
        raise InitError(
            f"no translation catalog found in {root}. init recognizes {KNOWN_LAYOUTS}; "
            f"for anything else, write {config.CONFIG_FILE} by hand: {SCHEMA_URL}"
        )
    text = render(detection)
    try:
        if exists:
            path.unlink()
        path.write_text(text, encoding="utf-8", newline="\n")
    except OSError as error:
        raise InitError(f"cannot write {path}: {error.strerror or error}") from error
    out.write(_summary(detection, path))
    return path


def _summary(detection: Detection, path: Path) -> str:
    rows = [
        (
            surface.name,
            surface.layout.format + (f" ({surface.placeholders})" if surface.placeholders else ""),
            " + ".join(surface.patterns),
            ", ".join(surface.shown_locales(surface.source_locale or detection.source_locale)),
        )
        for surface in detection.surfaces
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(3)]
    count = len(rows)
    lines = [f"Found {count} catalog set{'s' if count > 1 else ''}:"]
    lines.extend(
        "  "
        + "  ".join(cell.ljust(width) for cell, width in zip(row[:3], widths, strict=True))
        + f"  {row[3]}"
        for row in rows
    )
    lines.extend(
        (
            f"Source locale: {detection.source_locale}. {detection.source_note}",
            f"Wrote {path}. Running i18n-gates check:",
            "",
        )
    )
    return "\n".join(lines) + "\n"


def _common_prefix(words: list[str]) -> str:
    """The longest prefix of every word (``os.path.commonprefix``, deprecated in 3.15)."""
    shortest, longest = min(words), max(words)
    for index, (left, right) in enumerate(zip(shortest, longest, strict=False)):
        if left != right:
            return shortest[:index]
    return shortest
