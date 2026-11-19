"""The gettext Plural-Forms header: parsing, evaluation, and naming its forms after CLDR."""

from __future__ import annotations

import pytest

from i18n_gates import plurals
from i18n_gates.formats import _plural_forms as plural_forms
from i18n_gates.formats._plural_forms import PluralFormsError


def evaluate(expression: str, n: int = 0) -> int:
    return plural_forms.parse(f"nplurals=9; plural={expression};").index(n)


def names(locale: str, header: str) -> tuple[str, ...]:
    forms = plural_forms.parse(header)
    rules = plurals.lookup(locale)
    plural_forms.check(forms, [*plural_forms.CHECKED_COUNTS, *plural_forms.samples_of(rules)])
    return plural_forms.form_names(forms, rules)


# ------------------------------------------------------------------------------ the header


def test_header_value_is_read_with_spaces_and_without_final_semicolon() -> None:
    forms = plural_forms.parse(" nplurals = 3 ;  plural = n % 3 ")
    assert forms.nplurals == 3
    assert [forms.index(n) for n in range(4)] == [0, 1, 2, 0]


def test_default_is_the_germanic_rule() -> None:
    assert plural_forms.DEFAULT.nplurals == 2
    assert [plural_forms.DEFAULT.index(n) for n in range(3)] == [1, 0, 1]


@pytest.mark.parametrize(
    ("value", "problem"),
    [
        ("plural=(n != 1);", "is not 'nplurals=N; plural=EXPRESSION;'"),
        ("nplurals=2;", "is not 'nplurals=N; plural=EXPRESSION;'"),
        ("nplurals=0; plural=0;", "nplurals=0"),
        ("nplurals=2; plural=;", "empty plural expression"),
        ("nplurals=2; plural=n = 1;", "unexpected '='"),
        ("nplurals=2; plural=n ** 2;", "unexpected '*'"),
        ("nplurals=2; plural=(n != 1;", "expected ')'"),
        ("nplurals=2; plural=n ? 1;", "expected ':'"),
        ("nplurals=2; plural=n 1;", "unexpected '1'"),
        ("nplurals=2; plural=n +;", "the expression ends too early"),
        ("nplurals=2; plural=(n > 1) ? 1 0;", "expected ':', found '0'"),
    ],
)
def test_malformed_header_values(value: str, problem: str) -> None:
    with pytest.raises(PluralFormsError, match="Plural-Forms") as caught:
        plural_forms.parse(value)
    assert problem in str(caught.value)


# -------------------------------------------------------------------------- the expression


@pytest.mark.parametrize(
    ("expression", "n", "expected"),
    [
        ("1 + 2 * 3", 0, 7),
        ("(1 + 2) * 3", 0, 9),
        ("10 - 2 - 3", 0, 5),
        ("100 / 10 / 2", 0, 5),
        ("17 % 5", 0, 2),
        ("!n", 0, 1),
        ("!!n", 7, 1),
        ("n > 1", 2, 1),
        ("n >= 2", 1, 0),
        ("n < 2", 1, 1),
        ("n <= 0", 1, 0),
        ("n == 3", 3, 1),
        ("n != 3", 3, 0),
        ("0 || n", 5, 1),
        ("0 || 0", 5, 0),
        ("1 && n", 0, 0),
        ("2 && 3", 0, 1),
        ("1 + 1 == 2 && 3 > 2", 0, 1),
        ("n == 0 ? 0 : n == 1 ? 1 : 2", 1, 1),
        ("n == 0 ? 0 : n == 1 ? 1 : 2", 5, 2),
        ("n ? n == 1 ? 1 : 2 : 0", 0, 0),
        # gettext computes in unsigned long: 0 - 2 wraps around.
        ("n - 2", 0, 2**64 - 2),
        ("n - 2 > 5", 0, 1),
        # || and && short-circuit: no division by zero is evaluated.
        ("n != 0 && 10 % n == 0", 0, 0),
        ("n == 0 || 10 / n", 0, 1),
    ],
)
def test_expression_follows_c(expression: str, n: int, expected: int) -> None:
    assert evaluate(expression, n) == expected


@pytest.mark.parametrize("expression", ["n / 0", "n % (n - n)"])
def test_division_by_zero_is_an_error_not_a_crash(expression: str) -> None:
    with pytest.raises(PluralFormsError, match="divides by zero"):
        evaluate(expression, 3)


