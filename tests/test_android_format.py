from __future__ import annotations

from pathlib import Path

import pytest

from i18n_gates import config, runner
from i18n_gates.formats import ParseError, SourceFile
from i18n_gates.formats.android import read
from i18n_gates.gates import Project
from i18n_gates.model import Catalog, Location

PATH = "res/values/strings.xml"
HEADER = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<resources xmlns:tools="http://schemas.android.com/tools"\n'
    '    xmlns:xliff="urn:oasis:names:tc:xliff:document:1.2">\n'
)


def resources(body: str) -> str:
    """A resource file whose body starts on line 4."""
    return f"{HEADER}{body}\n</resources>\n"


def catalog(text: str | bytes, locale: str = "en") -> Catalog:
    data = text.encode() if isinstance(text, str) else text
    (result,) = read(SourceFile(PATH, data, locale))
    return result


def values_of(result: Catalog) -> dict[str, str]:
    return {key: message.value for key, message in result.messages.items()}


def values(text: str | bytes) -> dict[str, str]:
    return values_of(catalog(text))


def at(line: int, column: int) -> Location:
    return Location(PATH, line, column)


def parse_error(text: str | bytes) -> tuple[str, int | None, int | None]:
    with pytest.raises(ParseError) as caught:
        catalog(text)
    return caught.value.message, caught.value.line, caught.value.column


def test_untranslatable_ignored_and_arrays_are_read() -> None:
    # An older checker read neither attribute nor arrays: every Android app got false
    # missing keys for its app name, its debug strings and every array item.
    result = catalog(
        resources(
            '<string name="app_name" translatable="false">Acme</string>\n'
            '<string name="title">Title</string>\n'
            '<string name="debug_menu" tools:ignore="MissingTranslation">Debug</string>\n'
            '<string-array name="planets">\n'
            "    <item>Mercury</item>\n"
            "    <item>Venus</item>\n"
            "</string-array>\n"
            '<string-array name="codes" translatable="false"><item>FR</item></string-array>\n'
            '<plurals name="units" translatable="FALSE"><item quantity="one">u</item></plurals>'
        )
    )
    assert values_of(result) == {
        "title": "Title",
        "debug_menu": "Debug",
        "planets[0]": "Mercury",
        "planets[1]": "Venus",
    }
    assert result.families == {}
    assert result.optional == {"debug_menu"}
    assert result.findings == []
    assert result.messages["planets[1]"].location == at(9, 5)
    assert result.messages["planets[1]"].value_location == at(9, 11)


@pytest.mark.parametrize(
    ("ignore", "optional"),
    [
        ("MissingTranslation", True),
        ("UnusedResources, MissingTranslation", True),
        ("all", True),
        ("missingtranslation", True),
        ("UnusedResources", False),
    ],
)
def test_tools_ignore_on_an_entry(ignore: str, optional: bool) -> None:
    result = catalog(resources(f'<string name="a" tools:ignore="{ignore}">A</string>'))
    assert result.optional == ({"a"} if optional else set())


def test_tools_ignore_on_resources_makes_every_entry_optional() -> None:
    text = (
        '<resources xmlns:tools="http://schemas.android.com/tools"'
        ' tools:ignore="MissingTranslation">'
        '<string name="a">A</string>'
        '<string-array name="list"><item>x</item><item>y</item></string-array>'
        '<plurals name="n"><item quantity="other">n</item></plurals>'
        "</resources>"
    )
    result = catalog(text)
    assert result.optional == {"a", "list[0]", "list[1]", "n"}


def test_ignore_in_another_namespace_is_not_lint() -> None:
    text = '<resources xmlns:x="urn:x"><string name="a" x:ignore="MissingTranslation">A</string>'
    assert catalog(text + "</resources>").optional == set()


