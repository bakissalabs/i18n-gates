from __future__ import annotations

import plistlib
from pathlib import Path

import pytest

from i18n_gates.formats import FORMATS, ParseError, SourceFile
from i18n_gates.formats.stringsdict import read
from i18n_gates.model import Catalog, Finding, Location

FIXTURES = Path(__file__).parent / "fixtures" / "stringsdict"
PATH = "en.lproj/Localizable.stringsdict"
HEADER = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"'
    ' "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
    '<plist version="1.0">\n'
    "<dict>\n"
)

Forms = dict[str, tuple[str, Location, Location]]


def stringsdict(body: str) -> str:
    """A .stringsdict file whose root dictionary starts its entries on line 5."""
    return f"{HEADER}{body}\n</dict>\n</plist>\n"


def catalog(data: str | bytes, locale: str = "en", path: str = PATH) -> Catalog:
    raw = data.encode() if isinstance(data, str) else data
    (result,) = read(SourceFile(path, raw, locale))
    return result


def fixture(name: str, locale: str = "en") -> Catalog:
    path = f"{name}/{locale}.lproj/Localizable.stringsdict"
    return catalog((FIXTURES / path).read_bytes(), locale, path)


def messages_of(result: Catalog) -> dict[str, tuple[str, Location, Location]]:
    return {
        key: (message.value, message.location, message.value_location)
        for key, message in result.messages.items()
    }


def families_of(result: Catalog) -> dict[str, tuple[Location, Forms]]:
    return {
        key: (
            family.location,
            {
                category: (form.value, form.location, form.value_location)
                for category, form in family.forms.items()
            },
        )
        for key, family in result.families.items()
    }


def findings_of(result: Catalog) -> list[tuple[str, str, Location, str | None]]:
    found = sorted(result.findings, key=Finding.sort_key)
    return [(f.rule, f.message, f.location, f.key) for f in found]


def at(line: int, column: int, path: str = PATH) -> Location:
    return Location(path, line, column)


def plural(name: str, forms: str, indent: str = "\t\t") -> str:
    """A plural variable written as Xcode writes it."""
    return (
        f"{indent}<key>{name}</key>\n"
        f"{indent}<dict>\n"
        f"{indent}\t<key>NSStringFormatSpecTypeKey</key>\n"
        f"{indent}\t<string>NSStringPluralRuleType</string>\n"
        f"{indent}\t<key>NSStringFormatValueTypeKey</key>\n"
        f"{indent}\t<string>d</string>\n"
        f"{forms}"
        f"{indent}</dict>\n"
    )


def test_compiled_by_xcode() -> None:
    path = "compiled/en.lproj/Localizable.stringsdict"
    result = fixture("compiled")

    def here(line: int, column: int) -> Location:
        return at(line, column, path)

    assert families_of(result) == {
        "%lld items": (
            here(9, 3),
            {
                "one": ("%lld item", here(15, 4), here(16, 12)),
                "other": ("%lld items", here(17, 4), here(18, 12)),
            },
        ),
        "%lld items in %lld folders[folders]": (
            here(25, 3),
            {
                "one": ("%2$lld folder", here(31, 4), here(32, 12)),
                "other": ("%2$lld folders", here(33, 4), here(34, 12)),
            },
        ),
        "%lld items in %lld folders[items]": (
            here(36, 3),
            {
                "one": ("%1$lld item", here(42, 4), here(43, 12)),
                "other": ("%1$lld items", here(44, 4), here(45, 12)),
            },
        ),
    }
    assert messages_of(result) == {
        "%lld items in %lld folders": (
            "%1$#@items@ in %2$#@folders@",
            here(21, 2),
            here(24, 11),
        ),
        "Device label[device=iphone]": ("Tap to continue", here(52, 4), here(53, 12)),
        "Device label[device=mac]": ("Click to continue", here(54, 4), here(55, 12)),
    }
    assert result.families["%lld items"].forms["one"].key == "%lld items.one"
    assert result.optional == {"Device label[device=iphone]", "Device label[device=mac]"}
    assert result.findings == []
    assert (result.path, result.locale) == (path, "en")


