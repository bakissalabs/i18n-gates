from __future__ import annotations

import pytest

from i18n_gates.placeholders import SYNTAXES, Placeholder
from i18n_gates.placeholders.i18next import parse


def placeholders(text: str) -> list[tuple[str, str, int]]:
    parsed = parse(text)
    assert parsed.issues == ()
    return [(item.token, item.text, item.offset) for item in parsed.placeholders]


def test_the_registry_loads_this_module() -> None:
    assert SYNTAXES["i18next"].load() is parse


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", []),
        ("No placeholder, only { and } and {x}", []),
        ("Hi {{name}}!", [("name", "{{name}}", 3)]),
        ("{{ name }}", [("name", "{{ name }}", 0)]),
        ("<b>{{- html}}</b>", [("html", "{{- html}}", 3)]),
        ("{{-html}}", [("html", "{{-html}}", 0)]),
        ("{{name, uppercase}}", [("name", "{{name, uppercase}}", 0)]),
        (
            "{{val, number(minimumFractionDigits: 2)}}",
            [("val", "{{val, number(minimumFractionDigits: 2)}}", 0)],
        ),
        ("{{ when , datetime }}", [("when", "{{ when , datetime }}", 0)]),
        ("{{user.name}}", [("user.name", "{{user.name}}", 0)]),
        ("é {{a}} {{b}}", [("a", "{{a}}", 2), ("b", "{{b}}", 8)]),
        ("{{a}}}", [("a", "{{a}}", 0)]),
        ("{{{a}}", [("{a", "{{{a}}", 0)]),
        # i18next stops at the first }}: the "name" it reads holds the second {{.
        ("{{a {{b}}", [("a {{b", "{{a {{b}}", 0)]),
        # An unescaped interpolation is read first, then the rest.
        ("{{a}} {{- b}} {{c}}", [("a", "{{a}}", 0), ("b", "{{- b}}", 6), ("c", "{{c}}", 14)]),
        ("{{-}}", [("-", "{{-}}", 0)]),
    ],
)
def test_interpolations(text: str, expected: list[tuple[str, str, int]]) -> None:
    assert placeholders(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "{{ broken",
        "broken }}",
        "{{}}",
        "{{ }}",
        "{{ , format}}",
        "{{a\nb}}",
        "{{a\rb}}",
        "{{a\u2028b}}",
        "{{a\u2029b}}",
        "$t()",
        "$t( , {})",
        "$t(unclosed",
        '$t(a "unclosed)',
    ],
)
def test_text_that_i18next_renders_as_is(text: str) -> None:
    assert parse(text).placeholders == ()
    assert parse(text).issues == ()


def test_an_interpolation_spanning_an_unescaped_one_names_no_argument() -> None:
    # The unescaped pass replaces {{- b}} first; what the escaped pass then reads depends on
    # the value of b at runtime.
    assert placeholders("{{a {{- b}} c}}") == [("b", "{{- b}}", 4)]
    assert placeholders("{{a {{- b}}") == [("b", "{{- b}}", 4)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("See $t(help)", [("$t(help)", "$t(help)", 4)]),
        ("$t(common:help)", [("$t(common:help)", "$t(common:help)", 0)]),
        ("$t(help, uppercase)", [("$t(help)", "$t(help, uppercase)", 0)]),
        ("$t( help )", [("$t(help)", "$t( help )", 0)]),
        ('$t(items, {"count": 3})', [("$t(items)", '$t(items, {"count": 3})', 0)]),
        ("$t(items,{'count': 3})", [("$t(items)", "$t(items,{'count': 3})", 0)]),
        (
            '$t(items, {"count": 3}, uppercase)',
            [("$t(items)", '$t(items, {"count": 3}, uppercase)', 0)],
        ),
        ('$t(a, {"x": "(y)"})', [("$t(a)", '$t(a, {"x": "(y)"})', 0)]),
        ('$t(a, {"x": ")"})', [("$t(a)", '$t(a, {"x": ")"})', 0)]),
        ("$t(a, {'x': ')'})", [("$t(a)", "$t(a, {'x': ')'})", 0)]),
        ("$t(a (b))", [("$t(a (b))", "$t(a (b))", 0)]),
        ("$t(a) and $t(b)", [("$t(a)", "$t(a)", 0), ("$t(b)", "$t(b)", 10)]),
        # i18next splits the options from the key at ", {".
        ("$t(a {x})", [("$t(a {x})", "$t(a {x})", 0)]),
        ("$t(a, b, {})", [("$t(a, b)", "$t(a, b, {})", 0)]),
    ],
)
def test_nestings(text: str, expected: list[tuple[str, str, int]]) -> None:
    assert placeholders(text) == expected


def test_an_interpolation_in_nesting_options_is_an_argument_too() -> None:
    text = 'From $t(source, {"count": {{sourceCount}}}) and $t(fund, { "count": "{{ n }}" })'
    assert parse(text).placeholders == (
        Placeholder("$t(source)", '$t(source, {"count": {{sourceCount}}})', 5),
        Placeholder("sourceCount", "{{sourceCount}}", 26),
        Placeholder("$t(fund)", '$t(fund, { "count": "{{ n }}" })', 48),
        Placeholder("n", "{{ n }}", 69),
    )


def test_tokens_ignore_the_spelling() -> None:
    assert parse("{{count}} items").tokens == parse("{{ count, number }} Artikel").tokens
    assert parse("$t(a, uppercase)").tokens == parse('$t(a, {"count": 1})').tokens == {"$t(a)"}


def test_an_unclosed_nesting_is_read_in_linear_time() -> None:
    text = "$t(" + "x" * 50_000
    assert parse(text).placeholders == ()