def test_key_and_value_locations() -> None:
    # A value starts at its first character: past the whitespace aapt2 trims and an opening
    # quote. An empty one is where its text would start; an empty-element tag has no such
    # place, and a value of whitespace only is where that whitespace starts.
    result = catalog(
        resources(
            '  <string name="plain">Plain</string>\n'
            '  <string name="empty"></string>\n'
            '  <string name="self_closed"/>\n'
            '  <string name="wrapped">\n'
            "      Wrapped\n"
            "  </string>\n"
            '  <string name="styled"><b>Bold</b></string>\n'
            '  <string name="quoted">  " Quoted"</string>\n'
            '  <string name="quotes">""</string>\n'
            '  <string name="blank">   </string>\n'
            '  <string name="escaped">&amp;</string>'
        )
    )
    expected = {
        "plain": (at(4, 3), at(4, 24)),
        "empty": (at(5, 3), at(5, 24)),
        "self_closed": (at(6, 3), at(6, 3)),
        "wrapped": (at(7, 3), at(8, 7)),
        "styled": (at(10, 3), at(10, 28)),
        "quoted": (at(11, 3), at(11, 28)),
        "quotes": (at(12, 3), at(12, 26)),
        "blank": (at(13, 3), at(13, 24)),
        "escaped": (at(14, 3), at(14, 26)),
    }
    found = {
        key: (message.location, message.value_location) for key, message in result.messages.items()
    }
    assert found == expected
    assert result.messages["empty"].value == ""
    assert result.messages["wrapped"].value == "Wrapped"


def test_plurals() -> None:
    result = catalog(
        resources(
            '<plurals name="songs">\n'
            '    <item quantity="other">%d songs</item>\n'
            '    <item quantity="one">One song</item>\n'
            "    <!-- a comment is not an item -->\n"
            '    <eat-comment><item quantity="few">ignored</item></eat-comment>\n'
            "</plurals>"
        )
    )
    assert result.messages == {}
    family = result.families["songs"]
    assert list(family.forms) == ["one", "other"]
    assert family.location == at(4, 1)
    one = family.forms["one"]
    assert (one.key, one.value, one.formatted) == ("songs.one", "One song", True)
    assert one.location == at(6, 5)
    assert one.value_location == at(6, 26)
    assert result.findings == []


def test_plural_quantity_errors() -> None:
    result = catalog(
        resources(
            '<plurals name="days">\n'
            '    <item quantity="one">day</item>\n'
            '    <item quantity="single">day</item>\n'
            "    <item>days</item>\n"
            '    <item quantity="one">a day</item>\n'
            '    <item quantity="other">days</item>\n'
            "</plurals>"
        )
    )
    family = result.families["days"]
    assert {category: form.value for category, form in family.forms.items()} == {
        "one": "day",
        "other": "days",
    }
    found = [(f.rule, f.message, f.location, f.key) for f in result.findings]
    assert found == [
        (
            "G001",
            '"days" has an <item> with quantity "single"; '
            "a quantity is zero, one, two, few, many, other",
            at(6, 5),
            "days",
        ),
        (
            "G001",
            '"days" has an <item> with no quantity; a quantity is zero, one, two, few, many, other',
            at(7, 5),
            "days",
        ),
        (
            "I004",
            '"days.one" is defined twice; the first definition is on line 5',
            at(8, 5),
            "days",
        ),
    ]


def test_plurals_without_a_valid_form_is_no_family() -> None:
    result = catalog(
        resources(
            '<plurals name="empty"></plurals>\n'
            '<plurals name="alias"><item quantity="other">@string/other</item></plurals>'
        )
    )
    assert result.families == {}
    assert result.findings == []


def test_formatted_false_applies_to_every_form_and_item() -> None:
    result = catalog(
        resources(
            '<string name="rate" formatted="false">100% sure</string>\n'
            '<string name="plain">%d%%</string>\n'
            '<string-array name="list" formatted="false"><item>a%</item><item>b%</item>'
            "</string-array>\n"
            '<plurals name="n" formatted="false"><item quantity="one">1%</item>'
            '<item quantity="other">n%</item></plurals>'
        )
    )
    assert {key: m.formatted for key, m in result.messages.items()} == {
        "rate": False,
        "plain": True,
        "list[0]": False,
        "list[1]": False,
    }
    assert [form.formatted for form in result.families["n"].forms.values()] == [False, False]


