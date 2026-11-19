from __future__ import annotations

import pytest

from i18n_gates.placeholders import Placeholder, SyntaxIssue
from i18n_gates.placeholders.go_template import parse

STRAY_END = "Go template: {{end}} closes no {{if}}, {{range}}, {{with}}, {{block}} or {{define}}"


def issues(text: str) -> list[tuple[str, int]]:
    parsed = parse(text)
    assert all(issue.rule == "I104" for issue in parsed.issues)
    return [(issue.message, issue.offset) for issue in parsed.issues]


def tokens(text: str) -> list[str]:
    return [placeholder.token for placeholder in parse(text).placeholders]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", []),
        ("No action, only } and }} and {", []),
        ("Hi {{.Name}}!", [("{{.Name}}", "{{.Name}}", 3)]),
        ("{{ .Name }}", [("{{.Name}}", "{{ .Name }}", 0)]),
        ("a{{- .Name -}}b", [("{{.Name}}", "{{- .Name -}}", 1)]),
        ("{{-\t.Name\n-}}", [("{{.Name}}", "{{-\t.Name\n-}}", 0)]),
        ("{{-3}}", [("{{-3}}", "{{-3}}", 0)]),
        ("{{ -3 }}", [("{{-3}}", "{{ -3 }}", 0)]),
        ("{{.X -3}}", [("{{.X -3}}", "{{.X -3}}", 0)]),
        ("{{-}}", [("{{-}}", "{{-}}", 0)]),
        ('{{ "a" -}}', [('{{"a"}}', '{{ "a" -}}', 0)]),
        ("{{3}}}", [("{{3}}", "{{3}}", 0)]),
        (
            '{{ printf  \t"%d  }}"   .N }}',
            [('{{printf "%d  }}" .N}}', '{{ printf  \t"%d  }}"   .N }}', 0)],
        ),
        ("{{index .M `a }} b`}}", [("{{index .M `a }} b`}}", "{{index .M `a }} b`}}", 0)]),
        ("{{eq .C '}'}}", [("{{eq .C '}'}}", "{{eq .C '}'}}", 0)]),
        ('{{print "a\\"}}" }}', [('{{print "a\\"}}"}}', '{{print "a\\"}}" }}', 0)]),
        ("{{.Ünïcode}} é {{.B}}", [("{{.Ünïcode}}", "{{.Ünïcode}}", 0), ("{{.B}}", "{{.B}}", 15)]),
        (
            "{{if .Grace}}{{.Month}}{{else}}none{{end}}",
            [
                ("{{if .Grace}}", "{{if .Grace}}", 0),
                ("{{.Month}}", "{{.Month}}", 13),
                ("{{else}}", "{{else}}", 23),
                ("{{end}}", "{{end}}", 35),
            ],
        ),
        (
            '{{with $x := .Y}}{{template "row" $x}}{{end}}',
            [
                ("{{with $x := .Y}}", "{{with $x := .Y}}", 0),
                ('{{template "row" $x}}', '{{template "row" $x}}', 17),
                ("{{end}}", "{{end}}", 38),
            ],
        ),
        ("{{/* a }} comment */}}{{.A}}", [("{{.A}}", "{{.A}}", 22)]),
        ("x {{- /* trimmed */ -}} y", []),
    ],
)
def test_placeholders(text: str, expected: list[tuple[str, str, int]]) -> None:
    parsed = parse(text)
    assert parsed.placeholders == tuple(Placeholder(*row) for row in expected)
    assert parsed.issues == ()


@pytest.mark.parametrize(
    "spelling",
    ["{{.Name}}", "{{ .Name }}", "{{- .Name -}}", "{{-  .Name}}", "{{.Name -}}", "{{\n.Name\r\n}}"],
)
def test_trim_markers_and_whitespace_share_the_token(spelling: str) -> None:
    assert tokens(spelling) == ["{{.Name}}"]


def test_whitespace_inside_literals_is_kept() -> None:
    assert tokens('{{printf "%s  %s" .A  .B}}') == ['{{printf "%s  %s" .A .B}}']
    assert tokens('{{printf "%s %s" .A .B}}') != tokens('{{printf "%s  %s" .A .B}}')


@pytest.mark.parametrize(
    "text",
    [
        "{{if .A}}a{{end}}",
        "{{if .A}}a{{else if .B}}b{{else if .C}}c{{else}}d{{end}}",
        "{{with .A}}a{{else with .B}}b{{else}}c{{end}}",
        "{{range .Items}}{{if .Last}}{{break}}{{end}}{{continue}}{{else}}none{{end}}",
        "{{range .A}}{{range .B}}{{with .C}}{{if .D}}{{.E}}{{end}}{{end}}{{end}}{{end}}",
        "{{range .A}}{{if .B}}{{else}}{{continue}}{{end}}{{end}}",
        '{{define "row"}}{{.Name}}{{end}}{{block "list" .}}{{range .}}{{end}}{{end}}',
        "{{- if .A -}} a {{- else -}} b {{- end -}}",
        "{{ifx .A}}{{endless}}{{elsewhere}}{{breaking}}",
        "{{if.A}}a{{end}}",
    ],
)
def test_well_formed_templates_have_no_issue(text: str) -> None:
    assert issues(text) == []


