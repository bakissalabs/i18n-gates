from __future__ import annotations

import re

import pytest

from i18n_gates.locales import (
    AndroidFolder,
    DeclaredLocale,
    LocaleError,
    android_qualifier,
    from_android_qualifier,
    is_locale,
    language,
    locale_group,
    locales_in_code,
    lookup_chain,
    normalize,
    resolve,
)


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("en", "en"),
        ("EN", "en"),
        ("fil", "fil"),
        ("pt_BR", "pt-BR"),
        ("pt_br", "pt-BR"),
        ("zh-hant-tw", "zh-Hant-TW"),
        ("ZH_HANS", "zh-Hans"),
        ("sr-latn-rs", "sr-Latn-RS"),
        ("es-419", "es-419"),
        ("de-DE-1996", "de-DE-1996"),
        ("sl-ROZAJ-biske", "sl-rozaj-biske"),
        ("ca-ES-VALENCIA", "ca-ES-valencia"),
        ("hy-Latn-IT-arevela", "hy-Latn-IT-arevela"),
        ("en-1abc", "en-1abc"),
    ],
)
def test_normalize_canonicalizes(tag: str, expected: str) -> None:
    assert normalize(tag) == expected
    assert normalize(expected) == expected
    assert is_locale(tag)


@pytest.mark.parametrize(
    ("deprecated", "current"),
    [("in", "id"), ("iw", "he"), ("ji", "yi"), ("jw", "jv"), ("mo", "ro"), ("iw_IL", "he-IL")],
)
def test_normalize_replaces_deprecated_languages(deprecated: str, current: str) -> None:
    assert normalize(deprecated) == current


@pytest.mark.parametrize(
    ("tag", "message"),
    [
        ("", "empty locale tag"),
        ("en--US", "empty subtag in 'en--US'"),
        ("-en", "empty subtag in '-en'"),
        ("en-", "empty subtag in 'en-'"),
        ("english", "invalid language 'english' in 'english': expected 2 or 3 letters"),
        ("engl", "invalid language 'engl'"),
        ("e", "invalid language 'e'"),
        ("e1", "invalid language 'e1'"),
        ("é", "invalid language 'é'"),
        (" en", "invalid language ' en'"),
        ("en-USA", "invalid subtag 'USA' in 'en-USA'"),
        ("en-US-Latn", "invalid subtag 'Latn'"),
        ("en-1a", "invalid subtag '1a'"),
        ("en-abcdefghi", "invalid subtag 'abcdefghi'"),
        ("en-US-x-private", "extension or private use subtag 'x' in 'en-US-x-private'"),
        ("de-u-co-phonebk", "extension or private use subtag 'u'"),
        ("sl-rozaj-ROZAJ", "duplicate variant 'ROZAJ' in 'sl-rozaj-ROZAJ'"),
        ("en.json", "invalid language 'en.json'"),
    ],
)
def test_normalize_rejects(tag: str, message: str) -> None:
    with pytest.raises(LocaleError, match=re.escape(message)):
        normalize(tag)
    assert not is_locale(tag)


def test_locale_error_is_a_value_error() -> None:
    assert issubclass(LocaleError, ValueError)


@pytest.mark.parametrize(
    ("tag", "expected"), [("en", "en"), ("pt-BR", "pt"), ("sr-Latn-RS", "sr"), ("fil", "fil")]
)
def test_language(tag: str, expected: str) -> None:
    assert language(tag) == expected


@pytest.mark.parametrize(
    ("tag", "chain"),
    [
        ("en", ("en",)),
        ("pt-PT", ("pt-PT", "pt")),
        ("sr-Latn-RS", ("sr-Latn-RS", "sr-Latn", "sr")),
        ("de-DE-1996", ("de-DE-1996", "de-DE", "de")),
    ],
)
def test_lookup_chain(tag: str, chain: tuple[str, ...]) -> None:
    assert lookup_chain(tag) == chain


@pytest.mark.parametrize(
    ("tag", "available", "expected"),
    [
        ("es-ES", {"es", "fr"}, "es"),
        ("es-ES", {"es-ES", "es"}, "es-ES"),
        ("sr-Latn-RS", ["sr", "sr-Latn"], "sr-Latn"),
        ("pt-BR", ("pt-PT",), None),
        ("en", frozenset(), None),
    ],
)
def test_resolve(tag: str, available: set[str], expected: str | None) -> None:
    assert resolve(tag, available) == expected


