"""The text output: one line per finding, sorted, colored only on a terminal."""

from __future__ import annotations

from i18n_gates.model import Finding
from i18n_gates.rules import Severity

_RESET = "\033[0m"
_STYLES = {
    "location": "\033[1m",
    Severity.ERROR: "\033[31m",
    Severity.WARNING: "\033[33m",
    "rule": "\033[2m",
}


def _paint(value: str, style: str | Severity, *, color: bool) -> str:
    return f"{_STYLES[style]}{value}{_RESET}" if color else value


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def render(findings: list[Finding], *, color: bool) -> str:
    """Render findings as ``path:line:column  severity  rule  message`` lines and a summary."""
    lines = [
        "  ".join(
            (
                _paint(str(finding.location), "location", color=color),
                _paint(finding.severity.value, finding.severity, color=color),
                _paint(finding.rule, "rule", color=color),
                finding.message,
            )
        )
        for finding in findings
    ]
    errors = sum(finding.severity is Severity.ERROR for finding in findings)
    warnings = len(findings) - errors
    if findings:
        lines.append("")
        lines.append(f"Found {_plural(errors, 'error')} and {_plural(warnings, 'warning')}.")
    else:
        lines.append("No problems found.")
    return "\n".join(lines) + "\n"
