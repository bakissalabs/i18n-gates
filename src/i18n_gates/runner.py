"""Run the selected gates and settle each finding's severity."""

from __future__ import annotations

import dataclasses

from i18n_gates import rules
from i18n_gates.config import Config
from i18n_gates.gates import GATES, Project
from i18n_gates.model import Finding


class UsageError(Exception):
    """A command line that cannot run with this configuration."""


def select_gates(config: Config, requested: list[str] | None) -> list[str]:
    """The gates to run: those requested, all of them configured, or else every configured one."""
    configured = config.configured_gates()
    if requested is None:
        return configured
    missing = [name for name in requested if name not in configured]
    if missing:
        raise UsageError(
            f"gate {missing[0]!r} is not configured; add its section to the configuration"
        )
    return [name for name in GATES if name in requested]


def run(
    config: Config, project: Project, gates: list[str], *, preview: bool = False
) -> list[Finding]:
    """Run gates and return their findings, sorted, with severities applied.

    A rule set to ``off`` reports nothing. A preview rule reports only with ``preview``, or
    when the ``[rules]`` table turns it on by name.
    """
    findings: list[Finding] = []
    for name in gates:
        findings.extend(GATES[name].load()(config, project))
    settled: list[Finding] = []
    for finding in findings:
        rule = rules.BY_ID[finding.rule]
        if enabled(config, rule, preview=preview):
            settled.append(dataclasses.replace(finding, severity=config.severity_of(rule)))
    return sorted(set(settled), key=Finding.sort_key)


def enabled(config: Config, rule: rules.Rule, *, preview: bool) -> bool:
    """Whether a rule reports: not ``off``, and stable, or preview turned on."""
    if config.severity_of(rule) is rules.Severity.OFF:
        return False
    return rule.maturity is rules.Maturity.STABLE or preview or rule.id in config.rules
