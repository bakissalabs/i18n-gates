from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from i18n_gates import cli
from i18n_gates.formats import ParseError, SourceFile, go_i18n
from i18n_gates.formats.go_i18n import read
from i18n_gates.model import Catalog, Finding, Location, Message, PluralFamily

PATH = "locales/active.en.toml"


def catalog(text: str | bytes, locale: str = "en") -> Catalog:
    data = text.encode() if isinstance(text, str) else text
    (result,) = read(SourceFile(PATH, data, locale))
    return result


def values(text: str) -> dict[str, str]:
    return {key: message.value for key, message in catalog(text).messages.items()}


def at(line: int | None = None, column: int | None = None) -> Location:
    return Location(PATH, line, column)


def parse_error(text: str | bytes) -> tuple[str, int | None, int | None]:
    with pytest.raises(ParseError) as caught:
        catalog(text)
    return caught.value.message, caught.value.line, caught.value.column


def findings(text: str) -> list[tuple[str, str, Location]]:
    return [(finding.rule, finding.message, finding.location) for finding in catalog(text).findings]


def forms(family: PluralFamily) -> dict[str, str]:
    return {category: message.value for category, message in family.forms.items()}


# --- What go-i18n reads as a message -----------------------------------------------------------


def test_the_goi18n_example_reads_as_go_i18n_reads_it() -> None:
    result = catalog(
        'HelloPerson = "Hello {{.Name}}"\n'
        "\n"
        "[MyUnreadEmails]\n"
        'description = "The number of unread emails I have"\n'
        'one = "I have {{.PluralCount}} unread email."\n'
        'other = "I have {{.PluralCount}} unread emails."\n'
    )
    assert result.messages == {
        "HelloPerson": Message("HelloPerson", "Hello {{.Name}}", at(1, 1), at(1, 16)),
    }
    family = result.families["MyUnreadEmails"]
    assert family.location == at(3, 2)
    assert family.forms == {
        "one": Message(
            "MyUnreadEmails.one", "I have {{.PluralCount}} unread email.", at(5, 1), at(5, 8)
        ),
        "other": Message(
            "MyUnreadEmails.other", "I have {{.PluralCount}} unread emails.", at(6, 1), at(6, 10)
        ),
    }
    assert not family.ordinal
    assert result.findings == []


def test_a_table_with_other_alone_is_a_plain_message_at_its_header() -> None:
    # goi18n writes the translations this way, with the hash of their source.
    result = catalog('[HelloPerson]\nhash = "sha1-5b49"\nother = "Hola {{.Name}}"\n')
    assert result.messages == {
        "HelloPerson": Message("HelloPerson", "Hola {{.Name}}", at(1, 2), at(3, 10)),
    }
    assert result.families == {}


def test_forms_are_kept_in_cldr_order_whatever_the_file_order() -> None:
    family = catalog('[n]\nother = "many"\nfew = "few"\nzero = "none"\n').families["n"]
    assert list(family.forms) == ["zero", "few", "other"]


def test_a_family_needs_no_other_form() -> None:
    # Polish integers never select "other": a family is any message with a plural form.
    family = catalog('[n]\none = "{{.Count}} plik"\nfew = "{{.Count}} pliki"\n').families["n"]
    assert forms(family) == {"one": "{{.Count}} plik", "few": "{{.Count}} pliki"}


def test_nested_tables_join_their_keys_with_dots() -> None:
    text = (
        "[cart]\n"
        'title = "Cart"\n'  # cart.title
        "[cart.items]\n"
        'one = "One item"\n'  # cart.items, a family
        'other = "{{.Count}} items"\n'
        "[cart.deep.er]\n"
        'empty = "Empty"\n'  # cart.deep.er.empty
    )
    result = catalog(text)
    assert values(text) == {"cart.title": "Cart", "cart.deep.er.empty": "Empty"}
    assert result.messages["cart.title"].location == at(2, 1)
    assert result.messages["cart.deep.er.empty"].location == at(7, 1)
    assert result.families["cart.items"].location == at(3, 2)
    assert result.families["cart.items"].forms["one"].key == "cart.items.one"


