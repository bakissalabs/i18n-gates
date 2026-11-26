from __future__ import annotations

import json
import plistlib
from pathlib import Path
from typing import Any

import pytest

from i18n_gates.formats import ParseError, SourceFile, apple
from i18n_gates.formats.xcstrings import read
from i18n_gates.model import Catalog, Finding, Location

PATH = "Localizable.xcstrings"
#: Made by Xcode from ``Inbox.swift``: compiled, synced, translated, synced, then compiled to
#: ``compiled/`` by ``xcstringstool compile``.
FIXTURES = Path(__file__).parent / "fixtures" / "xcstrings"

Json = dict[str, Any]


def read_text(text: str | bytes) -> dict[str, Catalog]:
    data = text.encode() if isinstance(text, str) else text
    return {catalog.locale: catalog for catalog in read(SourceFile(PATH, data, None))}


def document(strings: Json, source: str = "en") -> str:
    return json.dumps(
        {"sourceLanguage": source, "strings": strings, "version": "1.0"},
        indent=2,
        ensure_ascii=False,
    )


def unit(value: str, state: str = "translated") -> Json:
    return {"stringUnit": {"state": state, "value": value}}


def plural(**forms: str) -> Json:
    return {"variations": {"plural": {name: unit(value) for name, value in forms.items()}}}


def devices(**variants: Json) -> Json:
    return {"variations": {"device": variants}}


def substitution(arg_num: int | None, **forms: str) -> Json:
    found: Json = {} if arg_num is None else {"argNum": arg_num}
    return {**found, "formatSpecifier": "lld", **plural(**forms)}


def where(text: str, needle: str, offset: int = 0, occurrence: int = 1) -> Location:
    """The location of the ``occurrence``-th ``needle`` in ``text``, moved by ``offset``."""
    index = -1
    for _ in range(occurrence):
        index = text.index(needle, index + 1)
    index += offset
    line = text.count("\n", 0, index) + 1
    column = index - (text.rfind("\n", 0, index) + 1) + 1
    return Location(PATH, line, column)


def inside(text: str, value: str, occurrence: int = 1) -> Location:
    """Where the text of the string ``value`` starts, past its opening quote."""
    return where(text, f'"{value}"', 1, occurrence)


def values(catalog: Catalog) -> dict[str, str]:
    found = {key: message.value for key, message in catalog.messages.items()}
    for family in catalog.families.values():
        found.update({form.key: form.value for form in family.forms.values()})
    return found


# The fixture, read whole.


def read_fixture() -> dict[str, Catalog]:
    return read_text((FIXTURES / "Localizable.xcstrings").read_bytes())


def test_fixture_locales_keys_and_values() -> None:
    catalogs = read_fixture()
    assert list(catalogs) == ["en", "de", "fr"]
    en, de, fr = catalogs["en"], catalogs["de"], catalogs["fr"]
    threads = "%lld threads from %lld senders"
    assert values(en) == {
        threads: "%1$#@threads@ from %2$#@senders@",
        f"{threads}[threads].one": "%1$lld thread",
        f"{threads}[threads].other": "%1$lld threads",
        f"{threads}[senders].one": "%2$lld sender",
        f"{threads}[senders].other": "%2$lld senders",
        "%lld unread messages.one": "%lld unread message",
        "%lld unread messages.other": "%lld unread messages",
        "Archive": "Archive",
        "Inbox": "Inbox",
        "Swipe to delete": "Delete",
        "Swipe to delete[device=iphone]": "Swipe to delete",
        # Only French varies on a Mac: there, English shows its default value.
        "Swipe to delete[device=mac]": "Delete",
        "Welcome back, %@": "Welcome back, %@",
    }
    assert en.optional == {"Swipe to delete[device=iphone]", "Swipe to delete[device=mac]"}
    assert set(en.families) == {
        f"{threads}[threads]",
        f"{threads}[senders]",
        "%lld unread messages",
    }
    assert values(de) == {
        "%lld unread messages.one": "%lld ungelesene Nachricht",
        "%lld unread messages.other": "%lld ungelesene Nachrichten",
        "Archive": "Archiv",
        "Inbox": "Posteingang",
        "Welcome back, %@": "Willkommen zurück, %@",
    }
    assert list(fr.families["%lld unread messages"].forms) == ["one", "many", "other"]
    assert values(fr)["%lld unread messages.many"] == "%lld de messages non lus"
    assert values(fr)[f"{threads}[senders].one"] == "%2$lld expéditeur"
    assert values(fr)["Swipe to delete[device=mac]"] == "Clic droit pour supprimer"
    assert "Legacy banner" not in fr.keys
    assert not de.optional
    assert not fr.optional


