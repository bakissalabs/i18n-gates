"""The SARIF 2.1.0 output, for GitHub code scanning and other SARIF viewers.

Every rule of the registry is listed, whether it reported or not: GitHub expects the rules of
a tool to change only with the tool, not from one analysis to the next. A whole-file finding
has a location without a region, which SARIF reads as the whole artifact.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from i18n_gates import rules
from i18n_gates.baseline import fingerprint
from i18n_gates.model import Finding, Location
from i18n_gates.rules import Rule, Severity

SCHEMA_URI = (
    "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
)
INFORMATION_URI = "https://github.com/bakissalabs/i18n-gates"
#: Paths are relative to the repository root, the first folder above the configuration
#: that holds ``.git`` (else the folder of the configuration): the root of a checkout.
SRCROOT = "%SRCROOT%"
#: The key of the line-independent identity in ``partialFingerprints``.
FINGERPRINT_KEY = "i18nGates/v1"

# A path segment keeps its sub-delimiters; ":" is encoded, since a relative reference whose
# first segment holds one would read as a URI scheme.
_SAFE_IN_PATH = "/!$&'()*+,;=@"
_INDEX = {rule.id: index for index, rule in enumerate(rules.RULES)}


def render(findings: list[Finding], *, version: str) -> str:
    """Render findings as one SARIF run, ASCII-only like the JSON output."""
    document = {
        "$schema": SCHEMA_URI,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "i18n-gates",
                        "version": version,
                        "informationUri": INFORMATION_URI,
                        "rules": [_rule(rule) for rule in rules.RULES],
                    }
                },
                "columnKind": "unicodeCodePoints",
                "results": [_result(finding) for finding in findings],
            }
        ],
    }
    return json.dumps(document, indent=2) + "\n"


def _rule(rule: Rule) -> dict[str, Any]:
    configuration: dict[str, Any] = (
        {"enabled": False} if rule.severity is Severity.OFF else {"level": rule.severity.value}
    )
    return {
        "id": rule.id,
        "name": rule.slug,
        "shortDescription": {"text": rule.summary},
        "fullDescription": {"text": rule.summary},
        "helpUri": rule.docs_url,
        "help": {
            "text": f"{rule.summary} See {rule.docs_url}",
            "markdown": f"{rule.summary} See [{rule.id} {rule.slug}]({rule.docs_url}).",
        },
        "defaultConfiguration": configuration,
    }


def _result(finding: Finding) -> dict[str, Any]:
    return {
        "ruleId": finding.rule,
        "ruleIndex": _INDEX[finding.rule],
        "level": finding.severity.value,
        "message": {"text": finding.message},
        "locations": [{"physicalLocation": _physical_location(finding.location)}],
        "partialFingerprints": {FINGERPRINT_KEY: fingerprint(finding)},
    }


def _physical_location(location: Location) -> dict[str, Any]:
    physical: dict[str, Any] = {
        "artifactLocation": {
            # A file name that is not UTF-8 reaches Python as escaped bytes: encode those bytes.
            "uri": quote(location.path, safe=_SAFE_IN_PATH, errors="surrogateescape"),
            "uriBaseId": SRCROOT,
        }
    }
    if location.line is not None:
        region = {"startLine": location.line}
        if location.column is not None:
            region["startColumn"] = location.column
        physical["region"] = region
    return physical
