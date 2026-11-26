"""The po reader: GNU gettext catalogs read as msgfmt reads them."""

from __future__ import annotations

from pathlib import Path

import pytest

from i18n_gates import cli
from i18n_gates.formats import ParseError, SourceFile
from i18n_gates.formats.po import read
from i18n_gates.model import Catalog, Location

PATH = "locale/fr/LC_MESSAGES/django.po"


def header(plural_forms: str = "nplurals=2; plural=(n > 1);", charset: str = "UTF-8") -> str:
    """A header of five lines: the next entry starts on line 6."""
    return (
        'msgid ""\n'
        'msgstr ""\n'
        f'"Content-Type: text/plain; charset={charset}\\n"\n'
        f'"Plural-Forms: {plural_forms}\\n"\n'
        "\n"
    )


def catalog(text: str | bytes, locale: str = "fr", *, is_source: bool = False) -> Catalog:
    data = text.encode() if isinstance(text, str) else text
    (result,) = read(SourceFile(PATH, data, locale, is_source))
    return result


def values(text: str | bytes, locale: str = "fr", *, is_source: bool = False) -> dict[str, str]:
    result = catalog(text, locale, is_source=is_source)
    return {key: message.value for key, message in result.messages.items()}


def forms(text: str, locale: str = "fr", *, is_source: bool = False) -> dict[str, dict[str, str]]:
    result = catalog(text, locale, is_source=is_source)
    return {
        key: {name: form.value for name, form in family.forms.items()}
        for key, family in result.families.items()
    }


def at(line: int, column: int) -> Location:
    return Location(PATH, line, column)


def parse_error(text: str | bytes, locale: str = "fr") -> tuple[str, int | None, int | None]:
    with pytest.raises(ParseError) as caught:
        catalog(text, locale)
    return caught.value.message, caught.value.line, caught.value.column


# ------------------------------------------------------------------------------- entries


def test_messages_their_keys_and_positions() -> None:
    result = catalog(
        header()
        + "#: views.py:12\n"
        + 'msgid "Save"\n'
        + 'msgstr "Enregistrer"\n'
        + "\n"
        + 'msgctxt "menu"\n'
        + '  msgid "Open"\n'
        + 'msgstr "Ouvrir"\n'
    )
    assert {key: message.value for key, message in result.messages.items()} == {
        "Save": "Enregistrer",
        "menu|Open": "Ouvrir",
    }
    save, open_ = result.messages["Save"], result.messages["menu|Open"]
    assert (save.location, save.value_location) == (at(7, 1), at(8, 9))
    # The location is the msgid keyword, not the msgctxt above it.
    assert (open_.location, open_.value_location) == (at(11, 3), at(12, 9))
    assert result.findings == []
    assert (result.path, result.locale) == (PATH, "fr")


def test_header_is_not_a_message() -> None:
    assert catalog(header()).is_empty()


def test_a_context_makes_a_distinct_key() -> None:
    text = (
        header()
        + 'msgid "May"\nmsgstr "Mai"\n\nmsgctxt "abbrev. month"\nmsgid "May"\nmsgstr "Mai"\n'
    )
    assert values(text) == {"May": "Mai", "abbrev. month|May": "Mai"}


def test_continuation_strings_are_concatenated() -> None:
    result = catalog(
        header()
        + 'msgid ""\n'
        + '"No file was submitted. "\n'
        + '"Check the encoding."\n'
        + 'msgstr ""\n'
        + '"Aucun fichier. " "Vérifiez le codage."\n'
    )
    message = result.messages["No file was submitted. Check the encoding."]
    assert message.value == "Aucun fichier. Vérifiez le codage."
    # The value starts at the first non-empty string: the one after `msgstr ""`.
    assert (message.location, message.value_location) == (at(6, 1), at(10, 2))


def test_escapes() -> None:
    text = header() + r'msgid "a"' + "\n" + r'msgstr "\n\t\r\"\\\a\b\f\v \101\x42\x4A \0"' + "\n"
    assert values(text) == {"a": '\n\t\r"\\\a\b\f\v ABJ \0'}


@pytest.mark.parametrize(
    ("value", "problem", "column"),
    [
        (r'"ok \q"', "invalid escape sequence \\q", 12),
        (r'"\x110000"', "escape sequence \\x110000 is out of range", 9),
        ('"open', "unterminated string: a string ends on its line", 8),
        (r'"ends with \"', "unterminated string: a string ends on its line", 8),
    ],
)
def test_malformed_strings(value: str, problem: str, column: int) -> None:
    assert parse_error(header() + f'msgid "a"\nmsgstr {value}\n') == (problem, 7, column)


