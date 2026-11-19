"""The JUnit XML output, for the test reports of Jenkins, Azure DevOps, CircleCI and Bitrise.

One ``testsuite`` per rule that reported, in registry order, and one failing ``testcase`` per
finding, named after its location, warnings included. Its class name, ``i18n-gates.<rule>``,
groups the cases by rule where a reader splits class names on dots (Jenkins). Without a
finding, a single passing case shows the check as a green test. Times are zero: the output
stays the same byte for byte from one run to the next.
"""

from __future__ import annotations

import re
from itertools import groupby

from i18n_gates import rules
from i18n_gates.model import Finding

#: Characters XML 1.0 forbids anywhere, even as character references.
_FORBIDDEN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_TEXT = {"&": "&amp;", "<": "&lt;", ">": "&gt;", "\r": "&#13;"}
# In an attribute, a parser turns tabs and line breaks into spaces unless they are references.
_ATTRIBUTE = {**_TEXT, '"': "&quot;", "\t": "&#9;", "\n": "&#10;"}
_TEXT_TABLE = str.maketrans(_TEXT)
_ATTRIBUTE_TABLE = str.maketrans(_ATTRIBUTE)
_ORDER = {rule.id: index for index, rule in enumerate(rules.RULES)}


def render(findings: list[Finding]) -> str:
    """Render findings as a ``testsuites`` document."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>']
    count = max(len(findings), 1)
    lines.append(
        f'<testsuites name="i18n-gates" tests="{count}" failures="{len(findings)}" errors="0"'
        ' time="0">'
    )
    if not findings:
        lines.append(_suite("i18n-gates", 1, 0))
        lines.append('    <testcase name="no problems found" classname="i18n-gates" time="0"/>')
        lines.append("  </testsuite>")
    by_rule = sorted(findings, key=lambda finding: _ORDER[finding.rule])
    for rule_id, group in groupby(by_rule, key=lambda finding: finding.rule):
        cases = list(group)
        lines.append(_suite(f"{rule_id} {rules.BY_ID[rule_id].slug}", len(cases), len(cases)))
        lines.extend(_case(finding) for finding in cases)
        lines.append("  </testsuite>")
    lines.append("</testsuites>")
    # ASCII-only, like the JSON output: the declared UTF-8 stays true whatever stdout encodes to.
    return ("\n".join(lines) + "\n").encode("ascii", "xmlcharrefreplace").decode("ascii")


def _suite(name: str, tests: int, failures: int) -> str:
    return (
        f'  <testsuite name="{_attribute(name)}" tests="{tests}" failures="{failures}"'
        ' errors="0" skipped="0" time="0">'
    )


def _case(finding: Finding) -> str:
    rule = rules.BY_ID[finding.rule]
    details = "\n".join(
        (
            f"{finding.severity.value} {rule.id} {rule.slug} at {finding.location}",
            finding.message,
            f"See {rule.docs_url}",
        )
    )
    return (
        f'    <testcase name="{_attribute(str(finding.location))}"'
        f' classname="i18n-gates.{rule.id}" time="0">\n'
        f'      <failure type="{finding.severity.value}" message="{_attribute(finding.message)}">'
        f"{_text(details)}</failure>\n"
        "    </testcase>"
    )


def _legal(value: str) -> str:
    r"""Spell out the characters XML cannot carry, as ``\uXXXX``."""
    return _FORBIDDEN.sub(lambda match: f"\\u{ord(match.group()):04x}", value)


def _text(value: str) -> str:
    return _legal(value).translate(_TEXT_TABLE)


def _attribute(value: str) -> str:
    return _legal(value).translate(_ATTRIBUTE_TABLE)
