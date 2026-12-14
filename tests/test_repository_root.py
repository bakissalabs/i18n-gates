"""Paths in every output start from the repository root, wherever the configuration lies.

The reference project keeps its configuration in ``apps/shop`` of a repository; each test
copies it and marks its root with ``.git``. Set ``I18N_GATES_UPDATE_REFERENCES=1`` to rewrite
the reference outputs after a deliberate change, then review the diff.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from i18n_gates import __version__, baseline, cli, files
from i18n_gates.gates import Project
from test_report_formats import CHECKS

TESTS = Path(__file__).parent
FIXTURE = TESTS / "fixtures" / "repository"
REFERENCES = TESTS / "reports"
EXTENSIONS = {
    "text": "txt",
    "json": "json",
    "sarif": "sarif.json",
    "github": "github.txt",
    "gitlab": "gitlab.json",
    "junit": "junit.xml",
}


def repository(tmp_path: Path, *, marker: str | None = "folder") -> Path:
    """A copy of the reference repository; its configuration file."""
    root = tmp_path / "repository"
    shutil.copytree(FIXTURE, root)
    if marker == "folder":
        (root / ".git").mkdir()
    elif marker == "file":  # a worktree or a submodule
        (root / ".git").write_text("gitdir: ../.git/worktrees/repository\n", encoding="utf-8")
    return root / "apps" / "shop" / "i18n-gates.toml"


def run(
    capsys: pytest.CaptureFixture[str], config: Path, *arguments: str, command: str = "check"
) -> tuple[int, str, str]:
    code = cli.main([command, "--config", str(config), *arguments])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize("name", EXTENSIONS)
def test_reference_output(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = repository(tmp_path)
    monkeypatch.chdir(tmp_path)
    code, out, err = run(capsys, config, "--format", name)
    assert (code, err) == (cli.FINDINGS, "")
    if name in CHECKS:
        CHECKS[name](out)
    # The version of the tool changes with every release, not the reference.
    out = out.replace(f'"version": "{__version__}"', '"version": "<version>"')
    reference = REFERENCES / f"repository.{EXTENSIONS[name]}"
    if os.environ.get("I18N_GATES_UPDATE_REFERENCES"):
        reference.write_text(out, encoding="utf-8", newline="\n")
    assert out == reference.read_text(encoding="utf-8")


def test_every_path_starts_from_the_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _code, out, _err = run(capsys, repository(tmp_path), "--format", "json")
    findings = json.loads(out)["findings"]
    assert findings
    assert {finding["path"].partition("shop/")[0] for finding in findings} == {"apps/"}
    # The messages that name a file name it from the root too; G002 quotes a pattern.
    messages = [f["message"] for f in findings if f["rule"] in {"I001", "I004"}]
    assert len(messages) == 3
    assert all("apps/shop/web/" in message for message in messages)
    assert sorted(f["message"] for f in findings if f["rule"] == "I005") == [
        "de-DE is declared but has no catalog (expected apps/shop/mobile/de-DE.json)",
        "the fr catalog serves no locale declared in apps/shop/mobile/Locales.swift",
    ]


def test_a_worktree_marks_its_root_with_a_git_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _code, out, _err = run(capsys, repository(tmp_path, marker="file"))
    assert out == (REFERENCES / "repository.txt").read_text(encoding="utf-8")


def test_without_a_repository_paths_start_from_the_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _code, out, _err = run(capsys, repository(tmp_path, marker=None))
    reference = (REFERENCES / "repository.txt").read_text(encoding="utf-8")
    assert out == reference.replace("apps/shop/", "")


def test_the_baseline_records_paths_from_the_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = repository(tmp_path)
    assert run(capsys, config, command="baseline")[0] == cli.OK
    recorded = baseline.load(config.parent / baseline.BASELINE_FILE)
    assert {entry.path.partition("shop/")[0] for entry in recorded} == {"apps/"}
    code, out, _err = run(capsys, config, "--format", "github")
    assert code == cli.FINDINGS  # G001 and G002 are never recorded
    assert [line.split(",")[0] for line in out.splitlines()[:-1]] == [
        "::error file=apps/shop/i18n-gates.toml",
        "::error file=apps/shop/web/legal/fr.json",
    ]


def test_fix_finds_its_files_below_the_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = repository(tmp_path)
    romanian = config.parent / "web" / "ro.json"
    romanian.write_text('{\n  "cart": {\n    "title": "Coş"\n  }\n}\n', encoding="utf-8")
    _code, _out, err = run(capsys, config, "--fix")
    assert err == "i18n-gates: fixed 1 finding in 1 file\n"
    assert '"Coș"' in romanian.read_text(encoding="utf-8")


def test_the_root_is_the_nearest_folder_with_git(tmp_path: Path) -> None:
    inner = tmp_path / "outer" / "inner"
    (inner / "a" / "b").mkdir(parents=True)
    (tmp_path / "outer" / ".git").mkdir()
    assert files.repository_root(inner / "a" / "b") == tmp_path / "outer"
    (inner / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    assert files.repository_root(inner / "a" / "b") == inner
    assert files.repository_root(inner) == inner


def test_a_project_shows_paths_from_the_root(tmp_path: Path) -> None:
    config = repository(tmp_path)
    project = Project.of(config)
    assert (project.root, project.config_file, project.prefix) == (
        config.parent.resolve(),
        "i18n-gates.toml",
        "apps/shop/",
    )
    assert project.shown("web/fr.json") == "apps/shop/web/fr.json"
    assert project.local("apps/shop/web/fr.json") == "web/fr.json"
    assert Project.of(config.parents[2] / "i18n-gates.toml").prefix == ""