def test_every_way_of_writing_a_key_reaches_the_same_id() -> None:
    text = (
        'a.b = "dotted"\n'
        '"c.d" = "quoted with a dot"\n'
        "'e.f' = 'literal'\n"
        '"\\u0067" = "escaped"\n'
        'h . i = "spaced dots"\n'
        "[j]\n"
        '"k" = "quoted in a table"\n'
    )
    result = catalog(text)
    assert values(text) == {
        "a.b": "dotted",
        "c.d": "quoted with a dot",
        "e.f": "literal",
        "g": "escaped",
        "h.i": "spaced dots",
        "j.k": "quoted in a table",
    }
    assert [message.location for message in result.messages.values()] == [
        at(1, 1),
        at(2, 1),
        at(3, 1),
        at(4, 1),
        at(5, 1),
        at(7, 1),
    ]
    assert [message.value_location for message in result.messages.values()] == [
        at(1, 8),
        at(2, 10),
        at(3, 10),
        at(4, 13),
        at(5, 10),
        at(7, 8),
    ]


def test_a_dotted_key_can_hold_a_message_table() -> None:
    result = catalog('emails.one = "One email"\nemails.other = "{{.Count}} emails"\n')
    family = result.families["emails"]
    assert family.location == at(1, 1)
    assert family.forms["one"].location == at(1, 1)
    assert family.forms["other"].value_location == at(2, 17)


def test_inline_tables_are_messages_with_their_positions() -> None:
    result = catalog('emails = { one = "One email", other = "{{.Count}} emails" }\n')
    family = result.families["emails"]
    assert family.location == at(1, 1)
    assert family.forms["one"] == Message("emails.one", "One email", at(1, 12), at(1, 19))
    assert family.forms["other"].location == at(1, 31)
    assert family.forms["other"].value_location == at(1, 40)


def test_a_table_under_a_reserved_name_nests() -> None:
    # go-i18n's own test: {"nested": {"description": {"other": "world"}}} is nested.description.
    text = '[nested.description]\nother = "world"\n[top.other]\nsub = "deep"\n'
    assert values(text) == {"nested.description": "world", "top.other.sub": "deep"}


def test_field_names_ignore_case_as_go_i18n_lowercases_them() -> None:
    result = catalog('[n]\nONE = "one"\nOther = "other"\nDescription = "text"\n')
    assert forms(result.families["n"]) == {"one": "one", "other": "other"}


def test_a_form_written_twice_in_two_cases_is_a_duplicate() -> None:
    result = catalog('[n]\nother = "first"\nOther = "second"\n')
    assert result.messages["n"].value == "first"
    assert [(f.rule, f.message, f.location, f.key) for f in result.findings] == [
        ("I004", '"n" has its other form twice; the first one is on line 2', at(3, 1), "n")
    ]


def test_an_id_field_names_the_message_under_its_nesting_tables() -> None:
    # go-i18n's own test: {"key": {"id": "forced.id"}} is the message forced.id.
    text = (
        '[key]\nid = "forced.id"\nother = "Forced"\n'
        '[outer.key]\nID = "inner"\nother = "Inner"\n'
        '[empty]\nid = ""\nother = "Named by its key"\n'
    )
    result = catalog(text)
    assert values(text) == {
        "forced.id": "Forced",
        "outer.inner": "Inner",
        "empty": "Named by its key",
    }
    assert result.messages["forced.id"].location == at(1, 2)


def test_go_i18n_v1_translation_field() -> None:
    text = (
        '[plain]\ntranslation = "Plain"\n'
        '[plural.translation]\none = "One"\nother = "Many"\nnote = "ignored"\n'
        '[Cased]\nTranslation = "a string named so is a field, which go-i18n ignores"\n'
        'other = "Kept"\n'
    )
    result = catalog(text)
    assert values(text) == {"plain": "Plain", "Cased": "Kept"}
    assert forms(result.families["plural"]) == {"one": "One", "other": "Many"}
    assert result.families["plural"].forms["one"].value_location == at(4, 8)
    assert result.findings == []


