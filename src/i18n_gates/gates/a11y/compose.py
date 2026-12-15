"""The Jetpack Compose rules: clipped numbers (A001), fixed heights (A002), erased actions (A003).

Each rule reports only what a reviewer would call a defect: when a site can be read both ways
(a height held in a variable, a number whose origin is unknown), it is left alone. A missed
case costs less than a false alarm, which teaches a team to suspend the rule.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import NamedTuple

from i18n_gates import config
from i18n_gates.gates.a11y import titles
from i18n_gates.gates.a11y.syntax import Argument, Source
from i18n_gates.gates.a11y.tokenizer import Kind
from i18n_gates.model import Finding

_TEXTS = frozenset(("Text", "BasicText"))
_DECLARATIONS = frozenset(("fun", "class", "interface", "object", "val", "var", "typealias"))
_DOTS = frozenset((".", "?."))
#: Jetpack Glance, the app widget toolkit, has a `Text` of its own: it takes no `overflow` and
#: ends a cut line with an ellipsis, so none of the Compose text rules apply to it.
_GLANCE_TEXT = "androidx.glance.text"

# ----------------------------------------------------------------------- A001 detectors

# A printf conversion that renders a number: %d, %,d, %1$d, %.2f, %05.1f. Not %s, which can
# be any text, nor %x or %o, which render identifiers rather than amounts. A letter right
# after the conversion means prose ("50%discount"), not a format; `%%` is removed first.
_PRINTF_NUMBER = re.compile(r"%(?:[1-9]\d*\$)?[-+0,(#]*\d*(?:\.\d+)?[df](?![A-Za-z])")
# The formatters of the JDK and ICU: their only output is a number.
_FORMATTERS = frozenset(
    ("NumberFormat", "DecimalFormat", "CompactDecimalFormat", "NumberFormatter")
)
# What an app calls its own number formatting: formatPrice(…), formattedBalance. A name that
# says it formats an amount is read at its word; any other helper is not guessed at.
_FORMATTING_NAME = re.compile(
    r"format(?:ted)?(?:Number|Currency|Price|Amount|Money|Balance|Decimal|Percent|Percentage)s?"
)

# ---------------------------------------------------------------------------- A002 data

#: Layouts whose content lambda holds their children, and that a fixed height can clip.
CONTAINERS = frozenset((
    "Box", "BoxWithConstraints", "Row", "Column", "Surface", "Card", "ElevatedCard",
    "OutlinedCard", "Button", "OutlinedButton", "TextButton", "ElevatedButton",
    "FilledTonalButton",
))  # fmt: skip
#: Above this height (dp), a layout holds two lines of text at the largest font scale, and is
#: most often a banner or a card sized for its picture: its text is not what the height cuts.
CONTAINER_HEIGHT_LIMIT = 96
#: A layout longer than this (lines) is a screen, whose height says nothing of the text in it.
LAYOUT_LINES = 40
_HEIGHTS = frozenset(("height", "requiredHeight"))
_SIZES = frozenset(("size", "requiredSize"))
_HEIGHT_SETTERS = _HEIGHTS | _SIZES
_SIZED = _TEXTS | CONTAINERS

# ---------------------------------------------------------------------------- A003 data

#: Modifiers that give a node an action.
INTERACTIVE_MODIFIERS = frozenset(
    ("clickable", "combinedClickable", "toggleable", "selectable", "triStateToggleable")
)
#: Composables that are actions in themselves.
INTERACTIVE_COMPOSABLES = frozenset((
    "Button", "IconButton", "FilledIconButton", "FilledTonalIconButton", "OutlinedIconButton",
    "IconToggleButton", "FilledIconToggleButton", "FilledTonalIconToggleButton",
    "OutlinedIconToggleButton", "TextButton", "OutlinedButton", "ElevatedButton",
    "FilledTonalButton", "FloatingActionButton", "SmallFloatingActionButton",
    "LargeFloatingActionButton", "ExtendedFloatingActionButton", "Switch", "Checkbox",
    "TriStateCheckbox", "RadioButton", "Slider", "RangeSlider", "TextField", "OutlinedTextField",
    "BasicTextField", "Chip", "AssistChip", "FilterChip", "InputChip", "SuggestionChip",
    "ElevatedAssistChip", "ElevatedFilterChip", "ElevatedSuggestionChip", "NavigationBarItem",
    "NavigationRailItem", "NavigationDrawerItem", "BottomNavigationItem", "Tab", "LeadingIconTab",
    "DropdownMenuItem", "SegmentedButton", "ClickableText",
))  # fmt: skip
#: Parameters that hand a composable an action; ``null`` hands it none.
ACTION_PARAMETERS = frozenset(
    ("onClick", "onLongClick", "onDoubleClick", "onCheckedChange", "onValueChange")
)
#: Values that hand a composable no action: none, or a lambda that does nothing.
_NO_ACTION = (("null",), ("{", "}"))
#: Semantics properties that declare an action inside a semantics block.
SEMANTIC_ACTIONS = frozenset((
    "onClick", "onLongClick", "customActions", "setProgress", "scrollBy", "scrollToIndex",
    "setText", "setSelection", "performImeAction", "onImeAction", "expand", "collapse",
    "dismiss", "pageUp", "pageDown", "pageLeft", "pageRight", "copyText", "cutText",
    "pasteText", "insertTextAtCursor",
))  # fmt: skip
#: Semantics properties that take a node out of the accessibility tree on purpose.
HIDING = frozenset(("hideFromAccessibility", "invisibleToUser"))


class Options(NamedTuple):
    """What the configuration adds to the Compose rules."""

    hero: tuple[re.Pattern[str], ...] = ()
    style: tuple[re.Pattern[str], ...] = ()
    metrics: tuple[re.Pattern[str], ...] = ()
    actions: frozenset[str] = frozenset()
    overlay: config.TitleOverlay | None = None


NO_OPTIONS = Options()


def check(
    source: Source, numeric: tuple[re.Pattern[str], ...], options: Options = NO_OPTIONS
) -> Iterator[Finding]:
    """Run the Compose rules on a Kotlin source."""
    yield from _clipped_numbers(source, numeric, options)
    yield from _fixed_heights(source, options.metrics)
    yield from _erased_actions(source, INTERACTIVE_COMPOSABLES | options.actions)
    yield from _middle_truncation(source)
    yield from titles.check(source, options.overlay)


def _calls(source: Source, names: frozenset[str]) -> Iterator[int]:
    """The calls of ``names``: a name followed by ``(`` that is not being declared."""
    for index, token in enumerate(source.tokens):
        if (
            token.kind is Kind.NAME
            and token.text in names
            and source.text(index + 1) == "("
            and source.text(index - 1) not in _DECLARATIONS
            # `fun Receiver.Text(`
            and not (source.text(index - 1) == "." and source.text(index - 3) == "fun")
        ):
            yield index


def _named(arguments: list[Argument]) -> dict[str, Argument]:
    return {argument.label: argument for argument in arguments if argument.label is not None}


def _text_argument(arguments: list[Argument]) -> Argument | None:
    """The ``text`` argument of ``Text``: named, or else the first, positional one."""
    named = _named(arguments)
    if "text" in named:
        return named["text"]
    if arguments and arguments[0].label is None:
        return arguments[0]
    return None


# ----------------------------------------------------------------------------- A001


def _compose_texts(source: Source) -> Iterator[int]:
    """The ``Text`` and ``BasicText`` calls that are Compose's, not Glance's."""
    glance = _text_is_glance(source)
    for index in _calls(source, _TEXTS):
        if source.text(index) == "Text" and (glance or _qualified_glance(source, index)):
            continue
        yield index


def _clipped_numbers(
    source: Source, numeric: tuple[re.Pattern[str], ...], options: Options
) -> Iterator[Finding]:
    for index in _compose_texts(source):
        arguments = source.arguments(index + 1)
        named = _named(arguments)
        is_hero = bool(options.hero) and _matches_call(source, index, options.hero)
        style = named.get("style")
        is_amount = is_hero or (
            style is not None
            and any(
                pattern.search(source.code(style.start, style.end)) for pattern in options.style
            )
        )
        if is_hero and _is_one_line(source, named) and "autoSize" not in named:
            yield source.finding(
                "A001",
                "the hero amount is limited to maxLines = 1 without autoSize: it ends with an "
                "ellipsis before it has shrunk at all; add autoSize = TextAutoSize.StepBased()",
                index,
            )
        clip = _clip(source, arguments)
        text = _text_argument(arguments)
        if clip is None or text is None or not (is_amount or _is_numeric(source, text, numeric)):
            continue
        yield source.finding(
            "A001",
            f"numeric text is clipped ({clip}): at a large font size it shows a cut, wrong "
            "number without any sign; let it wrap, or end it with overflow = "
            "TextOverflow.Ellipsis",
            index,
        )


def _imports(source: Source) -> Iterator[tuple[str, str | None]]:
    """The imports of a Kotlin file: the dotted path (``a.b.*`` for a star) and its alias."""
    tokens = source.tokens
    for index, token in enumerate(tokens):
        if token.kind is not Kind.NAME or token.text != "import" or source.text(index - 1) == ".":
            continue
        parts = [source.text(index + 1)]
        cursor = index + 2
        while source.text(cursor) == "." and (
            source.is_name(cursor + 1) or source.text(cursor + 1) == "*"
        ):
            parts.append(source.text(cursor + 1))
            cursor += 2
        alias = source.text(cursor + 1) if source.text(cursor) == "as" else None
        yield ".".join(parts), alias


def _text_is_glance(source: Source) -> bool:
    """Whether a plain ``Text`` call in this file is Glance's, by Kotlin's import rules.

    An explicit import of a ``Text`` (unaliased) decides; without one, a star import of
    Glance's text package does, unless a Compose package is star-imported too.
    """
    explicit: str | None = None
    stars: set[str] = set()
    for path, alias in _imports(source):
        package, _, name = path.rpartition(".")
        if name == "Text" and alias is None:
            explicit = package
        elif name == "*":
            stars.add(package)
    if explicit is not None:
        return explicit == _GLANCE_TEXT
    compose = any(package.startswith("androidx.compose.") for package in stars)
    return _GLANCE_TEXT in stars and not compose


def _matches_call(source: Source, index: int, patterns: tuple[re.Pattern[str], ...]) -> bool:
    """Whether a pattern matches anywhere in the call at ``index``, strings and comments aside."""
    code = source.code(index, source.partner[index + 1] + 1)
    return any(pattern.search(code) for pattern in patterns)


def _is_one_line(source: Source, named: dict[str, Argument]) -> bool:
    max_lines = named.get("maxLines")
    return max_lines is not None and source.texts(max_lines.start, max_lines.end) == ("1",)


def _qualified_glance(source: Source, index: int) -> bool:
    """Whether the call at ``index`` is written ``androidx.glance.text.Text(``."""
    qualifier = [source.text(index - offset) for offset in (6, 5, 4, 3, 2, 1)]
    return qualifier == ["androidx", ".", "glance", ".", "text", "."]


def _clip(source: Source, arguments: list[Argument]) -> str | None:
    """How a ``Text`` call clips its text, or ``None`` when it wraps or ellipsizes.

    ``autoSize`` does not save it: below its smallest size, the text overflows like any other,
    clipped unless ``overflow`` says otherwise.
    """
    named = _named(arguments)
    overflow = named.get("overflow")
    if overflow is not None and source.texts(overflow.start, overflow.end) not in (
        ("TextOverflow", ".", "Clip"),
        ("Clip",),
    ):
        return None
    clip = "TextOverflow.Clip" if overflow is not None else "the default TextOverflow.Clip"
    if "autoSize" in named:
        clip += ", which autoSize keeps below its smallest size"
    max_lines = named.get("maxLines")
    lines = source.texts(max_lines.start, max_lines.end) if max_lines is not None else None
    soft_wrap = named.get("softWrap")
    if lines == ("1",):
        return f"maxLines = 1 with {clip}"
    if soft_wrap is not None and source.texts(soft_wrap.start, soft_wrap.end) == ("false",):
        return f"softWrap = false with {clip}"
    if overflow is not None and lines is not None and lines != ("Int", ".", "MAX_VALUE"):
        return f"maxLines = {''.join(lines)} with {clip}"
    return None


def _is_numeric(source: Source, text: Argument, numeric: tuple[re.Pattern[str], ...]) -> bool:
    """Whether the ``text`` argument of a ``Text`` call is a formatted number."""
    code = source.code(text.start, text.end)
    if any(pattern.search(code) for pattern in numeric):
        return True
    tokens = source.tokens[text.start : text.end]
    formats = False
    printf = False
    for offset, token in enumerate(tokens):
        if token.kind is Kind.NAME:
            if token.text in _FORMATTERS or _FORMATTING_NAME.fullmatch(token.text):
                return True
            # String.format(…), "%.2f".format(…), java.lang.String.format(…)
            if token.text == "format" and source.text(text.start + offset + 1) == "(":
                formats = True
        elif token.kind is Kind.STRING and _PRINTF_NUMBER.search(token.text.replace("%%", "")):
            printf = True
    # A numeric conversion only renders a number once formatted; shown as is, "%d" is text.
    return formats and printf


# ----------------------------------------------------------------------------- A002


def _modifiers(source: Source, arguments: list[Argument]) -> Iterator[Argument]:
    """The modifier arguments of a call: named ``modifier``, or a ``Modifier…`` chain."""
    for argument in arguments:
        if argument.label == "modifier" or (
            argument.label is None and source.text(argument.start) in ("Modifier", "modifier")
        ):
            yield argument


def _fixed_heights(source: Source, metrics: tuple[re.Pattern[str], ...]) -> Iterator[Finding]:
    for index in _calls(source, _SIZED):
        paren = index + 1
        arguments = source.arguments(paren)
        name = source.text(index)
        if name in _TEXTS:
            text = _text_argument(arguments)
            if text is not None and source.is_glyph(text.start, text.end):
                continue
            fixed = _fixed_height(source, arguments, metrics, container=False)
            if fixed is not None:
                anchor, call, _value, _by_metric = fixed
                yield source.finding(
                    "A002",
                    f"{name} has a fixed height ({call}): a large font "
                    "size cuts the text off; give it a minimum height instead "
                    f"(heightIn(min = …)), or none",
                    anchor,
                )
            continue
        lambdas = source.closures_after(source.partner[paren])
        if not lambdas:
            continue
        fixed = _fixed_height(source, arguments, metrics, container=True)
        if fixed is None:
            continue
        anchor, call, value, by_metric = fixed
        # A height read from a configured metric is no number: no height limit applies, and
        # the text may sit anywhere in a layout that is still a row or a card, not a screen.
        holds_text = (
            _nested_text(source, lambdas[0][1])
            if by_metric
            else _direct_text(source, lambdas[0][1]) is not None
        )
        if not holds_text:
            continue
        yield source.finding(
            "A002",
            f"{name} has a fixed height ({call}) and holds a Text: a large font size cuts "
            f"the text off; give it a minimum height instead (heightIn(min = {value}))",
            anchor,
        )


def _direct_text(source: Source, brace: int) -> int | None:
    """The first ``Text`` call that is a direct child of a content lambda, glyphs aside."""
    for call in source.direct_calls(brace, control=True):
        if source.text(call) in _TEXTS and source.text(call + 1) == "(":
            text = _text_argument(source.arguments(call + 1))
            if text is None or not source.is_glyph(text.start, text.end):
                return call
    return None


def _nested_text(source: Source, brace: int) -> bool:
    """Whether a content lambda of at most :data:`LAYOUT_LINES` lines holds a ``Text`` call."""
    first, last = source.tokens[brace], source.tokens[source.partner[brace]]
    if last.line - first.line > LAYOUT_LINES:
        return False
    return any(
        source.text(call) in _TEXTS
        and source.text(call + 1) == "("
        and not _is_glyph_text(source, call)
        for call in range(brace + 1, source.partner[brace])
        if source.is_name(call)
    )


def _is_glyph_text(source: Source, call: int) -> bool:
    text = _text_argument(source.arguments(call + 1))
    return text is not None and source.is_glyph(text.start, text.end)


def _fixed_height(
    source: Source,
    arguments: list[Argument],
    metrics: tuple[re.Pattern[str], ...],
    *,
    container: bool,
) -> tuple[int, str, str, bool] | None:
    """The first modifier that fixes the height: its name, call, value, and whether by metric.

    A dp literal (``48.dp``, ``40.dp + 8.dp``) is fixed, and so is a height whose code matches
    one of the ``fixed-metrics`` patterns. Any other height: a height held in a
    variable, read from a resource (a ``sp`` dimension scales with the font) or derived from
    the text (``with(LocalDensity.current) { 20.sp.toDp() }``) is not reported. A layout's
    square ``size(…)`` is an avatar, an icon or a badge, sized on purpose; only a size with
    a separate height, ``size(width, height)``, counts there.
    """
    for modifier in _modifiers(source, arguments):
        for link in source.chain_after(modifier.start):
            name = source.text(link.name)
            if link.paren is None or name not in _HEIGHT_SETTERS:
                continue
            height = _height_argument(name, source.arguments(link.paren), container=container)
            if height is None:
                continue
            literal = _is_dp_literal(source, height)
            by_metric = not literal and any(
                pattern.search(source.code(height.start, height.end)) for pattern in metrics
            )
            if not literal and not by_metric:
                continue
            if literal and container and not _within_limit(source, height):
                continue
            call = source.excerpt(link.name, source.partner[link.paren] + 1)
            return link.name, call, source.excerpt(height.start, height.end), by_metric
    return None


def _height_argument(name: str, arguments: list[Argument], *, container: bool) -> Argument | None:
    """The argument of ``height(…)`` or ``size(…)`` that sets the height, if one does."""
    named = _named(arguments)
    if "height" in named:
        return named["height"]
    positional = [argument for argument in arguments if argument.label is None]
    if name in _SIZES and len(positional) == 2:
        return positional[1]
    if len(positional) == 1 and (name in _HEIGHTS or not container):
        return positional[0]
    return None


def _is_dp_literal(source: Source, value: Argument) -> bool:
    """Whether a value is dp literals and arithmetic only: ``48.dp``, ``(40 + 8).dp``."""
    texts = source.texts(value.start, value.end)
    if "dp" not in texts:
        return False
    for offset, token in enumerate(source.tokens[value.start : value.end]):
        previous = texts[offset - 1] if offset else ""
        if token.kind is Kind.NUMBER or token.text in ("+", "-", "*", "/", "(", ")", "."):
            continue
        if token.text == "dp" and previous == ".":
            continue
        return False
    return True


def _within_limit(source: Source, value: Argument) -> bool:
    """Whether a single ``N.dp`` literal is at most :data:`CONTAINER_HEIGHT_LIMIT`."""
    texts = source.texts(value.start, value.end)
    if len(texts) != 3:
        return False
    try:
        return float(texts[0].replace("_", "")) <= CONTAINER_HEIGHT_LIMIT
    except ValueError:  # `0x30.dp`, `48f.dp`: rare enough to leave alone
        return False


# ----------------------------------------------------------------------------- A003


def _erased_actions(source: Source, composables: frozenset[str]) -> Iterator[Finding]:
    for index, token in enumerate(source.tokens):
        if (
            token.text != "clearAndSetSemantics"
            or token.kind is not Kind.NAME
            or source.text(index - 1) not in _DOTS
            or source.text(index + 1) != "{"
        ):
            continue
        block = index + 1
        inside = {source.text(inner) for inner in range(block + 1, source.partner[block])}
        # An empty block, or one that hides the node, removes it from the accessibility tree
        # on purpose: its action is offered elsewhere (a row, a duplicate button), or is
        # decorative. A block that re-declares an action keeps it.
        if not inside or inside & (SEMANTIC_ACTIONS | HIDING):
            continue
        finding = _erasure(source, index, composables)
        if finding is not None:
            yield finding


def _erasure(source: Source, index: int, composables: frozenset[str]) -> Finding | None:
    """The action a ``clearAndSetSemantics`` at ``index`` erases, as a finding, if any."""
    root = source.chain_root(index - 1)
    links = source.chain_after(source.expression_end(root))
    position = next((number for number, link in enumerate(links) if link.name == index), None)
    if position is None:
        return None  # a receiver this reading does not follow, such as `items[0].modifier`
    # Compose applies a node's semantics from the last modifier to the first, and the clear
    # discards what it has gathered so far: an action after it in the chain is erased, one
    # before it survives.
    erased = next(
        (
            source.text(link.name)
            for link in links[position + 1 :]
            if source.text(link.name) in INTERACTIVE_MODIFIERS
        ),
        None,
    )
    if erased is not None:
        return source.finding(
            "A003",
            f"clearAndSetSemantics comes before .{erased} in this chain and erases its "
            f"action: screen readers cannot activate the node; move it after .{erased}, or "
            "re-declare the action (onClick(…)) in the block",
            index,
        )
    if any(source.text(link.name) in INTERACTIVE_MODIFIERS for link in links[:position]):
        return None  # the node keeps its own action, which is what a screen reader activates
    return _erased_through_call(source, index, root, source.link_end(links[-1]), composables)


def _erased_through_call(
    source: Source, index: int, root: int, end: int, composables: frozenset[str]
) -> Finding | None:
    """The action erased on the composable a modifier chain from ``root`` to ``end`` is given."""
    paren = source.enclosing_call(root)
    if paren is None:
        return None
    own = next((argument for argument in source.arguments(paren) if argument.start == root), None)
    if own is None or own.end != end + 1:
        return None  # the chain is part of a larger expression: what it ends up on is unknown
    callee = paren - 1
    name = source.text(callee)
    if _is_interactive_call(source, callee, composables):
        return source.finding(
            "A003",
            f"clearAndSetSemantics erases the action of {name}: screen readers can focus it "
            "but not activate it; re-declare the action (onClick(…)) in the block, or use "
            "semantics { … } instead",
            index,
        )
    close = source.partner[paren]
    regions = [(paren + 1, own.first), (own.end, close)]
    regions.extend((brace, source.partner[brace]) for _, brace in source.closures_after(close))
    marker = next(
        (
            inner
            for start, stop in regions
            for inner in range(start, stop)
            if _is_action(source, inner, composables)
        ),
        None,
    )
    if marker is None:
        return None
    return source.finding(
        "A003",
        f"clearAndSetSemantics erases the action of {_describe(source, marker, composables)} "
        f"inside {name}: screen readers cannot reach it; "
        "re-declare it (onClick(…), customActions) in the block, or use "
        "semantics(mergeDescendants = true)",
        index,
    )


def _is_interactive_call(source: Source, callee: int, composables: frozenset[str]) -> bool:
    """Whether a call is an action: an interactive composable, or one handed an action."""
    arguments = source.arguments(callee + 1)
    for argument in arguments:
        value = source.texts(argument.start, argument.end)
        if value in _NO_ACTION and (argument.label is None or argument.label in ACTION_PARAMETERS):
            # `Switch(checked, onCheckedChange = null)`: a toggle that its parent operates.
            return False
    if source.text(callee) in composables:
        return True
    return any(argument.label in ACTION_PARAMETERS for argument in arguments)


def _is_action(source: Source, index: int, composables: frozenset[str]) -> bool:
    """Whether the token at ``index`` starts an interactive element.

    An interactive composable that is given an action, an interactive modifier, or an
    action parameter (``onClick = …``) that is not ``null`` nor an empty lambda.
    """
    token = source.tokens[index]
    after = source.text(index + 1)
    if token.kind is not Kind.NAME:
        return False
    if token.text in composables and after in ("(", "{"):
        return after == "{" or _is_interactive_call(source, index, composables)
    if token.text in INTERACTIVE_MODIFIERS:
        return source.text(index - 1) in _DOTS
    return (
        token.text in ACTION_PARAMETERS
        and after == "="
        and source.text(index - 1) not in ("val", "var")
        and source.texts(index + 2, index + 4) not in (("null", ","), ("null", ")"), ("{", "}"))
    )


def _describe(source: Source, marker: int, composables: frozenset[str]) -> str:
    """How a message names an interactive element: ``.clickable``, ``Switch``, ``Row(onClick)``."""
    name = source.text(marker)
    if name in INTERACTIVE_MODIFIERS:
        return f".{name}"
    if name in composables:
        return name
    paren = source.enclosing_call(marker)
    if paren is None:
        return f"{name} ="
    return f"{source.text(paren - 1)}({name} = …)"


# ----------------------------------------------------------------------------- A006


def _middle_truncation(source: Source) -> Iterator[Finding]:
    """Report a ``Text`` limited to one line that is cut in the middle.

    An identifier (a name, an address) cut with ``TextOverflow.MiddleEllipsis`` on a single
    line keeps its two ends at a large font scale, and nothing between them.
    """
    for index in _compose_texts(source):
        named = _named(source.arguments(index + 1))
        overflow = named.get("overflow")
        if (
            overflow is not None
            and _is_one_line(source, named)
            and source.texts(overflow.start, overflow.end)[-1] == "MiddleEllipsis"
        ):
            yield source.finding(
                "A006",
                "maxLines = 1 with TextOverflow.MiddleEllipsis: at large font scales only the "
                "two ends of the text remain; let the line count follow the font scale",
                index,
            )
