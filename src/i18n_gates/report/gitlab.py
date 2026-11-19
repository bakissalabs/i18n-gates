"""The GitLab Code Quality output: a JSON array of Code Climate issues.

GitLab keys the issues of a report by fingerprint, so two findings that share one (two unknown
placeholders in one message) would show as one. The first keeps the baseline fingerprint; each
later one gets a fingerprint derived from it and its rank, which stays the same from one run to
the next. GitLab requires a line: a whole-file finding is reported on line 1.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from i18n_gates.baseline import fingerprint
from i18n_gates.model import Finding
from i18n_gates.rules import Severity

#: An error fails the check, a warning does not; ``critical`` and ``blocker`` are left to
#: defects worse than a broken translation.
SEVERITIES = {Severity.ERROR: "major", Severity.WARNING: "minor"}


def render(findings: list[Finding]) -> str:
    """Render findings as an indented JSON array, ASCII-only like the JSON output."""
    issues = [
        _issue(finding, identity)
        for finding, identity in zip(findings, _fingerprints(findings), strict=True)
    ]
    return json.dumps(issues, indent=2) + "\n"


def _fingerprints(findings: list[Finding]) -> list[str]:
    """One fingerprint per finding, unique within the report."""
    seen: dict[str, int] = {}
    unique = []
    for finding in findings:
        base = fingerprint(finding)
        rank = seen[base] = seen.get(base, 0) + 1
        if rank == 1:
            unique.append(base)
        else:
            unique.append(hashlib.sha256(f"{base}:{rank}".encode("ascii")).hexdigest()[:32])
    return unique


def _issue(finding: Finding, identity: str) -> dict[str, Any]:
    return {
        "description": f"{finding.rule}: {finding.message}",
        "check_name": finding.rule,
        "fingerprint": identity,
        "severity": SEVERITIES[finding.severity],
        "location": {
            "path": finding.location.path,
            "lines": {"begin": finding.location.line or 1},
        },
    }