def test_a_message_with_no_form_is_left_out_as_go_i18n_drops_it() -> None:
    result = catalog('[described]\ndescription = "No text"\n[empty]\n')
    assert result.is_empty()
    assert result.findings == []


def test_an_empty_file_is_an_empty_catalog() -> None:
    assert catalog("").is_empty()
    assert catalog("# only a comment\n").is_empty()
    # No line break at the end of the file.
    assert catalog('a = "x"').messages["a"].value_location == at(1, 6)


def test_empty_values_are_kept_for_the_empty_value_rule() -> None:
    result = catalog('empty = ""\n[n]\none = ""\nother = "{{.Count}}"\n')
    assert result.messages["empty"].value == ""
    assert result.families["n"].forms["one"].value == ""


# --- Delimiters ---------------------------------------------------------------------------------


def test_custom_delimiters_leave_the_message_out_of_placeholder_checks() -> None:
    result = catalog(
        '[plain]\nleftdelim = "<<"\nrightdelim = ">>"\nother = "Hi <<.Name>>"\n'
        '[family]\nrightDelim = "]]"\none = "[[.Count]] file"\nother = "[[.Count]] files"\n'
        '[default]\nleftdelim = "{{"\nrightdelim = ""\nother = "Hi {{.Name}}"\n'
    )
    assert not result.messages["plain"].formatted
    assert not any(form.formatted for form in result.families["family"].forms.values())
    assert result.messages["default"].formatted
    assert all(message.syntax is None for message in result.messages.values())


# --- What go-i18n refuses -----------------------------------------------------------------------


def test_a_table_mixing_fields_and_keys_is_refused_like_go_i18n_does() -> None:
    message, line, column = parse_error('[cart]\nother = "Cart"\n[cart.title]\nother = "Title"\n')
    assert message == (
        '"cart" mixes message fields (other) with other keys (title); go-i18n refuses the file'
    )
    assert (line, column) == (1, 2)


def test_a_top_level_mixing_fields_and_keys_is_refused() -> None:
    # go-i18n's own test: {"other": "world", "foo": "bar"} is a mixed keys error.
    message, line, column = parse_error('foo = "bar"\nother = "world"\n')
    assert message == (
        "the top level mixes message fields (other) with other keys (foo); go-i18n refuses the file"
    )
    assert (line, column) == (2, 1)


def test_a_file_that_is_a_single_message_without_id_is_reported() -> None:
    result = catalog('description = "Greeting"\nother = "Hello"\n')
    assert result.is_empty()
    assert findings('description = "Greeting"\nother = "Hello"\n') == [
        (
            "G001",
            "the file holds the fields of a single message (description, other) and no id; "
            "go-i18n reads it as one message without a name",
            at(),
        )
    ]


def test_a_file_that_is_a_single_message_with_an_id_is_that_message() -> None:
    result = catalog('id = "hello"\none = "Hi"\nother = "Hello"\n')
    family = result.families["hello"]
    assert family.location == at(2, 1)
    assert forms(family) == {"one": "Hi", "other": "Hello"}


def test_values_that_are_no_strings_are_reported_and_left_out() -> None:
    text = (
        "count = 3\n"
        "ratio = 0.5\n"
        "flag = true\n"
        "day = 1979-05-27\n"
        "moment = 1979-05-27 07:32:00Z\n"
        "clock = 07:32:00\n"
        'list = ["a", "b"]\n'
        'kept = "Kept"\n'
        "[n]\n"
        'one = "One"\n'
        "other = 2\n"
        "[bad]\n"
        "other = [1]\n"
        "description = 4\n"
    )
    result = catalog(text)
    assert values(text) == {"kept": "Kept"}
    assert forms(result.families["n"]) == {"one": "One"}
    assert findings(text) == [
        ("G001", '"count" is an integer; a message is a string or a table', at(1, 9)),
        ("G001", '"ratio" is a float; a message is a string or a table', at(2, 9)),
        ("G001", '"flag" is a boolean; a message is a string or a table', at(3, 8)),
        ("G001", '"day" is a date; a message is a string or a table', at(4, 7)),
        ("G001", '"moment" is a date-time; a message is a string or a table', at(5, 10)),
        ("G001", '"clock" is a time; a message is a string or a table', at(6, 9)),
        ("G001", '"list" is an array; a message is a string or a table', at(7, 8)),
        ("G001", '"n": other is an integer; a message field is a string', at(11, 9)),
        ("G001", '"bad": other is an array; a message field is a string', at(13, 9)),
        ("G001", '"bad": description is an integer; a message field is a string', at(14, 15)),
    ]
    assert {finding.key for finding in result.findings} >= {"count", "n", "bad"}
    assert all(finding.locale == "en" for finding in result.findings)


