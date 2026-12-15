"""The Compose rules on Kotlin snippets: A001, A002, A003."""

from __future__ import annotations

import re

import pytest

from i18n_gates import config
from i18n_gates.gates.a11y import compose
from i18n_gates.gates.a11y.syntax import Source
from i18n_gates.gates.a11y.tokenizer import tokenize


def findings(code: str, numeric: tuple[str, ...] = ()) -> list[str]:
    """Run the Compose rules; render each finding as ``line:column rule message``."""
    source = Source("Main.kt", tokenize(code, "kotlin"), "kotlin")
    patterns = tuple(re.compile(pattern) for pattern in numeric)
    return [
        f"{finding.location.line}:{finding.location.column} {finding.rule} {finding.message}"
        for finding in compose.check(source, patterns)
    ]


def at(code: str, numeric: tuple[str, ...] = ()) -> list[str]:
    """The ``line:column rule`` of each finding."""
    return [" ".join(line.split()[:2]) for line in findings(code, numeric)]


# ----------------------------------------------------------------------------- A001


@pytest.mark.parametrize(
    "text",
    [
        'String.format("%d", count)',
        'String.format(Locale.US, "%,d", count)',
        '"%.2f".format(total)',
        '"Total: %1$d items".format(count)',
        '"%05.1f %%".format(ratio)',
        "NumberFormat.getCurrencyInstance().format(total)",
        'DecimalFormat("#.##").format(total)',
        "CompactDecimalFormat.getInstance(locale, SHORT).format(total)",
        "NumberFormatter.withLocale(locale).format(total).toString()",
        "formatCurrency(total)",
        "money.formatAmount()",
        "item.formattedPrice",
        "formatPercentage(ratio)",
        "buildString { append(formatMoney(total)) }",
    ],
)
def test_numeric_text_is_detected(text: str) -> None:
    assert at(f"Text({text}, maxLines = 1)") == ["1:1 A001"]
    assert at(f"Text(text = {text}, maxLines = 1)") == ["1:1 A001"]


GLANCE_CALL = 'Text("%.2f".format(total), maxLines = 1)\n'


@pytest.mark.parametrize(
    "imports",
    [
        "import androidx.glance.text.Text\n",
        "import androidx.glance.text.*\n",
        "import androidx.compose.material3.*\nimport androidx.glance.text.Text\n",
        "import androidx.glance.text.Text\nimport androidx.compose.ui.text.style.TextOverflow\n",
    ],
)
def test_glance_text_is_not_compose_text(imports: str) -> None:
    # Glance's Text has no overflow parameter and ends a cut line with an ellipsis.
    assert at(imports + GLANCE_CALL) == []


@pytest.mark.parametrize(
    "imports",
    [
        "",
        "import androidx.compose.material3.Text\n",
        "import androidx.glance.text.Text as GlanceText\n",
        "import androidx.glance.text.*\nimport androidx.compose.material3.*\n",
        "import androidx.glance.text.TextStyle\n",
        "import androidx.glance.text.Text\nimport androidx.compose.material3.Text\n",
    ],
)
def test_compose_text_stays_checked_next_to_glance(imports: str) -> None:
    line = imports.count("\n") + 1
    assert at(imports + GLANCE_CALL) == [f"{line}:1 A001"]


def test_qualified_glance_text_is_skipped_and_basic_text_is_not() -> None:
    code = (
        "import androidx.glance.text.Text\n"
        'androidx.glance.text.Text("%.2f".format(total), maxLines = 1)\n'
        'BasicText("%.2f".format(total), maxLines = 1)\n'
    )
    assert at(code) == ["3:1 A001"]
    assert at('androidx.glance.text.Text("%d".format(n), maxLines = 1)') == []


@pytest.mark.parametrize(
    "text",
    [
        "userName",
        '"%d items"',
        '"%s".format(name)',
        '"%x".format(id)',
        '"50%discount".format(name)',
        '"100%% %s".format(name)',
        "count.toString()",
        '"$count"',
        "stringResource(R.string.balance, total)",
        "formatter.format(total)",
        "formatDate(date)",
    ],
)
def test_other_text_is_not_numeric(text: str) -> None:
    assert at(f"Text({text}, maxLines = 1)") == []