def test_compiled_by_xcode_keeps_cldr_order() -> None:
    path = "compiled/fr.lproj/Localizable.stringsdict"
    result = fixture("compiled", "fr")
    family = result.families["%lld items"]
    assert {category: form.value for category, form in family.forms.items()} == {
        "one": "%lld article",
        "many": "%lld d\u2019articles",
        "other": "%lld articles",
    }
    assert list(family.forms) == ["one", "many", "other"]
    assert family.forms["one"].value_location == at(18, 12, path)
    assert result.messages["%lld items in %lld folders"].value == "%1$#@items@ dans %2$#@folders@"
    assert set(result.messages) == {"%lld items in %lld folders", "Device label[device=iphone]"}
    assert result.findings == []


def test_binary_compiled_by_xcode_reads_alike_without_positions() -> None:
    path = "binary/en.lproj/Localizable.stringsdict"
    binary = fixture("binary")
    text = fixture("compiled")
    whole = Location(path)

    def values(result: Catalog) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
        return (
            {key: message.value for key, message in result.messages.items()},
            {
                key: {category: form.value for category, form in family.forms.items()}
                for key, family in result.families.items()
            },
        )

    assert values(binary) == values(text)
    assert binary.optional == text.optional
    assert binary.findings == []
    locations = {message.location for message in binary.messages.values()}
    locations |= {message.value_location for message in binary.messages.values()}
    for family in binary.families.values():
        locations.add(family.location)
        locations |= {form.location for form in family.forms.values()}
        locations |= {form.value_location for form in family.forms.values()}
    assert locations == {whole}


def test_hand_written_legacy_file() -> None:
    path = "legacy/en.lproj/Localizable.stringsdict"
    result = fixture("legacy")

    def here(line: int, column: int) -> Location:
        return at(line, column, path)

    assert families_of(result) == {
        "items_count": (
            here(9, 3),
            {
                "zero": ("No items", here(15, 4), here(16, 12)),
                "one": ("%d item", here(17, 4), here(18, 12)),
                "other": ("%d items", here(19, 4), here(20, 12)),
            },
        ),
        "inbox_summary[messages]": (
            here(27, 3),
            {
                "one": ("%d new message", here(33, 4), here(34, 12)),
                "other": ("%d new messages", here(35, 4), here(36, 12)),
            },
        ),
    }
    assert messages_of(result) == {
        "inbox_summary": ("You have %#@messages@.", here(23, 2), here(26, 11)),
    }
    assert result.optional == set()
    assert result.findings == []


def test_the_registry_names_this_reader() -> None:
    assert FORMATS["stringsdict"].load_reader() is read


def test_device_and_width_variants() -> None:
    result = catalog(
        stringsdict(
            "\t<key>label</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringDeviceSpecificRuleType</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>ipad</key>\n"
            "\t\t\t<string>Tap</string>\n"
            "\t\t\t<key>other</key>\n"
            "\t\t\t<string>Continue</string>\n"
            "\t\t</dict>\n"
            "\t\t<key>NSStringVariableWidthRuleType</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>20</key>\n"
            "\t\t\t<string>Short</string>\n"
            "\t\t</dict>\n"
            "\t</dict>"
        )
    )
    assert messages_of(result) == {
        "label[device=ipad]": ("Tap", at(9, 4), at(10, 12)),
        "label": ("Continue", at(11, 4), at(12, 12)),
        "label[width=20]": ("Short", at(16, 4), at(17, 12)),
    }
    assert result.optional == {"label[device=ipad]", "label[width=20]"}
    assert result.findings == []


