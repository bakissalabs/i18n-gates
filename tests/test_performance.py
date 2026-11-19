"""A check of the performance reference project: 4 surfaces, 13 locales, 2,000 keys each.

The check runs in process, as ``i18n-gates check`` would, a few times; the best run counts, so
that a busy machine does not fail it. The time limit applies only when
``I18N_GATES_PERFORMANCE`` is set, as the ``performance`` job of the CI does on one known
runner: elsewhere the test only proves the project is checked, correctly. The measured time is
added to ``GITHUB_STEP_SUMMARY`` when that file is given.
"""

from __future__ import annotations

import gc
import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

import perf_fixture
from i18n_gates import cli, config, runner
from i18n_gates.gates import Project
from i18n_gates.gates.i18n import loader

#: The longest a check of the project may take, in seconds, on the CI runner.
LIMIT = 1.5
#: The runs measured when the limit applies; the best one counts.
RUNS = 3


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The generated project, written once for the module: generating it is not measured."""
    return perf_fixture.write(tmp_path_factory.mktemp("performance"))


def test_every_surface_has_every_locale_and_key(project: Path) -> None:
    settings = config.load(project)
    assert settings.i18n is not None
    where = Project(project.parent, project.name)
    for surface in settings.i18n.surfaces:
        loaded = loader.load(surface, settings.i18n, where)
        assert len(loaded.catalogs) == len(perf_fixture.LOCALES), surface.name
        for locale, catalog in loaded.catalogs.items():
            # An array item (name[0]) or a device variant (name[device=iphone]) is part of its
            # entry; the untranslatable app name comes on top.
            entries = {key.partition("[")[0] for key in catalog.keys} - {"app_name"}
            assert len(entries) == perf_fixture.KEYS, (surface.name, locale)


def test_check_is_fast_and_finds_nothing(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    timed = bool(os.environ.get("I18N_GATES_PERFORMANCE"))
    best = float("inf")
    for _ in range(RUNS if timed else 1):
        start = time.perf_counter()
        code = cli.main(["check", "--config", str(project)])
        best = min(best, time.perf_counter() - start)
        captured = capsys.readouterr()
        assert (code, captured.out, captured.err) == (cli.OK, "No problems found.\n", "")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as file:
            file.write(f"Check of the performance project: {best:.3f} s (limit {LIMIT} s)\n")
    if timed:
        assert best < LIMIT, f"the check took {best:.3f} s"


@pytest.fixture
def collector() -> Iterator[None]:
    """Leave the cyclic collector as it was found, whatever a test does to it."""
    enabled = gc.isenabled()
    yield
    if enabled:
        gc.enable()
    else:
        gc.disable()


@pytest.mark.usefixtures("collector")
@pytest.mark.parametrize("enabled", [True, False])
def test_the_collector_is_suspended_then_restored(*, enabled: bool) -> None:
    if enabled:
        gc.enable()
    else:
        gc.disable()
    with runner._without_cycle_collection():
        assert not gc.isenabled()
    assert gc.isenabled() is enabled