def test_fixture_positions() -> None:
    catalogs = read_fixture()
    en, fr = catalogs["en"], catalogs["fr"]
    threads = "%lld threads from %lld senders"
    message = en.messages[threads]
    assert (message.location, message.value_location) == (at(6, 9), at(9, 24))
    family = en.families[f"{threads}[senders]"]
    assert family.location == at(12, 13)
    one = family.forms["one"]
    assert (one.location, one.value_location) == (at(17, 19), at(20, 34))
    unread = fr.families["%lld unread messages"]
    assert unread.location == at(142, 9)
    many = unread.forms["many"]
    assert (many.location, many.value_location) == (at(145, 15), at(148, 30))
    implicit = en.messages["Archive"]
    assert (implicit.location, implicit.value_location) == (at(168, 5), at(168, 6))
    iphone = fr.messages["Swipe to delete[device=iphone]"]
    assert (iphone.location, iphone.value_location) == (at(234, 15), at(237, 30))
    # A copy of the source default keeps the default's positions.
    assert en.messages["Swipe to delete[device=mac]"][2:] == en.messages["Swipe to delete"][2:]
    assert en.messages["Swipe to delete"].value_location == at(225, 30)


def at(line: int, column: int) -> Location:
    return Location(PATH, line, column)


def test_fixture_findings() -> None:
    catalogs = read_fixture()
    assert catalogs["en"].findings == [
        Finding(
            "I403",
            '"Legacy banner" is stale: no code uses it any more',
            at(200, 5),
            locale="en",
            key="Legacy banner",
        )
    ]
    assert catalogs["de"].findings == [
        Finding("I403", '"Archive" needs review in de', at(172, 24), locale="de", key="Archive")
    ]
    assert catalogs["fr"].findings == [
        Finding(
            "I403",
            '"Welcome back, %@" is new in fr',
            at(267, 24),
            locale="fr",
            key="Welcome back, %@",
        )
    ]


def test_values_are_those_xcstringstool_compiles() -> None:
    catalogs = read_fixture()
    for folder in sorted((FIXTURES / "compiled").iterdir()):
        catalog = catalogs[folder.stem]
        strings = plistlib.loads((folder / "Localizable.strings").read_bytes())
        for key, value in strings.items():
            if key != "Legacy banner":  # stale: compiled, but not read
                assert catalog.messages[key].value == value, (folder.stem, key)
        entries = plistlib.loads((folder / "Localizable.stringsdict").read_bytes())
        for key, entry in entries.items():
            if "NSStringDeviceSpecificRuleType" in entry:
                for device, value in entry["NSStringDeviceSpecificRuleType"].items():
                    assert catalog.messages[apple.device_key(key, device)].value == value
                continue
            format_ = entry.pop("NSStringLocalizedFormatKey")
            for name, variable in entry.items():
                forms = {
                    category: value
                    for category, value in variable.items()
                    if not category.startswith("NSString")
                }
                family_key = key if format_ == f"%#@{name}@" else apple.substitution_key(key, name)
                family = catalog.families[family_key]
                assert {name: form.value for name, form in family.forms.items()} == forms
            if apple.lone_substitution(format_) is None:
                assert catalog.messages[key].value == format_


# Whole-file errors.