def test_a_device_variant_that_varies_by_plural() -> None:
    # As xcstringstool compiles a device variation whose iPhone value has plural variations.
    result = catalog(
        stringsdict(
            "\t<key>taps</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringDeviceSpecificRuleType</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>iphone</key>\n"
            "\t\t\t<dict>\n"
            "\t\t\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t\t\t<string>%#@value@</string>\n"
            + plural(
                "value",
                "\t\t\t\t\t<key>one</key>\n\t\t\t\t\t<string>%lld tap</string>\n",
                "\t\t\t\t",
            )
            + "\t\t\t</dict>\n"
            "\t\t\t<key>other</key>\n"
            "\t\t\t<dict>\n"
            "\t\t\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t\t\t<string>%#@n@ or %#@m@</string>\n"
            + plural("n", "\t\t\t\t\t<key>other</key>\n\t\t\t\t\t<string>n</string>\n", "\t\t\t\t")
            + plural("m", "\t\t\t\t\t<key>other</key>\n\t\t\t\t\t<string>m</string>\n", "\t\t\t\t")
            + "\t\t\t</dict>\n"
            "\t\t</dict>\n"
            "\t</dict>"
        )
    )
    assert families_of(result) == {
        "taps[device=iphone]": (at(13, 5), {"one": ("%lld tap", at(19, 6), at(20, 14))}),
        "taps[n]": (at(27, 5), {"other": ("n", at(33, 6), at(34, 14))}),
        "taps[m]": (at(36, 5), {"other": ("m", at(42, 6), at(43, 14))}),
    }
    assert messages_of(result) == {"taps": ("%#@n@ or %#@m@", at(23, 4), at(26, 13))}
    assert result.optional == {"taps[device=iphone]"}
    assert result.findings == []


def test_variant_entries_are_optional_with_their_substitutions() -> None:
    result = catalog(
        stringsdict(
            "\t<key>k</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringVariableWidthRuleType</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>50</key>\n"
            "\t\t\t<dict>\n"
            "\t\t\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t\t\t<string>%#@n@ files</string>\n"
            + plural("n", "\t\t\t\t\t<key>other</key>\n\t\t\t\t\t<string>%d</string>\n", "\t\t\t\t")
            + "\t\t\t</dict>\n"
            "\t\t</dict>\n"
            "\t</dict>"
        )
    )
    assert set(result.messages) == {"k[width=50]"}
    assert set(result.families) == {"k[width=50][n]"}
    assert result.optional == {"k[width=50]", "k[width=50][n]"}


def test_a_format_without_substitution_is_a_message() -> None:
    result = catalog(
        stringsdict(
            "\t<key>k</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<string>Fish &amp; chips</string>\n"
            "\t\t<key>NSStringLocalizedFormatKey2</key>\n"
            "\t\t<string>ignored</string>\n"
            "\t\t<key>unused</key>\n"
            "\t\t<string>a variable never substituted is ignored</string>\n"
            "\t</dict>\n"
            "\t<key>empty</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<string/>\n"
            "\t</dict>"
        )
    )
    assert messages_of(result) == {
        "k": ("Fish & chips", at(5, 2), at(8, 11)),
        "empty": ("", at(14, 2), at(17, 3)),
    }
    assert result.families == {}
    assert result.findings == []


def test_variable_and_category_defects() -> None:
    result = catalog(
        stringsdict(
            "\t<key>k</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<string>%#@a@ %#@b@ %#@c@ %#@d@ %#@e@ %#@f@ %#@g@</string>\n"
            "\t\t<key>a</key>\n"
            "\t\t<string>not a dict</string>\n"
            "\t\t<key>b</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>one</key>\n"
            "\t\t\t<string>no spec type</string>\n"
            "\t\t</dict>\n"
            "\t\t<key>c</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>NSStringFormatSpecTypeKey</key>\n"
            "\t\t\t<string>NSStringGenderRuleType</string>\n"
            "\t\t</dict>\n"
            "\t\t<key>d</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>NSStringFormatSpecTypeKey</key>\n"
            "\t\t\t<integer>1</integer>\n"
            "\t\t</dict>\n"
            + plural(
                "e",
                "\t\t\t<key>single</key>\n"
                "\t\t\t<string>x</string>\n"
                "\t\t\t<key>few</key>\n"
                "\t\t\t<array/>\n"
                "\t\t\t<key>NSStringFutureKey</key>\n"
                "\t\t\t<string>ignored</string>\n"
                "\t\t\t<key>other</key>\n"
                "\t\t\t<string>%d e</string>\n",
            )
            + plural("f", "")
            + "\t</dict>"
        )
    )
    assert set(result.messages) == {"k"}
    assert families_of(result) == {
        "k[e]": (at(26, 3), {"other": ("%d e", at(38, 4), at(39, 12))}),
    }
    assert findings_of(result) == [
        ("G001", '"k" substitutes %#@g@, but defines no variable "g"', at(8, 11), "k"),
        ("G001", '"k[a]" is not a <dict>', at(9, 3), "k[a]"),
        (
            "G001",
            '"k[b]" has the NSStringFormatSpecTypeKey missing; '
            "a variable is NSStringPluralRuleType",
            at(11, 3),
            "k[b]",
        ),
        (
            "G001",
            '"k[c]" has the NSStringFormatSpecTypeKey "NSStringGenderRuleType"; '
            "a variable is NSStringPluralRuleType",
            at(16, 3),
            "k[c]",
        ),
        (
            "G001",
            '"k[d]" has the NSStringFormatSpecTypeKey missing; '
            "a variable is NSStringPluralRuleType",
            at(21, 3),
            "k[d]",
        ),
        (
            "G001",
            '"k[e]" has the plural category "single"; '
            "a category is zero, one, two, few, many, other",
            at(32, 4),
            "k[e]",
        ),
        ("G001", '"k[e].few" is not a <string>', at(34, 4), "k[e]"),
    ]


