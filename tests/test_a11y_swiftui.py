"""The SwiftUI rules on Swift snippets: A002 and A004."""

from __future__ import annotations

import re

import pytest

from i18n_gates import config
from i18n_gates.gates.a11y import swiftui
from i18n_gates.gates.a11y.syntax import Source
from i18n_gates.gates.a11y.tokenizer import tokenize


def findings(code: str) -> list[str]:
    """Run the SwiftUI rules; render each finding as ``line:column rule message``."""
    source = Source("V.swift", tokenize(code, "swift"), "swift")
    return [
        f"{finding.location.line}:{finding.location.column} {finding.rule} {finding.message}"
        for finding in swiftui.check(source)
    ]


def at(code: str) -> list[str]:
    """The ``line:column rule`` of each finding."""
    return [" ".join(line.split()[:2]) for line in findings(code)]


# ----------------------------------------------------------------------------- A002


def test_frame_after_other_modifiers_is_seen() -> None:
    code = """
Text(title)
    .font(.headline)
    .padding(.horizontal, 8)
    .background { Color.red }
    .frame(height: 44)
"""
    assert findings(code) == [
        "6:6 A002 Text has a fixed height (.frame(height: 44)): at large Dynamic Type sizes the "
        "text is truncated; use frame(minHeight:) instead, or a @ScaledMetric height"
    ]


@pytest.mark.parametrize(
    "code",
    [
        "Text(title).frame(height: 44)",
        "Text(title).frame(width: 120, height: 44, alignment: .leading)",
        "Text(title).frame(height: 40 + 4)",
        'Label("Inbox", systemImage: "tray").frame(height: 30)',
        'TextField("Name", text: $name).frame(height: 36)',
        'SecureField("Password", text: $secret).frame(height: 36)',
        'Button("Save") { save() }.frame(height: 44)',
        "Button(title, action: save).frame(height: 44)",
        "Button(action: save) { Text(title) }.frame(height: 44)",
        "Button { save() } label: { Label(title, systemImage: icon) }.frame(height: 44)",
        "HStack { Image(systemName: icon); Text(title) }.frame(height: 32)",
        "VStack(spacing: 4) { Text(title) }.frame(height: 96)",
        "Text(title).font(.system(size: scaled)).frame(height: 44)",
        "Text(title).font.frame(height: 44)",
        'Label("Edit", systemImage: "pencil").labelStyle.frame(height: 25)',
    ],
)
def test_text_with_a_fixed_height(code: str) -> None:
    assert [line.split()[1] for line in findings(code)] == ["A002"]


def test_a_constant_of_the_file_is_fixed() -> None:
    code = """
enum Layout { static let rowHeight: CGFloat = 44 }
private let badge = 20.0
Text(a).frame(height: Layout.rowHeight)
Text(b).frame(height: badge)
"""
    assert at(code) == ["4:9 A002", "5:9 A002"]


@pytest.mark.parametrize(
    "declarations",
    [
        "@ScaledMetric var rowHeight: CGFloat = 44",
        "@ScaledMetric(relativeTo: .body) private static var rowHeight = 44",
        "@MainActor @ScaledMetric @Clamped var rowHeight = 44",
        "var rowHeight: CGFloat = 44",
        "let rowHeight = 44 + extra",
        "let rowHeight = 0x2C",
        "@ScaledMetric\nfunc f() {}\nlet rowHeight = 44 * scale",
        "let rowHeight = 44\nlet other = { let rowHeight = 50 }",
        "let rowHeight = 44\nfunc row(rowHeight: CGFloat) {}",
        "",
    ],
)
def test_a_height_that_scales_or_cannot_be_told(declarations: str) -> None:
    assert at(f"{declarations}\nText(a).frame(height: rowHeight)") == []