@pytest.mark.parametrize(
    ("text", "message", "line", "column"),
    [
        (
            '{"sourceLanguage": "en",\n "strings": {',
            "expected a string key, found the end of the input",
            2,
            14,
        ),
        (b'{"sourceLanguage": "\xff"}', "invalid UTF-8 byte 0xff", 1, 21),
        ("[]", "a String Catalog is a JSON object, not an array", 1, 1),
        ('{"strings": {}}', 'a String Catalog has no "sourceLanguage"', 1, 1),
        (
            '{"sourceLanguage": 1, "strings": {}}',
            '"sourceLanguage" is a number, not a string',
            1,
            20,
        ),
        (
            '{"sourceLanguage": "english", "strings": {}}',
            "\"sourceLanguage\" is not a valid locale: invalid language 'english' in 'english': "
            "expected 2 or 3 letters",
            1,
            20,
        ),
        ('{"sourceLanguage": "en"}', 'a String Catalog has no "strings"', 1, 1),
        (
            '{"sourceLanguage": "en",\n "strings": []}',
            '"strings" is an array, not an object',
            2,
            13,
        ),
    ],
)
def test_unreadable_files(text: str | bytes, message: str, line: int, column: int) -> None:
    with pytest.raises(ParseError) as caught:
        read_text(text)
    assert (caught.value.message, caught.value.line, caught.value.column) == (message, line, column)


def test_the_source_catalog_is_always_returned_first() -> None:
    (only,) = read(SourceFile(PATH, document({}).encode(), None))
    assert only.locale == "en"
    assert only.is_empty()
    text = document(
        {"Cart": {"localizations": {"en": unit("Cart"), "de": unit("Warenkorb")}}}, "fr"
    )
    catalogs = read(SourceFile(PATH, text.encode(), None))
    assert [catalog.locale for catalog in catalogs] == ["fr", "de", "en"]
    assert all(catalog.path == PATH for catalog in catalogs)


def test_bom_and_unknown_members_are_ignored() -> None:
    text = document({"Cart": {"comment": "A title", "localizations": {"fr": unit("Panier")}}})
    catalogs = read_text(b"\xef\xbb\xbf" + text.encode())
    assert catalogs["fr"].messages["Cart"].value_location == inside(text, "Panier")


# Entries.


def test_the_key_is_the_source_value_until_a_source_localization_is_written() -> None:
    text = document(
        {
            "Cart": {"localizations": {"fr": unit("Panier")}},
            "checkout.button": {"localizations": {"en": unit("Check out"), "fr": unit("Payer")}},
            "Untranslated": {},
        }
    )
    catalogs = read_text(text)
    en, fr = catalogs["en"], catalogs["fr"]
    cart = en.messages["Cart"]
    assert cart.value == "Cart"
    assert (cart.location, cart.value_location) == (where(text, '"Cart"'), inside(text, "Cart"))
    assert en.messages["Untranslated"].value == "Untranslated"
    button = en.messages["checkout.button"]
    assert button.value == "Check out"
    assert button.location == where(text, '"en": {')
    assert button.value_location == inside(text, "Check out")
    payer = fr.messages["checkout.button"]
    assert (payer.location, payer.value_location) == (
        where(text, '"fr"', occurrence=2),
        inside(text, "Payer"),
    )
    assert not en.optional


def test_should_translate_false_is_skipped_in_every_locale() -> None:
    text = document(
        {
            "Acme": {"shouldTranslate": False, "localizations": {"fr": unit("Acme")}},
            "Cart": {"shouldTranslate": True},
        }
    )
    catalogs = read_text(text)
    assert list(catalogs["en"].messages) == ["Cart"]
    assert "fr" not in catalogs


def test_the_empty_key_without_localization_is_skipped() -> None:
    catalogs = read_text(document({"": {}, "Cart": {}}))
    assert list(catalogs["en"].messages) == ["Cart"]
    catalogs = read_text(document({"": {"localizations": {"fr": unit("Vide")}}}))
    assert catalogs["fr"].messages[""].value == "Vide"