def test_numeric_text_is_read_from_the_text_argument_only() -> None:
    assert at('Text(style = s, text = "%d".format(n), maxLines = 1)') == ["1:1 A001"]
    assert at("Text(modifier = Modifier.semantics { d = formatPrice(p) }, maxLines = 1)") == []
    assert at("Text(name, Modifier.semantics { d = formatPrice(p) }, maxLines = 1)") == []
    assert at("Text()") == []


def test_configured_numeric_text_searches_code_only() -> None:
    assert at("Text(money(total), maxLines = 1)", (r"\bmoney\(",)) == ["1:1 A001"]
    assert at('Text("money(total)", maxLines = 1)', (r"\bmoney\(",)) == []
    assert at('Text("${money(total)} left", maxLines = 1)', (r"\bmoney\(",)) == ["1:1 A001"]


def test_maxlines_without_spaces_is_seen() -> None:
    assert at('Text("%d".format(n),maxLines=1)') == ["1:1 A001"]
    assert at('Text("%d".format(n), maxLines\n    =\n    1)') == ["1:1 A001"]


def test_explicit_textoverflow_clip_is_reported() -> None:
    assert at('Text("%d".format(n), maxLines = 1, overflow = TextOverflow.Clip)') == ["1:1 A001"]
    assert at('Text("%d".format(n), maxLines = 3, overflow = TextOverflow.Clip)') == ["1:1 A001"]
    assert at('Text("%d".format(n), maxLines = 1, overflow = Clip)') == ["1:1 A001"]
    assert at('Text("%d".format(n), softWrap = false, overflow = TextOverflow.Clip)') == [
        "1:1 A001"
    ]


@pytest.mark.parametrize(
    "arguments",
    [
        "",
        "maxLines = 2",
        "maxLines = lines",
        "overflow = TextOverflow.Clip",
        "maxLines = Int.MAX_VALUE, overflow = TextOverflow.Clip",
        "maxLines = 1, overflow = TextOverflow.Ellipsis",
        "maxLines = 1, overflow = TextOverflow.Visible",
        "maxLines = 1, overflow = overflow",
        "maxLines = 1, overflow = TextOverflow.Ellipsis, autoSize = TextAutoSize.StepBased()",
        "autoSize = TextAutoSize.StepBased()",
        "softWrap = true",
        "softWrap = false, overflow = TextOverflow.MiddleEllipsis",
    ],
)
def test_text_that_wraps_or_ellipsizes_is_not_clipped(arguments: str) -> None:
    separator = ", " if arguments else ""
    assert at(f'Text("%d".format(n){separator}{arguments})') == []


def test_a001_messages() -> None:
    [default] = findings('BasicText("%d".format(n), softWrap = false)')
    assert default == (
        "1:1 A001 numeric text is clipped (softWrap = false with the default TextOverflow.Clip): "
        "at a large font size it shows a cut, wrong number without any sign; let it wrap, or "
        "end it with overflow = TextOverflow.Ellipsis"
    )
    [explicit] = findings('Text("%d".format(n), maxLines = 2, overflow = TextOverflow.Clip)')
    assert "(maxLines = 2 with TextOverflow.Clip)" in explicit


def test_auto_size_still_clips_below_its_smallest_size() -> None:
    [finding] = findings("Text(formatMoney(x), maxLines = 1, autoSize = TextAutoSize.StepBased())")
    assert finding.startswith(
        "1:1 A001 numeric text is clipped (maxLines = 1 with the default TextOverflow.Clip, "
        "which autoSize keeps below its smallest size): "
    )
    assert at(
        "Text(formatMoney(x), softWrap = false, overflow = TextOverflow.Clip, autoSize = a)"
    ) == ["1:1 A001"]


def test_declarations_are_not_calls() -> None:
    assert at('fun Text(text: String = "%d".format(1), maxLines: Int = 1) {}') == []
    assert at('fun Foo.Text(text: String = "%d".format(1), maxLines: Int = 1) {}') == []
    assert at('class Text(val text: String = "%d".format(1), val maxLines: Int = 1)') == []
    assert at('androidx.compose.material3.Text("%d".format(n), maxLines = 1)') == ["1:28 A001"]


# ----------------------------------------------------------------------------- A002


