"""The GitHub Actions output: one workflow command per finding, shown as a pull request annotation.

The escaping is the one of GitHub's runner and ``@actions/core``: in the message, ``%``, CR and
LF; in a property value, also ``:`` and ``,``, which would otherwise end the property or the
command. A whole-file finding names its file only.
"""

from __future__ import annotations

from i18n_gates import rules
from i18n_gates.model import Finding
from i18n_gates.rules import Severity

_DATA = str.maketrans({"%": "%25", "\r": "%0D", "\n": "%0A"})
_PROPERTY = str.maketrans({"%": "%25", "\r": "%0D", "\n": "%0A", ":": "%3A", ",": "%2C"})


def render(findings: list[Finding]) -> str:
    """Render findings as ``::error`` and ``::warning`` commands, then a plain summary line."""
    lines = [_command(finding) for finding in findings]
    errors = sum(finding.severity is Severity.ERROR for finding in findings)
    warnings = len(findings) - errors
    if findings:
        lines.append(f"i18n-gates: {_plural(errors, 'error')} and {_plural(warnings, 'warning')}.")
    else:
        lines.append("i18n-gates: no problems found.")
    return "\n".join(lines) + "\n"


def _command(finding: Finding) -> str:
    location = finding.location
    properties = [("file", location.path)]
    if location.line is not None:
        properties.append(("line", str(location.line)))
        if location.column is not None:
            properties.append(("col", str(location.column)))
    properties.append(("title", f"{finding.rule} {rules.BY_ID[finding.rule].slug}"))
    joined = ",".join(f"{name}={value.translate(_PROPERTY)}" for name, value in properties)
    return f"::{finding.severity.value} {joined}::{finding.message.translate(_DATA)}"


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"