def test_a_stale_entry_is_reported_once_and_not_read() -> None:
    text = document(
        {
            "Old": {"extractionState": "stale", "localizations": {"fr": unit("Vieux", "new")}},
            "Manual": {"extractionState": "manual", "localizations": {"fr": unit("Manuel")}},
        }
    )
    catalogs = read_text(text)
    (finding,) = catalogs["en"].findings
    assert finding == Finding(
        "I403",
        '"Old" is stale: no code uses it any more',
        where(text, '"Old"'),
        locale="en",
        key="Old",
    )
    assert list(catalogs["en"].messages) == ["Manual"]
    assert list(catalogs["fr"].messages) == ["Manual"]
    assert not catalogs["fr"].findings


def test_locale_codes_are_normalized_and_an_invalid_one_is_skipped() -> None:
    text = document(
        {
            "Cart": {
                "localizations": {
                    "zh-hans": unit("购物车"),
                    "english": unit("Cart"),
                    "pt_BR": unit("Carrinho"),
                    "pt-BR": unit("Cesto"),
                }
            }
        }
    )
    catalogs = read_text(text)
    assert list(catalogs) == ["en", "pt-BR", "zh-Hans"]
    assert catalogs["pt-BR"].messages["Cart"].value == "Carrinho"
    invalid, duplicate = catalogs["en"].findings
    first_line = where(text, '"pt_BR"').line
    assert invalid == Finding(
        "G001",
        "\"Cart\": \"english\" is not a valid locale: invalid language 'english' in 'english': "
        "expected 2 or 3 letters",
        where(text, '"english"'),
        locale="en",
        key="Cart",
    )
    assert duplicate == Finding(
        "I004",
        f'"Cart.localizations.pt-BR" is defined twice; the first definition is on line '
        f"{first_line}",
        where(text, '"pt-BR"'),
        locale="pt-BR",
        key="Cart",
    )


def test_duplicate_members_keep_the_first() -> None:
    text = (
        '{\n  "sourceLanguage" : "en",\n  "sourceLanguage" : "fr",\n  "strings" : {\n'
        '    "Cart" : {\n      "localizations" : {\n        "fr" : {\n'
        '          "stringUnit" : {\n            "state" : "translated",\n'
        '            "value" : "Panier",\n            "value" : "Chariot"\n          }\n'
        "        }\n      }\n    },\n"
        '    "Cart" : {\n\n    }\n  }\n}'
    )
    catalogs = read_text(text)
    en, fr = catalogs["en"], catalogs["fr"]
    assert fr.messages["Cart"].value == "Panier"
    assert en.findings == [
        Finding(
            "I004",
            '"sourceLanguage" is defined twice; the first definition is on line 2',
            at(3, 3),
            locale="en",
            key="sourceLanguage",
        ),
        Finding(
            "I004",
            '"Cart" is defined twice; the first definition is on line 5',
            at(16, 5),
            locale="en",
            key="Cart",
        ),
    ]
    assert fr.findings == [
        Finding(
            "I004",
            '"Cart.localizations.fr.stringUnit.value" is defined twice; the first definition '
            "is on line 10",
            at(11, 13),
            locale="fr",
            key="Cart",
        )
    ]


def test_an_entry_named_like_a_variant_is_a_duplicate_key() -> None:
    text = document(
        {
            "Label": {"localizations": {"fr": devices(mac=unit("Cliquer"), other=unit("Toucher"))}},
            "Label[device=mac]": {"localizations": {"fr": unit("Mac")}},
        }
    )
    catalogs = read_text(text)
    fr = catalogs["fr"]
    assert fr.messages["Label[device=mac]"].value == "Cliquer"
    (finding,) = fr.findings
    first_line = where(text, '"mac"').line
    assert finding.rule == "I004"
    assert finding.message == (
        f'"Label[device=mac]" is defined twice; the first definition is on line {first_line}'
    )
    assert finding.location == where(text, '"fr"', occurrence=2)
    # In the source, the copy of the default came first.
    (source_finding,) = catalogs["en"].findings
    assert source_finding.key == "Label[device=mac]"


# States.