@pytest.mark.parametrize(
    ("code", "anchor"),
    [
        ("Text(title, Modifier.height(24.dp))", "1:22"),
        ("Text(title, modifier = Modifier.padding(4.dp).requiredHeight(20.dp))", "1:47"),
        ("Text(title, modifier = modifier.size(16.dp))", "1:33"),
        ("Text(title, modifier = Modifier.requiredSize(16.dp, 24.dp))", "1:33"),
        ("Text(title, modifier = Modifier.size(width = 120.dp, height = 32.dp))", "1:33"),
        ("Text(title, Modifier.height(height = 24.dp))", "1:22"),
        ("Text(title, Modifier.height(40.dp + 8.dp))", "1:22"),
        ("Text(title, Modifier.height((20 + 4).dp))", "1:22"),
        ("Text(title, Modifier.height(0.5.dp))", "1:22"),
    ],
)
def test_text_with_a_fixed_height(code: str, anchor: str) -> None:
    assert at(code) == [f"{anchor} A002"]


@pytest.mark.parametrize(
    "modifier",
    [
        "Modifier.heightIn(min = 48.dp)",
        "Modifier.defaultMinSize(minHeight = 48.dp)",
        "Modifier.height(IntrinsicSize.Min)",
        "Modifier.height(with(LocalDensity.current) { 24.sp.toDp() })",
        "Modifier.height(24.sp.toDp())",
        "Modifier.height(dimensionResource(R.dimen.row))",
        "Modifier.height(rowHeight)",
        "Modifier.height(Dimens.Row)",
        "Modifier.width(120.dp)",
        "Modifier.size(width = 120.dp)",
        "Modifier.size(DpSize(10.dp, 20.dp))",
        "Modifier.then(Modifier.height(24.dp))",
        "Modifier.height",
    ],
)
def test_text_without_a_fixed_dp_height(modifier: str) -> None:
    assert at(f"Text(title, {modifier})") == []


def test_a_glyph_in_a_fixed_box_is_sized_on_purpose() -> None:
    assert at('Text("★", Modifier.size(24.dp))') == []
    assert at('Text(text = "\\uE8B6", modifier = Modifier.size(24.dp))') == []
    assert at('Text("A", Modifier.size(24.dp))') == ["1:20 A002"]
    assert at('Text("é", Modifier.size(24.dp))') == ["1:20 A002"]


def test_container_with_a_fixed_height_and_a_text_child() -> None:
    code = """
Row(modifier = Modifier.fillMaxWidth().height(56.dp)) {
    Icon(icon, null)
    Text(title)
}
"""
    assert findings(code) == [
        "2:40 A002 Row has a fixed height (height(56.dp)) and holds a Text: a large font size "
        "cuts the text off; give it a minimum height instead (heightIn(min = 56.dp))"
    ]


@pytest.mark.parametrize(
    "content",
    [
        "if (loading) { Spinner() } else { Text(title) }",
        "when (state) { Loading -> Spinner()\n else -> { Text(title) } }",
        "when { a -> { Text(title) } }",
        "for (x in xs) { Text(x) }",
        "Text(title)",
    ],
)
def test_container_text_reached_through_control_flow(content: str) -> None:
    assert at(f"Box(Modifier.height(48.dp)) {{ {content} }}") == ["1:14 A002"]


@pytest.mark.parametrize(
    "code",
    [
        "Box(Modifier.size(40.dp).clip(CircleShape)) { Text(initials) }",
        "Box(Modifier.height(200.dp)) { Text(caption) }",
        "Box(Modifier.height(97.dp)) { Text(caption) }",
        "Box(Modifier.height(40.dp + 8.dp)) { Text(caption) }",
        "Box(Modifier.height(0x18.dp)) { Text(caption) }",
        "Column(Modifier.height(56.dp)) { Card { Text(title) } }",
        "Column(Modifier.height(56.dp)) { Content(text = { Text(title) }) }",
        "Row(Modifier.height(48.dp)) { Icon(icon, null) }",
        'Row(Modifier.height(48.dp)) { Text("•") }',
        "Row(Modifier.height(48.dp))",
        "Row(Modifier.height(48.dp)) { val t = remember { Text(x) } }",
        "Row { Text(title) }",
        "Spacer(Modifier.height(16.dp))",
        "Row(Modifier.heightIn(min = 48.dp)) { Text(title) }",
        "Row(verticalAlignment = Top) { Text(title) }",
    ],
)
def test_containers_that_cut_no_text(code: str) -> None:
    assert at(code) == []


