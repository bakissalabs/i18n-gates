"""The SwiftUI rules: A002, A004, A005, A006 and A007.

Fixed heights on text (A002), fixed font sizes (A004), symbols in a fixed width (A005),
identifiers cut in the middle on one line (A006) and overlaid titles (A007).

As in Compose, a site is reported only when it is a defect on any reading: a height or a size
whose value scales, or cannot be told, is left alone.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator

from i18n_gates import config
from i18n_gates.gates.a11y import titles
from i18n_gates.gates.a11y.syntax import Argument, Link, Source
from i18n_gates.gates.a11y.tokenizer import Kind
from i18n_gates.model import Finding

_DOTS = frozenset((".", "?."))
_DECLARATIONS = frozenset((
    "func", "init", "struct", "class", "enum", "extension", "protocol", "typealias", "case",
    "let", "var", "actor",
))  # fmt: skip
#: Views whose own content is text.
TEXT_VIEWS = frozenset(("Text", "Label", "TextField", "SecureField"))
#: Stacks whose closure lays out their children.
STACKS = frozenset(("HStack", "VStack", "ZStack"))
#: Above this height (points), a stack holds two lines of text at the largest Dynamic Type
#: sizes, and is most often a banner or a card sized for its picture.
STACK_HEIGHT_LIMIT = 96
_FRAMED = TEXT_VIEWS | STACKS | {"Button"}
_NOT_A_VIEW = _DECLARATIONS | _DOTS
#: Views that show text; ``Button`` only with a title, which is checked apart.
_TEXTUAL = frozenset((
    "Text", "Label", "TextField", "SecureField", "TextEditor", "Toggle", "Link", "Menu",
    "Picker", "Stepper", "DatePicker",
))  # fmt: skip
#: Names whose presence in a value means it follows the user's text size.
_SCALING = frozenset(("scaledValue", "UIFontMetrics", "dynamicTypeSize", "sizeCategory"))
#: Modifiers after which a fixed frame no longer truncates the text, or the text is not shown.
_FITTING = frozenset(("minimumScaleFactor", "dynamicTypeSize", "hidden"))
_SWIFT_MODIFIERS = frozenset((
    "private", "fileprivate", "internal", "public", "open", "static", "nonisolated", "lazy",
))  # fmt: skip


def check(
    source: Source,
    fixed_metrics: tuple[re.Pattern[str], ...] = (),
    overlay: config.TitleOverlay | None = None,
) -> Iterator[Finding]:
    """Run the SwiftUI rules on a Swift source."""
    scaled = _scaled_metrics(source)
    constants = _constants(source)
    yield from _fixed_heights(source, scaled, constants)
    yield from _fixed_fonts(source, scaled, constants)
    yield from _symbols_in_fixed_width(source, scaled, constants, fixed_metrics)
    yield from _middle_truncation(source)
    yield from titles.check(source, overlay)


def _named(arguments: list[Argument]) -> dict[str, Argument]:
    return {argument.label: argument for argument in arguments if argument.label is not None}


# ------------------------------------------------------------------------ declarations


def _scaled_metrics(source: Source) -> frozenset[str]:
    """The properties declared ``@ScaledMetric`` in the file: their value follows Dynamic Type."""
    names: set[str] = set()
    for index, token in enumerate(source.tokens):
        if token.text != "ScaledMetric" or source.text(index - 1) != "@":
            continue
        cursor = index + 1
        while True:
            if source.text(cursor) == "(":
                cursor = source.partner[cursor] + 1
            elif source.text(cursor) == "@" and source.is_name(cursor + 1):
                cursor += 2
            elif source.text(cursor) in _SWIFT_MODIFIERS:
                cursor += 1
            else:
                break
        if source.text(cursor) in ("var", "let") and source.is_name(cursor + 1):
            names.add(source.text(cursor + 1))
    return frozenset(names)


def _constants(source: Source) -> dict[str, float]:
    """The ``let name: CGFloat = 44`` constants of the file, by name.

    A name that is declared twice, or that also labels an argument or a parameter
    (``height: height``), may refer to something else at the site, and is left out.
    """
    declared: dict[str, list[float | None]] = {}
    labels: dict[str, int] = {}
    tokens = source.tokens
    for index, token in enumerate(tokens):
        if token.kind is not Kind.NAME:
            continue
        if source.text(index + 1) == ":":
            labels[token.text] = labels.get(token.text, 0) + 1
        if token.text not in ("let", "var") or not source.is_name(index + 1):
            continue
        name = source.text(index + 1)
        cursor = index + 2
        if source.text(cursor) == ":" and source.is_name(cursor + 1):
            labels[name] = labels.get(name, 0) - 1  # its own type annotation
            cursor += 2
        value = None
        number = cursor + 1
        if (
            token.text == "let"
            and source.text(cursor) == "="
            and number < len(tokens)
            and tokens[number].kind is Kind.NUMBER
            and (
                number + 1 == len(tokens)
                or tokens[number + 1].line != tokens[number].line
                or tokens[number + 1].text in (";", "}")
            )
        ):
            value = _number(tokens[number].text)
        declared.setdefault(name, []).append(value)
    return {
        name: values[0]
        for name, values in declared.items()
        if len(values) == 1 and values[0] is not None and labels.get(name, 0) <= 0
    }


def _number(text: str) -> float | None:
    try:
        return float(text.replace("_", ""))
    except ValueError:  # hexadecimal and other forms no height is written in
        return None


def _fixed_value(
    source: Source, value: Argument, scaled: frozenset[str], constants: dict[str, float]
) -> float | None:
    """The fixed number a value stands for, ``inf`` when fixed but not a single number.

    ``None`` when the value scales or cannot be told: a ``@ScaledMetric`` property, a
    geometry (``proxy.size.height``), a parameter.
    """
    texts = source.texts(value.start, value.end)
    if any(text in scaled or text in _SCALING for text in texts):
        return None
    if source.is_literal_number(value.start, value.end):
        return _number(texts[0]) if len(texts) == 1 else math.inf
    # `rowHeight`, `Layout.rowHeight`, `Self.rowHeight`: a constant of this file.
    if (
        texts[-1] in constants
        and all(text == "." for text in texts[1::2])
        and all(source.is_name(value.start + offset) for offset in range(0, len(texts), 2))
    ):
        return constants[texts[-1]]
    return None


# ----------------------------------------------------------------------------- A002


def _fixed_heights(
    source: Source, scaled: frozenset[str], constants: dict[str, float]
) -> Iterator[Finding]:
    for index, token in enumerate(source.tokens):
        name = token.text
        if (
            token.kind is not Kind.NAME
            or name not in _FRAMED
            or source.text(index - 1) in _NOT_A_VIEW
        ):
            continue
        end = _holds_text(source, index, scaled, constants)
        if end is None:
            continue
        links = source.chain_after(end)
        if name in TEXT_VIEWS and not _text_grows(source, links, scaled, constants):
            continue
        found = _frame_height(source, links, scaled, constants, icon=name == "Label")
        if found is None:
            continue
        anchor, spelled, value = found
        what = f"{name} has a fixed height (.frame(height: {spelled}))"
        if name in STACKS:
            if value > STACK_HEIGHT_LIMIT:
                continue
            what += " and holds text"
        yield source.finding(
            "A002",
            f"{what}: at large Dynamic Type sizes the text is truncated; use "
            "frame(minHeight:) instead, or a @ScaledMetric height",
            anchor,
        )


def _holds_text(
    source: Source, index: int, scaled: frozenset[str], constants: dict[str, float]
) -> int | None:
    """Where the view at ``index`` ends, if it shows text."""
    name = source.text(index)
    paren = index + 1 if source.text(index + 1) == "(" else None
    end = _view_end(source, index)
    arguments = source.arguments(paren) if paren is not None else []
    positional = [argument for argument in arguments if argument.label is None]
    title = positional[0] if positional else None
    if name in TEXT_VIEWS or (name == "Button" and title is not None):
        if paren is None or (title is not None and source.is_glyph(title.start, title.end)):
            return None
        return end
    closed = source.partner[paren] if paren is not None else index
    content = _content_closure(name, arguments, source.closures_after(closed))
    if content is None:
        return None
    outer = source.chain_after(end)
    for call in source.direct_calls(content, control=False):
        child = source.text(call)
        if child not in ("Text", "Label") or source.text(call + 1) != "(":
            continue
        links = source.chain_after(_view_end(source, call))
        if child == "Label" and _icon_only(source, [*links, *outer]):
            continue  # its style, or the one the view passes down, shows the icon alone
        if _text_grows(source, links, scaled, constants):
            return end
    return None


def _view_end(source: Source, index: int) -> int:
    """The last token of the view built at ``index``: its arguments and trailing closures."""
    end = source.partner[index + 1] if source.text(index + 1) == "(" else index
    closures = source.closures_after(end)
    return source.partner[closures[-1][1]] if closures else end


def _content_closure(
    name: str, arguments: list[Argument], closures: list[tuple[str | None, int]]
) -> int | None:
    """The closure that holds a stack's children, or a button's label."""
    if not closures:
        return None
    if name in STACKS:
        return closures[0][1]
    labelled = dict(closures)
    if "label" in labelled:
        return labelled["label"]
    if "action" in _named(arguments):
        return closures[0][1]
    return None  # `Button { action }`: the only closure is the action


def _text_grows(
    source: Source, links: list[Link], scaled: frozenset[str], constants: dict[str, float]
) -> bool:
    """Whether the text a chain applies to grows with Dynamic Type and is shown.

    Not when it shrinks to fit (``minimumScaleFactor``), caps its size (``dynamicTypeSize``),
    is hidden (a spacer made of text), or has a fixed font, which A004 reports itself.
    """
    for link in links:
        name = source.text(link.name)
        if name in _FITTING or (name == "font" and _fixed_font_in(source, link, scaled, constants)):
            return False
    return True


def _frame_height(
    source: Source,
    links: list[Link],
    scaled: frozenset[str],
    constants: dict[str, float],
    *,
    icon: bool,
) -> tuple[int, str, float] | None:
    """The first ``.frame(height:)`` of a chain that fixes the height of the text, if any.

    With ``icon``, a ``Label`` framed in a fixed width as well, or styled ``.iconOnly``, shows
    its icon alone: it holds no text to truncate. The style reaches the label through the
    environment, wherever it lies in the chain; the innermost ``labelStyle`` wins.
    """
    if icon and _icon_only(source, links):
        return None
    for link in links:
        name = source.text(link.name)
        if name == "fixedSize":
            # The text takes its full height and overflows the frame instead of truncating.
            return None
        if name != "frame" or link.paren is None:
            continue
        named = _named(source.arguments(link.paren))
        height = named.get("height")
        if height is None or "minHeight" in named or (icon and "width" in named):
            continue
        value = _fixed_value(source, height, scaled, constants)
        if value is not None:
            return link.name, source.excerpt(height.start, height.end), value
    return None


def _icon_only(source: Source, links: list[Link]) -> bool:
    """Whether the innermost ``labelStyle`` of a chain is ``.iconOnly``."""
    style = next((link for link in links if source.text(link.name) == "labelStyle"), None)
    if style is None:
        return False
    texts = _link_texts(source, style)
    return "iconOnly" in texts or "IconOnlyLabelStyle" in texts


def _link_texts(source: Source, link: Link) -> tuple[str, ...]:
    if link.paren is None:
        return ()
    return source.texts(link.paren + 1, source.partner[link.paren])


def _fixed_font_in(
    source: Source, link: Link, scaled: frozenset[str], constants: dict[str, float]
) -> bool:
    """Whether a ``.font(…)`` link sets a size that does not scale."""
    if link.paren is None:
        return False
    return any(
        _fixed_system(source, index, scaled, constants) is not None
        or _fixed_custom(source, index) is not None
        for index in range(link.paren + 1, source.partner[link.paren])
    )


# ----------------------------------------------------------------------------- A004


def _fixed_system(
    source: Source, index: int, scaled: frozenset[str], constants: dict[str, float]
) -> Argument | None:
    """The size of a ``.system(size:)`` font at ``index`` that is fixed, if it is one.

    Fixed means a number, or a constant of the file: a size computed from the view's
    geometry, a parameter or a ``@ScaledMetric`` property may well scale.
    """
    if (
        source.text(index) != "system"
        or source.text(index - 1) not in _DOTS
        or source.text(index + 1) != "("
    ):
        return None
    size = _named(source.arguments(index + 1)).get("size")
    if size is None or _fixed_value(source, size, scaled, constants) is None:
        return None
    return size


def _fixed_custom(source: Source, index: int) -> Argument | None:
    """The size of a ``.custom(_, fixedSize:)`` font at ``index``, if it is one."""
    if (
        source.text(index) != "custom"
        or source.text(index - 1) not in _DOTS
        or source.text(index + 1) != "("
    ):
        return None
    return _named(source.arguments(index + 1)).get("fixedSize")


def _fixed_fonts(
    source: Source, scaled: frozenset[str], constants: dict[str, float]
) -> Iterator[Finding]:
    for index in range(len(source.tokens)):
        size = _fixed_system(source, index, scaled, constants)
        if size is not None and not _sizes_a_picture(source, index):
            spelled = source.excerpt(size.start, size.end)
            yield source.finding(
                "A004",
                f".system(size: {spelled}) is a fixed point size: the text ignores Dynamic Type "
                "and stays small for people who enlarge it; use a text style (.body, "
                ".headline), or a @ScaledMetric size",
                index,
            )
        fixed = _fixed_custom(source, index)
        if fixed is not None:
            spelled = source.excerpt(fixed.start, fixed.end)
            yield source.finding(
                "A004",
                f".custom(…, fixedSize: {spelled}) never scales with Dynamic Type; use "
                f".custom(name, size: {spelled}, relativeTo: .body) so it grows with the text",
                index,
            )


#: Modifiers that only apply to an image or an SF Symbol.
_SYMBOL_MODIFIERS = frozenset(
    ("imageScale", "symbolRenderingMode", "symbolVariant", "symbolEffect", "resizable")
)


def _sizes_a_picture(source: Source, system: int) -> bool:
    """Whether a ``.system(size:)`` font at ``system`` sizes an image rather than text.

    ``Image(systemName: "star").font(.system(size: 24))`` sizes an SF Symbol in points: it
    does not grow with Dynamic Type, but it truncates no text either. So does a chain with a
    symbol modifier (``.imageScale``), the icon of a label style (``configuration.icon``), a
    button or a stack whose content is images only, and a glyph such as ``Text("🎉")``.
    """
    paren = source.parent[system]
    if paren is None or source.text(paren - 1) != "font" or source.text(paren - 2) not in _DOTS:
        return False
    root = source.chain_root(paren - 2)
    links = source.chain_after(source.expression_end(root))
    names = [source.text(link.name) for link in links]
    if any(name in _SYMBOL_MODIFIERS for name in names) or (
        source.text(root) == "configuration" and names[:1] == ["icon"]
    ):
        return True
    if source.text(root) == "Text" and source.text(root + 1) == "(":
        arguments = source.arguments(root + 1)
        return bool(arguments) and source.is_glyph(arguments[0].start, arguments[0].end)
    images = False
    for index in range(root, source.expression_end(root) + 1):
        if source.text(index + 1) != "(" or not source.is_name(index):
            continue
        name = source.text(index)
        if name in _TEXTUAL:
            return False
        if name == "Button" and any(a.label is None for a in source.arguments(index + 1)):
            return False
        images = images or name == "Image"
    return images


# ----------------------------------------------------------------------------- A005


def _symbols_in_fixed_width(
    source: Source,
    scaled: frozenset[str],
    constants: dict[str, float],
    fixed_metrics: tuple[re.Pattern[str], ...],
) -> Iterator[Finding]:
    """Report an SF Symbol sized by ``.font`` that sits in a ``.frame(width:)`` that is fixed.

    The symbol grows with the text, its column does not: at large sizes the glyph overflows
    onto the text beside it. Left alone: a ``.resizable()`` symbol, which bends to its frame;
    a square frame, which is a badge the glyph does not command; and a width that scales or
    cannot be told (a parameter, a geometry).
    """
    for index, token in enumerate(source.tokens):
        if (
            token.text != "Image"
            or source.text(index + 1) != "("
            or source.text(index - 1) in _NOT_A_VIEW
            or "systemName" not in _named(source.arguments(index + 1))
        ):
            continue
        links = source.chain_after(source.expression_end(index))
        names = {source.text(link.name) for link in links}
        if "font" not in names or "resizable" in names:
            continue
        widths = _column_widths(source, links)
        if not widths or not all(
            _is_fixed_width(source, width, scaled, constants, fixed_metrics) for width in widths
        ):
            continue
        spelled = source.excerpt(widths[0].start, widths[0].end)
        yield source.finding(
            "A005",
            f"an SF Symbol sized by .font sits in .frame(width: {spelled}): the symbol grows "
            "with Dynamic Type, its column does not, and at large sizes it overflows onto the "
            "text beside it; size the width with a @ScaledMetric",
            index,
        )


def _column_widths(source: Source, links: list[Link]) -> list[Argument]:
    """The ``width:`` of each non-square ``.frame`` of a chain."""
    widths: list[Argument] = []
    for link in links:
        if source.text(link.name) != "frame" or link.paren is None:
            continue
        named = _named(source.arguments(link.paren))
        width = named.get("width")
        height = named.get("height")
        if width is None or (
            height is not None
            and source.texts(width.start, width.end) == source.texts(height.start, height.end)
        ):
            continue
        widths.append(width)
    return widths


def _is_fixed_width(
    source: Source,
    width: Argument,
    scaled: frozenset[str],
    constants: dict[str, float],
    fixed_metrics: tuple[re.Pattern[str], ...],
) -> bool:
    """Whether a width is a number, a constant of the file or a configured fixed metric."""
    if _fixed_value(source, width, scaled, constants) is not None:
        return True
    if any(text in scaled or text in _SCALING for text in source.texts(width.start, width.end)):
        return False
    code = source.code(width.start, width.end)
    return any(pattern.search(code) for pattern in fixed_metrics)


# ----------------------------------------------------------------------------- A006


def _middle_truncation(source: Source) -> Iterator[Finding]:
    """Report ``.truncationMode(.middle)`` on a view limited to ``.lineLimit(1)``.

    An identifier (a name, an address) cut in the middle on a single line keeps its two ends
    at a large text size, and nothing between them: let the line grow with the text size.
    """
    for index, token in enumerate(source.tokens):
        if (
            token.text != "truncationMode"
            or source.text(index - 1) not in _DOTS
            or source.text(index + 1) != "("
            or source.texts(index + 2, source.partner[index + 1])
            not in ((".", "middle"), ("middle",))
        ):
            continue
        root = source.chain_root(index - 1)
        links = source.chain_after(source.expression_end(root))
        one_line = any(
            source.text(link.name) == "lineLimit"
            and link.paren is not None
            and source.texts(link.paren + 1, source.partner[link.paren]) == ("1",)
            for link in links
        )
        if one_line:
            yield source.finding(
                "A006",
                ".truncationMode(.middle) on a view limited to .lineLimit(1): at large text "
                "sizes only the two ends of the text remain; let the line count follow the "
                "text size",
                index,
            )