def test_lost_end_is_reported() -> None:
    source = "Your plan renews in {{.Month}}.{{if .Grace}} You have a grace period.{{end}}"
    translation = "Votre forfait est renouvelé en {{.Month}}.{{if .Grace}} Délai de grâce."
    assert issues(source) == []
    assert issues(translation) == [("Go template: {{if .Grace}} has no {{end}}", 42)]
    assert "{{end}}" in parse(source).tokens - parse(translation).tokens


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hi {{.Name", [("Go template: {{ opened at column 4 is never closed", 3)]),
        ("{{ .A ", [("Go template: {{ opened at column 1 is never closed", 0)]),
        ("{{", [("Go template: {{ opened at column 1 is never closed", 0)]),
        ("one\ntwo {{.A", [("Go template: {{ opened at line 2, column 5 is never closed", 8)]),
        ("{{.Name, see {{.Link}}", [("Go template: {{ opened at column 1 is never closed", 0)]),
        ("{{}}", [("Go template: empty action {{}} at column 1", 0)]),
        ("a {{ }}", [("Go template: empty action {{ }} at column 3", 2)]),
        ("{{- -}}", [("Go template: empty action {{- -}} at column 1", 0)]),
        ("{{ -}}", [("Go template: empty action {{ -}} at column 1", 0)]),
        ('{{print "abc}}', [("Go template: quoted string opened at column 9 is never closed", 8)]),
        ('{{print "a\\', [("Go template: quoted string opened at column 9 is never closed", 8)]),
        (
            '{{print "a\\\nb"}}',
            [("Go template: quoted string opened at column 9 is never closed", 8)],
        ),
        (
            '{{print "ab\n"}}',
            [("Go template: quoted string opened at column 9 is never closed", 8)],
        ),
        ("{{print `ab}}", [("Go template: raw string opened at column 9 is never closed", 8)]),
        ("{{eq 'a}}", [("Go template: character constant opened at column 6 is never closed", 5)]),
        ("{{/* never", [("Go template: comment opened at column 1 is never closed", 0)]),
        (
            "{{/* note */ .A}}",
            [("Go template: comment opened at column 1 does not end right before }}", 0)],
        ),
        (
            "{{/* note */ }}",
            [("Go template: comment opened at column 1 does not end right before }}", 0)],
        ),
        (
            "{{/* note */",
            [("Go template: comment opened at column 1 does not end right before }}", 0)],
        ),
        (
            "a{{end}}",
            [
                (
                    STRAY_END,
                    1,
                )
            ],
        ),
        ("{{else}}", [("Go template: {{else}} is outside any {{if}}, {{range}} or {{with}}", 0)]),
        (
            "{{range .A}}{{else if .B}}{{end}}",
            [("Go template: {{else if .B}} cannot continue {{range .A}}", 12)],
        ),
        (
            "{{if .A}}{{else with .B}}{{end}}",
            [("Go template: {{else with .B}} cannot continue {{if .A}}", 9)],
        ),
        (
            '{{block "b" .}}{{else}}{{end}}',
            [('Go template: {{else}} cannot continue {{block "b" .}}', 15)],
        ),
        (
            "{{if .A}}{{else}}{{else}}{{end}}",
            [("Go template: {{else}} cannot follow the final {{else}} of {{if .A}}", 17)],
        ),
        (
            "{{if .A}}{{else}}{{else if .B}}{{end}}",
            [("Go template: {{else if .B}} cannot follow the final {{else}} of {{if .A}}", 17)],
        ),
        ("{{break}}", [("Go template: {{break}} is outside any {{range}}", 0)]),
        (
            "{{if .A}}{{continue}}{{end}}",
            [("Go template: {{continue}} is outside any {{range}}", 9)],
        ),
        (
            '{{range .A}}{{block "b" .}}{{break}}{{end}}{{end}}',
            [("Go template: {{break}} is outside any {{range}}", 27)],
        ),
        (
            '{{if .A}}{{define "d"}}{{end}}{{end}}',
            [('Go template: {{define "d"}} must be at the top level, not inside {{if .A}}', 9)],
        ),
        (
            "{{if .A}}{{range .B}}{{with .C}}{{end}}",
            [
                ("Go template: {{if .A}} has no {{end}}", 0),
                ("Go template: {{range .B}} has no {{end}}", 9),
            ],
        ),
    ],
)
def test_issues(text: str, expected: list[tuple[str, int]]) -> None:
    assert issues(text) == expected


def test_every_issue_is_reported_in_offset_order() -> None:
    text = '{{if .A}}{{end}}{{end}} {{- /* x */ .B}} {{print "y}} {{}} {{range .C}}{{break}} {{.D'
    assert parse(text).issues == (
        SyntaxIssue(
            "I104",
            STRAY_END,
            16,
        ),
        SyntaxIssue(
            "I104", "Go template: comment opened at column 25 does not end right before }}", 24
        ),
        SyntaxIssue("I104", "Go template: quoted string opened at column 50 is never closed", 49),
        SyntaxIssue("I104", "Go template: empty action {{}} at column 55", 54),
        SyntaxIssue("I104", "Go template: {{range .C}} has no {{end}}", 59),
        SyntaxIssue("I104", "Go template: {{ opened at column 82 is never closed", 81),
    )


def test_recovery_keeps_the_actions_after_a_defect() -> None:
    assert tokens('{{print "x}} then {{.A}}') == ["{{.A}}"]
    assert tokens("{{.Name, see {{.Link}}") == ["{{.Link}}"]
    assert tokens("{{/* x */ {{.A}}") == ["{{.A}}"]
