"""The sarif, github, gitlab and junit outputs, each checked against its schema or reader.

The reference outputs under ``tests/reports/`` come from hand-built findings with hostile
text: ``%``, ``::``, commas, colons, line breaks, non-ASCII and control characters, findings
without a line or a column, and findings that share a fingerprint. Set
``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite them after a deliberate change, then review the
diff.
"""

from __future__ import annotations

import dataclasses
import io
import json
import os
import re
import string
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import jsonschema
import pytest
import xmlschema

from i18n_gates import cli, rules
from i18n_gates.baseline import fingerprint
from i18n_gates.model import Finding, Location
from i18n_gates.report import REPORTERS, ReportOptions, github, gitlab, junit, sarif
from i18n_gates.rules import Severity

TESTS = Path(__file__).parent
SCHEMAS = TESTS / "schemas"
REFERENCES = TESTS / "reports"
FOUR_SURFACES = TESTS / "fixtures" / "four-surfaces" / "i18n-gates.toml"
FORMATS = ("sarif", "github", "gitlab", "junit")
EXTENSIONS = {"sarif": "sarif.json", "github": "github.txt", "gitlab": "gitlab.json"}
OPTIONS = ReportOptions(version="1.2.3")

_HOSTILE = 'Unknown "%s" in 100% of «cas», a::b, c:d,e\r\nnext line %0A %25 ::warning::x'
_PLACEHOLDER = Finding(
    "I101",
    _HOSTILE,
    Location("web/messages/fr-FR.json", 3, 7),
    surface="web",
    locale="fr-FR",
    key="greeting",
)
_OTHER_PLACEHOLDER = dataclasses.replace(
    _PLACEHOLDER,
    message='Unknown placeholder "{name}"',
    location=Location("web/messages/fr-FR.json", 3, 19),
)
SAMPLES: list[Finding] = sorted(
    [
        # One identity for three findings: another column, then an exact duplicate.
        _PLACEHOLDER,
        _OTHER_PLACEHOLDER,
        _OTHER_PLACEHOLDER,
        Finding(
            "I005",
            "the it-IT catalog serves no locale declared in ios/SupportedLocale.swift",
            Location("ios/Resources/it-IT.json"),
            surface="ios",
            locale="it-IT",
        ),
        Finding(
            "G001",
            "invalid XML: mismatched tag",
            Location("android/res/values-b+sr+Latn/strings.xml", 12),
            surface="android",
        ),
        Finding(
            "I401",
            '"title" is 2.0\u00d7 its source: check that it fits on screen',
            Location("dir with space/50%/ünï#?,a:b.json", 1, 2),
            surface="odd",
            locale="de",
            key="title",
            severity=Severity.WARNING,
        ),
        Finding(
            "I003",
            "value holds \x01\x0b\x1f, a tab\t, <&> and \ufffe",
            Location("web/messages/de-DE.json", 9, 1),
            surface="web",
            locale="de-DE",
            key="ctrl",
        ),
        Finding(
            "C001",
            '"EUR" is missing from android',
            Location("constants/currencies.toml", 4, 11),
            surface="currencies",
            key="EUR",
            anchor="android",
        ),
    ],
    key=Finding.sort_key,
)


def render(name: str, findings: list[Finding]) -> str:
    return REPORTERS[name](findings, OPTIONS)


# --- The readers ------------------------------------------------------------------------------


@cache
def _json_validator(name: str) -> Any:
    schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    validator_class = jsonschema.validators.validator_for(schema)
    validator_class.check_schema(schema)
    return validator_class(schema)


@cache
def _junit_schema() -> xmlschema.XMLSchema10:
    return xmlschema.XMLSchema10(str(SCHEMAS / "junit-10.xsd"))


# RFC 3986: what a relative reference without a scheme, query or fragment may hold.
_URI_PATH = re.compile(r"(?:[A-Za-z0-9\-._~!$&'()*+,;=@/]|%[0-9A-F]{2})+")