def test_product_variants_are_not_duplicates() -> None:
    result = catalog(
        resources(
            '<string name="device" product="tablet">Tablet</string>\n'
            '<string name="device" product="default">Phone</string>\n'
            '<string name="tv" product="tv">TV</string>\n'
            '<string name="tv" product="car">Car</string>\n'
            '<string-array name="list" product="tablet"><item>T</item></string-array>\n'
            '<string-array name="list"><item>D</item></string-array>'
        )
    )
    assert values_of(result) == {"device": "Phone", "tv": "TV", "list[0]": "D"}
    assert result.messages["device"].location == at(5, 1)
    assert result.findings == []


def test_same_product_twice_is_a_duplicate() -> None:
    result = catalog(
        resources(
            '<string name="a">first</string>\n'
            '<string name="a" product="default">second</string>\n'
            '<string name="b" product="tv">first</string>\n'
            '<string name="b" product="tv">second</string>\n'
            '<string-array name="c"><item>first</item></string-array>\n'
            '<string-array name="c"><item>second</item></string-array>'
        )
    )
    assert values_of(result) == {"a": "first", "b": "first", "c[0]": "first"}
    found = [(f.rule, f.message, f.location, f.key, f.locale) for f in result.findings]
    assert found == [
        ("I004", '"a" is defined twice; the first definition is on line 4', at(5, 1), "a", "en"),
        ("I004", '"b" is defined twice; the first definition is on line 6', at(7, 1), "b", "en"),
        ("I004", '"c" is defined twice; the first definition is on line 8', at(9, 1), "c", "en"),
    ]


def test_a_string_and_plurals_of_one_name_are_two_resources() -> None:
    result = catalog(
        resources(
            '<string name="items">Items</string>\n'
            '<plurals name="items"><item quantity="other">%d items</item></plurals>'
        )
    )
    assert values_of(result) == {"items": "Items"}
    assert list(result.families) == ["items"]
    assert result.findings == []


def test_an_entry_needs_a_name() -> None:
    result = catalog(
        resources(
            "<string>No name</string>\n"
            '<plurals name=""><item quantity="one">x</item></plurals>\n'
            '<string name="ok">OK</string>'
        )
    )
    assert values_of(result) == {"ok": "OK"}
    found = [(f.rule, f.message, f.location) for f in result.findings]
    assert found == [
        ("G001", "a <string> has no name", at(4, 1)),
        ("G001", "a <plurals> has no name", at(5, 1)),
    ]


@pytest.mark.parametrize(
    "reference",
    [
        "@string/app_name",
        "@android:string/ok",
        "@*android:string/private",
        "?attr/colorPrimary",
        "?android:attr/textColorPrimary",
        "?colorAccent",
        "@null",
        "@empty",
        "\n    @string/app_name\n",
    ],
)
def test_a_reference_is_an_alias_not_a_message(reference: str) -> None:
    result = catalog(
        resources(
            f'<string name="alias">{reference}</string>\n'
            f'<string-array name="list"><item>{reference}</item><item>Own</item></string-array>'
        )
    )
    assert values_of(result) == {"list[1]": "Own"}


@pytest.mark.parametrize(
    ("text", "value"),
    [
        (r"\@string/app_name", "@string/app_name"),
        ("@username", "@username"),
        ("Write to me@example.com", "Write to me@example.com"),
        ("?", "?"),
        ("See @string/x", "See @string/x"),
    ],
)
def test_text_that_only_looks_like_a_reference(text: str, value: str) -> None:
    assert values(resources(f'<string name="a">{text}</string>')) == {"a": value}