def test_check_rejects_an_index_out_of_range() -> None:
    forms = plural_forms.parse("nplurals=2; plural=n % 3;")
    plural_forms.check(forms, [0, 1, 3])
    with pytest.raises(PluralFormsError, match=r"picks form 2 for n = 2, but nplurals=2"):
        plural_forms.check(forms, [0, 1, 2])


# ------------------------------------------------------------------------- the CLDR samples


def test_samples_of_an_unknown_locale() -> None:
    assert plural_forms.samples_of(None) == []
    assert 1000000 in plural_forms.samples_of(plurals.lookup("fr"))


# --------------------------------------------------------------------- naming the forms


FRENCH_DJANGO = "nplurals=3; plural=(n == 0 || n == 1) ? 0 : n != 0 && n % 1000000 == 0 ? 1 : 2;"
POLISH = (
    "nplurals=4; plural=(n==1 ? 0 : (n%10>=2 && n%10<=4) && (n%100<12 || n%100>14) ? 1 : "
    "n!=1 && (n%10>=0 && n%10<=1) || (n%10>=5 && n%10<=9) || (n%100>=12 && n%100<=14) ? 2 : 3);"
)
RUSSIAN_GNU = (
    "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && "
    "(n%100<10 || n%100>=20) ? 1 : 2);"
)
RUSSIAN_DJANGO = (
    "nplurals=4; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && "
    "(n%100<12 || n%100>14) ? 1 : n%10==0 || (n%10>=5 && n%10<=9) || "
    "(n%100>=11 && n%100<=14)? 2 : 3);"
)
ARABIC = (
    "nplurals=6; plural=n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : "
    "n%100>=11 && n%100<=99 ? 4 : 5;"
)
CZECH_DJANGO = (
    "nplurals=4; plural=(n == 1 && n % 1 == 0) ? 0 : (n >= 2 && n <= 4 && n % 1 == 0) ? 1: "
    "(n % 1 != 0 ) ? 2 : 3;"
)
LITHUANIAN_DJANGO = (
    "nplurals=4; plural=(n % 10 == 1 && (n % 100 > 19 || n % 100 < 11) ? 0 : "
    "(n % 10 >= 2 && n % 10 <=9) && (n % 100 > 19 || n % 100 < 11) ? 1 : n % 1 != 0 ? 2: 3);"
)


@pytest.mark.parametrize(
    ("locale", "header", "expected"),
    [
        # The rule French catalogs had for years: CLDR 49 also selects many for a million,
        # which this catalog cannot write, so the plural check asks to add it.
        ("fr", "nplurals=2; plural=(n > 1);", ("one", "other")),
        ("fr", FRENCH_DJANGO, ("one", "many", "other")),
        ("pl", POLISH, ("one", "few", "many", "other")),
        ("ru", RUSSIAN_GNU, ("one", "few", "many")),
        ("ru", RUSSIAN_DJANGO, ("one", "few", "many", "other")),
        ("ar", ARABIC, ("zero", "one", "two", "few", "many", "other")),
        ("ja", "nplurals=1; plural=0;", ("other",)),
        ("cs", "nplurals=3; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2;", ("one", "few", "other")),
        ("cs", CZECH_DJANGO, ("one", "few", "many", "other")),
        ("lt", LITHUANIAN_DJANGO, ("one", "few", "many", "other")),
        # 0 and 1 are both one in CLDR pt, but this rule sends them to two forms: the tie
        # goes to the lowest index.
        ("pt", "nplurals=2; plural=(n != 1);", ("one", "other")),
        ("pt-BR", "nplurals=2; plural=(n > 1);", ("one", "other")),
        ("pt-PT", "nplurals=2; plural=(n != 1);", ("one", "other")),
    ],
)
def test_forms_are_named_after_cldr(locale: str, header: str, expected: tuple[str, ...]) -> None:
    assert names(locale, header) == expected


def test_a_form_no_count_selects_keeps_its_index() -> None:
    # English selects nothing for decimals only, so a third form stays msgstr[2], which the
    # plural check reports as a form English never selects.
    assert names("en", "nplurals=3; plural=(n != 1);") == ("one", "other", "msgstr[2]")


def test_forms_of_a_locale_cldr_does_not_know() -> None:
    forms = plural_forms.parse("nplurals=2; plural=(n != 1);")
    assert plural_forms.form_names(forms, None) == ("msgstr[0]", "msgstr[1]")
