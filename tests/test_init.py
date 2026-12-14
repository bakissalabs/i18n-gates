"""``i18n-gates init``: one example project per known layout, configured on its own.

Each project under ``fixtures/init/`` is copied, cluttered with folders the walk must skip,
then initialized; the written configuration is compared with ``fixtures/init/<layout>.toml``
and the check that follows passes. Set ``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite the
references after a deliberate change, then review the diff.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import stat
import sys
from pathlib import Path

import pytest

from i18n_gates import cli, config, init

FIXTURES = Path(__file__).parent / "fixtures" / "init"
LAYOUTS = sorted(path.name for path in FIXTURES.iterdir() if path.is_dir())
CONFIG = config.CONFIG_FILE


def compare(name: str, actual: str) -> None:
    reference = FIXTURES / name
    if os.environ.get("I18N_GATES_UPDATE_REFERENCES"):
        reference.write_text(actual, encoding="utf-8", newline="\n")
    assert actual == reference.read_text(encoding="utf-8")


def write(root: Path, files: dict[str, str]) -> Path:
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def clutter(project: Path, outside: Path) -> None:
    """Catalogs in folders init must not walk, and links it must not follow."""
    write(
        project,
        {
            "node_modules/lib/messages/en.json": '{"a": "A"}',
            "node_modules/lib/messages/fr.json": '{"a": "B"}',
            "build/res/values-es/strings.xml": "<resources/>",
            "Pods/Kit/es.lproj/Kit.strings": '"a" = "b";',
            ".dart_tool/gen/app_fr.arb": "{}",
            ".git/locales/en/translation.json": "{}",
            "vendor/i18n/active.es.toml": "",
        },
    )
    write(outside, {"Escape.xcstrings": '{"sourceLanguage": "en", "strings": {}}'})
    (project / "Escape.xcstrings").symlink_to(outside / "Escape.xcstrings")
    (project / "linked").symlink_to(outside, target_is_directory=True)


def initialize(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str, str]:
    code = cli.main(["init", *arguments])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def detect(root: Path) -> init.Detection:
    detection = init.detect(root)
    assert detection is not None
    return detection


@pytest.mark.parametrize("layout", LAYOUTS)
def test_each_layout_configures_itself(
    layout: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / layout
    shutil.copytree(FIXTURES / layout, project)
    clutter(project, tmp_path / "outside")
    monkeypatch.chdir(project)
    code, out, err = initialize(capsys)
    assert (code, err) == (0, "")
    assert f"Wrote {CONFIG}. Running i18n-gates check:\n\nNo problems found.\n" in out
    written = (project / CONFIG).read_text(encoding="utf-8")
    compare(f"{layout}.toml", written)
    config.load(project / CONFIG)
    # The same project always gives the same bytes.
    assert init.render(detect(project)) == written


def test_mixed_summary(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project = tmp_path / "mixed"
    shutil.copytree(FIXTURES / "mixed", project)
    code, out, err = initialize(capsys, str(project))
    assert (code, err) == (0, "")
    compare("mixed.txt", out.replace(f"{project}{os.sep}", "<root>/"))


def test_the_examples_load_once_uncommented(tmp_path: Path) -> None:
    write(tmp_path, {"web/en.json": '{"a": "A"}', "web/fr.json": '{"a": "B"}'})
    text = init.render(detect(tmp_path))
    examples = text[text.index("# [[constants.sets]]") :]
    uncommented = "\n".join(
        line.removeprefix("# ")
        for line in examples.splitlines()
        if line.startswith("# ") and not line[2:].startswith(("constants:", "a11y:", "The ", "For"))
    )
    settings = config.parse(text[: text.index("# The gates below")] + uncommented)
    assert settings.a11y is not None
    assert settings.a11y.compose == ("android/app/src/main/java",)
    assert settings.a11y.swiftui == ("ios/App",)
    assert settings.constants is not None
    assert settings.rules == {"I402": "warn"}


# ------------------------------------------------------------------------------ error paths


def test_refuses_an_existing_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, {CONFIG: "# mine\n", "messages/en.json": "{}", "messages/fr.json": "{}"})
    code, out, err = initialize(capsys, str(tmp_path))
    assert (code, out) == (2, "")
    assert err == (
        f"i18n-gates: error: {tmp_path / CONFIG} already exists: edit it, or pass --force to "
        "replace it\n"
    )
    assert (tmp_path / CONFIG).read_text(encoding="utf-8") == "# mine\n"


def test_refuses_a_dangling_link_named_like_the_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, {"messages/en.json": "{}", "messages/fr.json": "{}"})
    (tmp_path / CONFIG).symlink_to(tmp_path / "missing.toml")
    assert initialize(capsys, str(tmp_path))[0] == 2


def test_force_replaces_the_configuration_not_its_target(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = write(
        tmp_path / "project",
        {"messages/en.json": '{"a": "Hello"}', "messages/fr.json": '{"a": "Bonjour"}'},
    )
    target = write(tmp_path, {"elsewhere.toml": "# kept\n"}) / "elsewhere.toml"
    (project / CONFIG).symlink_to(target)
    code, out, _err = initialize(capsys, str(project), "--force")
    assert code == 0
    assert out.endswith("No problems found.\n")
    assert not (project / CONFIG).is_symlink()
    assert target.read_text(encoding="utf-8") == "# kept\n"


def test_nothing_detected_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, {"README.md": "# app", "data/us.json": "{}", "package.json": "{}"})
    code, out, err = initialize(capsys, str(tmp_path))
    assert (code, out) == (2, "")
    assert err.startswith(f"i18n-gates: error: no translation catalog found in {tmp_path}.")
    assert init.KNOWN_LAYOUTS in err
    assert init.SCHEMA_URL in err
    assert not (tmp_path / CONFIG).exists()


def test_root_must_be_a_directory(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "missing"
    assert initialize(capsys, str(missing)) == (
        2,
        "",
        f"i18n-gates: error: {missing} is not a directory\n",
    )


def test_cannot_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write(tmp_path, {"messages/en.json": "{}", "messages/fr.json": "{}"})

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "write_text", refuse)
    code, out, err = initialize(capsys, str(tmp_path))
    assert (code, out) == (2, "")
    assert err == f"i18n-gates: error: cannot write {tmp_path / CONFIG}: Permission denied\n"


def test_returns_the_exit_code_of_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tmp_path, {"App/Localizable.xcstrings": '{"sourceLanguage": "en", "strings": '})
    code, out, _err = initialize(capsys, str(tmp_path))
    assert code == 1
    assert "G001" in out
    assert 'files = "App/Localizable.xcstrings"' in (tmp_path / CONFIG).read_text(encoding="utf-8")


def test_unknown_option_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert initialize(capsys, "--overwrite")[0] == 2


# -------------------------------------------------------------------------------- detection


def test_a_file_or_folder_name_alone_needs_two_known_locales(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "single/en.json": '{"a": "A"}',
            "unknown/en.json": '{"a": "A"}',
            "unknown/tlh.json": '{"a": "B"}',
            "pair/en.json": '{"a": "A"}',
            "pair/fr.json": '{"a": "B"}',
            "pyproject.toml": "",
            "Base.lproj/Main.strings": '"a" = "b";',
        },
    )
    detection = detect(tmp_path)
    assert [surface.pattern for surface in detection.surfaces] == ["pair/{locale}.json"]
    assert detection.surfaces[0].placeholders is None
    assert "set placeholders" in init.render(detection).replace("\n# ", " ")


def test_json_syntax_from_the_values(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "flat/en.json": '{"items_one": "One", "items_other": "Many"}',
            "flat/de.json": '{"items_one": "Eins", "items_other": "Viele"}',
            "nested/locales/en/main.json": '{"a": "{{name}}"}',
            "nested/locales/de/main.json": '{"a": "{{name}}"}',
            "nested/locales/en/plain.json": '{"a": "Plain", "list": ["x", 1]}',
            "nested/locales/de/plain.json": '{"a": "Schlicht", "list": ["y", 2]}',
            "nested/locales/schema/plain.json": "[",
            "bare/locales/en/x.json": '{"a": "A"}',
            "bare/locales/de/x.json": '{"a": "B"}',
        },
    )
    surfaces = {surface.pattern: surface for surface in detect(tmp_path).surfaces}
    assert surfaces["flat/{locale}.json"].kind == "i18next"
    assert surfaces["nested/locales/{locale}/plain.json"].kind == "i18next"
    assert surfaces["nested/locales/{locale}/plain.json"].placeholders_note == (
        "The values of nested/locales/{locale}/*.json hold i18next interpolations, such as "
        "{{name}}, or plural keys (_one)."
    )
    assert surfaces["bare/locales/{locale}/x.json"].kind == "i18next"
    assert "A guess from the layout" in (
        surfaces["bare/locales/{locale}/x.json"].placeholders_note or ""
    )


def test_go_i18n_without_merge_files(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "active.en.toml": 'a = "A"',
            "active.de.toml": 'a = "B"',
            "plain/en.toml": 'a = "A"',
            "plain/de.toml": 'a = "B"',
            "plain/translate.de.toml": "",
            "solo/active.en.toml": 'a = "A"',
        },
    )
    surfaces = detect(tmp_path).surfaces
    assert [(surface.pattern, surface.fact) for surface in surfaces] == [
        ("active.{locale}.toml", None),
        ("plain/{locale}.toml", None),
        ("solo/active.{locale}.toml", None),
    ]


def test_go_i18n_with_several_untranslated_locales(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "active.en.toml": 'a = "A"',
            "active.de.toml": 'a = "B"',
            "active.fr.toml": 'a = "C"',
            "translate.fr.toml": "",
        },
    )
    assert detect(tmp_path).surfaces[0].fact is None


def test_gettext_source_needs_a_single_untranslated_catalog(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "po/en.po": 'msgid "a"\nmsgstr ""\n',
            "po/de.po": 'msgid "a"\nmsgstr ""\n',
            "po/fr.po": 'msgid "a"\nmsgstr "b"\n\nmsgid "c"\nmsgid_plural "cs"\nmsgstr[0] "d"\n'
            'msgstr[1] "ds"\n',
            "po/es.po": 'msgid "a"\nmsgstr "\\q"\n',
            "lingui/en/messages.po": 'msgctxt "menu"\nmsgid "Open"\nmsgstr "Open"\n',
            "lingui/de/messages.po": 'msgctxt "menu"\nmsgid "Open"\nmsgstr "Öffnen"\n',
        },
    )
    surfaces = {surface.pattern: surface for surface in detect(tmp_path).surfaces}
    assert surfaces["po/{locale}.po"].fact is None
    lingui = surfaces["lingui/{locale}/messages.po"]
    assert lingui.fact == init.Fact(
        "en", "lingui/en/messages.po, the only catalog that translates nothing"
    )
    assert lingui.name == "lingui"


def test_a_gettext_template_stands_for_a_missing_source_catalog(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "gnu/po/de.po": 'msgid "a"\nmsgstr "b"\n',
            "gnu/po/nl.po": 'msgid "a"\nmsgstr "c"\n',
            "gnu/po/hello.pot": 'msgid "a"\nmsgstr ""\n',
            "two/po/de.po": 'msgid "a"\nmsgstr "b"\n',
            "two/po/nl.po": 'msgid "a"\nmsgstr "c"\n',
            "two/po/one.pot": "",
            "two/po/other.pot": "",
            "nested/locale/de/app.po": 'msgid "a"\nmsgstr "b"\n',
            "nested/locale/nl/app.po": 'msgid "a"\nmsgstr "c"\n',
            "nested/locale/app.pot": 'msgid "a"\nmsgstr ""\n',
            "nested/locale/other.pot": "",
            "owned/po/en.po": 'msgid "a"\nmsgstr ""\n',
            "owned/po/de.po": 'msgid "a"\nmsgstr "b"\n',
            "owned/po/owned.pot": "",
            "both/po/en.po": 'msgid "a"\nmsgstr "A"\n',
            "both/po/de.po": 'msgid "a"\nmsgstr "b"\n',
            "both/po/both.pot": "",
            "odd[1]/po/de.po": 'msgid "a"\nmsgstr "b"\n',
            "odd[1]/po/nl.po": 'msgid "a"\nmsgstr "c"\n',
            # A template whose name is a pattern; Windows has no such file name.
            **({} if sys.platform == "win32" else {"odd[1]/po/x*.pot": ""}),
        },
    )
    detection = detect(tmp_path)
    assert {surface.pattern: surface.patterns[1:] for surface in detection.surfaces} == {
        "both/po/{locale}.po": (),  # en.po is the source catalog, translated or not
        "gnu/po/{locale}.po": ("gnu/po/hello.pot",),
        "nested/locale/{locale}/app.po": ("nested/locale/app.pot",),
        "odd[1]/po/{locale}.po": (),
        "owned/po/{locale}.po": (),  # en.po holds the source text
        "two/po/{locale}.po": (),
    }
    assert detection.source_locale == "en"
    rendered = init.render(detection).replace("\n# ", " ")
    assert "The template gnu/po/hello.pot holds the source text: no catalog holds en" in rendered


def test_a_name_that_is_no_known_locale_is_left_out(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "web/en.json": '{"a": "A"}',
            "web/fr.json": '{"a": "B"}',
            "web/app.json": '{"name": "shop"}',
            "web/api.json": '{"url": "/"}',
            "web/schema.json": "{}",
        },
    )
    [surface] = detect(tmp_path).surfaces
    assert (surface.locales, surface.left_out) == (("en", "fr"), ("web/api.json", "web/app.json"))
    rendered = init.render(detect(tmp_path))
    assert "web/api.json, web/app.json are not named after a locale CLDR knows" in rendered
    assert 'locales = ["en", "fr"]\n' in rendered


def test_flutter_without_l10n_yaml(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "meta/intl_en.arb": '{"a": "A", "@a": {"description": "d"}}',
            "meta/intl_fr.arb": '{"a": "B"}',
            "meta/intl_template.arb": '{"a": "A", "@a": {}, "@b": {}}',
            "tie/app_en.arb": '{"a": "A"}',
            "tie/app_fr.arb": '{"a": "B"}',
            "broken/app_en.arb": "[",
            "broken/app_de.arb": "[1]",
            "single/app_pt_BR.arb": '{"@@locale": "pt_BR", "a": "A"}',
        },
    )
    surfaces = {surface.pattern: surface for surface in detect(tmp_path).surfaces}
    assert surfaces["meta/intl_{locale}.arb"].fact == init.Fact(
        "en", "meta/intl_en.arb, the only file with @key metadata, as a gen_l10n template"
    )
    assert surfaces["tie/app_{locale}.arb"].fact is None
    assert surfaces["broken/app_{locale}.arb"].fact is None
    assert surfaces["single/app_{locale}.arb"].locales == ("pt-BR",)


def test_flutter_l10n_yaml(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "app/l10n.yaml": "arb-dir: 'res/arb'  # where\ntemplate-arb-file: \"app_de.arb\"\n",
            "app/res/arb/app_en.arb": '{"a": "A"}',
            "app/res/arb/app_de.arb": '{"a": "B", "@a": {}}',
            "defaults/l10n.yaml": "synthetic-package: false\narb-dir:\n",
            "defaults/lib/l10n/app_en.arb": '{"a": "A"}',
            "defaults/lib/l10n/app_es.arb": '{"a": "B"}',
            "missing/l10n.yaml": "template-arb-file: app_xx.arb\n",
            "missing/lib/l10n/app_en.arb": '{"a": "A"}',
            "missing/lib/l10n/app_es.arb": '{"a": "B"}',
            "escape/l10n.yaml": "arb-dir: ../../elsewhere\n",
        },
    )
    surfaces = {surface.pattern: surface for surface in detect(tmp_path).surfaces}
    assert surfaces["app/res/arb/app_{locale}.arb"].fact == init.Fact(
        "de", "the template-arb-file of app/l10n.yaml"
    )
    assert surfaces["defaults/lib/l10n/app_{locale}.arb"].fact == init.Fact(
        "en", "the template-arb-file of defaults/l10n.yaml"
    )
    assert surfaces["missing/lib/l10n/app_{locale}.arb"].fact is None


def test_disagreeing_sources(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "ios/Localizable.xcstrings": json.dumps(
                {"sourceLanguage": "en", "strings": {"a": {"localizations": {"de": {}}}}}
            ),
            "flutter/l10n.yaml": "arb-dir: arb\ntemplate-arb-file: app_de.arb\n",
            "flutter/arb/app_de.arb": '{"@@locale": "de", "a": "A"}',
            "flutter/arb/app_en.arb": '{"@@locale": "en", "a": "B"}',
        },
    )
    detection = detect(tmp_path)
    assert detection.source_locale == "de"
    assert "Other catalogs name another source locale" in detection.source_note
    ios = next(surface for surface in detection.surfaces if surface.kind == "xcstrings")
    assert (ios.source_locale, ios.source_note) == (
        "en",
        "Read from the sourceLanguage of ios/Localizable.xcstrings.",
    )
    text = init.render(detection)
    assert 'source-locale = "en"' in text
    assert config.parse(text).i18n is not None


def test_a_surface_without_the_source_locale_gets_its_own(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "App/Localizable.xcstrings": '{"sourceLanguage": "en", "strings": []}',
            "web/messages/en-US.json": '{"a": "A"}',
            "web/messages/fr-FR.json": '{"a": "B"}',
            "admin/locales/de.json": '{"a": "A"}',
            "admin/locales/fr.json": '{"a": "B"}',
            "android/res/values-fr/strings.xml": "<resources/>",
            "android/res/values-pl/strings.xml": "<resources/>",
        },
    )
    by_name = {surface.name: surface for surface in detect(tmp_path).surfaces}
    assert by_name["web"].source_locale == "en-US"
    assert by_name["admin"].source_locale == "de"
    assert by_name["android"].source_locale == "fr"
    assert by_name["ios"].source_locale is None


def test_only_android_translations(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "res/values/strings.xml": "<resources/>",
            "res/values-fr/strings.xml": "<resources/>",
            "res/values-b+x/strings.xml": "<resources/>",
        },
    )
    detection = detect(tmp_path)
    assert detection.source_locale == "en"
    assert "the default" in detection.source_note


def test_unreadable_xcstrings_is_still_configured(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "A.xcstrings": "[]",
            "B.xcstrings": '{"sourceLanguage": 1, "strings": {"x": 1, "y": {"localizations": 2}}}',
            "web/en-US.json": '{"a": "A"}',
            "web/de.json": '{"a": "B"}',
        },
    )
    detection = detect(tmp_path)
    assert [surface.fact for surface in detection.surfaces] == [None, None, None]
    assert detection.source_locale == "en-US"


def test_names_stay_unique(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "Resources/Localizable.xcstrings": "{}",
            "res/Localizable.xcstrings": "{}",
            "lib/Localizable.xcstrings": "{}",
            "Mon App/messages/en.json": '{"a": "A"}',
            "Mon App/messages/de.json": '{"a": "B"}',
            "Mon App/locales/en.json": '{"a": "A"}',
            "Mon App/locales/de.json": '{"a": "B"}',
            "{weird}/en.json": "{}",
            "{weird}/de.json": "{}",
        },
    )
    names = sorted(surface.name for surface in detect(tmp_path).surfaces)
    assert names == [
        "ios-localizable-xcstrings",
        "ios-localizable-xcstrings-2",
        "ios-localizable-xcstrings-3",
        "mon-app-json",
        "mon-app-json-2",
    ]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_unreadable_folders_and_files_are_skipped(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "web/en.json": '{"a": "A"}',
            "web/fr.json": '{"a": "B"}',
            "locked/de.json": "{}",
            "locked/it.json": "{}",
            "ui/Screen.kt": "@Composable fun Screen() {}",
        },
    )
    locked = tmp_path / "locked"
    screen = tmp_path / "ui" / "Screen.kt"
    locked.chmod(0)
    screen.chmod(0)
    try:
        if os.access(locked, os.R_OK):
            pytest.skip("running with permissions that ignore the mode")
        detection = detect(tmp_path)
    finally:
        locked.chmod(stat.S_IRWXU)
        screen.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert [surface.pattern for surface in detection.surfaces] == ["web/{locale}.json"]
    assert detection.compose == ()


def test_ui_source_roots(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "messages/en.json": '{"a": "A"}',
            "messages/fr.json": '{"a": "B"}',
            "Root.swift": "import SwiftUI\n",
            "ios/App/Views/A.swift": "  import SwiftUI\nstruct A {}\n",
            "ios/App/B.swift": "import SwiftUI\n",
            "ios/App/C.swift": "import UIKit\n",
            "android/feature/src/main/java/a/Screen.kt": "@Composable fun A() {}",
            "android/core/src/main/java/b/Theme.kt": "@Composable fun B() {}",
        },
    )
    detection = detect(tmp_path)
    assert detection.compose == ("android",)
    assert detection.swiftui == ("Root.swift", "ios/App")
    text = init.render(detection)
    assert '# swiftui = ["Root.swift", "ios/App"]' in text
    assert '# compose = "android"' in text


def test_only_swiftui_found(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "messages/en.json": '{"a": "A"}',
            "messages/fr.json": '{"a": "B"}',
            "App/View.swift": "import SwiftUI\n",
        },
    )
    text = init.render(detect(tmp_path))
    assert "# Found SwiftUI code in App.\n# [a11y]\n# swiftui" in text
    assert "# compose" not in text


def test_only_compose_found(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "messages/en.json": '{"a": "A"}',
            "messages/fr.json": '{"a": "B"}',
            "ui/Screen.kt": "@Composable\nfun Screen() {}\n",
            "ui/Model.kt": "data class Model(val name: String)\n",
        },
    )
    text = init.render(detect(tmp_path))
    assert '# Found Compose code in ui.\n# [a11y]\n# compose = "ui"\n#\n' in text
    assert "# swiftui" not in text


def test_toml_strings_escape_what_toml_requires() -> None:
    assert init._toml('a"b\\c\x7f\x01é') == '"a\\"b\\\\c\\u007f\\u0001é"'
    assert init._toml(("x",)) == '"x"'
    assert init._toml(("x", "y")) == '["x", "y"]'


def test_summary_counts_one_set(tmp_path: Path) -> None:
    write(tmp_path, {"messages/en.json": '{"a": "A"}', "messages/fr.json": '{"a": "B"}'})
    out = io.StringIO()
    path = init.run(tmp_path, force=False, out=out)
    assert path == tmp_path / CONFIG
    assert out.getvalue().startswith(
        "Found 1 catalog set:\n  web  json (icu)  messages/{locale}.json  en, fr\n"
    )


def test_common_prefix_of_file_stems() -> None:
    assert init._common_prefix(["app_en", "app_fr", "app_es"]) == "app_"
    assert init._common_prefix(["app", "app_fr"]) == "app"
    assert init._common_prefix(["en", "fr"]) == ""