def test_container_size_with_a_separate_height() -> None:
    assert at("Box(Modifier.size(42.dp, 56.dp)) { Text(digit) }") == ["1:14 A002"]
    assert at(
        "Card(modifier = Modifier.requiredSize(width = 9.dp, height = 9.dp)) { Text(t) }"
    ) == ["1:26 A002"]


# ----------------------------------------------------------------------------- A003


#: A clear that declares no action; `CLEAR[9:]` drops `Modifier.`.
CLEAR = "Modifier.clearAndSetSemantics { d = x }"
#: A content lambda holding a button.
BUTTON = "{ Button(onClick = a) { } }"


def test_an_interactive_child_loses_its_action() -> None:
    code = """
Card(modifier = Modifier.clearAndSetSemantics { contentDescription = summary }) {
    Text(summary)
    Button(onClick = onSubscribe) { Text("Subscribe") }
}
"""
    assert findings(code) == [
        "2:26 A003 clearAndSetSemantics erases the action of Button inside Card: screen readers "
        "cannot reach it; re-declare it (onClick(…), customActions) in the block, or use "
        "semantics(mergeDescendants = true)"
    ]


@pytest.mark.parametrize(
    ("child", "described"),
    [
        ("Icon(icon, null, Modifier.clickable { open() })", ".clickable"),
        ("Row(Modifier.combinedClickable(onClick = open)) { }", ".combinedClickable"),
        ("Avatar(onClick = open)", "Avatar(onClick = …)"),
        ("Switch(checked = c, onCheckedChange = { toggle(it) })", "Switch"),
        ("FilterChip { }", "FilterChip"),
        ("state.onClick = open", "onClick ="),
    ],
)
def test_interactive_children(child: str, described: str) -> None:
    [finding] = findings(f"Box(Modifier.clearAndSetSemantics {{ d = x }}) {{ {child} }}")
    assert f"erases the action of {described} inside Box" in finding


def test_an_action_in_another_argument_is_erased_too() -> None:
    code = f"ListItem(trailing = {{ IconButton(onClick = delete) {{ }} }}, modifier = {CLEAR})"
    assert at(code) == ["1:79 A003"]


def test_an_interactive_composable_loses_its_own_action() -> None:
    [finding] = findings(
        "IconButton(onClick = open, modifier = Modifier.clearAndSetSemantics { d = x }) { }"
    )
    assert finding == (
        "1:48 A003 clearAndSetSemantics erases the action of IconButton: screen readers can focus "
        "it but not activate it; re-declare the action (onClick(…)) in the block, or use "
        "semantics { … } instead"
    )
    assert at("MyRow(onClick = open, modifier = Modifier.clearAndSetSemantics { d = x })") == [
        "1:43 A003"
    ]


def test_an_action_after_the_clear_in_the_chain_is_erased() -> None:
    code = (
        "Row(Modifier\n    .clearAndSetSemantics { d = x }\n    .padding(4.dp)\n"
        "    .selectable(selected = s, onClick = pick))"
    )
    [finding] = findings(code)
    assert finding == (
        "2:6 A003 clearAndSetSemantics comes before .selectable in this chain and erases its "
        "action: screen readers cannot activate the node; move it after .selectable, or "
        "re-declare the action (onClick(…)) in the block"
    )
    assert at("val m = Modifier.clearAndSetSemantics { d = x }.clickable { }") == ["1:18 A003"]


def test_the_chain_may_go_on_after_the_clear() -> None:
    tail = ") { Button(onClick = a) { } }"
    assert at("Row(Modifier.clearAndSetSemantics { d = x }.padding(4.dp)" + tail) == ["1:14 A003"]
    assert at("Row(Modifier.clearAndSetSemantics { d = x }.inspectable" + tail) == ["1:14 A003"]