def test_comments_after_a_string_and_blank_lines_are_ignored() -> None:
    text = (
        header() + '\n\n# translator\n#. extracted\n#| msgid "old"\nmsgid "a"\nmsgstr "b"  # why\n'
    )
    assert values(text) == {"a": "b"}


def test_line_breaks_bom_and_crlf() -> None:
    text = (header() + 'msgid "a"\nmsgstr "b"\n').replace("\n", "\r\n")
    result = catalog(b"\xef\xbb\xbf" + text.encode())
    assert result.messages["a"].value_location == at(7, 9)
    lone_cr = (header() + 'msgid "a"\nmsgstr "b"').replace("\n", "\r")
    assert catalog(lone_cr).messages["a"].value_location == at(7, 9)


def test_empty_file_reads_as_an_empty_catalog() -> None:
    assert catalog("").is_empty()
    assert catalog("# only a comment\n").is_empty()


def test_duplicate_keys_are_reported_and_the_first_is_kept() -> None:
    result = catalog(
        header()
        + 'msgid "a"\nmsgstr "first"\n\n'
        + '#, fuzzy\nmsgid "a"\nmsgstr "second"\n\n'
        + 'msgctxt "c"\nmsgid "a"\nmsgstr "third"\n'
    )
    assert {key: message.value for key, message in result.messages.items()} == {
        "a": "first",
        "c|a": "third",
    }
    (finding,) = result.findings
    assert finding.rule == "I004"
    assert finding.message == '"a" is defined twice; the first definition is on line 6'
    assert (finding.location, finding.locale, finding.key) == (at(10, 1), "fr", "a")


# ------------------------------------------------------------------------ what gettext shows


def test_fuzzy_and_untranslated_entries_are_absent_from_a_translation() -> None:
    text = (
        header()
        + '#, fuzzy, python-format\nmsgid "a %s"\nmsgstr "approximatif %s"\n\n'
        + 'msgid "b"\nmsgstr ""\n\n'
        + 'msgid "c"\nmsgid_plural "cs"\nmsgstr[0] ""\nmsgstr[1] ""\n\n'
        + 'msgid "d"\nmsgstr "dé"\n'
    )
    result = catalog(text)
    assert list(result.messages) == ["d"]
    assert result.families == {}


def test_untranslated_entries_of_the_source_read_as_their_msgid() -> None:
    result = catalog(
        header("nplurals=2; plural=(n != 1);")
        + '#, python-format\nmsgid "Delete %(name)s"\nmsgstr ""\n\n'
        + 'msgid "%(count)d item"\nmsgid_plural "%(count)d items"\nmsgstr[0] ""\nmsgstr[1] ""\n\n'
        + '#, fuzzy\nmsgid "Draft"\nmsgstr "Stale text"\n\n'
        + 'msgid "Filled"\nmsgstr "Filled in"\n',
        "en",
        is_source=True,
    )
    assert {key: message.value for key, message in result.messages.items()} == {
        "Delete %(name)s": "Delete %(name)s",
        # gettext ignores a fuzzy msgstr: it shows the msgid, the source text.
        "Draft": "Draft",
        # Lingui writes the source text in msgstr: it is read as written.
        "Filled": "Filled in",
    }
    delete = result.messages["Delete %(name)s"]
    assert (delete.value_location, delete.syntax) == (at(7, 8), "python-percent")
    family = result.families["%(count)d item"]
    assert {name: form.value for name, form in family.forms.items()} == {
        "one": "%(count)d item",
        "other": "%(count)d items",
    }
    assert family.location == at(10, 1)
    assert family.forms["one"].value_location == at(10, 8)
    assert family.forms["other"].value_location == at(11, 15)
    assert family.forms["other"].key == "%(count)d item[1]"