def test_translation_fields_that_are_no_strings_are_reported() -> None:
    text = '[a]\ntranslation = 1\n[b.translation]\nother = false\none = "One"\n'
    result = catalog(text)
    assert forms(result.families["b"]) == {"one": "One"}
    assert findings(text) == [
        ("G001", '"a": translation is an integer; a message field is a string', at(2, 15)),
        ("G001", '"b": translation.other is a boolean; a message field is a string', at(4, 9)),
    ]


def test_an_array_of_tables_is_reported_at_its_first_header() -> None:
    text = (
        "[[legacy]]\n"
        'id = "a"\n'
        'translation = "A"\n'
        "[legacy.sub]\n"
        'x = "ignored"\n'
        "[[legacy]]\n"
        'id = "b"\n'
        "[after]\n"
        'other = "After"\n'
    )
    result = catalog(text)
    assert result.messages["after"].location == at(8, 2)
    assert result.messages["after"].value_location == at(9, 10)
    assert findings(text) == [
        ("G001", '"legacy" is an array; a message is a string or a table', at(1, 3)),
    ]


def test_an_id_written_twice_is_a_duplicate_reported_once() -> None:
    text = '"a.b" = "flat"\n[a]\nb = "nested"\n[c]\nid = "a.b"\none = "x"\nother = "y"\n'
    result = catalog(text)
    assert result.messages["a.b"].value == "flat"
    assert result.families == {}
    assert findings(text) == [
        ("I004", '"a.b" is defined twice; the first definition is on line 1', at(3, 1)),
        ("I004", '"a.b" is defined twice; the first definition is on line 1', at(4, 2)),
    ]


# --- Positions ----------------------------------------------------------------------------------


def test_multiline_strings_start_after_their_delimiter_and_trimmed_newline() -> None:
    text = (
        'a = """\nfirst line\nsecond"""\n'
        'b = """same line"""\n'
        "c = '''\nliteral'''\n"
        'd = """ends with a quote""""\n'
        'e = """escaped \\""" still inside"""\n'
        'f = """\\\n  line ending backslash"""\n'
        "g = '''two quotes'''''\n"
        'h = "after"\n'
    )
    result = catalog(text)
    assert values(text) == {
        "a": "first line\nsecond",
        "b": "same line",
        "c": "literal",
        "d": 'ends with a quote"',
        "e": 'escaped """ still inside',
        "f": "line ending backslash",
        "g": "two quotes''",
        "h": "after",
    }
    positions = {key: message.value_location for key, message in result.messages.items()}
    assert positions == {
        "a": at(2, 1),
        "b": at(4, 8),
        "c": at(6, 1),
        "d": at(7, 8),
        "e": at(8, 8),
        "f": at(9, 8),
        "g": at(11, 8),
        "h": at(12, 6),
    }


def test_strings_that_look_like_toml_do_not_mislead_the_scanner() -> None:
    text = (
        'a = """\n[fake]\nb = "not a key"\n"""\n'
        "c = '# not a comment' # a comment\n"
        'd = "] [ { } = # \\" \'"\n'
        "[real] # header comment\n"
        'other = "Real"\n'
    )
    result = catalog(text)
    assert set(result.messages) == {"a", "c", "d", "real"}
    assert result.messages["real"].location == at(7, 2)
    assert result.messages["real"].value_location == at(8, 10)


