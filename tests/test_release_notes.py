"""The notes the release workflow publishes on the GitHub release of a version."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load() -> ModuleType:
    path = ROOT / "tools" / "release_notes.py"
    spec = importlib.util.spec_from_file_location("release_notes", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


release_notes = _load()

CHANGELOG = """\
# Changelog

Intro.

## [Unreleased]

### Fixed

- Next fix.

## [1.1.0] - 2026-12-15

### Added

- A005.

## [1.0.0] - 2026-12-14

### Added

- First release.

[Unreleased]: https://github.com/bakissalabs/i18n-gates/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/bakissalabs/i18n-gates/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/bakissalabs/i18n-gates/releases/tag/v1.0.0
"""


def test_a_version_gets_its_own_section() -> None:
    assert release_notes.notes(CHANGELOG, "1.1.0") == "### Added\n\n- A005.\n"


def test_the_last_section_stops_before_the_link_definitions() -> None:
    assert release_notes.notes(CHANGELOG, "1.0.0") == "### Added\n\n- First release.\n"


def test_a_link_definition_inside_a_section_keeps_the_lines_after_it() -> None:
    changelog = "## [1.1.0] - 2026-12-15\n\n- A.\n\n[x]: https://example.com\n\n- B.\n"
    assert release_notes.notes(changelog, "1.1.0") == "- A.\n\n\n- B.\n"


def test_a_prerelease_without_section_previews_unreleased() -> None:
    assert release_notes.notes(CHANGELOG, "1.2.0rc1") == "### Fixed\n\n- Next fix.\n"


def test_a_final_version_without_section_is_refused() -> None:
    with pytest.raises(release_notes.NotesError, match=r"no notes for 1\.2\.0$"):
        release_notes.notes(CHANGELOG, "1.2.0")


def test_an_empty_section_is_refused() -> None:
    changelog = "## [Unreleased]\n\n## [1.2.0] - 2027-01-01\n\n## [1.1.0] - 2026-12-15\n\n- A.\n"
    with pytest.raises(release_notes.NotesError):
        release_notes.notes(changelog, "1.2.0")
    with pytest.raises(release_notes.NotesError):
        release_notes.notes(changelog, "1.3.0rc1")


def test_the_real_changelog_has_notes_for_every_released_version() -> None:
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    for name in release_notes.sections(changelog):
        if name != "Unreleased":
            assert release_notes.notes(changelog, name).strip()