@pytest.mark.parametrize(
    "code",
    [
        "Text(title).frame(minHeight: 44)",
        "Text(title).frame(height: proxy.size.height)",
        "Text(title).frame(height: rows[0])",
        "Text(title).frame(height: UIFontMetrics.default.scaledValue(for: 44))",
        "Text(title).fixedSize(horizontal: false, vertical: true).frame(height: 44)",
        "Text(title).lineLimit(1).minimumScaleFactor(0.5).frame(height: 20)",
        "Text(title).frame(height: 20).dynamicTypeSize(...DynamicTypeSize.large)",
        'Text("Spacer").hidden().frame(height: 300)',
        "Text(title).font(.system(size: 12)).frame(height: 20)",
        'Text(title).font(.custom("Avenir", fixedSize: 12)).frame(height: 20)',
        'Text("•").frame(width: 8, height: 8)',
        'Button("+") { add() }.frame(height: 44)',
        'Label("Edit", systemImage: "pencil").frame(width: 25, height: 25)',
        'Label("Edit", systemImage: "pencil").labelStyle(.iconOnly).frame(height: 25)',
        "ZStack { Image(hero); Text(title) }.frame(height: 300)",
        "HStack { Image(systemName: icon) }.frame(height: 32)",
        "HStack { if a { Text(title) } }.frame(height: 32)",
        "HStack { Text(t).minimumScaleFactor(0.5) }.frame(height: 32)",
        "HStack { Text(title) }.frame(height: 20 + 4)",
        "HStack.frame(height: 20)",
        "Button { save() } label: { Image(systemName: icon) }.frame(height: 44)",
        "Button { save() }.frame(height: 44)",
        "Button(action: save) { Image(systemName: icon) }.frame(height: 44)",
        "Text.frame(height: 44)",
        "Image(systemName: icon).frame(height: 24)",
        "Text(title).background(Rectangle().frame(height: 2))",
        "Text(title).frame",
        "func Text(_ s: String) -> some View { s.frame(height: 4) }",
        "extension Text { func row() -> some View { frame(height: 44) } }",
        'let s = "Text(title).frame(height: 44)"',
    ],
)
def test_text_that_a_fixed_frame_does_not_truncate(code: str) -> None:
    assert [line for line in at(code) if "A002" in line] == []


@pytest.mark.parametrize(
    "chain",
    [
        ".labelStyle(.iconOnly).frame(height: 25)",
        ".frame(height: 25).labelStyle(.iconOnly)",
        ".padding(4).frame(height: 25).background(Color.red).labelStyle(.iconOnly)",
        ".labelStyle(IconOnlyLabelStyle()).frame(height: 25)",
    ],
)
def test_an_icon_only_label_is_exempt_wherever_its_style_lies(chain: str) -> None:
    assert at(f'Label("Edit", systemImage: "pencil"){chain}') == []


@pytest.mark.parametrize(
    "code",
    [
        'Button { add() } label: { Label("Add", systemImage: "plus").labelStyle(.iconOnly) }'
        ".frame(height: 44)",
        'Button { add() } label: { Label("Add", systemImage: "plus") }'
        ".frame(height: 44).labelStyle(.iconOnly)",
        'HStack { Label("Add", systemImage: "plus") }.labelStyle(.iconOnly).frame(height: 32)',
    ],
)
def test_a_view_that_holds_only_an_icon_only_label_is_exempt(code: str) -> None:
    assert at(code) == []


@pytest.mark.parametrize(
    "code",
    [
        'HStack { Label("Add", systemImage: "plus").labelStyle(.titleOnly) }'
        ".labelStyle(.iconOnly).frame(height: 32)",
        'HStack { Label("Add", systemImage: "plus").labelStyle(.iconOnly); Text(title) }'
        ".frame(height: 32)",
    ],
)
def test_a_view_with_a_label_that_shows_its_title_is_reported(code: str) -> None:
    assert [line.split()[1] for line in at(code)] == ["A002"]


@pytest.mark.parametrize(
    "chain",
    [
        ".labelStyle(.titleAndIcon).frame(height: 25).labelStyle(.iconOnly)",
        ".frame(height: 25).labelStyle(.titleOnly).labelStyle(.iconOnly)",
    ],
)
def test_the_innermost_label_style_wins(chain: str) -> None:
    found = at(f'Label("Edit", systemImage: "pencil"){chain}')
    assert [line.split()[1] for line in found] == ["A002"]


def test_a_stack_names_its_text() -> None:
    [finding] = findings(
        "HStack {\n    Image(systemName: icon)\n    Text(title)\n}\n.frame(height: 32)"
    )
    assert finding.startswith(
        "5:2 A002 HStack has a fixed height (.frame(height: 32)) and holds text:"
    )