# What aapt2 compiles from the text of a value.
DECODING = [
    ("Hello  world", "Hello world"),
    ("  padded  ", "padded"),
    ("one\n      two", "one two"),
    ("tab\t\there", "tab here"),
    ('" kept  spaces "', " kept  spaces "),
    ('a "b  c" d', "a b  c d"),
    ('a "  " b', "a    b"),
    ('""', ""),
    ('"unclosed  quote', "unclosed  quote"),
    (r"It\'s", "It's"),
    ("It's", "It's"),
    (r"Say \"hi\"", 'Say "hi"'),
    (r"back\\slash", "back\\slash"),
    (r"\@home", "@home"),
    (r"\?mark", "?mark"),
    (r"\#hash", "#hash"),
    (r"one\ntwo", "one\ntwo"),
    ("one\\n\n    two", "one\n two"),
    (r"tab\there", "tab\there"),
    (r"\u00e9t\u00E9", "\u00e9t\u00e9"),
    (r"\uD83D\uDE00", "\U0001f600"),
    (r"lone \uD83D!", "lone \ufffd!"),
    (r"\u12", "u12"),
    (r"\q", "q"),
    ("trailing \\", "trailing"),
    ("escaped space\\ ", "escaped space "),
    ("%1$s  %2$d", "%1$s %2$d"),
    ("\u00a0no-break\u00a0", "\u00a0no-break\u00a0"),
]


@pytest.mark.parametrize(("text", "value"), DECODING)
def test_value_decoding(text: str, value: str) -> None:
    assert values(resources(f'<string name="a">{text}</string>')) == {"a": value}


def test_entities_and_character_references() -> None:
    assert values(
        resources(
            '<string name="a">Tom &amp; Jerry &lt;3 &gt; &apos;s &#233;&#x1F600;</string>\n'
            # &quot; is a quote once parsed, so aapt2 reads it as one.
            '<string name="b">&quot;a  b&quot;</string>\n'
            # &#10; is a newline once parsed, so it collapses like one.
            '<string name="c">a&#10;b</string>'
        )
    ) == {"a": "Tom & Jerry <3 > 's é\U0001f600", "b": "a  b", "c": "a b"}


def test_cdata() -> None:
    result = catalog(
        resources(
            '<string name="html"><![CDATA[<b>bold</b> & co]]></string>\n'
            '<string name="mixed">Hi <![CDATA[<i>]]>there</string>'
        )
    )
    assert values_of(result) == {"html": "<b>bold</b> & co", "mixed": "Hi <i>there"}
    assert result.messages["html"].value_location == at(4, 30)


def test_nested_markup_is_text() -> None:
    result = catalog(
        resources(
            '<string name="a">Hello <b>big <i>bold</i></b> <u>under</u> '
            '<font color="#f00">red</font> <a href="https://example.com">link</a> '
            '<annotation font="title">note</annotation> '
            '<xliff:g id="name" example="Bob">%1$s</xliff:g>!</string>\n'
            '<string-array name="list"><item><b>B</b> and <i>I</i></item></string-array>'
        )
    )
    assert values_of(result) == {
        "a": "Hello big bold under red link note %1$s!",
        "list[0]": "B and I",
    }


def test_other_resource_types_are_ignored() -> None:
    result = catalog(
        resources(
            '<color name="red">#f00</color>\n'
            '<dimen name="gap">8dp</dimen>\n'
            '<bool name="flag">true</bool>\n'
            '<integer-array name="sizes"><item>1</item></integer-array>\n'
            '<array name="icons"><item>@drawable/a</item></array>\n'
            '<item type="string" name="typed">Typed</item>\n'
            '<declare-styleable name="View"><attr name="label" format="string"/>'
            "</declare-styleable>\n"
            "<eat-comment/>\n"
            '<string name="kept">Kept</string>'
        )
    )
    assert values_of(result) == {"kept": "Kept"}
    assert result.findings == []