def test_the_singular_of_the_source_is_the_form_the_rule_picks_for_one() -> None:
    text = 'msgid "a"\nmsgid_plural "as"\nmsgstr[0] ""\nmsgstr[1] ""\nmsgstr[2] ""\n'
    reversed_rule = header("nplurals=3; plural=n == 1 ? 2 : n == 0 ? 0 : 1;")
    assert forms(reversed_rule + text, "en", is_source=True) == {
        "a": {"msgstr[0]": "as", "other": "as", "one": "a"}
    }
    japanese = header("nplurals=1; plural=0;") + 'msgid "a"\nmsgid_plural "as"\nmsgstr[0] ""\n'
    assert forms(japanese, "ja", is_source=True) == {"a": {"other": "a"}}


def test_a_plural_entry_keeps_its_empty_forms() -> None:
    text = header() + 'msgid "a"\nmsgid_plural "as"\nmsgstr[0] "un"\nmsgstr[1] ""\n'
    result = catalog(text)
    family = result.families["a"]
    assert {name: form.value for name, form in family.forms.items()} == {"one": "un", "other": ""}
    assert family.forms["other"].value_location == at(9, 12)


def test_obsolete_entries_are_ignored_with_their_comments() -> None:
    text = (
        header()
        + "# translator comment\n"
        + "#, fuzzy\n"
        + '#~ msgid "a"\n'
        + '#~ msgstr "obsolete"\n'
        + "\n"
        + 'msgid "a"\nmsgstr "vivant"\n'
    )
    result = catalog(text)
    assert {key: message.value for key, message in result.messages.items()} == {"a": "vivant"}
    assert result.findings == []


# ---------------------------------------------------------------------------------- flags


@pytest.mark.parametrize(
    ("flags", "syntax"),
    [
        ("#, c-format", "c-printf"),
        ("#, python-format", "python-percent"),
        ("#, python-brace-format", "python-brace"),
        ("#, no-c-format", None),
        ("#, range: 0..10", None),
        ("#, c-format\n#, no-wrap", "c-printf"),
        ("#,no-wrap,python-format", "python-percent"),
        ("", None),
    ],
)
def test_format_flags_give_the_syntax(flags: str, syntax: str | None) -> None:
    text = header() + f'{flags}\nmsgid "a %d"\nmsgstr "b %d"\n'
    assert catalog(text).messages["a %d"].syntax == syntax


def test_every_form_of_a_plural_entry_has_its_syntax() -> None:
    text = header() + '#, c-format\nmsgid "%d"\nmsgid_plural "%d"\nmsgstr[0] "%d"\nmsgstr[1] "%d"\n'
    family = catalog(text).families["%d"]
    assert {form.syntax for form in family.forms.values()} == {"c-printf"}


# ----------------------------------------------------------------------------- plural forms


def test_forms_are_named_by_the_header_rule() -> None:
    django_french = (
        "nplurals=3; plural=(n == 0 || n == 1) ? 0 : n != 0 && n % 1000000 == 0 ? 1 : 2;"
    )
    text = header(django_french) + (
        'msgid "a"\nmsgid_plural "as"\nmsgstr[0] "un"\nmsgstr[1] "millions"\nmsgstr[2] "des"\n'
    )
    assert forms(text) == {"a": {"one": "un", "many": "millions", "other": "des"}}


def test_forms_beyond_nplurals_and_missing_forms() -> None:
    text = (
        header()
        + 'msgid "a"\nmsgid_plural "as"\nmsgstr[0] "un"\nmsgstr[1] "des"\nmsgstr[2] "trop"\n\n'
        + 'msgid "b"\nmsgid_plural "bs"\nmsgstr[0] "un seul"\n'
    )
    # The plural check reports msgstr[2] as never selected, and "b" as lacking other.
    assert forms(text) == {
        "a": {"one": "un", "other": "des", "msgstr[2]": "trop"},
        "b": {"one": "un seul"},
    }


def test_without_a_header_the_rule_is_germanic() -> None:
    text = 'msgid "a"\nmsgid_plural "as"\nmsgstr[0] "one"\nmsgstr[1] "other"\n'
    assert forms(text, "en") == {"a": {"one": "one", "other": "other"}}


def test_an_empty_plural_forms_is_the_default_rule() -> None:
    # Lingui writes `"Plural-Forms: \n"`: its ICU messages do not use gettext plurals.
    text = header("") + 'msgid "a"\nmsgid_plural "as"\nmsgstr[0] "one"\nmsgstr[1] "other"\n'
    assert forms(text, "en") == {"a": {"one": "one", "other": "other"}}