def test_arrays_and_inline_tables_are_skipped_whole() -> None:
    text = (
        "meta = { list = [1, [2, 3], { x = 'y' }], when = 1979-05-27 07:32:00 }\n"
        "values = [\n"
        "  1, # a comment\n"
        '  "two",\n'
        "  { a = 1 },\n"
        "]\n"
        "empty = {}\n"
        'next = "Next"\n'
    )
    result = catalog(text)
    assert result.messages["next"].value_location == at(8, 9)
    assert [(rule, where) for rule, _, where in findings(text)] == [
        ("G001", at(1, 17)),
        ("G001", at(1, 50)),
        ("G001", at(2, 10)),
    ]


def test_columns_count_code_points_and_ignore_the_byte_order_mark() -> None:
    text = '"clé" = "valeur"\n[n]\none = "😀 {{.Count}}"\nother = "😀😀"\n'
    plain = catalog(text)
    bom = catalog(b"\xef\xbb\xbf" + text.encode())
    crlf = catalog(text.replace("\n", "\r\n"))
    for result in (plain, bom, crlf):
        assert result.messages["clé"].value_location == at(1, 10)
        assert result.families["n"].forms["other"].value_location == at(4, 10)


def test_the_scanner_stops_where_it_cannot_follow_and_keeps_what_it_found() -> None:
    for broken in (
        'a = "x"\n= 1\n',
        'a = "x"\n"open = 1\n',
        'a = "x"\n\'open = 1\n',
        'a = "x"\nb = """open\n',
        'a = "x"\nb = "open\n',
        'a = "x"\nb = 1 2\n',
        'a = "x"\nb = { c = 1 d = 2 }\n',
        'a = "x"\nb = [1 2]\n',
        'a = "x"\nb = \n',
        'a = "x"\n[b\n',
        'a = "x"\n"\\u00" = 1\n',
        'a = "x"\n"\\q" = 1\n',
    ):
        positions = go_i18n._scan(PATH, broken)
        assert positions.keys[("a",)] == 0, broken
        assert positions.values[("a",)] == 5, broken


def test_the_scanner_reads_inline_tables_of_toml_1_1() -> None:
    positions = go_i18n._scan(PATH, 'n = {\n  one = "a", # c\n  other = "b",\n}\nz = "z"\n')
    assert positions.key(("n", "other")) == at(3, 3)
    assert positions.value(("z",)) == at(5, 6)


def test_positions_fall_back_to_the_enclosing_table_then_the_file() -> None:
    positions = go_i18n._scan(PATH, '[a]\nb = "x"\n')
    assert positions.key(("a", "unknown")) == at(1, 2)
    assert positions.value(("a", "unknown")) == at(1, 2)
    assert positions.key(("unknown",)) == at()


def test_a_message_without_position_is_still_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(go_i18n, "_scan", lambda path, text: go_i18n._Positions(path, [0]))
    text = '"a.b" = "x"\n[a]\nb = "y"\n[n]\nother = "z"\nOther = "w"\n'
    result = catalog(text)
    assert result.messages["a.b"] == Message("a.b", "x", at(), at())
    assert [message for _, message, _ in findings(text)] == [
        '"n" has its other form twice; the first one is earlier in the file',
        '"a.b" is defined twice; the first definition is earlier in the file',
    ]


# --- Files that cannot be read -----------------------------------------------------------------


def test_invalid_toml_is_a_parse_error_at_its_position() -> None:
    assert parse_error('a = "x"\nb = = 1\n') == ("invalid TOML: invalid value", 2, 5)
    assert parse_error('a = "x"\na = "y"\n')[0] == "invalid TOML: cannot overwrite a value"
    assert parse_error('a = "x') == ("invalid TOML: unterminated string", 1, 7)


class _OldError(tomllib.TOMLDecodeError):
    """The error of Python 3.11 to 3.13: the position is only in the message."""

    def __init__(self, message: str) -> None:
        ValueError.__init__(self, message)


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        ("Invalid value (at line 2, column 5)", ("invalid TOML: invalid value", 2, 5)),
        ("Unterminated string (at end of document)", ("invalid TOML: unterminated string", 2, 7)),
        (
            "Something without a position",
            ("invalid TOML: something without a position", None, None),
        ),
    ],
)
def test_the_position_of_a_toml_error_before_python_3_14(
    monkeypatch: pytest.MonkeyPatch, raised: str, expected: tuple[str, int | None, int | None]
) -> None:
    def loads(text: str) -> dict[str, object]:
        raise _OldError(raised)

    monkeypatch.setattr(tomllib, "loads", loads)
    assert parse_error('a = 1\nb = "x') == expected


