"""The gettext ``Plural-Forms`` header: parse it, evaluate it, and name its forms after CLDR.

``nplurals=N; plural=EXPR;`` gives the number of forms and the C expression over ``n`` that
picks the index of the form. The expression is read by a small precedence-climbing parser
that accepts what GNU gettext's own grammar (``plural.y``) accepts: decimal integers, ``n``,
parentheses, ``!``, ``* / %``, ``+ -``, ``< <= > >=``, ``== !=``, ``&&``, ``||`` and ``?:``,
with C precedence and associativity. It is compiled into closures, never evaluated as code.
Like gettext, the arithmetic is unsigned 64-bit: ``n - 2`` wraps around for ``n < 2``.

A gettext index means nothing to the plural check, which compares CLDR categories. Each
cardinal category of the locale with integer samples goes to the index that most of its
samples select (ties to the lowest index). An index is then named ``other`` when ``other`` is
among its categories, else after its first category in CLDR order. An index no integer
reaches (the fourth form Polish, Russian or Czech catalogs carry for fractions) takes, in
order, a category the locale selects for decimals only (Polish and Russian ``other``, Czech
``many``). Any index left keeps the name ``msgstr[i]``, a form the locale never selects.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from i18n_gates.plurals import PluralRules

_MASK = (1 << 64) - 1

#: The counts every expression is evaluated for, beside the CLDR samples of the locale, as
#: ``msgfmt --check`` does.
CHECKED_COUNTS = range(1001)

_NPLURALS = re.compile(r"(?<![A-Za-z_])nplurals\s*=\s*([0-9]+)")
_PLURAL = re.compile(r"(?<![A-Za-z_])plural\s*=([^;\n]*)")
_TOKEN = re.compile(r"\s*(?:([0-9]+)|(n)|(\|\||&&|[=!<>]=|[-+*/%<>!?:()]))")

Evaluator = Callable[[int], int]


class PluralFormsError(ValueError):
    """A ``Plural-Forms`` value that cannot be read or evaluated."""


@dataclass(frozen=True, slots=True)
class PluralForms:
    """The number of forms and the expression that picks one."""

    nplurals: int
    #: The index of the form for a count; raises :class:`PluralFormsError` on a division by
    #: zero.
    index: Evaluator


def parse(value: str) -> PluralForms:
    """Read the value of a ``Plural-Forms`` header field."""
    nplurals = _NPLURALS.search(value)
    plural = _PLURAL.search(value)
    if nplurals is None or plural is None:
        raise PluralFormsError(
            f"Plural-Forms {value.strip()!r} is not 'nplurals=N; plural=EXPRESSION;'"
        )
    count = int(nplurals[1])
    if count == 0:
        raise PluralFormsError("Plural-Forms declares nplurals=0; a catalog has at least one form")
    return PluralForms(count, _Parser(plural[1].strip()).parse())


def check(forms: PluralForms, counts: list[int]) -> None:
    """Raise when the expression fails, or picks no form, for one of ``counts``."""
    for n in counts:
        index = forms.index(n)
        if index >= forms.nplurals:
            raise PluralFormsError(
                f"Plural-Forms picks form {index} for n = {n}, but nplurals={forms.nplurals}"
            )


def samples_of(rules: PluralRules | None) -> list[int]:
    """Every integer sample of the cardinal categories of a locale."""
    if rules is None:
        return []
    return [n for category in rules.cardinal for n in category.integer_samples()]


def form_names(forms: PluralForms, rules: PluralRules | None) -> tuple[str, ...]:
    """The name of each form, by index: a CLDR category, else ``msgstr[i]``.

    The expression must have passed :func:`check` for the samples of ``rules``.
    """
    names = [f"msgstr[{index}]" for index in range(forms.nplurals)]
    if rules is None:
        return tuple(names)
    reached: dict[int, list[str]] = {}
    decimal_only: list[str] = []
    for category in rules.cardinal:
        samples = category.integer_samples()
        if not samples:
            decimal_only.append(category.name)
            continue
        votes = Counter(forms.index(n) for n in samples)
        index = min(votes, key=lambda candidate: (-votes[candidate], candidate))
        reached.setdefault(index, []).append(category.name)
    for index, categories in reached.items():
        names[index] = "other" if "other" in categories else categories[0]
    unreached = [index for index in range(forms.nplurals) if index not in reached]
    for index, name in zip(unreached, decimal_only, strict=False):
        names[index] = name
    return tuple(names)


# ------------------------------------------------------------------------------ the parser

# Binary operators by precedence level, lowest first, all left-associative. ``||`` and
# ``&&`` short-circuit, as in C: ``n != 0 && 10 % n == 0`` never divides by zero.
_LOGICAL: tuple[str, ...] = ("||", "&&")
_ARITHMETIC: tuple[dict[str, Callable[[int, int], int]], ...] = (
    {"==": lambda a, b: int(a == b), "!=": lambda a, b: int(a != b)},
    {
        "<": lambda a, b: int(a < b),
        "<=": lambda a, b: int(a <= b),
        ">": lambda a, b: int(a > b),
        ">=": lambda a, b: int(a >= b),
    },
    {"+": lambda a, b: (a + b) & _MASK, "-": lambda a, b: (a - b) & _MASK},
    {
        "*": lambda a, b: (a * b) & _MASK,
        "/": lambda a, b: a // _divisor(b),
        "%": lambda a, b: a % _divisor(b),
    },
)
_LEVELS = len(_LOGICAL) + len(_ARITHMETIC)


def _divisor(b: int) -> int:
    if b == 0:
        raise PluralFormsError("Plural-Forms divides by zero")
    return b


class _Parser:
    """Compile an expression into a function of ``n``."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = self._tokenize(text)
        self.position = 0

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        tokens: list[str] = []
        offset = 0
        while offset < len(text):
            match = _TOKEN.match(text, offset)
            if match is None:
                # The expression is stripped: a character that is no token follows.
                unexpected = text[offset:].lstrip()[0]
                raise PluralFormsError(
                    f"Plural-Forms expression {text!r}: unexpected {unexpected!r}"
                )
            tokens.append(match[match.lastindex or 0])
            offset = match.end()
        return tokens

    def parse(self) -> Evaluator:
        if not self.tokens:
            raise PluralFormsError("Plural-Forms has an empty plural expression")
        evaluate = self._conditional()
        if self.position < len(self.tokens):
            raise self._error(f"unexpected {self.tokens[self.position]!r}")
        return evaluate

    def _error(self, problem: str) -> PluralFormsError:
        return PluralFormsError(f"Plural-Forms expression {self.text!r}: {problem}")

    def _peek(self) -> str | None:
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def _expect(self, token: str) -> None:
        if self._peek() != token:
            found = self._peek()
            raise self._error(
                f"expected {token!r}, found {found!r}" if found else f"expected {token!r}"
            )
        self.position += 1

    def _conditional(self) -> Evaluator:
        condition = self._binary(0)
        if self._peek() != "?":
            return condition
        self.position += 1
        then = self._conditional()
        self._expect(":")
        otherwise = self._conditional()
        return lambda n: then(n) if condition(n) else otherwise(n)

    def _binary(self, level: int) -> Evaluator:
        if level == _LEVELS:
            return self._unary()
        if level < len(_LOGICAL):
            operator = _LOGICAL[level]
            left = self._binary(level + 1)
            while self._peek() == operator:
                self.position += 1
                left = _logical(operator, left, self._binary(level + 1))
            return left
        operators = _ARITHMETIC[level - len(_LOGICAL)]
        left = self._binary(level + 1)
        while (token := self._peek()) in operators:
            self.position += 1
            left = _combine(operators[token or ""], left, self._binary(level + 1))
        return left

    def _unary(self) -> Evaluator:
        symbol = self._peek()
        self.position += 1
        if symbol == "!":
            operand = self._unary()
            return lambda n: int(not operand(n))
        if symbol == "(":
            inner = self._conditional()
            self._expect(")")
            return inner
        if symbol == "n":
            return lambda n: n
        if symbol is not None and symbol.isdigit():
            value = int(symbol) & _MASK
            return lambda _n: value
        raise self._error(f"unexpected {symbol!r}" if symbol else "the expression ends too early")


def _logical(operator: str, left: Evaluator, right: Evaluator) -> Evaluator:
    if operator == "||":
        return lambda n: int(bool(left(n)) or bool(right(n)))
    return lambda n: int(bool(left(n)) and bool(right(n)))


def _combine(operator: Callable[[int, int], int], left: Evaluator, right: Evaluator) -> Evaluator:
    return lambda n: operator(left(n), right(n))


#: What gettext uses when a catalog has no ``Plural-Forms``: the Germanic rule.
DEFAULT = parse("nplurals=2; plural=(n != 1);")