def test_a_lone_substitution_without_its_variable() -> None:
    result = catalog(
        stringsdict(
            "\t<key>k</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<string>%1$#@count@</string>\n"
            "\t</dict>"
        )
    )
    assert result.is_empty()
    assert findings_of(result) == [
        ("G001", '"k" substitutes %#@count@, but defines no variable "count"', at(8, 11), "k")
    ]
    assert result.findings[0].locale == "en"


def test_entry_defects() -> None:
    result = catalog(
        stringsdict(
            "\t<key>string</key>\n"
            "\t<string>an entry is a dict</string>\n"
            "\t<key>nothing</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringFormatValueTypeKey</key>\n"
            "\t\t<string>d</string>\n"
            "\t</dict>\n"
            "\t<key>format</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<true/>\n"
            "\t</dict>\n"
            "\t<key>rule</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringDeviceSpecificRuleType</key>\n"
            "\t\t<string>iphone</string>\n"
            "\t</dict>\n"
            "\t<key>variant</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringVariableWidthRuleType</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>20</key>\n"
            "\t\t\t<integer>20</integer>\n"
            "\t\t\t<key>30</key>\n"
            "\t\t\t<string>Thirty</string>\n"
            "\t\t</dict>\n"
            "\t</dict>"
        )
    )
    assert messages_of(result) == {"variant[width=30]": ("Thirty", at(28, 4), at(29, 12))}
    assert findings_of(result) == [
        ("G001", '"string" is not a <dict>', at(5, 2), "string"),
        (
            "G001",
            '"nothing" has no NSStringLocalizedFormatKey, NSStringDeviceSpecificRuleType'
            " or NSStringVariableWidthRuleType",
            at(7, 2),
            "nothing",
        ),
        (
            "G001",
            'the NSStringLocalizedFormatKey of "format" is not a <string>',
            at(14, 3),
            "format",
        ),
        (
            "G001",
            'the NSStringDeviceSpecificRuleType of "rule" is not a <dict>',
            at(19, 3),
            "rule",
        ),
        (
            "G001",
            '"variant[width=20]" is neither a <string> nor a <dict>',
            at(26, 4),
            "variant[width=20]",
        ),
    ]