@pytest.mark.parametrize(
    "code",
    [
        # Decorative: nothing to activate.
        'Box(Modifier.clearAndSetSemantics { contentDescription = "Chart" }) { Chart(data) }',
        # The node keeps its own action, declared before the clear.
        f"Row(Modifier.clickable {{ open() }}.{CLEAR[9:]}) {BUTTON}",
        # The action is declared again.
        f"Card(Modifier.clearAndSetSemantics {{ d = x; onClick(label = l) {{ true }} }}) {BUTTON}",
        f"Card(Modifier.clearAndSetSemantics {{ customActions = actions }}) {BUTTON}",
        # Hidden on purpose.
        "IconButton(onClick = a, modifier = Modifier.clearAndSetSemantics {}) { }",
        "IconButton(onClick = a, modifier = Modifier.clearAndSetSemantics { /* hidden */ }) { }",
        "IconButton(a, modifier = Modifier.clearAndSetSemantics { hideFromAccessibility() }) { }",
        "IconButton(a, modifier = Modifier.clearAndSetSemantics { invisibleToUser() }) { }",
        # No action to erase.
        f"Row({CLEAR}) {{ Checkbox(checked = c, onCheckedChange = null) }}",
        f"Row({CLEAR}) {{ RadioButton(selected, null) }}",
        f"Row({CLEAR}) {{ IconButton(onClick = {{}}) {{ }} }}",
        f"Row({CLEAR}) {{ Item(onClick = null) }}",
        f"Row({CLEAR}) {{ val onClick = remember {{ {{}} }} }}",
        f"Switch(checked = c, onCheckedChange = null, modifier = {CLEAR})",
        # What the chain ends up on is unknown.
        f"Row(if (a) {CLEAR} else Modifier) {BUTTON}",
        f"Row({CLEAR} then other) {BUTTON}",
        f"Row(items[0].{CLEAR[9:]}) {BUTTON}",
        f"val m = {CLEAR}",
        f"m[0] = (base).{CLEAR[9:]}",
        # Not a modifier call.
        "import androidx.compose.ui.semantics.clearAndSetSemantics",
        f"Row(Modifier.clearAndSetSemantics(block)) {BUTTON}",
        f'val s = "{CLEAR}.clickable {{ }}"',
    ],
)
def test_semantics_that_erase_no_action(code: str) -> None:
    assert at(code) == []


# ------------------------------------------------------------------- A001, the hero amount


def hero(code: str) -> list[str]:
    """The A001 findings of a snippet when ``Type.displayAmount`` marks the hero amount."""
    source = Source("Main.kt", tokenize(code, "kotlin"), "kotlin")
    return [
        f"{finding.location.line}:{finding.location.column} {finding.message}"
        for finding in compose.check(
            source, (), compose.Options(hero=(re.compile(r"Type\.displayAmount\b"),))
        )
        if finding.rule == "A001"
    ]


def test_a_hero_amount_that_ellipsizes_without_shrinking_is_refused() -> None:
    code = """
Text(
    text = balance,
    style = Type.displayAmount,
    maxLines = 1,
    overflow = TextOverflow.Ellipsis,
)
"""
    assert hero(code) == [
        "2:1 the hero amount is limited to maxLines = 1 without autoSize: it ends with an "
        "ellipsis before it has shrunk at all; add autoSize = TextAutoSize.StepBased()"
    ]


def test_a_hero_amount_without_an_ellipsis_is_clipped_and_shrinks_nothing() -> None:
    code = "Text(text = balance, style = Type.displayAmount, maxLines = 1)"
    assert len(hero(code)) == 2


@pytest.mark.parametrize(
    "code",
    [
        "Text(text = balance, style = Type.displayAmount, maxLines = 1, "
        "overflow = TextOverflow.Ellipsis, autoSize = TextAutoSize.StepBased())",
        "Text(text = balance, style = Type.displayAmount)",
        "Text(text = balance, style = Type.body, maxLines = 1, overflow = TextOverflow.Ellipsis)",
    ],
)
def test_a_hero_amount_that_shrinks_first_is_admitted(code: str) -> None:
    assert hero(code) == []


# ----------------------------------------------------------------------------- A006


@pytest.mark.parametrize(
    "call",
    [
        "Text(name, maxLines = 1, overflow = TextOverflow.MiddleEllipsis)",
        "Text(text = name, overflow = TextOverflow.MiddleEllipsis, maxLines = 1)",
        "BasicText(name, maxLines = 1, overflow = MiddleEllipsis)",
    ],
)
def test_an_identifier_cut_in_the_middle_on_one_line_is_refused(call: str) -> None:
    assert [line.split()[1] for line in findings(call)] == ["A006"]