def test_unconfirmed_translations_are_reported_and_still_read() -> None:
    text = document(
        {
            "Cart": {"localizations": {"de": unit("Warenkorb", "needs_review")}},
            "Inbox": {"localizations": {"de": unit("Posteingang", "new")}},
            "Old": {"localizations": {"de": unit("Alt", "stale")}},
            "Done": {"localizations": {"de": unit("Fertig"), "en": unit("Done", "new")}},
            "Odd": {"localizations": {"de": unit("Seltsam", "reviewed")}},
            "Plain": {"localizations": {"de": {"stringUnit": {"value": "Schlicht"}}}},
        }
    )
    catalogs = read_text(text)
    de = catalogs["de"]
    assert de.messages["Cart"].value == "Warenkorb"
    assert de.messages["Plain"].value == "Schlicht"
    assert [(finding.rule, finding.message, finding.key) for finding in de.findings] == [
        ("I403", '"Cart" needs review in de', "Cart"),
        ("I403", '"Inbox" is new in de', "Inbox"),
        ("I403", '"Old" is stale in de', "Old"),
    ]
    assert de.findings[0].location == inside(text, "needs_review")
    assert de.findings[0].locale == "de"
    assert not catalogs["en"].findings


def test_one_state_finding_per_entry_at_its_first_unconfirmed_value() -> None:
    localization = {
        "stringUnit": {"state": "translated", "value": "%#@n@ dans %#@m@"},
        "substitutions": {
            "m": {
                "argNum": 2,
                "formatSpecifier": "lld",
                "variations": {
                    "plural": {
                        "one": unit("%arg dossier", "needs_review"),
                        "other": unit("%arg dossiers", "new"),
                    }
                },
            },
            "n": substitution(1, one="%arg fichier", other="%arg fichiers"),
        },
    }
    text = document({"%lld files in %lld folders": {"localizations": {"fr": localization}}})
    (finding,) = read_text(text)["fr"].findings
    assert finding.message == '"%lld files in %lld folders[m]" needs review in fr'
    assert finding.key == "%lld files in %lld folders[m]"
    assert finding.location == inside(text, "needs_review")


def test_a_lone_substitution_family_takes_the_state_of_its_format_string() -> None:
    localization = {
        "stringUnit": {"state": "new", "value": "%#@n@"},
        "substitutions": {
            "n": {
                "argNum": 1,
                "formatSpecifier": "lld",
                "variations": {
                    "plural": {
                        "one": unit("%arg fichier", "stale"),
                        "other": unit("%arg fichiers"),
                    }
                },
            }
        },
    }
    text = document({"%lld files": {"localizations": {"fr": localization}}})
    fr = read_text(text)["fr"]
    family = fr.families["%lld files"]
    assert family.location == where(text, '"fr"')
    assert {form.key: form.value for form in family.forms.values()} == {
        "%lld files.one": "%1$lld fichier",
        "%lld files.other": "%1$lld fichiers",
    }
    assert not fr.messages
    (finding,) = fr.findings
    assert finding.message == '"%lld files" is new in fr'
    assert finding.location == inside(text, "new")


# Plurals, devices, substitutions.


def test_plural_forms_keep_cldr_order_and_their_positions() -> None:
    text = document(
        {"%lld items": {"localizations": {"fr": plural(other="%lld articles", one="%lld article")}}}
    )
    family = read_text(text)["fr"].families["%lld items"]
    assert family.location == where(text, '"fr"')
    assert list(family.forms) == ["one", "other"]
    one = family.forms["one"]
    assert one.key == "%lld items.one"
    assert (one.location, one.value_location) == (
        where(text, '"one"'),
        inside(text, "%lld article"),
    )


def test_a_form_with_more_than_its_unit_reads_the_same() -> None:
    one: Json = {"stringUnit": {"state": "translated", "value": "%lld article", "x": 1}, "y": 2}
    forms = {"one": one, **plural(other="%lld articles")["variations"]["plural"]}
    text = document({"%lld items": {"localizations": {"fr": {"variations": {"plural": forms}}}}})
    fr = read_text(text)["fr"]
    assert fr.findings == []
    form = fr.families["%lld items"].forms["one"]
    assert (form.value, form.value_location) == ("%lld article", inside(text, "%lld article"))