@pytest.mark.parametrize(
    ("qualifiers", "expected"),
    [
        ("", AndroidFolder.SOURCE),
        ("-es", "es"),
        ("-ES", "es"),
        ("-fil", "fil"),
        ("-es-rMX", "es-MX"),
        ("-es-rmx", "es-MX"),
        ("-in", "id"),
        ("-iw-rIL", "he-IL"),
        ("-b+sr+Latn", "sr-Latn"),
        ("-b+es+419", "es-419"),
        ("-b+zh+Hant+TW", "zh-Hant-TW"),
        ("-B+de+DE", "de-DE"),
        ("-night", AndroidFolder.IGNORED),
        ("-v21", AndroidFolder.IGNORED),
        ("-land", AndroidFolder.IGNORED),
        ("-sw600dp", AndroidFolder.IGNORED),
        ("-car", AndroidFolder.IGNORED),
        ("-mcc310-en", AndroidFolder.IGNORED),
        ("-es-night", AndroidFolder.IGNORED),
        ("-es-rMX-night", AndroidFolder.IGNORED),
        ("-b+sr+Latn-night", AndroidFolder.IGNORED),
        ("-es-r419", AndroidFolder.IGNORED),
        ("-", AndroidFolder.IGNORED),
        ("s", AndroidFolder.IGNORED),
    ],
)
def test_from_android_qualifier(qualifiers: str, expected: str | AndroidFolder) -> None:
    assert from_android_qualifier(qualifiers) == expected


@pytest.mark.parametrize(
    ("qualifiers", "message"),
    [("-b+", "empty locale tag"), ("-b+english", "invalid language 'english'")],
)
def test_from_android_qualifier_rejects_an_invalid_bcp47_qualifier(
    qualifiers: str, message: str
) -> None:
    with pytest.raises(LocaleError, match=re.escape(message)):
        from_android_qualifier(qualifiers)


@pytest.mark.parametrize(
    ("tag", "qualifier"),
    [
        ("fr", "-fr"),
        ("fil", "-fil"),
        ("es-MX", "-es-rMX"),
        ("sr-Latn", "-b+sr+Latn"),
        ("es-419", "-b+es+419"),
        ("zh-Hant-TW", "-b+zh+Hant+TW"),
        ("de-DE-1996", "-b+de+DE+1996"),
        ("car", "-b+car"),
    ],
)
def test_android_qualifier_round_trips(tag: str, qualifier: str) -> None:
    assert android_qualifier(tag) == qualifier
    assert from_android_qualifier(qualifier) == tag


def test_locale_group() -> None:
    assert locale_group(re.compile(r"case (\w+)")) == 1
    assert locale_group(re.compile(r"(case|let) (?P<locale>\w+)")) == "locale"
    with pytest.raises(ValueError, match="it has 2 groups"):
        locale_group(re.compile(r"(case|let) (\w+)"))
    with pytest.raises(ValueError, match="it has 0 groups"):
        locale_group(re.compile(r"case \w+"))


SWIFT = """\
enum AppLocale: String {
    case english = "en"
    case portuguese = "pt_BR"
    case english2 = "EN"
}
"""


def test_locales_in_code_with_a_numbered_group() -> None:
    assert locales_in_code(SWIFT, re.compile(r'case \w+ = "([^"]+)"')) == [
        DeclaredLocale("en", 2, 21),
        DeclaredLocale("pt-BR", 3, 24),
    ]


def test_locales_in_code_with_a_named_group_among_others() -> None:
    kotlin = 'val locales = listOf(\n  Locale("fr"), Locale("de-at"), Locale("fr")\n)'
    pattern = re.compile(r'(Locale)\("(?P<locale>[^"]+)"\)')
    assert locales_in_code(kotlin, pattern) == [
        DeclaredLocale("fr", 2, 11),
        DeclaredLocale("de-AT", 2, 25),
    ]


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_locales_in_code_positions_follow_every_line_ending(newline: str) -> None:
    text = newline.join(['"en"', "", 'x = "ja", "ko"'])
    assert locales_in_code(text, re.compile(r'"(\w+)"')) == [
        DeclaredLocale("en", 1, 2),
        DeclaredLocale("ja", 3, 6),
        DeclaredLocale("ko", 3, 12),
    ]


def test_locales_in_code_counts_columns_in_code_points() -> None:
    text = '// é😀 "es"'
    assert locales_in_code(text, re.compile(r'"(\w+)"')) == [DeclaredLocale("es", 1, 8)]


def test_locales_in_code_skips_a_match_without_the_group() -> None:
    pattern = re.compile(r'(?:skip|lang "(\w+)")')
    assert locales_in_code('skip lang "it"', pattern) == [DeclaredLocale("it", 1, 12)]


def test_locales_in_code_reports_an_invalid_tag_with_its_position() -> None:
    text = 'case a = "en"\r\ncase b = "english"\n'
    with pytest.raises(LocaleError, match=re.escape("invalid language 'english'")) as caught:
        locales_in_code(text, re.compile(r'"([^"]*)"'))
    assert (caught.value.line, caught.value.column) == (2, 11)


def test_locales_in_code_finds_nothing() -> None:
    assert locales_in_code("", re.compile(r'"(\w+)"')) == []
