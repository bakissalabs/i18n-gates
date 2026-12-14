"""The Homebrew formula the release workflow writes into the tap."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load() -> ModuleType:
    path = ROOT / "tools" / "homebrew_formula.py"
    spec = importlib.util.spec_from_file_location("homebrew_formula", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


homebrew = _load()

URL = "https://files.pythonhosted.org/packages/ab/cd/i18n_gates-1.0.0.tar.gz"
SHA = "0" * 64


def _release(*files: dict[str, Any]) -> dict[str, Any]:
    return {"urls": list(files)}


def _file(kind: str, sha256: str = SHA, url: str = URL) -> dict[str, Any]:
    return {"packagetype": kind, "url": url, "digests": {"sha256": sha256}}


def test_the_formula_installs_the_sdist_on_python_3_13() -> None:
    text = homebrew.formula(URL, SHA)
    assert "class I18nGates < Formula\n" in text
    assert f'  url "{URL}"\n  sha256 "{SHA}"\n' in text
    assert '  depends_on "python@3.13"\n' in text
    assert 'shell_output("#{bin}/i18n-gates --version")' in text


def test_the_sdist_is_found_among_the_files() -> None:
    release = _release(_file("bdist_wheel", url="wheel"), _file("sdist"))
    assert homebrew.sdist(release, SHA) == URL


def test_another_sdist_is_refused() -> None:
    with pytest.raises(homebrew.ReleaseError, match="SHA-256 1111"):
        homebrew.sdist(_release(_file("sdist", sha256="1" * 64)), SHA)


def test_a_release_without_sdist_is_refused() -> None:
    with pytest.raises(homebrew.ReleaseError, match="found 0"):
        homebrew.sdist(_release(_file("bdist_wheel")), SHA)
