"""The documentation pins the version it ships with."""

from __future__ import annotations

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
