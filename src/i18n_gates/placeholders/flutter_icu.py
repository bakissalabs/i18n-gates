"""ICU MessageFormat as Flutter's ``gen_l10n`` reads it by default: apostrophes are literal text.

``gen_l10n`` escapes nothing unless ``use-escaping: true`` is set in ``l10n.yaml``: every
apostrophe is then a character of the text, so ``l'{app}`` shows the argument and ``''`` shows
two apostrophes. Everything else reads as in :mod:`i18n_gates.placeholders.icu`, whose reader
this module reuses with that one difference: the same arguments, plural and select blocks,
I103 for an invalid message and I202 for a block without ``other``. An apostrophe never quotes
anything here, so I106 is never reported.
"""

from __future__ import annotations

from i18n_gates.placeholders import Parsed
from i18n_gates.placeholders.icu import PluralBlock, _Reader, blocks_of

__all__ = ["PluralBlock", "parse", "plural_blocks"]


def parse(text: str) -> Parsed:
    """Read the arguments of a message and the defects of its syntax."""
    return _LiteralApostropheReader(text).read()


def plural_blocks(text: str) -> list[PluralBlock]:
    """Return the plural, selectordinal and select blocks of a message, nested ones included.

    The blocks come in written order; an invalid message (I103) has none.
    """
    return blocks_of(_LiteralApostropheReader(text))


class _LiteralApostropheReader(_Reader):
    """The ICU reader, for which an apostrophe in a message is one character of text."""

    def apostrophe(self, pos: int, opening: int | None, *, in_plural: bool) -> int:
        """Read the apostrophe at ``pos`` as text: return the index after it."""
        return pos + 1