# ----------------------------------------------------------------------------- A004


def test_fixed_system_size() -> None:
    assert findings('Text("Balance").font(.system(size: 13, weight: .bold))') == [
        "1:23 A004 .system(size: 13) is a fixed point size: the text ignores Dynamic Type and "
        "stays small for people who enlarge it; use a text style (.body, .headline), or a "
        "@ScaledMetric size"
    ]


def test_fixed_custom_size() -> None:
    assert findings('let f = Font.custom("Avenir", fixedSize: 15)') == [
        "1:14 A004 .custom(…, fixedSize: 15) never scales with Dynamic Type; use .custom(name, "
        "size: 15, relativeTo: .body) so it grows with the text"
    ]


@pytest.mark.parametrize(
    "code",
    [
        "Text(t).font(.system(size: 12))",
        "Text(t).font(Font.system(size: 12).monospacedDigit())",
        "let caption = Font.system(size: 12)",
        "let s: CGFloat = 12\nText(t).font(.system(size: s))",
        "VStack { Text(t); Image(systemName: i) }.font(.system(size: 12))",
        'Button("Close") { }.font(.system(size: 12))',
        "Label(title, systemImage: icon).font(.system(size: 12))",
        "HStack { Text(t) }.font(.system(size: 12))",
        "MyView().font(.system(size: 12))",
        'Text("\\(count)").font(.system(size: 12))',
    ],
)
def test_fixed_fonts_on_text(code: str) -> None:
    assert [line.split()[1] for line in findings(code)] == ["A004"]


@pytest.mark.parametrize(
    "code",
    [
        "Text(t).font(.body)",
        "Text(t).font(.system(.body, design: .rounded))",
        'Text(t).font(.custom("Avenir", size: 15))',
        'Text(t).font(.custom("Avenir", size: 15, relativeTo: .headline))',
        "@ScaledMetric var size: CGFloat = 15\nText(t).font(.system(size: size))",
        "@ScaledMetric var base: CGFloat = 15\nText(t).font(.system(size: base * 1.5))",
        "Text(t).font(.system(size: UIFontMetrics.default.scaledValue(for: 15)))",
        "Text(t).font(.system(size: 15 * dynamicTypeSize.scale))",
        "Text(t).font(.system(size: proxy.size.width / 2))",
        "Text(t).font(.system(size: size))",
        'Image(systemName: "star").font(.system(size: 24))',
        'Image(systemName: "star").resizable().foregroundStyle(.red).font(.system(size: 24))',
        "configuration.icon.font(.system(size: 18))",
        "icon.imageScale(.large).font(.system(size: 18))",
        'Text("🎉").font(.system(size: 60))',
        'Button { close() } label: { Image(systemName: "xmark") }.font(.system(size: 20))',
        "Text(t).font(system(size: 12))",
        "Text(t).font(.system)",
        'let s = ".font(.system(size: 13))"',
    ],
)
def test_sizes_that_scale_or_size_a_picture(code: str) -> None:
    assert at(code) == []


# ----------------------------------------------------------------------------- A005


def symbols(code: str, metrics: tuple[str, ...] = ()) -> list[str]:
    """The A005 findings of a snippet, with the configured fixed metrics."""
    source = Source("V.swift", tokenize(code, "swift"), "swift")
    patterns = tuple(re.compile(metric) for metric in metrics)
    return [
        f"{finding.location.line}:{finding.location.column} {finding.rule}"
        for finding in swiftui.check(source, patterns)
        if finding.rule == "A005"
    ]


@pytest.mark.parametrize(
    "code",
    [
        'Image(systemName: "star").font(.body).frame(width: 22)',
        'Image(systemName: "star")\n    .font(.body)\n    .foregroundStyle(.red)\n'
        "    .frame(width: 22, height: 30)",
        'let column: CGFloat = 24\nImage(systemName: "star").font(.body).frame(width: column)',
    ],
)
def test_a_symbol_that_follows_the_text_in_a_fixed_width_is_refused(code: str) -> None:
    assert len(symbols(code)) == 1