def test_device_variants() -> None:
    text = document(
        {
            "Continue": {
                "localizations": {
                    "en": devices(
                        iphone=unit("Tap to continue"),
                        ipad=plural(one="%lld tap", other="%lld taps"),
                        other=unit("Continue"),
                    ),
                    "fr": devices(iphone=unit("Touchez"), other=unit("Continuer")),
                }
            }
        }
    )
    catalogs = read_text(text)
    en, fr = catalogs["en"], catalogs["fr"]
    assert values(en) == {
        "Continue": "Continue",
        "Continue[device=iphone]": "Tap to continue",
        "Continue[device=ipad].one": "%lld tap",
        "Continue[device=ipad].other": "%lld taps",
    }
    assert en.optional == {"Continue[device=iphone]", "Continue[device=ipad]"}
    assert en.families["Continue[device=ipad]"].location == where(text, '"ipad"')
    iphone = fr.messages["Continue[device=iphone]"]
    assert iphone.location == where(text, '"iphone"', occurrence=2)
    assert iphone.value_location == inside(text, "Touchez")
    assert fr.messages["Continue"].location == where(text, '"other"', occurrence=3)
    assert not fr.optional


def test_a_variant_only_a_translation_has_is_compared_with_the_source_default() -> None:
    text = document(
        {
            "Delete": {
                "localizations": {
                    "en": unit("Delete"),
                    "fr": devices(mac=unit("Clic droit"), other=unit("Supprimer")),
                    "de": devices(mac=unit("Rechtsklick"), other=unit("Löschen")),
                }
            },
            "%lld items": {
                "localizations": {
                    "en": plural(one="%lld item", other="%lld items"),
                    "fr": {
                        "variations": {
                            "device": {
                                "watch": plural(one="%lld art.", other="%lld art."),
                                "other": plural(one="%lld article", other="%lld articles"),
                            }
                        }
                    },
                }
            },
        }
    )
    en = read_text(text)["en"]
    copy, default = en.messages["Delete[device=mac]"], en.messages["Delete"]
    assert copy == default._replace(key="Delete[device=mac]")
    family = en.families["%lld items[device=watch]"]
    assert family.location == en.families["%lld items"].location
    assert {form.key: form.value for form in family.forms.values()} == {
        "%lld items[device=watch].one": "%lld item",
        "%lld items[device=watch].other": "%lld items",
    }
    assert family.forms["one"].location == en.families["%lld items"].forms["one"].location
    assert en.optional == {"Delete[device=mac]", "%lld items[device=watch]"}


def test_a_source_varied_on_some_devices_only_shows_its_key_elsewhere() -> None:
    text = document({"Hint": {"localizations": {"en": devices(mac=unit("Click"))}}})
    en = read_text(text)["en"]
    assert values(en) == {"Hint": "Hint", "Hint[device=mac]": "Click"}
    assert en.optional == {"Hint", "Hint[device=mac]"}
    assert en.messages["Hint"].location == where(text, '"Hint"')


def test_substitutions_compile_as_xcstringstool_does() -> None:
    localization = {
        "stringUnit": {"state": "new", "value": "%#@n@ and %#@k@, %3$#@n@ %#@ghost@"},
        "substitutions": {
            "n": substitution(None, one="%arg x %%arg y %%%arg", other="%arg xs %argument %ARG"),
            "k": {
                "argNum": 2,
                "formatSpecifier": "@",
                "variations": {"plural": {"other": unit("%arg k")}},
            },
            "unused": "never read",
        },
    }
    text = document({"A": {"localizations": {"en": localization}}})
    en = read_text(text)["en"]
    assert values(en) == {
        "A": "%#@n@ and %2$#@k@, %3$#@n@ %#@ghost@",
        "A[n].one": "%lld x %%arg y %%%lld",
        "A[n].other": "%lld xs %lldument %ARG",
        "A[k].other": "%2$@ k",
    }
    assert en.families["A[k]"].location == where(text, '"k"')
    assert not en.findings  # source states are never reported