def check_sarif(output: str) -> dict[str, Any]:
    """Validate against the OASIS schema, then GitHub code scanning's documented requirements."""
    document: dict[str, Any] = json.loads(output)
    _json_validator("sarif-schema-2.1.0.json").validate(document)
    # https://docs.github.com/en/code-security/code-scanning/integrating-with-code-scanning/sarif-support-for-code-scanning
    assert document["version"] == "2.1.0"
    assert document["$schema"] == sarif.SCHEMA_URI
    assert 1 <= len(document["runs"]) <= 20
    for run in document["runs"]:
        driver = run["tool"]["driver"]
        assert driver["name"]
        assert len(driver["rules"]) <= 25_000
        for rule in driver["rules"]:
            assert rule["id"]
            assert len(rule["name"]) <= 255
            for field in ("shortDescription", "fullDescription"):
                assert 0 < len(rule[field]["text"]) <= 1024
            assert rule["help"]["text"]
            level = rule["defaultConfiguration"].get("level", "warning")
            assert level in {"note", "warning", "error"}
        assert len(run["results"]) <= 25_000
        for result in run["results"]:
            assert result["message"]["text"]
            assert driver["rules"][result["ruleIndex"]]["id"] == result["ruleId"]
            assert result["level"] in {"warning", "error"}
            assert result["partialFingerprints"]
            assert len(result["locations"]) == 1
            physical = result["locations"][0]["physicalLocation"]
            uri = physical["artifactLocation"]["uri"]
            assert _URI_PATH.fullmatch(uri), uri
            split = urlsplit(uri)
            assert (split.scheme, split.netloc, split.query, split.fragment) == ("", "", "", "")
            assert not uri.startswith(("/", "./"))
            assert physical["artifactLocation"]["uriBaseId"] == "%SRCROOT%"
            region = physical.get("region")
            if region is not None:
                assert region["startLine"] >= 1
    return document


_DATA_ESCAPES = (("%0D", "\r"), ("%0A", "\n"))


def parse_workflow_command(line: str) -> tuple[str, dict[str, str], str] | None:
    """Read a line the way GitHub's runner does (``ActionCommand.TryParseV2``).

    ``::name key=value,key=value::data``; the first ``::`` after the opening one ends the
    command, the first space separates the name from the properties, a property splits on its
    first ``=``. Values unescape ``%0D``, ``%0A`` (and ``%3A``, ``%2C`` for properties) before
    ``%25``, as the runner does. A line that is not a command returns ``None``.
    """
    if not line.startswith("::"):
        return None
    end = line.find("::", 2)
    if end < 0:
        return None
    info, data = line[2:end], line[end + 2 :]
    name, _, raw_properties = info.partition(" ")
    properties = {}
    for item in raw_properties.split(","):
        if not item:
            continue
        key, separator, value = item.partition("=")
        if separator:
            properties[key] = _unescape(value, *_DATA_ESCAPES, ("%3A", ":"), ("%2C", ","))
    return name, properties, _unescape(data, *_DATA_ESCAPES)


def _unescape(value: str, *mappings: tuple[str, str]) -> str:
    for escaped, character in (*mappings, ("%25", "%")):
        value = value.replace(escaped, character)
    return value


def check_github(output: str) -> list[tuple[str, dict[str, str], str]]:
    """Every line but the last is an annotation command; the last is plain text."""
    assert output.endswith("\n")
    lines = output[:-1].split("\n")
    assert all("\r" not in line for line in lines)
    *commands, summary = lines
    assert parse_workflow_command(summary) is None
    parsed = [parse_workflow_command(line) for line in commands]
    assert all(command is not None for command in parsed)
    return [command for command in parsed if command is not None]


def check_gitlab(output: str) -> list[dict[str, Any]]:
    """Validate against GitLab's own parser schema and the documented required fields."""
    issues: list[dict[str, Any]] = json.loads(output)
    for issue in issues:
        _json_validator("codeclimate.json").validate(issue)
    _json_validator("code-quality.json").validate(issues)
    fingerprints = [issue["fingerprint"] for issue in issues]
    assert len(set(fingerprints)) == len(fingerprints)
    return issues