def test_a_fuzzy_header_is_still_read() -> None:
    text = (
        "#, fuzzy\n"
        + header("nplurals=1; plural=0;")
        + ('msgid "a"\nmsgid_plural "as"\nmsgstr[0] "mono"\n')
    )
    assert forms(text, "ja") == {"a": {"other": "mono"}}


def test_forms_of_a_locale_cldr_does_not_know() -> None:
    text = header("nplurals=2; plural=(n != 1);") + (
        'msgid "a"\nmsgid_plural "as"\nmsgstr[0] "x"\nmsgstr[1] "y"\n'
    )
    assert forms(text, "tlh") == {"a": {"msgstr[0]": "x", "msgstr[1]": "y"}}


@pytest.mark.parametrize(
    ("plural_forms", "problem"),
    [
        ("nplurals=2; plural=n % 3;", "Plural-Forms picks form 2 for n = 2, but nplurals=2"),
        ("nplurals=2; plural=n / 0;", "Plural-Forms divides by zero"),
        ("nplurals=two; plural=n;", "is not 'nplurals=N; plural=EXPRESSION;'"),
    ],
)
def test_a_broken_rule_is_reported_at_the_header(plural_forms: str, problem: str) -> None:
    message, line, column = parse_error(header(plural_forms))
    assert problem in message
    assert (line, column) == (4, 2)


def test_a_header_field_split_across_strings_is_reported_at_the_msgstr() -> None:
    text = 'msgid ""\nmsgstr ""\n"Plural-" "Forms: nplurals=1; plural=n;\\n"\n'
    assert parse_error(text, "ja")[1:] == (2, 1)


# --------------------------------------------------------------------------------- charsets


def test_the_declared_charset_decodes_the_file() -> None:
    text = header(charset="ISO-8859-1") + 'msgid "Save"\nmsgstr "Él é"\n'
    result = catalog(text.encode("latin-1"))
    assert result.messages["Save"].value == "Él é"
    assert result.messages["Save"].value_location == at(7, 9)


@pytest.mark.parametrize("charset", ["CHARSET", "utf8", "UTF-8"])
def test_utf8_and_the_unset_template_charset(charset: str) -> None:
    assert values(header(charset=charset) + 'msgid "a"\nmsgstr "é"\n') == {"a": "é"}


def test_a_content_type_without_charset_is_utf8() -> None:
    text = 'msgid ""\nmsgstr "Content-Type: text/plain\\n"\n\nmsgid "a"\nmsgstr "é"\n'
    assert values(text) == {"a": "é"}


@pytest.mark.parametrize(
    ("charset", "problem"),
    [
        ("KLINGON-1", "unknown charset 'KLINGON-1'"),
        ("base64", "unknown charset 'base64'"),
        ("UTF-16", "charset 'UTF-16' is not ASCII-compatible; save the file as UTF-8"),
        ("UTF-32", "charset 'UTF-32' is not ASCII-compatible; save the file as UTF-8"),
    ],
)
def test_unusable_charsets(charset: str, problem: str) -> None:
    assert parse_error(header(charset=charset)) == (problem, 3, 2)


def test_bytes_invalid_in_the_charset() -> None:
    text = header(charset="ASCII").encode() + b'msgid "a"\nmsgstr "ab\xe9"\n'
    assert parse_error(text) == ("invalid ASCII byte 0xe9", 7, 11)
    utf8 = header().encode() + b'msgid "a"\nmsgstr "\xe9"\n'
    assert parse_error(utf8) == ("invalid UTF-8 byte 0xe9", 7, 9)


def test_utf16_files_are_refused() -> None:
    text = (header() + 'msgid "a"\nmsgstr "b"\n').encode("utf-16")
    assert parse_error(text) == ("file is UTF-16; save it as UTF-8", None, None)


def test_a_syntax_error_before_the_header_is_reported_in_utf8() -> None:
    # The charset cannot be read, so the file is read as UTF-8, and the column counts "é"
    # as one character.
    text = 'msgid "é" bad\n' + header(charset="ISO-8859-1")
    assert parse_error(text) == ("unknown keyword 'bad'", 1, 11)


