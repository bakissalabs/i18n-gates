"""The header title rule (A007), shared by SwiftUI and Compose.

A title laid over the controls of its row does not know where they are: at a large text size
it slides under them. The rule is configured with the names of the views that mark a title
(``[a11y] title-overlay``) and reports none when the table is absent.
"""

from __future__ import annotations

from collections.abc import Iterator

from i18n_gates import config
from i18n_gates.gates.a11y.syntax import Source
from i18n_gates.gates.a11y.tokenizer import Kind
from i18n_gates.model import Finding

#: How many enclosing views are looked at: the layout the marker sits in, and its parent.
DEPTH = 2
_DECLARATIONS = frozenset(("fun", "func", "struct", "class", "object", "init"))


def check(source: Source, overlay: config.TitleOverlay | None) -> Iterator[Finding]:
    """Report each marker view of ``overlay`` that is laid over its siblings."""
    if overlay is None:
        return
    markers = frozenset(overlay.markers)
    fix = f"; put the title in {overlay.container}" if overlay.container else ""
    for index, token in enumerate(source.tokens):
        if (
            token.kind is not Kind.NAME
            or token.text not in markers
            or source.text(index + 1) != "("
            or source.text(index - 1) in _DECLARATIONS
        ):
            continue
        layouts = _layouts(source, index)
        if source.language == "swift":
            if any(source.text(name) == "ZStack" for name, _ in layouts):
                yield source.finding(
                    "A007",
                    f"{token.text} is laid in a ZStack, over the controls of its row: at large "
                    f"Dynamic Type sizes the title slides under them{fix}",
                    index,
                )
        elif _aligned(source, index, layouts):
            yield source.finding(
                "A007",
                f"{token.text} is aligned in its parent with Modifier.align, over the controls "
                f"of its row: at large font scales the title slides under them{fix}",
                index,
            )


def _layouts(source: Source, index: int) -> list[tuple[int, int | None]]:
    """The views whose content holds the token ``index``, innermost first, up to ``DEPTH``.

    Each is the index of the view's name and of the ``(`` of its arguments, if it has any;
    a block that is no view (``if``, a lambda) is skipped.
    """
    found: list[tuple[int, int | None]] = []
    brace = source.parent[index]
    while brace is not None and len(found) < DEPTH:
        if source.text(brace) == "{":
            before = brace - 1
            if source.text(before) == ")":
                paren = source.partner[before]
                if source.is_name(paren - 1):
                    found.append((paren - 1, paren))
            elif source.is_name(before):
                found.append((before, None))
        brace = source.parent[brace]
    return found


def _aligned(source: Source, index: int, layouts: list[tuple[int, int | None]]) -> bool:
    """Whether the call at ``index``, or the arguments of its layouts, use ``.align(``."""
    ranges = [(index, source.partner[index + 1])]
    ranges += [(paren, source.partner[paren]) for _, paren in layouts if paren is not None]
    return any(
        source.text(cursor) == "align"
        and source.text(cursor - 1) in (".", "?.")
        and source.text(cursor + 1) == "("
        for start, end in ranges
        for cursor in range(start, end)
    )