def check_junit(output: str) -> ET.Element:
    """Validate against the Jenkins JUnit schema, then check the counts add up."""
    output.encode("ascii")
    _junit_schema().validate(output)
    root = ET.fromstring(output)  # noqa: S314 - our own output
    suites = root.findall("testsuite")
    assert int(root.get("tests", "")) == sum(int(suite.get("tests", "")) for suite in suites)
    assert int(root.get("failures", "")) == sum(int(suite.get("failures", "")) for suite in suites)
    for suite in suites:
        cases = suite.findall("testcase")
        assert int(suite.get("tests", "")) == len(cases)
        assert int(suite.get("failures", "")) == sum(len(case.findall("failure")) for case in cases)
    return root


CHECKS: dict[str, Callable[[str], object]] = {
    "sarif": check_sarif,
    "github": check_github,
    "gitlab": check_gitlab,
    "junit": check_junit,
}


# --- Every format -----------------------------------------------------------------------------


def test_every_format_is_registered() -> None:
    assert set(FORMATS) <= set(REPORTERS)


@pytest.mark.parametrize("name", FORMATS)
def test_reference_output(name: str) -> None:
    output = render(name, SAMPLES)
    CHECKS[name](output)
    reference = REFERENCES / f"samples.{EXTENSIONS.get(name, 'junit.xml')}"
    if os.environ.get("I18N_GATES_UPDATE_REFERENCES"):
        reference.write_text(output, encoding="utf-8", newline="\n")
    assert output == reference.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", FORMATS)
def test_output_is_deterministic(name: str) -> None:
    assert render(name, SAMPLES) == render(name, list(SAMPLES))


@pytest.mark.parametrize("name", FORMATS)
def test_no_finding(name: str) -> None:
    CHECKS[name](render(name, []))


@pytest.mark.parametrize(
    ("name", "broken"),
    [
        ("sarif", lambda output: output.replace('"level": "error"', '"level": "fatal"', 1)),
        ("sarif", lambda output: output.replace('"ruleIndex": 0', '"ruleIndex": -1', 1)),
        ("github", lambda output: output.replace("::error ", "error ", 1)),
        ("gitlab", lambda output: output.replace('"major"', '"MAJOR"', 1)),
        ("gitlab", lambda output: output.replace('"begin": 12', '"begin": "12"', 1)),
        ("junit", lambda output: output.replace(' tests="1"', "", 1)),
        ("junit", lambda output: output.replace("<failure ", "<failed ", 1)),
    ],
)
def test_readers_reject_a_broken_output(name: str, broken: Callable[[str], str]) -> None:
    output = render(name, SAMPLES)
    assert broken(output) != output
    with pytest.raises((AssertionError, jsonschema.ValidationError, xmlschema.XMLSchemaException)):
        CHECKS[name](broken(output))


@pytest.mark.parametrize("name", FORMATS)
@pytest.mark.parametrize("severity", [Severity.ERROR, Severity.WARNING])
def test_every_rule_and_severity(name: str, severity: Severity) -> None:
    findings = [
        Finding(rule.id, f"{rule.slug} here", Location("a/b.json", 1, 1), severity=severity)
        for rule in rules.RULES
    ]
    CHECKS[name](render(name, findings))