def test_text_between_items_is_not_a_value() -> None:
    result = catalog(
        resources('<string-array name="list">stray<item>a</item>stray<item>b</item></string-array>')
    )
    assert values_of(result) == {"list[0]": "a", "list[1]": "b"}


def test_empty_resources() -> None:
    result = catalog("<resources/>")
    assert result.is_empty()
    assert result.findings == []


def test_crlf() -> None:
    text = resources(
        '<string name="a">one\n    two</string>\n<string name="b">"keep\n  this"</string>'
    ).replace("\n", "\r\n")
    result = catalog(text)
    assert values_of(result) == {"a": "one two", "b": "keep\n  this"}
    assert result.messages["b"].location == at(6, 1)


def test_byte_order_mark_is_not_a_column() -> None:
    body = '<resources><string name="a">A</string></resources>'
    plain = catalog(body).messages["a"]
    with_bom = catalog(b"\xef\xbb\xbf" + body.encode()).messages["a"]
    assert with_bom == plain
    assert plain.location == at(1, 12)
    assert parse_error(b"\xef\xbb\xbf<resources>")[1:] == (1, 12)


@pytest.mark.parametrize(
    ("declared", "codec", "column"),
    [
        pytest.param("UTF-16", "utf-16", 51, id="byte order mark"),
        pytest.param("UTF-16LE", "utf-16-le", 53, id="little endian"),
        pytest.param("UTF-16BE", "utf-16-be", 53, id="big endian"),
    ],
)
def test_utf16_declared_file(declared: str, codec: str, column: int) -> None:
    text = (
        f'<?xml version="1.0" encoding="{declared}"?><resources>'
        '<string name="a">\u00c9t\u00e9 \U0001f600</string></resources>'
    )
    message = catalog(text.encode(codec)).messages["a"]
    assert message.value == "\u00c9t\u00e9 \U0001f600"
    assert message.location == at(1, column)


@pytest.mark.parametrize(
    ("declared", "reason"),
    [("x-unknown", "unknown encoding: x-unknown"), ("Shift_JIS", "multi-byte encodings")],
)
def test_unsupported_declared_encoding(declared: str, reason: str) -> None:
    message, line, column = parse_error(f'<?xml version="1.0" encoding="{declared}"?><resources/>')
    assert message.startswith(f"the declared encoding is not supported ({reason}")
    assert message.endswith("; save the file as UTF-8")
    assert (line, column) == (1, None)


def test_declared_single_byte_encoding() -> None:
    text = '<?xml version="1.0" encoding="ISO-8859-1"?>\n<resources><string name="a">Caf\xe9'
    assert values(text.encode("latin-1") + b"</string></resources>") == {"a": "Café"}


def test_columns_count_code_points() -> None:
    result = catalog(
        '<resources><string name="é">éé\U0001f600</string><string name="b">x</string></resources>'
    )
    assert result.messages["b"].location == at(1, 41)
    assert result.messages["b"].value_location == at(1, 58)
    assert parse_error("<resources>é\U0001f600é</resource>") == (
        "invalid XML: mismatched tag",
        1,
        17,
    )


BILLION_LAUGHS = """<?xml version="1.0"?>
<!DOCTYPE resources [
  <!ENTITY lol "lol">
  <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
  <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
  <!ENTITY lol4 "&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;">
]>
<resources><string name="a">&lol4;</string></resources>
"""


@pytest.mark.parametrize(
    ("text", "line", "column"),
    [
        pytest.param(BILLION_LAUGHS, 2, 1, id="billion laughs"),
        pytest.param(
            '<!DOCTYPE resources SYSTEM "file:///etc/passwd"><resources/>', 1, 1, id="external"
        ),
        pytest.param(
            '<?xml version="1.0"?>\r\n<!-- note\r\n --> <!DOCTYPE resources><resources/>',
            3,
            6,
            id="after a comment",
        ),
        pytest.param("\ufeff<!DOCTYPE resources><resources/>", 1, 1, id="after a byte order mark"),
    ],
)
def test_doctype_is_refused(text: str, line: int, column: int) -> None:
    assert parse_error(text) == ("a DOCTYPE is not allowed in Android resources", line, column)


