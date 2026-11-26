"""Settings shared by every test."""

from __future__ import annotations

from pathlib import Path

import pytest

from i18n_gates import files

#: The folder that holds the tests, the root of a checkout or of a source distribution.
CHECKOUT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _fixtures_stand_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each fixture project stands for a repository of its own.

    The search for the repository root would otherwise reach this checkout, or a repository
    around it, and prefix every reference output with ``tests/fixtures/<project>/``. A test
    that builds its own repository elsewhere still finds it.
    """
    lookup = files.repository_root

    def repository_root(start: Path) -> Path | None:
        found = lookup(start)
        return None if found is not None and CHECKOUT.is_relative_to(found) else found

    monkeypatch.setattr(files, "repository_root", repository_root)
