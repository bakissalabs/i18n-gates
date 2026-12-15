"""The rule registry: the single list of rules.

Severity, maturity, documentation and ``explain`` all derive from this table. A rule ID is
stable and never reused; a new rule takes the next number of its family (G general, I0 keys,
I1 placeholders, I2 plurals, I3 language, I4 quality, C constants, A accessibility).
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from enum import StrEnum

DOCS_URL = "https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/{id}.md"


class Severity(StrEnum):
    """How a finding of a rule weighs on the result."""

    ERROR = "error"
    WARNING = "warning"
    OFF = "off"


class Maturity(StrEnum):
    """Whether a rule runs by default (stable) or only with ``--preview``."""

    STABLE = "stable"
    PREVIEW = "preview"


@dataclass(frozen=True, slots=True)
class Rule:
    """A rule of the registry.

    ``gate`` is ``None`` for the general rules, which any gate may report.
    """

    id: str
    slug: str
    severity: Severity
    maturity: Maturity
    gate: str | None
    summary: str

    @property
    def docs_url(self) -> str:
        """The rule page on GitHub."""
        return DOCS_URL.format(id=self.id)


_E, _W, _OFF = Severity.ERROR, Severity.WARNING, Severity.OFF
_STABLE, _PREVIEW = Maturity.STABLE, Maturity.PREVIEW

RULES: tuple[Rule, ...] = (
    Rule("G001", "parse-error", _E, _STABLE, None,
         "A file or an entry that cannot be read is reported at its position instead of "
         "stopping the run."),
    Rule("G002", "empty-input", _E, _STABLE, None,
         "A surface, a source or an a11y entry that matches no file, or a catalog without a "
         "single key, fails instead of passing."),
    Rule("I001", "missing-key", _E, _STABLE, "i18n",
         "A key of the source locale is missing from a locale."),
    Rule("I002", "orphan-key", _E, _STABLE, "i18n",
         "A key of a locale is absent from the source locale."),
    Rule("I003", "empty-value", _E, _STABLE, "i18n",
         "A value is empty or whitespace only."),
    Rule("I004", "duplicate-key", _E, _STABLE, "i18n",
         "A key is defined twice in a file, or in two files of one locale."),
    Rule("I005", "locale-mismatch", _E, _STABLE, "i18n",
         "The locales declared for a surface differ from its catalogs; with same-locales, "
         "surfaces serve different locales."),
    Rule("I006", "partial-namespace", _E, _STABLE, "i18n",
         "A partial namespace is incomplete: a locale translates it entirely or not at all."),
    Rule("I101", "placeholder-unknown", _E, _STABLE, "i18n",
         "A translation has a placeholder that the source does not have."),
    Rule("I102", "placeholder-missing", _E, _STABLE, "i18n",
         "A translation loses a placeholder of the source, outside a plural form."),
    Rule("I103", "icu-syntax", _E, _STABLE, "i18n",
         "An ICU message is invalid: unbalanced braces, malformed plural or select."),
    Rule("I104", "template-syntax", _E, _STABLE, "i18n",
         "A Go template is unbalanced: {{if}}, {{range}} or {{with}} without its {{end}}, "
         "a stray {{end}}."),
    Rule("I105", "printf-invalid", _E, _STABLE, "i18n",
         "A format string its runtime refuses: Java or C printf, Python % or str.format."),
    Rule("I106", "icu-apostrophe", _E, _STABLE, "i18n",
         "An apostrophe before { in ICU, which quotes the argument out of the message."),
    Rule("I201", "plural-categories", _E, _STABLE, "i18n",
         "The plural categories differ from the CLDR categories of the locale."),
    Rule("I202", "icu-missing-other", _E, _STABLE, "i18n",
         "An ICU plural, select or selectordinal has no other branch."),
    Rule("I203", "plural-unknown-locale", _E, _STABLE, "i18n",
         "A locale that CLDR does not know, in a catalog that has plurals."),
    Rule("I204", "ordinal-categories", _E, _STABLE, "i18n",
         "The selectordinal categories differ from the CLDR ordinal categories of the locale."),
    Rule("I301", "romanian-cedilla", _E, _STABLE, "i18n",
         "Romanian text uses s and t with a cedilla instead of a comma below."),
    Rule("I302", "brand-inflected", _E, _STABLE, "i18n",
         "An inflection is glued to a configured brand name."),
    Rule("I401", "length-ratio", _W, _STABLE, "i18n",
         "A translation is much longer than its source and may not fit on screen."),
    Rule("I402", "untranslated", _OFF, _STABLE, "i18n",
         "A translation is identical to its source, outside the allowed exceptions."),
    Rule("I403", "xcstrings-state", _W, _STABLE, "i18n",
         "A String Catalog entry is new, needs review or stale."),
    Rule("I404", "edge-whitespace", _W, _STABLE, "i18n",
         "Leading or trailing whitespace differs from the source."),
    Rule("C001", "constant-missing", _E, _STABLE, "constants",
         "A source of a constants set lacks a value that the others declare or that is "
         "expected."),
    Rule("C002", "constant-extra", _E, _STABLE, "constants",
         "A source of a constants set declares a value that the others lack or that is not "
         "expected."),
    Rule("A001", "compose-clipped-number", _E, _STABLE, "a11y",
         "Numeric text is clipped in Compose instead of wrapping or ending with an ellipsis."),
    Rule("A002", "fixed-height-text", _E, _PREVIEW, "a11y",
         "Text sits in a fixed height that large text sizes overflow."),
    Rule("A003", "compose-semantics-erased", _E, _STABLE, "a11y",
         "clearAndSetSemantics erases an action that screen readers need."),
    Rule("A004", "swiftui-fixed-font-size", _E, _STABLE, "a11y",
         "A SwiftUI font size that does not scale with Dynamic Type."),
    Rule("A005", "swiftui-fixed-width-symbol", _E, _STABLE, "a11y",
         "An SF Symbol that grows with the text sits in a width that does not."),
    Rule("A006", "middle-truncated-single-line", _E, _STABLE, "a11y",
         "An identifier cut in the middle on a single line, which large text leaves with "
         "two ends."),
    Rule("A007", "header-title-overlay", _E, _STABLE, "a11y",
         "A header title laid over the controls of its row, which large text slides under."),
)  # fmt: skip

BY_ID: dict[str, Rule] = {rule.id: rule for rule in RULES}
BY_SLUG: dict[str, Rule] = {rule.slug: rule for rule in RULES}


def find(name: str) -> Rule | None:
    """Return the rule named by its ID (any case) or its slug."""
    return BY_ID.get(name.upper()) or BY_SLUG.get(name.lower())


def suggest(name: str) -> str | None:
    """Return the closest rule ID for a misspelled ID or slug, if any is close enough."""
    by_slug = difflib.get_close_matches(name.lower(), BY_SLUG, n=1, cutoff=0.6)
    if by_slug:
        return BY_SLUG[by_slug[0]].id
    by_id = difflib.get_close_matches(name.upper(), BY_ID, n=1, cutoff=0.75)
    return by_id[0] if by_id else None