def test_duplicates_keep_the_first_definition() -> None:
    result = catalog(
        stringsdict(
            "\t<key>k</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<string>%#@n@</string>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<string>second</string>\n"
            + plural(
                "n",
                "\t\t\t<key>one</key>\n"
                "\t\t\t<string>first</string>\n"
                "\t\t\t<key>one</key>\n"
                "\t\t\t<string>second</string>\n",
            )
            + "\t</dict>\n"
            "\t<key>k</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<string>second entry</string>\n"
            "\t</dict>\n"
            "\t<key>d</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<string>Default</string>\n"
            "\t\t<key>NSStringDeviceSpecificRuleType</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>mac</key>\n"
            "\t\t\t<string>first</string>\n"
            "\t\t\t<key>mac</key>\n"
            "\t\t\t<string>second</string>\n"
            "\t\t\t<key>other</key>\n"
            "\t\t\t<string>Other</string>\n"
            "\t\t</dict>\n"
            "\t</dict>"
        )
    )
    assert families_of(result) == {
        "k": (at(11, 3), {"one": ("first", at(17, 4), at(18, 12))}),
    }
    assert messages_of(result) == {
        "d": ("Default", at(28, 2), at(31, 11)),
        "d[device=mac]": ("first", at(34, 4), at(35, 12)),
    }
    assert findings_of(result) == [
        (
            "I004",
            '"k.NSStringLocalizedFormatKey" is defined twice; the first definition is on line 7',
            at(9, 3),
            "k",
        ),
        ("I004", '"k.one" is defined twice; the first definition is on line 17', at(19, 4), "k"),
        ("I004", '"k" is defined twice; the first definition is on line 5', at(23, 2), "k"),
        (
            "I004",
            '"d[device=mac]" is defined twice; the first definition is on line 34',
            at(36, 4),
            "d[device=mac]",
        ),
        ("I004", '"d" is defined twice; the first definition is on line 28', at(38, 4), "d"),
    ]


def test_the_root_must_be_a_dictionary() -> None:
    text = HEADER.replace("<dict>\n", "<array/>\n") + "</plist>\n"
    with pytest.raises(ParseError) as caught:
        catalog(text)
    error = caught.value
    assert (error.message, error.line, error.column) == (
        "the root of a .stringsdict file is not a <dict>",
        4,
        1,
    )
    with pytest.raises(ParseError) as caught:
        catalog(plistlib.dumps(["x"], fmt=plistlib.FMT_BINARY))
    assert (caught.value.line, caught.value.column) == (None, None)


@pytest.mark.parametrize(
    ("data", "message", "line", "column"),
    [
        (stringsdict("\t<key>a</key>"), 'the key "a" has no value', 5, 2),
        (stringsdict("\t<key>a</string>"), "invalid XML: mismatched tag", 5, 10),
        (b"bplist00\x00", "invalid binary property list: Invalid file", None, None),
    ],
)
def test_an_unreadable_file_raises_a_parse_error(
    data: str | bytes, message: str, line: int | None, column: int | None
) -> None:
    with pytest.raises(ParseError) as caught:
        catalog(data)
    assert (caught.value.message, caught.value.line, caught.value.column) == (
        message,
        line,
        column,
    )


def test_an_empty_dictionary_is_an_empty_catalog() -> None:
    result = catalog(stringsdict(""))
    assert result.is_empty()
    assert result.findings == []


def test_a_stringsdict_file_needs_a_locale() -> None:
    with pytest.raises(AssertionError):
        read(SourceFile(PATH, stringsdict("").encode(), None))


def test_a_family_whose_key_is_taken_is_a_duplicate() -> None:
    # A key the format string holds, then the plural of its device `other` variant.
    result = catalog(
        stringsdict(
            "\t<key>k</key>\n"
            "\t<dict>\n"
            "\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t<string>Default</string>\n"
            "\t\t<key>NSStringDeviceSpecificRuleType</key>\n"
            "\t\t<dict>\n"
            "\t\t\t<key>other</key>\n"
            "\t\t\t<dict>\n"
            "\t\t\t\t<key>NSStringLocalizedFormatKey</key>\n"
            "\t\t\t\t<string>%#@n@</string>\n"
            + plural("n", "\t\t\t\t\t<key>other</key>\n\t\t\t\t\t<string>%d</string>\n", "\t\t\t\t")
            + "\t\t\t</dict>\n"
            "\t\t</dict>\n"
            "\t</dict>"
        )
    )
    assert messages_of(result) == {"k": ("Default", at(5, 2), at(8, 11))}
    assert result.families == {}
    assert result.optional == set()
    assert findings_of(result) == [
        ("I004", '"k" is defined twice; the first definition is on line 5', at(15, 5), "k")
    ]
