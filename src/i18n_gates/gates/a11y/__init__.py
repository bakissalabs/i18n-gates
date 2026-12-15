"""The a11y gate: SwiftUI and Compose patterns that break large text or screen readers.

Each configured entry names a source directory, read recursively, or a file pattern. Every
file is tokenized, so that no rule ever matches inside a string or a comment, then checked;
a finding is suspended by a ``// i18n-gates: ignore A001 -- reason`` comment on its line or
alone on the line above, and only when that comment gives a reason. Preview code
(``@Preview``, ``#Preview``, ``PreviewProvider``) and test sources are never shipped, and
never reported.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Iterable, Iterator
from typing import NamedTuple

from i18n_gates import config, files
from i18n_gates.gates import Project
from i18n_gates.gates.a11y import compose, swiftui
from i18n_gates.gates.a11y.syntax import Source, preview_ranges
from i18n_gates.gates.a11y.tokenizer import Language, LexError, Suppression, tokenize
from i18n_gates.model import Finding, Location

#: The rules this gate reports, besides G001 and G002.
RULES = ("A001", "A002", "A003", "A004", "A005", "A006", "A007")


class Platform(NamedTuple):
    """A configuration entry list and how its files are read and checked."""

    key: str
    language: Language
    label: str
    extension: str


PLATFORMS = (
    Platform("compose", "kotlin", "Kotlin", ".kt"),
    Platform("swiftui", "swift", "Swift", ".swift"),
)

_WILDCARDS = re.compile(r"[*?{]")
# Test sources: a Gradle test source set (`src/test`, `src/androidTest`, `src/commonTest`), or a
# Swift test target or file. Their views are never shown to a user, and their fonts and sizes
# are fixtures.
_TEST_SOURCE = re.compile(
    r"(?:^|/)(?:src/(?:test|[a-z][A-Za-z]*Test)[A-Za-z]*/|[^/]*Tests/)|Tests\.swift$"
)


def run(settings: config.Config, project: Project) -> list[Finding]:
    """Run the a11y gate."""
    a11y = settings.a11y
    if a11y is None:
        raise AssertionError("the runner only starts configured gates")
    numeric = tuple(re.compile(pattern) for pattern in a11y.numeric_text)
    fixed = tuple(re.compile(pattern) for pattern in a11y.fixed_metrics)
    options = compose.Options(
        hero=tuple(re.compile(pattern) for pattern in a11y.numeric_hero),
        style=tuple(re.compile(pattern) for pattern in a11y.numeric_style),
        metrics=fixed,
        actions=frozenset(a11y.interactive_composables),
        overlay=a11y.title_overlay,
    )
    checks: dict[str, Callable[[Source], Iterable[Finding]]] = {
        "compose": lambda source: compose.check(source, numeric, options),
        "swiftui": lambda source: swiftui.check(source, fixed, a11y.title_overlay),
    }
    findings: list[Finding] = []
    for platform in PLATFORMS:
        entries: tuple[str, ...] = getattr(a11y, platform.key)
        paths = _sources(platform, entries, project, findings)
        for path in paths:
            findings.extend(_check_file(path, platform, project, checks[platform.key]))
    return findings


def _sources(
    platform: Platform, entries: tuple[str, ...], project: Project, findings: list[Finding]
) -> list[str]:
    """The source files the entries match, sorted, each once; G002 for an entry that reads none."""
    paths: set[str] = set()
    for entry in entries:
        pattern = entry
        if not _WILDCARDS.search(entry) and (project.root / entry).is_dir():
            pattern = f"{entry}/**"
        found = [
            match.path
            for match in files.expand(project.root, pattern)
            if match.path.endswith(platform.extension)
        ]
        matched = [path for path in found if not _TEST_SOURCE.search(path)]
        if not matched:
            # Saying "no file" when test sources were set aside would send the user hunting.
            message = (
                f'a11y.{platform.key}: only test sources match "{entry}"'
                if found
                else f'a11y.{platform.key}: no {platform.label} file matches "{entry}"'
            )
            anchor = f"{platform.key}: {entry}"
            findings.append(Finding("G002", message, Location(project.config_file), anchor=anchor))
        paths.update(matched)
    return sorted(paths)


def _check_file(
    path: str,
    platform: Platform,
    project: Project,
    check: Callable[[Source], Iterable[Finding]],
) -> list[Finding]:
    try:
        text = files.read_text(project.root, path)
    except files.FileReadError as error:
        return [Finding("G001", error.message, Location(path, error.line, error.column))]
    try:
        lexed = tokenize(text, platform.language)
    except LexError as error:
        return [Finding("G001", error.message, Location(path, error.line, error.column))]
    source = Source(path, lexed, platform.language)
    previews = preview_ranges(source)
    shipped = (
        finding
        for finding in _ranked(check(source))
        if not any(_inside(source, finding, start, end) for start, end in previews)
    )
    return list(_suspend(shipped, lexed.suppressions))


def _ranked(findings: Iterable[Finding]) -> list[Finding]:
    """The findings of a file in order, the anchor of a repeated one suffixed by its rank.

    Two identical calls in one declaration share a site; ``#2`` tells the second one apart
    from the first, so that each finding has its own fingerprint. Preview code and
    suspended findings keep their rank: suppressing one finding renames no other.
    """
    ranked: list[Finding] = []
    seen: dict[tuple[str, str | None], int] = {}
    for finding in sorted(set(findings), key=Finding.sort_key):
        identity = (finding.rule, finding.anchor)
        rank = seen[identity] = seen.get(identity, 0) + 1
        if rank > 1:
            finding = dataclasses.replace(finding, anchor=f"{finding.anchor} #{rank}")  # noqa: PLW2901
        ranked.append(finding)
    return ranked


def _inside(source: Source, finding: Finding, start: int, end: int) -> bool:
    """Whether a finding lies between the tokens ``start`` and ``end``."""
    first, last = source.tokens[start], source.tokens[end]
    position = (finding.location.line, finding.location.column)
    return (first.line, first.column) <= position <= (last.line, last.column)


def _suspend(
    findings: Iterable[Finding], suppressions: tuple[Suppression, ...]
) -> Iterator[Finding]:
    """Drop the findings a suppression with a reason suspends; note those without a reason."""
    by_line: dict[int, list[Suppression]] = {}
    for suppression in suppressions:
        by_line.setdefault(suppression.line, []).append(suppression)
    for finding in findings:
        matching = [
            suppression
            for suppression in by_line.get(finding.location.line or 0, [])
            if finding.rule in suppression.rules
        ]
        if any(suppression.reason for suppression in matching):
            continue
        if matching:
            note = '; its suppression gives no reason, so it suspends nothing: write "-- <reason>"'
            finding = dataclasses.replace(finding, message=finding.message + note)  # noqa: PLW2901
        yield finding