def test_device_variants_with_substitutions() -> None:
    def localization(phone: str, one: str, other: str) -> Json:
        return {
            "substitutions": {"n": substitution(1, one=one, other=other)},
            **devices(iphone=unit(phone), other=unit("Files")),
        }

    text = document(
        {
            "Files": {
                "localizations": {
                    "en": {"stringUnit": {"state": "translated", "value": "%#@n@ files"}},
                    "fr": localization("%#@n@ sur iPhone", "%arg fichier", "%arg fichiers"),
                }
            }
        }
    )
    catalogs = read_text(text)
    en, fr = catalogs["en"], catalogs["fr"]
    assert values(fr) == {
        "Files": "Files",
        "Files[device=iphone]": "%1$#@n@ sur iPhone",
        "Files[device=iphone][n].one": "%1$lld fichier",
        "Files[device=iphone][n].other": "%1$lld fichiers",
    }
    # The source default has no substitution `n`: the variant's family has nothing to copy.
    assert set(en.keys) == {"Files", "Files[device=iphone]"}
    assert en.messages["Files[device=iphone]"].value == "%#@n@ files"


# Malformed localizations.

LOC = "localizations.fr"
UNIT = unit("Panier")
FORMAT = {"state": "translated", "value": "%#@n@ fichiers"}
SUB = f"{LOC}.substitutions.n"
CATEGORIES = "zero, one, two, few, many, other"


def subs(value: Any) -> Json:
    return {"stringUnit": FORMAT, "substitutions": {"n": value}}


@pytest.mark.parametrize(
    ("localization", "problem", "needle", "offset"),
    [
        ("x", f"{LOC} is a string, not an object", '"x"', 0),
        ({"stringUnit": "x"}, f"{LOC}.stringUnit is a string, not an object", '"x"', 0),
        (
            {"stringUnit": {"state": "translated"}},
            f"{LOC}.stringUnit has no value",
            '"stringUnit": {',
            14,
        ),
        (
            {"stringUnit": {"value": 42}},
            f"{LOC}.stringUnit.value is a number, not a string",
            "42",
            0,
        ),
        (
            {"stringUnit": {"state": True, "value": "Panier"}},
            f"{LOC}.stringUnit.state is a literal, not a string",
            "true",
            0,
        ),
        (
            {**UNIT, **plural(one="Panier")},
            f"{LOC} has both a stringUnit and variations",
            '"variations"',
            0,
        ),
        ({}, f"{LOC} has neither a stringUnit nor variations", '"fr": {', 6),
        ({"variations": []}, f"{LOC}.variations is an array, not an object", "[", 0),
        ({"variations": {}}, f"{LOC}.variations has no plural or device variation", "{}", 0),
        (
            {"variations": {"plural": {"other": UNIT}, "device": {"other": UNIT}}},
            f"{LOC}.variations varies by both plural and device",
            '"device"',
            0,
        ),
        ({"variations": {"device": {}}}, f"{LOC}.variations.device is empty", "{}", 0),
        (
            {"variations": {"device": {"iphone": {}}}},
            f"{LOC}.variations.device.iphone has neither a stringUnit nor variations",
            "{}",
            0,
        ),
        (
            {"variations": {"device": {"iphone": {"variations": {}}}}},
            f"{LOC}.variations.device.iphone.variations has no plural variation",
            "{}",
            0,
        ),
        ({"variations": {"plural": {}}}, f"{LOC}.variations.plural is empty", "{}", 0),
        (
            {"variations": {"plural": {"several": UNIT}}},
            f'{LOC}.variations.plural has the category "several"; a category is {CATEGORIES}',
            '"several"',
            0,
        ),
        (
            {"variations": {"plural": {"one": {}}}},
            f"{LOC}.variations.plural.one has no stringUnit",
            "{}",
            0,
        ),
        (
            {"stringUnit": FORMAT, "substitutions": "x"},
            f"{LOC}.substitutions is a string, not an object",
            '"x"',
            0,
        ),
        (subs("x"), f"{SUB} is a string, not an object", '"x"', 0),
        (subs({"argNum": "1"}), f"{SUB}.argNum is not a positive integer", '"1"', 0),
        (subs({"argNum": 0}), f"{SUB}.argNum is not a positive integer", "0", 0),
        (subs({"argNum": 1.5}), f"{SUB}.argNum is not a positive integer", "1.5", 0),
        (subs({"argNum": 1}), f"{SUB} has no formatSpecifier", '"n": {', 5),
        (
            subs({"formatSpecifier": 1}),
            f"{SUB}.formatSpecifier is a number, not a string",
            '"formatSpecifier": 1',
            19,
        ),
        (subs({"formatSpecifier": "lld"}), f"{SUB} has no variations", '"n": {', 5),
        (
            subs({"formatSpecifier": "lld", "variations": {}}),
            f"{SUB}.variations has no plural variation",
            "{}",
            0,
        ),
    ],
)
def test_a_malformed_localization_is_skipped_in_its_locale_only(
    localization: Any, problem: str, needle: str, offset: int
) -> None:
    text = document({"Cart": {"localizations": {"fr": localization}}})
    catalogs = read_text(text)
    fr = catalogs["fr"]
    assert fr.findings == [
        Finding(
            "G001",
            f'"Cart" in fr: {problem}',
            where(text, needle, offset),
            locale="fr",
            key="Cart",
        )
    ]
    assert fr.is_empty()
    assert catalogs["en"].messages["Cart"].value == "Cart"