@pytest.mark.parametrize("name", FORMATS)
def test_cli_output_is_valid(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(["check", "--config", str(FOUR_SURFACES), "--format", name])
    captured = capsys.readouterr()
    assert (code, captured.err) == (1, "")
    CHECKS[name](captured.out)


# --- sarif ------------------------------------------------------------------------------------


def test_sarif_lists_every_rule_whatever_the_findings() -> None:
    empty = check_sarif(render("sarif", []))["runs"][0]["tool"]
    full = check_sarif(render("sarif", SAMPLES))["runs"][0]["tool"]
    assert empty == full
    listed = full["driver"]["rules"]
    assert [rule["id"] for rule in listed] == [rule.id for rule in rules.RULES]
    for rule, entry in zip(rules.RULES, listed, strict=True):
        assert entry["name"] == rule.slug
        assert entry["helpUri"] == rule.docs_url
        expected = {"enabled": False} if rule.severity is Severity.OFF else {"level": rule.severity}
        assert entry["defaultConfiguration"] == expected
    assert full["driver"]["version"] == "1.2.3"
    assert full["driver"]["informationUri"] == "https://github.com/bakissalabs/i18n-gates"


def test_sarif_results() -> None:
    results = check_sarif(render("sarif", SAMPLES))["runs"][0]["results"]
    assert len(results) == len(SAMPLES)
    for finding, result in zip(SAMPLES, results, strict=True):
        assert result["ruleId"] == finding.rule
        assert result["level"] == finding.severity
        assert result["message"]["text"] == finding.message
        assert result["partialFingerprints"] == {"i18nGates/v1": fingerprint(finding)}
        physical = result["locations"][0]["physicalLocation"]
        assert unquote(physical["artifactLocation"]["uri"]) == finding.location.path
        expected = {}
        if finding.location.line is not None:
            expected["startLine"] = finding.location.line
        if finding.location.column is not None:
            expected["startColumn"] = finding.location.column
        # A whole-file finding has no region: SARIF reads it as the whole file, as GitHub does.
        assert physical.get("region", {}) == expected


def test_sarif_uri_of_a_file_name_that_is_not_utf8() -> None:
    # The bytes of the name, as os.fsdecode escapes them.
    location = sarif._physical_location(Location("caf\udce9.json", 1, 1))
    assert location["artifactLocation"]["uri"] == "caf%E9.json"


# --- github -----------------------------------------------------------------------------------


def test_github_round_trip() -> None:
    commands = check_github(render("github", SAMPLES))
    assert len(commands) == len(SAMPLES)
    for finding, (name, properties, data) in zip(SAMPLES, commands, strict=True):
        assert name == finding.severity
        assert data == finding.message
        expected = {"file": finding.location.path}
        if finding.location.line is not None:
            expected["line"] = str(finding.location.line)
        if finding.location.column is not None:
            expected["col"] = str(finding.location.column)
        expected["title"] = f"{finding.rule} {rules.BY_ID[finding.rule].slug}"
        assert properties == expected


def test_github_escapes_like_the_toolkit() -> None:
    finding = Finding("I003", "a%b\rc\nd:e,f", Location("x:y,z%.json", 2, 3))
    assert github.render([finding]).splitlines()[0] == (
        "::error file=x%3Ay%2Cz%25.json,line=2,col=3,title=I003 empty-value::a%25b%0Dc%0Ad:e,f"
    )


@pytest.mark.parametrize("text", ["%", "%25", "%%0A", "::", "a,b=c:d", "\r\n\r", "ünï 😀", ""])
def test_github_round_trip_of_hostile_text(text: str) -> None:
    finding = Finding("I003", text, Location(f"p{text}.json", 1, 1))
    [(_, properties, data)] = check_github(github.render([finding]))
    assert (properties["file"], data) == (f"p{text}.json", text)


def test_github_summary() -> None:
    warning = Finding("I401", "long", Location("a.json", 1, 1), severity=Severity.WARNING)
    error = Finding("I003", "empty", Location("a.json", 2, 1))
    assert github.render([]) == "i18n-gates: no problems found.\n"
    assert github.render([error, warning]).endswith("i18n-gates: 1 error and 1 warning.\n")
    assert github.render([error, error]).endswith("i18n-gates: 2 errors and 0 warnings.\n")


# --- gitlab -----------------------------------------------------------------------------------


def test_gitlab_issues() -> None:
    issues = check_gitlab(render("gitlab", SAMPLES))
    assert len(issues) == len(SAMPLES)
    for finding, issue in zip(SAMPLES, issues, strict=True):
        assert issue["check_name"] == finding.rule
        assert issue["description"] == f"{finding.rule}: {finding.message}"
        assert issue["severity"] == gitlab.SEVERITIES[finding.severity]
        assert issue["location"] == {
            "path": finding.location.path,
            "lines": {"begin": finding.location.line or 1},
        }


def test_gitlab_fingerprints_are_unique_and_stable() -> None:
    issues = check_gitlab(render("gitlab", SAMPLES))
    shared = fingerprint(_PLACEHOLDER)
    ranks = [issue["fingerprint"] for issue in issues if issue["check_name"] == "I101"]
    assert len(ranks) == 3
    assert ranks[0] == shared
    assert len(set(ranks)) == 3
    assert all(len(rank) == 32 and set(rank) <= set(string.hexdigits.lower()) for rank in ranks)
    # A unique finding keeps the baseline fingerprint.
    singles = [issue for issue in issues if issue["check_name"] != "I101"]
    by_rule = {finding.rule: fingerprint(finding) for finding in SAMPLES}
    assert all(issue["fingerprint"] == by_rule[issue["check_name"]] for issue in singles)


def test_gitlab_severities() -> None:
    assert gitlab.SEVERITIES == {Severity.ERROR: "major", Severity.WARNING: "minor"}


def test_gitlab_no_finding() -> None:
    assert gitlab.render([]) == "[]\n"


# --- junit ------------------------------------------------------------------------------------


def test_junit_layout() -> None:
    root = check_junit(render("junit", SAMPLES))
    suites = root.findall("testsuite")
    order = [rule.id for rule in rules.RULES]
    names = [suite.get("name", "") for suite in suites]
    assert names == sorted(names, key=lambda name: order.index(name.split()[0]))
    assert len(names) == len({finding.rule for finding in SAMPLES})
    cases = [case for suite in suites for case in suite.findall("testcase")]
    assert len(cases) == len(SAMPLES)
    assert all(case.get("classname", "").startswith("i18n-gates.") for case in cases)
    whole_file = next(case for case in cases if case.get("classname") == "i18n-gates.I005")
    assert whole_file.get("name") == "ios/Resources/it-IT.json"


def test_junit_keeps_the_text_xml_can_hold() -> None:
    root = check_junit(render("junit", SAMPLES))
    failures = {
        case.get("name"): case.find("failure")
        for suite in root.findall("testsuite")
        for case in suite.findall("testcase")
    }
    hostile = failures["web/messages/fr-FR.json:3:7"]
    assert hostile is not None
    assert hostile.get("message") == _HOSTILE
    assert hostile.get("type") == "error"
    assert hostile.text is not None
    assert _HOSTILE in hostile.text
    control = failures["web/messages/de-DE.json:9:1"]
    assert control is not None
    spelled = r"value holds \u0001\u000b\u001f, a tab" + "\t" + r", <&> and \ufffe"
    assert control.get("message") == spelled


def test_junit_spells_out_nul_and_lone_surrogates() -> None:
    finding = Finding("I003", "nul \x00, lone \ud800 and \udfff", Location("a.json", 1, 1))
    root = check_junit(junit.render([finding]))
    failure = root.find("testsuite/testcase/failure")
    assert failure is not None
    assert failure.get("message") == r"nul \u0000, lone \ud800 and \udfff"


def test_junit_without_finding_is_one_passing_test() -> None:
    root = check_junit(junit.render([]))
    cases = root.findall("testsuite/testcase")
    assert len(cases) == 1
    assert cases[0].findall("failure") == []
    assert root.get("failures") == "0"
    assert root.get("tests") == "1"


def test_github_output_is_utf8_whatever_the_console(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "i18n-gates.toml").write_text(
        'version = 1\n[i18n]\nsource-locale = "en"\n'
        '[[i18n.surfaces]]\nname = "web"\nformat = "json"\nfiles = "{locale}.json"\n',
        encoding="utf-8",
    )
    (tmp_path / "en.json").write_text('{"café": "Café", "b": "B"}', encoding="utf-8")
    (tmp_path / "fr.json").write_text('{"b": "B"}', encoding="utf-8")
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", console)
    code = cli.main(["check", "--config", str(tmp_path / "i18n-gates.toml"), "--format", "github"])
    console.flush()
    assert code == cli.FINDINGS
    assert '"café" is missing' in raw.getvalue().decode("utf-8")
