from __future__ import annotations

import codecs
import dataclasses
import sys
from pathlib import Path

import pytest

from i18n_gates import cli, config, files, fix
from i18n_gates.formats import FORMATS, Format, SourceFile
from i18n_gates.formats import json as json_format
from i18n_gates.gates import Project
from i18n_gates.gates import i18n as i18n_gate
from i18n_gates.gates.i18n import language
from i18n_gates.model import Catalog, Finding, Location, Message, group_plural_suffixes


@pytest.fixture(autouse=True)
def language_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the language checks whether or not the gate lists them yet."""
    if language.check not in i18n_gate.CHECKS:
        monkeypatch.setattr(i18n_gate, "CHECKS", (*i18n_gate.CHECKS, language.check))


CONFIG = """version = 1
[i18n]
source-locale = "en"
[[i18n.surfaces]]
name = "app"
format = "json"
files = "{locale}.json"
"""


def escaped(text: str) -> str:
    """Write ``~`` for a backslash, which keeps JSON escapes readable in the fixtures below."""
    return text.replace("~", "\\")


def project(tmp_path: Path, catalogs: dict[str, bytes | str], extra: str = "") -> Path:
    (tmp_path / "i18n-gates.toml").write_text(CONFIG + extra, encoding="utf-8")
    for name, content in catalogs.items():
        data = content if isinstance(content, bytes) else content.encode("utf-8")
        (tmp_path / name).write_bytes(data)
    return tmp_path / "i18n-gates.toml"


def run(path: Path, *options: str) -> int:
    return cli.main(["check", "--config", str(path), *options])


# Literal and escaped cedillas, a key spelled with one, an escaped backslash before "u015f",
# and a value already correct.
RO_TEMPLATE = """{
  "settings": {
    "title": "Setări şi opţiuni",
    "hint": "Apăsa~u0163i aici"
  },
  "aşezare": "Aşezare ~u015F",
  "path": "C:~~u015f ş",
  "upper": "~u0162ARA ~u015E",
  "ok": "Și ț"
}
"""
RO_EXPECTED = """{
  "settings": {
    "title": "Setări și opțiuni",
    "hint": "Apăsa~u021bi aici"
  },
  "aşezare": "Așezare ~u0219",
  "path": "C:~~u015f ș",
  "upper": "~u021aARA ~u0218",
  "ok": "Și ț"
}
"""
EN = (
    '{"settings": {"title": "Settings", "hint": "Tap here"}, "aşezare": "Layout", '
    '"path": "Path", "upper": "UPPER", "ok": "OK"}'
)
TR = (
    '{"settings": {"title": "Ayarlar", "hint": "Başlat"}, "aşezare": "Düzen", '
    '"path": "Yol", "upper": "ŞİMDİ", "ok": "Tamam"}\n'
)


def windows_file(template: str) -> bytes:
    return codecs.BOM_UTF8 + escaped(template).replace("\n", "\r\n").encode("utf-8")


def test_fix_rewrites_only_the_cedillas_byte_for_byte(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = project(tmp_path, {"en.json": EN, "ro.json": windows_file(RO_TEMPLATE), "tr.json": TR})
    assert run(path) == cli.FINDINGS
    assert capsys.readouterr().out.count("  I301  ") == 5

    assert run(path, "--fix") == cli.OK
    captured = capsys.readouterr()
    assert captured.err == "i18n-gates: fixed 5 findings in 1 file\n"
    assert captured.out == "No problems found.\n"
    assert (tmp_path / "ro.json").read_bytes() == windows_file(RO_EXPECTED)
    assert (tmp_path / "tr.json").read_bytes() == TR.encode("utf-8")

    assert run(path) == cli.OK
    assert capsys.readouterr().out == "No problems found.\n"


def test_fix_a_plural_form(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ro = (
        '{\n  "files": {\n    "one": "un fişier",\n'
        '    "few": "# fişiere",\n    "other": "# ok"\n  }\n}\n'
    )
    path = project(tmp_path, {"en.json": '{"files": {"one": "a", "other": "b"}}', "ro.json": ro})
    assert run(path, "--fix") == cli.OK
    assert capsys.readouterr().err == "i18n-gates: fixed 2 findings in 1 file\n"
    assert (tmp_path / "ro.json").read_text(encoding="utf-8") == ro.replace("ş", "ș")


def read_with_families(source: SourceFile) -> list[Catalog]:
    """A reader that returns plural families itself, as formats with explicit plurals do."""
    catalogs = json_format.read(source)
    for catalog in catalogs:
        group_plural_suffixes(catalog, frozenset())
    return catalogs


def test_fix_a_form_of_a_family_the_reader_returns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Format, "load_reader", lambda _self: read_with_families)
    ro = '{"n": {"one": "# fişier", "few": "# fişiere", "other": "# de fişiere"}, "a": "ţ"}'
    path = project(
        tmp_path, {"en.json": '{"n": {"one": "a", "other": "b"}, "a": "t"}', "ro.json": ro}
    )
    assert run(path, "--fix") == cli.OK
    assert capsys.readouterr().err == "i18n-gates: fixed 4 findings in 1 file\n"
    assert (tmp_path / "ro.json").read_text(encoding="utf-8") == language.fix_cedillas(ro)


@pytest.mark.parametrize(
    "extra",
    ['[rules]\nI301 = "off"\n', '[[i18n.surfaces.ignore]]\nrule = "I301"\nkeys = "a"\n'],
)
def test_a_rule_turned_off_or_a_suspended_finding_is_not_fixed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: str
) -> None:
    path = project(tmp_path, {"en.json": '{"a": "s"}', "ro.json": '{"a": "ş"}'}, extra)
    assert run(path, "--fix") == cli.OK
    assert capsys.readouterr().err == "i18n-gates: fixed 0 findings in 0 files\n"
    assert (tmp_path / "ro.json").read_text(encoding="utf-8") == '{"a": "ş"}'


def test_a_warning_is_fixed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = project(
        tmp_path, {"en.json": '{"a": "s"}', "ro.json": '{"a": "ş"}'}, '[rules]\nI301 = "warn"\n'
    )
    assert run(path, "--fix", "--strict") == cli.OK
    assert capsys.readouterr().err == "i18n-gates: fixed 1 finding in 1 file\n"


def test_a_value_that_cannot_be_located_exactly_is_left_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A JSON value holds "&#351;" as plain text: read as a character reference, it would
    # be fixed instead of the real cedilla, which the second read catches.
    ro = '{"a": "&#351; ş"}'
    path = project(tmp_path, {"en.json": '{"a": "s"}', "ro.json": ro})
    assert run(path, "--fix") == cli.FINDINGS
    captured = capsys.readouterr()
    assert captured.err == (
        "i18n-gates: not fixed: ro.json: the values could not be located exactly\n"
        "i18n-gates: fixed 0 findings in 0 files\n"
    )
    assert "  I301  " in captured.out
    assert (tmp_path / "ro.json").read_text(encoding="utf-8") == ro


@pytest.mark.parametrize(
    ("text", "count", "upper", "expected"),
    [
        ("ş Ş ţ Ţ", 4, False, "ș Ș ț Ț"),
        ("ş ş", 1, False, "ș ş"),
        (escaped("~u015f ~u015E ~u0163 ~u0162 ~u0041 ~n ~~u015f"), 4, False,
         escaped("~u0219 ~u0218 ~u021b ~u021a ~u0041 ~n ~~u015f")),
        (escaped("~u0163 ~u015F"), 2, True, escaped("~u021B ~u0219")),
        ("&#351; &#x15F; &#x15f; &#0355; &#65; &amp; &#x; ţ", 5, False,
         "&#537; &#x219; &#x219; &#0539; &#65; &amp; &#x; ț"),
        ("&#x162;", 1, True, "&#x21A;"),
        ("ab", 1, False, None),
        (escaped("a~"), 1, False, None),
    ],
)  # fmt: skip
def test_replace_cedillas_in_their_written_form(
    text: str, count: int, upper: bool, expected: str | None
) -> None:
    assert fix._replace_cedillas(text, 0, count, upper=upper) == expected


@pytest.mark.parametrize(
    ("text", "upper"),
    [("~u00E9 &#x1F600;", True), ("~u00e9 ~u00E9", False), ("~u0041", False), ("plain", False)],
)
def test_fixed_escapes_follow_the_hex_case_of_the_file(text: str, upper: bool) -> None:
    assert fix._prefers_uppercase(escaped(text)) is upper


def finding(location: Location, rule: str = "I301", surface: str = "app") -> Finding:
    return Finding(rule, "m", location, surface=surface, locale="ro", key="a")


def test_findings_that_name_no_fixable_value(tmp_path: Path) -> None:
    path = project(tmp_path, {"en.json": '{"a": "s"}', "ro.json": '{"a": "ş", "b": "s"}'})
    settings = config.load(path)
    found = [
        finding(Location("ro.json", 1, 8), rule="I001"),
        finding(Location("ro.json", 1, 8), surface="elsewhere"),
        finding(Location("ro.json", 1, 18)),  # a value without a cedilla
        finding(Location("ro.json")),  # a whole file
        finding(Location("ro.json", 9, 1)),  # past the last line
        finding(Location("ro.json", 1, 2)),  # a key, not a value
    ]
    outcome = fix.apply(settings, Project(tmp_path, path.name), found)
    assert outcome == fix.Outcome()
    no_gate = dataclasses.replace(settings, i18n=None)
    assert fix.apply(no_gate, Project(tmp_path, path.name), found[2:]) == fix.Outcome()


def test_files_that_cannot_be_read_again(tmp_path: Path) -> None:
    path = project(
        tmp_path, {"en.json": '{"a": "s"}', "bad.json": "[]", "utf16.json": b"\xff\xfe{}"}
    )
    found = [
        finding(Location("gone.json", 1, 8)),
        finding(Location("bad.json", 1, 1)),
        finding(Location("utf16.json", 1, 1)),
    ]
    outcome = fix.apply(config.load(path), Project(tmp_path, path.name), found)
    assert outcome.skipped == [
        "bad.json: a catalog is a JSON object, not an array",
        "gone.json: file not found",
        "utf16.json: file is UTF-16; save it as UTF-8",
    ]


def test_a_file_that_cannot_be_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = project(tmp_path, {"en.json": '{"a": "s"}', "ro.json": '{"a": "ş"}'})

    def refuse(_self: Path, _target: Path) -> Path:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "replace", refuse)
    assert run(path, "--fix") == cli.FINDINGS
    assert capsys.readouterr().err == (
        "i18n-gates: not fixed: ro.json: cannot write the file: Permission denied\n"
        "i18n-gates: fixed 0 findings in 0 files\n"
    )
    assert sorted(item.name for item in tmp_path.iterdir()) == [
        "en.json",
        "i18n-gates.toml",
        "ro.json",
    ]


def test_an_error_without_a_reason_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = project(tmp_path, {"en.json": '{"a": "s"}', "ro.json": '{"a": "ş"}'})

    def refuse(_self: Path, _target: Path) -> Path:
        raise OSError

    monkeypatch.setattr(Path, "replace", refuse)
    outcome = fix.apply(
        config.load(path), Project(tmp_path, path.name), [finding(Location("ro.json", 1, 8))]
    )
    assert outcome.skipped == ["ro.json: cannot write the file: OSError"]


def test_a_file_is_never_written_outside_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text('{"a": "ş"}', encoding="utf-8")
    root = tmp_path / "project"
    root.mkdir()
    path = project(root, {"en.json": '{"a": "s"}'})
    (root / "ro.json").symlink_to(outside)
    # Reads are confined too; a read that is not (a link changed after it) is caught on write.
    monkeypatch.setattr(files, "read_bytes", lambda base, relative: (base / relative).read_bytes())
    outcome = fix.apply(
        config.load(path), Project(root, path.name), [finding(Location("ro.json", 1, 8))]
    )
    assert outcome.skipped == ["ro.json: resolves outside the project root"]
    assert outside.read_text(encoding="utf-8") == '{"a": "ş"}'


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_the_mode_of_a_fixed_file_is_kept(tmp_path: Path) -> None:
    path = project(tmp_path, {"en.json": '{"a": "s"}', "ro.json": '{"a": "ş"}'})
    (tmp_path / "ro.json").chmod(0o640)
    outcome = fix.apply(
        config.load(path), Project(tmp_path, path.name), [finding(Location("ro.json", 1, 8))]
    )
    assert (outcome.fixed, outcome.files) == (1, 1)
    assert (tmp_path / "ro.json").stat().st_mode & 0o777 == 0o640
    assert sorted(item.name for item in tmp_path.iterdir()) == [
        "en.json",
        "i18n-gates.toml",
        "ro.json",
    ]


def test_a_read_only_file_leaves_no_temporary(tmp_path: Path) -> None:
    # Windows refuses to replace it, and the file is skipped; POSIX replaces it.
    path = project(tmp_path, {"en.json": '{"a": "s"}', "ro.json": '{"a": "ş"}'})
    (tmp_path / "ro.json").chmod(0o440)
    fix.apply(config.load(path), Project(tmp_path, path.name), [finding(Location("ro.json", 1, 8))])
    assert sorted(item.name for item in tmp_path.iterdir()) == [
        "en.json",
        "i18n-gates.toml",
        "ro.json",
    ]


def test_a_multi_locale_file_is_read_without_a_locale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    multi = dataclasses.replace(FORMATS["json"], multi_locale=True)
    monkeypatch.setitem(FORMATS, "json", multi)
    path = project(tmp_path, {})
    path.write_text(CONFIG.replace("{locale}.json", "all.json"), encoding="utf-8")
    targets = fix._targets(
        config.load(path), Project(tmp_path, path.name), [finding(Location("all.json", 1, 8))]
    )
    assert targets["all.json"].locale is None


@pytest.mark.parametrize(
    ("value_location", "skipped"),
    [
        (Location("ro.json"), []),
        (Location("ro.json", 9, 1), []),
        (Location("ro.json", 1, 10), ["ro.json: the values could not be located exactly"]),
    ],
)
def test_a_reader_position_that_leads_nowhere(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    value_location: Location,
    skipped: list[str],
) -> None:
    def misplaced(source: SourceFile) -> list[Catalog]:
        message = Message("a", "ş", Location(source.path, 1, 2), value_location)
        return [Catalog(source.path, "ro", {"a": message})]

    path = project(tmp_path, {"en.json": '{"a": "s"}', "ro.json": '{"a": "ş"}'})
    monkeypatch.setattr(Format, "load_reader", lambda _self: misplaced)
    outcome = fix.apply(config.load(path), Project(tmp_path, path.name), [finding(value_location)])
    assert (outcome.fixed, outcome.skipped) == (0, skipped)
    assert (tmp_path / "ro.json").read_text(encoding="utf-8") == '{"a": "ş"}'


def stringsdict(forms: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0">\n<dict>\n'
        "\t<key>files</key>\n\t<dict>\n"
        "\t\t<key>NSStringLocalizedFormatKey</key>\n\t\t<string>%#@n@</string>\n"
        "\t\t<key>n</key>\n\t\t<dict>\n"
        "\t\t\t<key>NSStringFormatSpecTypeKey</key>\n"
        "\t\t\t<string>NSStringPluralRuleType</string>\n"
        "\t\t\t<key>NSStringFormatValueTypeKey</key>\n\t\t\t<string>d</string>\n"
        f"{forms}\t\t</dict>\n\t</dict>\n</dict>\n</plist>\n"
    )


# Each format whose values are located at their first character, past an opening quote, past
# the whitespace Android trims, or past the start tag of an empty element: the fix starts there.
FORMAT_CASES = [
    pytest.param(
        'format = "i18next"\nfiles = "{locale}.json"',
        {
            "en.json": '{"a": "s", "list": ["t", "u"]}',
            "ro.json": '{"a": "", "list": ["ţ", "ş ş"]}',
        },
        2,
        id="i18next",
    ),
    pytest.param(
        'format = "arb"\nfiles = "app_{locale}.arb"',
        {
            "app_en.arb": '{"@@locale": "en", "a": "s", "b": "t"}',
            "app_ro.arb": '{"@@locale": "ro", "a": "", "b": "ş ţ"}',
        },
        1,
        id="arb",
    ),
    pytest.param(
        'format = "android-strings"\nfiles = "values{android}/strings.xml"',
        {
            "values/strings.xml": (
                '<resources><string name="a">s</string><string name="b">t</string>'
                '<string name="c">u</string></resources>'
            ),
            "values-ro/strings.xml": (
                '<resources>\n  <string name="a"></string>\n  <string name="b">\n'
                '    "  ş"\n  </string>\n  <string name="c">  &#355;</string>\n</resources>\n'
            ),
        },
        2,
        id="android-strings",
    ),
    pytest.param(
        'format = "stringsdict"\nfiles = "{locale}.lproj/Localizable.stringsdict"',
        {
            "en.lproj/Localizable.stringsdict": stringsdict(
                "\t\t\t<key>one</key>\n\t\t\t<string>a file</string>\n"
                "\t\t\t<key>other</key>\n\t\t\t<string>files</string>\n"
            ),
            "ro.lproj/Localizable.stringsdict": stringsdict(
                "\t\t\t<key>one</key>\n\t\t\t<string></string>\n"
                "\t\t\t<key>few</key>\n\t\t\t<string>%d fişiere</string>\n"
                "\t\t\t<key>other</key>\n\t\t\t<string>%d de fişiere</string>\n"
            ),
        },
        2,
        id="stringsdict",
    ),
]


@pytest.mark.parametrize(("surface", "catalogs", "count"), FORMAT_CASES)
def test_fix_starts_at_the_first_character_of_each_value(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    surface: str,
    catalogs: dict[str, str],
    count: int,
) -> None:
    config_file = tmp_path / "i18n-gates.toml"
    config_file.write_text(
        f'version = 1\n[i18n]\nsource-locale = "en"\n[[i18n.surfaces]]\nname = "app"\n{surface}\n',
        encoding="utf-8",
    )
    for name, text in catalogs.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    romanian = list(catalogs)[-1]  # the source comes first

    run(config_file, "--fix")

    plural = "finding" if count == 1 else "findings"
    assert capsys.readouterr().err == f"i18n-gates: fixed {count} {plural} in 1 file\n"
    after = (tmp_path / romanian).read_text(encoding="utf-8")
    assert after == language.fix_cedillas(catalogs[romanian]).replace("&#355;", "&#539;")