def test_a_malformed_source_localization_skips_the_entry_in_the_source() -> None:
    text = document({"Cart": {"localizations": {"en": {}, "fr": unit("Panier")}}})
    catalogs = read_text(text)
    assert catalogs["en"].is_empty()
    assert [finding.rule for finding in catalogs["en"].findings] == ["G001"]
    assert catalogs["fr"].messages["Cart"].value == "Panier"


@pytest.mark.parametrize(
    ("entry", "message", "needle"),
    [
        ("x", '"Cart" is a string, not an object', '"x"'),
        ({"localizations": []}, '"Cart": localizations is an array, not an object', "["),
    ],
)
def test_a_malformed_entry_is_skipped(entry: Any, message: str, needle: str) -> None:
    text = document({"Cart": entry, "Inbox": {}})
    (en,) = read_text(text).values()
    assert list(en.messages) == ["Inbox"]
    assert en.findings == [Finding("G001", message, where(text, needle), locale="en", key="Cart")]


def test_a_device_variant_without_a_state_is_read_without_a_finding() -> None:
    text = document(
        {
            "Delete": {
                "localizations": {
                    "en": unit("Delete"),
                    "fr": devices(
                        other=unit("Supprimer"), mac={"stringUnit": {"value": "Effacer"}}
                    ),
                }
            }
        }
    )
    fr = read_text(text)["fr"]
    assert values(fr) == {"Delete": "Supprimer", "Delete[device=mac]": "Effacer"}
    assert fr.findings == []


def test_the_states_xcode_writes_in_the_source_work_out_no_position() -> None:
    # Xcode marks the substitutions it generates as new in the source locale, where states
    # are never reported: reading them must not place anything.
    text = document(
        {
            "%#@items@ in %#@carts@": {
                "localizations": {
                    "en": {
                        "stringUnit": {"state": "new", "value": "%#@items@ in %#@carts@"},
                        "substitutions": {
                            "items": {
                                "argNum": 1,
                                "formatSpecifier": "lld",
                                "variations": {
                                    "plural": {
                                        "one": unit("%arg item", "new"),
                                        "other": unit("%arg items", "new"),
                                    }
                                },
                            },
                            "carts": {
                                "argNum": 2,
                                "formatSpecifier": "lld",
                                "variations": {"plural": {"other": unit("%arg carts", "new")}},
                            },
                        },
                    }
                }
            }
        }
    )
    en = read_text(text)["en"]
    family = en.families["%#@items@ in %#@carts@[items]"]
    assert family.forms["one"].positions._offsets is None  # type: ignore[attr-defined]
    assert not en.findings