@pytest.mark.parametrize(
    "code",
    [
        'Image(systemName: "star").frame(width: 22)',  # no font: the symbol does not grow
        'Image(systemName: "star").font(.body).resizable().frame(width: 22)',
        'Image(systemName: "star").font(.body).frame(width: 30, height: 30)',  # a badge
        "@ScaledMetric var column: CGFloat = 22\n"
        'Image(systemName: "star").font(.body).frame(width: column)',
        'Image(systemName: "star").font(.body).frame(width: size)',  # cannot be told
        'Image(systemName: "star").font(.body).frame(minWidth: 22)',
        'Image("star").font(.body).frame(width: 22)',  # not a symbol
    ],
)
def test_a_symbol_that_scales_or_is_unknown_is_admitted(code: str) -> None:
    assert symbols(code) == []


def test_a_width_made_of_configured_fixed_metrics_is_refused() -> None:
    code = 'Image(systemName: "star").font(.body).frame(width: d.fontBody + d.xs)'
    assert symbols(code) == []
    assert len(symbols(code, (r"\bd\.\w+",))) == 1


def test_a_configured_metric_next_to_a_scaled_one_is_admitted() -> None:
    code = (
        "@ScaledMetric var icon: CGFloat = 22\n"
        'Image(systemName: "star").font(.body).frame(width: icon + d.xs)'
    )
    assert symbols(code, (r"\bd\.\w+",)) == []


# ----------------------------------------------------------------------------- A006


def truncations(code: str) -> list[str]:
    """The ``line:column rule`` of each A006 finding."""
    return [line for line in at(code) if line.split()[1] == "A006"]


@pytest.mark.parametrize(
    "code",
    [
        "Text(name).lineLimit(1).truncationMode(.middle)",
        "Text(name)\n    .truncationMode(.middle)\n    .font(.body)\n    .lineLimit(1)",
    ],
)
def test_an_identifier_cut_in_the_middle_on_one_line_is_refused(code: str) -> None:
    assert len(truncations(code)) == 1


@pytest.mark.parametrize(
    "code",
    [
        "Text(name).lineLimit(1).truncationMode(.tail)",
        "Text(name).truncationMode(.middle)",
        "Text(name).lineLimit(2).truncationMode(.middle)",
        "Text(name).lineLimit(1)\nText(other).truncationMode(.middle)",  # another view
    ],
)
def test_other_truncations_are_admitted(code: str) -> None:
    assert truncations(code) == []


# ----------------------------------------------------------------------------- A007


def overlays(code: str, markers: tuple[str, ...] = ("CaptionedTitle",)) -> list[str]:
    """The A007 findings of a snippet, configured with ``markers``."""
    source = Source("V.swift", tokenize(code, "swift"), "swift")
    overlay = config.TitleOverlay(markers=markers, container="HeaderBar")
    return [f.message for f in swiftui.check(source, (), overlay) if f.rule == "A007"]


def test_a_marker_laid_in_a_zstack_is_refused() -> None:
    code = """
ZStack {
    HStack { Button("Back") { } ; Spacer() }
    CaptionedTitle(title: month)
}
"""
    assert overlays(code) == [
        "CaptionedTitle is laid in a ZStack, over the controls of its row: at large Dynamic "
        "Type sizes the title slides under them; put the title in HeaderBar"
    ]


def test_a_marker_nested_in_a_stack_inside_a_zstack_is_refused() -> None:
    code = "ZStack(alignment: .center) {\n    VStack {\n        CaptionedTitle(title: t)\n    }\n}"
    assert len(overlays(code)) == 1


@pytest.mark.parametrize(
    "code",
    [
        'HStack { Button("Back") { } ; CaptionedTitle(title: t) }',
        "ZStack { Color.red }\nCaptionedTitle(title: t)",
        "struct CaptionedTitle: View { var body: some View { ZStack { Text(t) } } }",
        "ZStack { Other(title: t) }",
    ],
)
def test_a_marker_outside_a_zstack_is_admitted(code: str) -> None:
    assert overlays(code) == []


def test_without_configuration_the_rule_is_silent() -> None:
    code = "ZStack { CaptionedTitle(title: t) }"
    source = Source("V.swift", tokenize(code, "swift"), "swift")
    assert [f for f in swiftui.check(source) if f.rule == "A007"] == []