@pytest.mark.parametrize(
    ("text", "message", "line", "column"),
    [
        ("", "invalid XML: no element found", 1, 1),
        ("<resources>\n  <string name='a'>A</strin>\n", "invalid XML: mismatched tag", 2, 23),
        ("<resources>&nbsp;</resources>", "invalid XML: undefined entity", 1, 12),
        ("<resources><x:string/></resources>", "invalid XML: unbound prefix", 1, 12),
        ("<resources/><resources/>", "invalid XML: junk after document element", 1, 13),
        (b"<resources>\xff</resources>", "invalid XML: not well-formed (invalid token)", 1, 12),
        ("\n<manifest/>", "the root element is <manifest>, not <resources>", 2, 1),
        (
            '<x:resources xmlns:x="urn:x"/>',
            "the root element is <{urn:x}resources>, not <resources>",
            1,
            1,
        ),
    ],
)
def test_unreadable_files_raise_a_located_error(
    text: str | bytes, message: str, line: int, column: int
) -> None:
    assert parse_error(text) == (message, line, column)


def test_an_android_file_needs_a_locale() -> None:
    with pytest.raises(AssertionError):
        read(SourceFile(PATH, b"<resources/>", None))


def test_optional_source_string_is_not_missing(tmp_path: Path) -> None:
    files = {
        "res/values/strings.xml": resources(
            '<string name="title">Title</string>\n'
            '<string name="debug" tools:ignore="MissingTranslation">Debug</string>\n'
            '<string name="version" translatable="false">1.0</string>\n'
            '<string-array name="days"><item>Mon</item><item>Tue</item></string-array>'
        ),
        "res/values-fr/strings.xml": resources(
            '<string name="title">Titre</string>\n'
            '<string-array name="days"><item>Lun</item></string-array>'
        ),
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf-8")
    settings = config.parse(
        'version = 1\n[i18n]\nsource-locale = "en"\n'
        '[[i18n.surfaces]]\nname = "app"\nformat = "android-strings"\n'
        'files = "res/values{android}/strings.xml"\n'
    )
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    assert [f"{f.location} {f.rule} {f.message}" for f in findings] == [
        'res/values/strings.xml:7:43 I001 "days[1]" is missing from fr (res/values-fr/strings.xml)'
    ]


def test_aliases_count_as_present_and_plurals_split_across_files(tmp_path: Path) -> None:
    files = {
        "res/values/strings.xml": (
            '<resources><string name="app">Acme</string><string name="short">@string/app</string>'
            '<plurals name="n"><item quantity="one">1</item><item quantity="other">%d</item>'
            "</plurals></resources>"
        ),
        "res/values/more.xml": (
            '<resources><plurals name="n"><item quantity="one">One</item>'
            '<item quantity="other">Many</item></plurals></resources>'
        ),
        "res/values-fr/strings.xml": (
            '<resources><string name="app">@string/brand</string><string name="short">Ac</string>'
            '<plurals name="n"><item quantity="one">@string/one</item></plurals></resources>'
        ),
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    settings = config.parse(
        'version = 1\n[i18n]\nsource-locale = "en"\n[[i18n.surfaces]]\nname = "app"\n'
        'format = "android-strings"\nfiles = "res/values{android}/*.xml"\n'
    )
    findings = runner.run(settings, Project(tmp_path, "i18n-gates.toml"), ["i18n"])
    assert [f"{f.location} {f.rule} {f.message}" for f in findings] == [
        'res/values/strings.xml:1:85 I004 "n" is also defined in res/values/more.xml on line 1'
    ]