# ------------------------------------------------------------------------------ syntax errors


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ('msgid "a"\n', ("expected msgstr after msgid, found the end of the file", 2, 1)),
        ('msgid "a"\n# note\nmsgstr "b"\n', ("expected msgstr after msgid, found a comment", 2, 1)),
        ('"a"\n', ("expected msgid, found a string", 1, 2)),
        ('msgctxt "c"\nmsgstr "b"\n', ("expected msgid after msgctxt, found msgstr", 2, 1)),
        ('msgid\nmsgstr "b"\n', ("expected a quoted string after msgid, found msgstr", 2, 1)),
        ('msgid "a"\nmsgstr[0] "b"\n', ("msgstr[0] without msgid_plural, found msgstr", 2, 1)),
        (
            'msgid "a"\nmsgid_plural "as"\nmsgstr "b"\n',
            ("expected msgstr[0] after msgid_plural, found msgstr", 3, 1),
        ),
        (
            'msgid "a"\nmsgid_plural "as"\nmsgstr[1] "b"\n',
            ("msgstr[1] where msgstr[0] was expected, found msgstr", 3, 1),
        ),
        (
            'msgid "a"\nmsgid_plural "as"\nmsgstr[0]\n',
            ("expected a quoted string after msgstr[0], found the end of the file", 4, 1),
        ),
        ('domain "x"\n', ("unknown keyword 'domain'", 1, 1)),
        ('msgid "a"\nmsgstr "b" ;\n', ("unexpected character ';'", 2, 12)),
        ('msgid[0] "a"\n', ("unexpected character '['", 1, 6)),
    ],
)
def test_syntax_errors(text: str, error: tuple[str, int, int]) -> None:
    assert parse_error(text) == error


def test_a_po_file_names_its_locale() -> None:
    with pytest.raises(AssertionError):
        read(SourceFile(PATH, b"", None))


def test_fix_rewrites_values_across_continuation_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "en").mkdir()
    (tmp_path / "ro").mkdir()
    (tmp_path / "en" / "messages.po").write_text(
        'msgid "Save and exit"\nmsgstr ""\n', encoding="utf-8"
    )
    romanian = tmp_path / "ro" / "messages.po"
    romanian.write_text(
        'msgid "Save and exit"\nmsgstr ""\n"Salvează şi "\n"ieşi"\n', encoding="utf-8"
    )
    config = tmp_path / "i18n-gates.toml"
    config.write_text(
        'version = 1\n[i18n]\nsource-locale = "en"\n[[i18n.surfaces]]\nname = "app"\n'
        'format = "po"\nfiles = "{locale}/messages.po"\n',
        encoding="utf-8",
    )
    assert cli.main(["check", "--config", str(config), "--fix"]) == 0
    assert capsys.readouterr().err == "i18n-gates: fixed 1 finding in 1 file\n"
    assert (
        romanian.read_text(encoding="utf-8")
        == 'msgid "Save and exit"\nmsgstr ""\n"Salvează și "\n"ieși"\n'
    )


def test_an_unfilled_template_plural_forms_is_the_default_rule() -> None:
    text = header("nplurals=INTEGER; plural=EXPRESSION;") + (
        'msgid "a"\nmsgid_plural "as"\nmsgstr[0] ""\nmsgstr[1] ""\n'
    )
    assert forms(text, "en", is_source=True) == {"a": {"one": "a", "other": "as"}}


def test_a_template_is_the_source_catalog(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "nl").mkdir()
    (tmp_path / "messages.pot").write_text(
        header("nplurals=INTEGER; plural=EXPRESSION;", charset="CHARSET")
        + 'msgid "Save"\nmsgstr ""\n\nmsgid "Quit"\nmsgstr ""\n',
        encoding="utf-8",
    )
    (tmp_path / "nl" / "messages.po").write_text(
        'msgid "Save"\nmsgstr "Opslaan"\n\nmsgid "Help"\nmsgstr "Hulp"\n', encoding="utf-8"
    )
    config = tmp_path / "i18n-gates.toml"
    config.write_text(
        'version = 1\n[i18n]\nsource-locale = "en"\n[[i18n.surfaces]]\nname = "app"\n'
        'format = "po"\nfiles = ["{locale}/messages.po", "messages.pot"]\n',
        encoding="utf-8",
    )
    assert cli.main(["check", "--config", str(config), "--format", "github"]) == 1
    assert capsys.readouterr().out.splitlines()[:2] == [
        "::error file=messages.pot,line=9,col=1,title=I001 missing-key::"
        '"Quit" is missing from nl (nl/messages.po)',
        "::error file=nl/messages.po,line=4,col=1,title=I002 orphan-key::"
        '"Help" is not in the source locale en',
    ]
