"""The JSON output: every finding with its rule, position and identity."""

from __future__ import annotations

import json

from i18n_gates import rules
from i18n_gates.model import Finding
from i18n_gates.rules import Severity

#: Version of the JSON document layout, raised on any incompatible change.
SCHEMA_VERSION = 1


def render(findings: list[Finding], *, version: str) -> str:
    """Render findings as an indented JSON document, ASCII-only so any console can show it."""
    document = {
        "schema": SCHEMA_VERSION,
        "tool": {"name": "i18n-gates", "version": version},
        "summary": {
            "errors": sum(finding.severity is Severity.ERROR for finding in findings),
            "warnings": sum(finding.severity is Severity.WARNING for finding in findings),
        },
        "findings": [
            {
                "rule": finding.rule,
                "slug": rules.BY_ID[finding.rule].slug,
                "severity": finding.severity.value,
                "path": finding.location.path,
                "line": finding.location.line,
                "column": finding.location.column,
                "message": finding.message,
                "surface": finding.surface,
                "locale": finding.locale,
                "key": finding.key,
                "docs": rules.BY_ID[finding.rule].docs_url,
            }
            for finding in findings
        ],
    }
    return json.dumps(document, indent=2) + "\n"
