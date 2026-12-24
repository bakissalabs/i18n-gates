"""The documentation pins the version it ships with."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from i18n_gates import __version__

ROOT = Path(__file__).resolve().parents[1]
PINS = re.compile(r"(?:i18n-gates@|rev: v|<sha> # v)(\d+\.\d+\.\d+)")


@pytest.mark.parametrize("page", ["README.md", "docs/getting-started.md"])
def test_pinned_versions_are_current(page: str) -> None:
    pinned = set(PINS.findall((ROOT / page).read_text(encoding="utf-8")))
    assert pinned <= {__version__}


def test_the_getting_started_page_shows_a_pin() -> None:
    assert PINS.search((ROOT / "docs/getting-started.md").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "page", sorted((ROOT / "docs").rglob("*.md")), ids=lambda path: path.stem
)
def test_every_page_has_a_title_and_a_body(page: Path) -> None:
    title, _, body = page.read_text(encoding="utf-8").partition("\n")
    assert title.startswith("# ")
    assert body.strip()


def test_the_configuration_page_names_every_key() -> None:
    schema = json.loads((ROOT / "schema/i18n-gates.schema.json").read_text(encoding="utf-8"))
    page = (ROOT / "docs/configuration.md").read_text(encoding="utf-8")
    keys = set(schema["properties"]["i18n"]["properties"])
    keys |= set(schema["properties"]["a11y"]["properties"])
    assert {key for key in keys if key not in page} == set()