def test_invalid_utf8_is_a_parse_error_at_its_position() -> None:
    assert parse_error(b'a = "x"\nb = "\xff"\n') == ("invalid UTF-8 byte 0xff", 2, 6)


# --- Through the gate ---------------------------------------------------------------------------


def project(tmp_path: Path, files: dict[str, str]) -> Path:
    (tmp_path / "i18n-gates.toml").write_text(
        'version = 1\n[i18n]\nsource-locale = "en"\n'
        '[[i18n.surfaces]]\nname = "go"\nformat = "go-i18n-toml"\n'
        'files = "locales/active.{locale}.toml"\n',
        encoding="utf-8",
    )
    (tmp_path / "locales").mkdir()
    for name, text in files.items():
        (tmp_path / "locales" / name).write_text(text, encoding="utf-8")
    return tmp_path / "i18n-gates.toml"


def check(capsys: pytest.CaptureFixture[str], config: Path, *arguments: str) -> list[str]:
    cli.main(["check", "--config", str(config), *arguments])
    return [line for line in capsys.readouterr().out.splitlines() if line.startswith("locales/")]


def test_placeholders_are_go_template_actions_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = project(
        tmp_path,
        {
            "active.en.toml": (
                'hello = "Hello {{.Name}}"\n'
                '[emails]\none = "{{.Count}} email"\nother = "{{.Count}} emails"\n'
                '[custom]\nleftdelim = "<<"\nrightdelim = ">>"\nother = "Hi <<.Name>>"\n'
            ),
            "active.fr.toml": (
                '[hello]\nhash = "sha1-1"\nother = "Bonjour"\n'
                '[emails]\none = "{{.Count}} e-mail"\nmany = "{{.Count}} de e-mails"\n'
                'other = "{{.Count}} e-mails"\n'
                '[custom]\nleftdelim = "<<"\nrightdelim = ">>"\nother = "Salut"\n'
            ),
        },
    )
    assert check(capsys, config) == [
        'locales/active.fr.toml:3:10  error  I102  "hello" lost {{.Name}} of its source',
    ]


def test_fix_finds_the_values_the_reader_located(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    romanian = (
        '"a.b" = "Aşa"\n'
        "c = 'Ţară'\n"
        'd = """\nşi \\u015F"""\n'
        '[n]\none = "{{.Count}} ţară"\nfew = "{{.Count}} ţări"\nother = "{{.Count}} de ţări"\n'
    )
    config = project(
        tmp_path,
        {
            "active.en.toml": (
                '"a.b" = "So"\nc = "Country"\nd = "and"\n'
                '[n]\none = "{{.Count}} country"\nother = "{{.Count}} countries"\n'
            ),
            "active.ro.toml": romanian,
        },
    )
    assert [line.split("  ")[0] for line in check(capsys, config) if " I301 " in line] == [
        "locales/active.ro.toml:1:10",
        "locales/active.ro.toml:2:6",
        "locales/active.ro.toml:4:1",
        "locales/active.ro.toml:6:8",
        "locales/active.ro.toml:7:8",
        "locales/active.ro.toml:8:10",
    ]
    check(capsys, config, "--fix")
    fixed = (tmp_path / "locales" / "active.ro.toml").read_text(encoding="utf-8")
    assert fixed == (
        romanian.replace("ş", "ș").replace("Ţ", "Ț").replace("ţ", "ț").replace("015F", "0219")
    )


def test_findings_carry_the_locale_and_the_key() -> None:
    (finding,) = catalog("count = 3\n", locale="fr").findings
    assert finding == Finding(
        "G001",
        '"count" is an integer; a message is a string or a table',
        at(1, 9),
        locale="fr",
        key="count",
    )
