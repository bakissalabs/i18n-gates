"""The i18n gate: every locale of every surface is complete and safe to display."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import cast

from i18n_gates import config
from i18n_gates.gates import Project
from i18n_gates.gates.i18n import keys, language, loader, placeholders, plurals, quality
from i18n_gates.gates.i18n.patterns import KeyPattern
from i18n_gates.model import Finding

#: The checks run on each surface, in order.
CHECKS: tuple[Callable[[loader.Surface], Iterator[Finding]], ...] = (
    keys.check,
    placeholders.check,
    plurals.check,
    language.check,
    quality.check,
)


def run(settings: config.Config, project: Project) -> list[Finding]:
    """Run the i18n gate."""
    i18n = settings.i18n
    if i18n is None:
        raise AssertionError("the runner only starts configured gates")
    surfaces = [loader.load(surface, i18n, project) for surface in i18n.surfaces]
    across = keys.check_same_locales(surfaces, project.config_file) if i18n.same_locales else ()
    found = {surface.name: list(surface.findings) for surface in surfaces}
    for finding in across:
        found[cast("str", finding.surface)].append(finding)
    findings: list[Finding] = []
    for surface in surfaces:
        for check in CHECKS:
            found[surface.name].extend(check(surface))
        suspended = [
            (entry, KeyPattern(entry.keys) if entry.keys is not None else None)
            for entry in (*i18n.ignore, *surface.settings.ignore)
        ]
        findings.extend(f for f in found[surface.name] if not _ignored(f, suspended))
    return findings


def _ignored(finding: Finding, entries: list[tuple[config.Ignore, KeyPattern | None]]) -> bool:
    for entry, key_pattern in entries:
        if entry.rule != finding.rule:
            continue
        if entry.locales is not None and finding.locale not in entry.locales:
            continue
        if key_pattern is not None and (
            finding.key is None or not key_pattern.matches(finding.key)
        ):
            continue
        return True
    return False