@pytest.mark.parametrize(
    "call",
    [
        "Text(name, maxLines = 2, overflow = TextOverflow.MiddleEllipsis)",
        "Text(name, overflow = TextOverflow.MiddleEllipsis)",
        "Text(name, maxLines = 1, overflow = TextOverflow.Ellipsis)",
    ],
)
def test_other_overflows_are_admitted_by_a006(call: str) -> None:
    assert [line for line in findings(call) if " A006 " in line] == []


def test_a_glance_text_is_not_checked_by_a006() -> None:
    code = (
        "import androidx.glance.text.Text\n"
        "Text(name, maxLines = 1, overflow = TextOverflow.MiddleEllipsis)"
    )
    assert findings(code) == []


# ----------------------------------------------------------------------------- A007


def overlays(code: str) -> list[str]:
    """The A007 findings of a snippet, configured with the marker ``CaptionedTitle``."""
    source = Source("Main.kt", tokenize(code, "kotlin"), "kotlin")
    overlay = config.TitleOverlay(markers=("CaptionedTitle",), container="HeaderBar")
    return [
        f.message
        for f in compose.check(source, (), compose.Options(overlay=overlay))
        if f.rule == "A007"
    ]


@pytest.mark.parametrize(
    "code",
    [
        "Box { CaptionedTitle(title = t, modifier = Modifier.align(Alignment.Center)) }",
        "Box(modifier = Modifier.align(Alignment.Center)) { CaptionedTitle(title = t) }",
        "Box { Row { CaptionedTitle(title = t) } }\n"
        "Box(modifier = Modifier.fillMaxWidth().align(Alignment.TopCenter)) "
        "{ Column { CaptionedTitle(title = t) } }",
    ],
)
def test_a_marker_aligned_in_its_parent_is_refused(code: str) -> None:
    assert len(overlays(code)) == 1


@pytest.mark.parametrize(
    "code",
    [
        "Row { CaptionedTitle(title = t) }",
        "Box { CaptionedTitle(title = t) }",
        "@Composable fun CaptionedTitle(title: String) { Box(Modifier.align(Center)) { } }",
        "Box { Other(title = t, modifier = Modifier.align(Alignment.Center)) }",
    ],
)
def test_a_marker_that_is_not_aligned_is_admitted(code: str) -> None:
    assert overlays(code) == []


# ------------------------------------------------------------- the options of a project


def configured(code: str, **options: object) -> list[str]:
    """The ``line:column rule`` of each finding, with ``compose.Options`` built from ``options``."""
    source = Source("Main.kt", tokenize(code, "kotlin"), "kotlin")
    return [
        f"{finding.location.line}:{finding.location.column} {finding.rule}"
        for finding in compose.check(source, (), compose.Options(**options))  # type: ignore[arg-type]
    ]


def test_a_text_in_an_amount_style_is_numeric() -> None:
    code = "Text(label, style = Type.bodyAmount, maxLines = 1)"
    assert configured(code) == []
    assert configured(code, style=(re.compile(r"Type\.\w*Amount"),)) == ["1:1 A001"]


def test_a_text_in_another_style_is_not_numeric() -> None:
    code = "Text(label, style = Type.body, maxLines = 1)"
    assert configured(code, style=(re.compile(r"Type\.\w*Amount"),)) == []


def test_a_project_composable_that_is_an_action_is_erased_by_clear_and_set_semantics() -> None:
    code = """
Box(modifier = Modifier.clearAndSetSemantics { contentDescription = a11y }) {
    ActionButton(card = card) { open() }
}
"""
    assert configured(code) == []
    assert configured(code, actions=frozenset(("ActionButton",))) == ["2:25 A003"]


def test_a_height_read_from_a_configured_metric_is_fixed() -> None:
    code = """
Row(modifier = Modifier.height(t.fontDisplay.value.dp * 2.2f)) {
    items.forEach { item -> Column { Text(item.label) } }
}
"""
    assert configured(code) == []
    assert configured(code, metrics=(re.compile(r"\bt\.\w+"),)) == ["2:25 A002"]


def test_a_metric_height_over_a_screen_sized_layout_is_admitted() -> None:
    body = "\n".join("    Spacer(Modifier.size(1.dp))" for _ in range(45))
    code = f"Column(modifier = Modifier.height(t.page)) {{\n    Text(title)\n{body}\n}}"
    assert configured(code, metrics=(re.compile(r"\bt\.\w+"),)) == []
