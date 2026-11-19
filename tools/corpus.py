"""Measure the a11y gate on the pinned open-source corpus of ``tools/corpus.toml``.

Each app is fetched at its pinned commit into ``--workdir`` as data only: no hook, submodule,
LFS object or symbolic link is ever materialized, and nothing from the clone is built, run or
imported. The gate then reads the configured UI directories through ``python -m i18n_gates``
taken from this repository's ``src/``, so the measurement needs no installation.

The output is a Markdown table of findings per app and rule, then every finding on its own
line. ``--output`` also writes them as JSON, ``--summary`` appends the table to a file (such
as ``$GITHUB_STEP_SUMMARY``), and ``--clone-only`` stops after fetching.

Exit codes: 0 every selected app was measured; 1 an app could not be fetched or checked;
2 the command line or ``corpus.toml`` is invalid.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
CORPUS_FILE = REPOSITORY_ROOT / "tools" / "corpus.toml"
SOURCE_DIRECTORY = REPOSITORY_ROOT / "src"
CONFIG_NAME = "i18n-gates.toml"

#: The rules of the a11y gate, then the input rules it shares with every gate.
RULES = ("A001", "A002", "A003", "A004", "G001", "G002")
#: The source files each platform holds, counted to show how much code was read.
EXTENSIONS = {"compose": ".kt", "swiftui": ".swift"}

OK, FAILED, USAGE = 0, 1, 2
#: Exit codes of ``i18n-gates check`` that come with a report: no finding, findings.
CHECK_REPORTED = (0, 1)

_COMMIT = re.compile(r"[0-9a-f]{40}")
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_FETCH_TIMEOUT = 900
_CHECK_TIMEOUT = 900

#: Configuration given to every git command: the clone is data, never code.
_GIT_SAFETY = (
    "-c", f"core.hooksPath={os.devnull}",
    "-c", "core.symlinks=false",
    "-c", "core.fsmonitor=false",
    "-c", "submodule.recurse=false",
    "-c", "protocol.file.allow=never",
)  # fmt: skip


class CorpusError(Exception):
    """``corpus.toml`` cannot be used as it is."""


class AppError(Exception):
    """One app could not be fetched or checked; the others still can."""


@dataclass(frozen=True, slots=True)
class App:
    """A pinned repository of the corpus and the UI directories the gate reads in it."""

    name: str
    repository: str
    commit: str
    license: str
    platform: str
    directories: dict[str, tuple[str, ...]]
    numeric_text: tuple[str, ...] = ()


@dataclass(slots=True)
class Result:
    """What the measurement of one app produced."""

    app: App
    source_files: int = 0
    findings: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    def counts(self) -> Counter[str]:
        """The number of findings by rule ID."""
        return Counter(finding["rule"] for finding in self.findings)


# ---------------------------------------------------------------------------- the corpus


def load_corpus(path: Path) -> list[App]:
    """Read and validate every ``[[app]]`` entry of the corpus file."""
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise CorpusError(f"{path}: cannot read: {error.strerror}") from error
    except tomllib.TOMLDecodeError as error:
        raise CorpusError(f"{path}: invalid TOML: {error}") from error
    entries = document.get("app")
    if not isinstance(entries, list) or not entries:
        raise CorpusError(f"{path}: expected a non-empty [[app]] array")
    apps = [_parse_app(entry, index) for index, entry in enumerate(entries)]
    names = Counter(app.name for app in apps)
    duplicates = sorted(name for name, count in names.items() if count > 1)
    if duplicates:
        raise CorpusError(f"{path}: duplicate app names: {', '.join(duplicates)}")
    return apps


def _parse_app(entry: object, index: int) -> App:
    where = f"app[{index}]"
    if not isinstance(entry, dict):
        raise CorpusError(f"{where}: expected a table")
    known = {"name", "repository", "commit", "license", "platform", "numeric-text", *EXTENSIONS}
    unknown = sorted(set(entry) - known)
    if unknown:
        raise CorpusError(f"{where}: unknown keys: {', '.join(unknown)}")

    def text(key: str) -> str:
        value = entry.get(key)
        if not isinstance(value, str) or not value:
            raise CorpusError(f"{where}.{key}: expected a non-empty string")
        return value

    name = text("name")
    if not _NAME.fullmatch(name):
        raise CorpusError(f"{where}.name: {name!r} is not a lowercase slug")
    repository = text("repository")
    if not repository.startswith("https://"):
        raise CorpusError(f"{where}.repository: expected an https:// URL")
    commit = text("commit")
    if not _COMMIT.fullmatch(commit):
        raise CorpusError(f"{where}.commit: expected a full 40-character lowercase hex SHA")
    platform = text("platform")
    if platform not in EXTENSIONS:
        raise CorpusError(f"{where}.platform: expected one of {', '.join(EXTENSIONS)}")
    directories = {
        key: _directories(entry[key], f"{where}.{key}") for key in EXTENSIONS if key in entry
    }
    if platform not in directories:
        raise CorpusError(f"{where}: a {platform} app needs a {platform} list of directories")
    numeric_text = (
        _patterns(entry["numeric-text"], f"{where}.numeric-text") if "numeric-text" in entry else ()
    )
    return App(name, repository, commit, text("license"), platform, directories, numeric_text)


def _patterns(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise CorpusError(f"{where}: expected a non-empty array of regular expressions")
    for pattern in value:
        if not isinstance(pattern, str) or not pattern:
            raise CorpusError(f"{where}: expected non-empty strings")
        try:
            re.compile(pattern)
        except re.error as error:
            message = f"{where}: {pattern!r} is not a valid regular expression: {error}"
            raise CorpusError(message) from error
    return tuple(value)


def _directories(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise CorpusError(f"{where}: expected a non-empty array of directories")
    for directory in value:
        if not isinstance(directory, str) or not directory:
            raise CorpusError(f"{where}: expected non-empty strings")
        segments = directory.split("/")
        if directory.startswith("/") or "\\" in directory or {"", ".", ".."} & set(segments):
            raise CorpusError(f"{where}: {directory!r} is not a plain relative POSIX path")
        if any(char in directory for char in "*?{}"):
            raise CorpusError(f"{where}: {directory!r} must name a directory, not a pattern")
    return tuple(value)


# ---------------------------------------------------------------------------- fetching


def _git(clone: Path, *arguments: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    """Run git in ``clone`` with the safety configuration and no prompt, without raising."""
    environment = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_LFS_SKIP_SMUDGE": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    try:
        return subprocess.run(  # noqa: S603 - fixed git command, arguments from corpus.toml
            ["git", *_GIT_SAFETY, *arguments],  # noqa: S607 - git is looked up on PATH
            cwd=clone,
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as error:
        raise AppError("git is not installed or not on PATH") from error
    except subprocess.TimeoutExpired as error:
        raise AppError(f"git {arguments[0]} timed out after {timeout} s") from error


def _require(result: subprocess.CompletedProcess[str], action: str) -> None:
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        raise AppError(f"{action} failed: {detail[-1] if detail else f'exit {result.returncode}'}")


def _head(clone: Path) -> str | None:
    """The commit checked out in ``clone``, or ``None`` when there is none yet."""
    if not (clone / ".git").is_dir():
        return None
    result = _git(clone, "rev-parse", "--verify", "--quiet", "HEAD")
    return result.stdout.strip() if result.returncode == 0 else None


def fetch(app: App, workdir: Path) -> Path:
    """Check out ``app`` at its pinned commit in ``workdir/<name>``, reusing a matching clone."""
    clone = workdir / app.name
    if _head(clone) != app.commit:
        clone.mkdir(parents=True, exist_ok=True)
        # An empty template: no sample hook, whatever init.templateDir says.
        _require(_git(clone, "init", "--quiet", "--template="), "git init")
        _require(
            _git(
                clone,
                "fetch",
                "--quiet",
                "--depth",
                "1",
                "--no-tags",
                "--no-recurse-submodules",
                app.repository,
                app.commit,
                timeout=_FETCH_TIMEOUT,
            ),
            f"fetching {app.commit} from {app.repository}",
        )
        _require(
            _git(clone, "checkout", "--quiet", "--force", "--detach", "FETCH_HEAD", timeout=600),
            "git checkout",
        )
    head = _head(clone)
    if head != app.commit:
        raise AppError(f"{clone} is at {head or 'no commit'}, not at the pinned {app.commit}")
    for directory in (path for paths in app.directories.values() for path in paths):
        if not (clone / directory).is_dir():
            raise AppError(f"{directory!r} is not a directory at {app.commit[:12]}")
    return clone


def count_source_files(app: App, clone: Path) -> int:
    """The number of distinct source files under the configured directories."""
    found: set[Path] = set()
    for platform, directories in app.directories.items():
        pattern = f"*{EXTENSIONS[platform]}"
        for directory in directories:
            found.update(path for path in (clone / directory).rglob(pattern) if path.is_file())
    return len(found)


# ---------------------------------------------------------------------------- checking


def write_config(app: App, clone: Path) -> Path:
    """Write the ``i18n-gates.toml`` that points the a11y gate at the app's UI directories.

    The app's ``numeric-text`` patterns, when it has some, tell A001 which of its own helpers
    format numbers.
    """
    lines = ["version = 1", "", "[a11y]"]
    # A JSON array of strings is a valid TOML array.
    lines += [f"{key} = {json.dumps(list(paths))}" for key, paths in app.directories.items()]
    if app.numeric_text:
        lines.append(f"numeric-text = {json.dumps(list(app.numeric_text))}")
    config = clone / CONFIG_NAME
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config


def run_check(config: Path) -> list[dict[str, Any]]:
    """Run the a11y gate with the preview rules and return the findings of its JSON report."""
    command = [
        sys.executable,
        # Neither the current directory nor the clone joins sys.path: only src/ does.
        "-P",
        "-m",
        "i18n_gates",
        "check",
        "--gate",
        "a11y",
        "--preview",
        "--format",
        "json",
        "--config",
        str(config),
    ]
    environment = {**os.environ, "PYTHONPATH": str(SOURCE_DIRECTORY), "NO_COLOR": "1"}
    try:
        result = subprocess.run(  # noqa: S603 - our own interpreter and package
            command,
            cwd=REPOSITORY_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_CHECK_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise AppError(f"i18n-gates check timed out after {_CHECK_TIMEOUT} s") from error
    if result.returncode not in CHECK_REPORTED:
        detail = result.stderr.strip() or result.stdout.strip() or "no output"
        raise AppError(f"i18n-gates check exited with {result.returncode}: {detail}")
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise AppError(f"i18n-gates check printed invalid JSON: {error}") from error
    if not isinstance(report, dict) or report.get("schema") != 1:
        raise AppError("i18n-gates check printed a JSON report of an unknown schema")
    findings: list[dict[str, Any]] = report["findings"]
    return findings


def measure(app: App, workdir: Path, *, clone_only: bool) -> Result:
    """Fetch one app and, unless ``clone_only``, run the gate on it."""
    result = Result(app)
    try:
        clone = fetch(app, workdir)
        result.source_files = count_source_files(app, clone)
        if not clone_only:
            result.findings = run_check(write_config(app, clone))
    except AppError as error:
        result.error = str(error)
    except OSError as error:
        result.error = f"{error.filename or workdir}: {error.strerror}"
    return result


# ---------------------------------------------------------------------------- reporting


def _sort_key(finding: dict[str, Any]) -> tuple[str, int, int, str, str]:
    return (
        finding["path"],
        finding["line"] or 0,
        finding["column"] or 0,
        finding["rule"],
        finding["message"],
    )


def _position(finding: dict[str, Any]) -> str:
    parts = [finding["path"], finding["line"], finding["column"]]
    return ":".join(str(part) for part in parts if part is not None)


def markdown_summary(results: list[Result], *, clone_only: bool) -> str:
    """A Markdown table: per app, the source files read and the findings per rule."""
    rules = list(RULES)
    rules += sorted({rule for result in results for rule in result.counts()} - set(RULES))
    columns = ["app", "platform", "files"] + ([] if clone_only else [*rules, "total"])
    lines = [
        "| " + " | ".join(columns) + " |",
        "|" + "|".join([" --- "] * 2 + [" ---: "] * (len(columns) - 2)) + "|",
    ]
    totals: Counter[str] = Counter()
    for result in results:
        counts = result.counts()
        totals.update(counts)
        cells = [result.app.name, result.app.platform, str(result.source_files)]
        if not clone_only:
            failed = result.error is not None
            cells += ["n/a" if failed else str(counts[rule]) for rule in rules]
            cells.append("n/a" if failed else str(counts.total()))
        lines.append("| " + " | ".join(cells) + " |")
    if not clone_only:
        # The total covers the measured apps only, files included.
        files = sum(result.source_files for result in results if result.error is None)
        cells = ["**total**", "", str(files), *(str(totals[rule]) for rule in rules)]
        lines.append("| " + " | ".join([*cells, str(totals.total())]) + " |")
    failures = [result for result in results if result.error is not None]
    if failures:
        lines += ["", "Not measured:", ""]
        lines += [f"- `{result.app.name}`: {result.error}" for result in failures]
    return "\n".join(lines) + "\n"


def finding_lines(results: list[Result]) -> list[str]:
    """Every finding as ``app  path:line:col  rule  message``, sorted by app then position."""
    return [
        f"{result.app.name}  {_position(finding)}  {finding['rule']}  {finding['message']}"
        for result in results
        for finding in sorted(result.findings, key=_sort_key)
    ]


def json_document(results: list[Result]) -> str:
    """The combined measurement as deterministic JSON: the apps, then every finding."""
    document = {
        "apps": [
            {
                "name": result.app.name,
                "repository": result.app.repository,
                "commit": result.app.commit,
                "license": result.app.license,
                "platform": result.app.platform,
                "source_files": result.source_files,
                "counts": dict(sorted(result.counts().items())),
                "error": result.error,
            }
            for result in results
        ],
        "findings": [
            {
                "app": result.app.name,
                "rule": finding["rule"],
                "severity": finding["severity"],
                "path": finding["path"],
                "line": finding["line"],
                "column": finding["column"],
                "message": finding["message"],
            }
            for result in results
            for finding in sorted(result.findings, key=_sort_key)
        ],
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------------------- command line


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Measure the a11y gate on the pinned corpus of tools/corpus.toml."
    )
    parser.add_argument(
        "--workdir",
        type=Path,
        required=True,
        help="directory that receives the clones; must be outside this repository",
    )
    parser.add_argument(
        "--app",
        action="append",
        metavar="NAME",
        help="measure only this app (repeatable); default: every app",
    )
    parser.add_argument("--output", type=Path, metavar="FILE", help="write the findings as JSON")
    parser.add_argument(
        "--summary", type=Path, metavar="FILE", help="append the Markdown summary to FILE"
    )
    parser.add_argument(
        "--clone-only", action="store_true", help="fetch the apps without running the gate"
    )
    parser.add_argument(
        "--corpus", type=Path, default=CORPUS_FILE, help="corpus file (default: tools/corpus.toml)"
    )
    return parser


def _select(apps: list[App], names: list[str] | None) -> list[App]:
    if not names:
        return apps
    by_name = {app.name: app for app in apps}
    unknown = sorted(set(names) - by_name.keys())
    if unknown:
        raise CorpusError(
            f"unknown app {', '.join(unknown)}; the corpus has {', '.join(sorted(by_name))}"
        )
    return [app for app in apps if app.name in names]


def _workdir(path: Path) -> Path:
    workdir = path.expanduser().resolve()
    if workdir.is_relative_to(REPOSITORY_ROOT):
        raise CorpusError(f"--workdir {workdir} must be outside the repository")
    try:
        workdir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise CorpusError(f"cannot create --workdir {workdir}: {error.strerror}") from error
    return workdir


def main(argv: Sequence[str] | None = None) -> int:
    """Run the measurement and return the exit code."""
    options = _parser().parse_args(argv)
    try:
        apps = _select(load_corpus(options.corpus), options.app)
        workdir = _workdir(options.workdir)
    except CorpusError as error:
        print(f"corpus: error: {error}", file=sys.stderr)
        return USAGE

    results = []
    for app in apps:
        print(f"{app.name}: {app.repository} at {app.commit[:12]}", file=sys.stderr, flush=True)
        result = measure(app, workdir, clone_only=options.clone_only)
        if result.error is not None:
            print(f"{app.name}: error: {result.error}", file=sys.stderr, flush=True)
        results.append(result)

    summary = markdown_summary(results, clone_only=options.clone_only)
    print(summary)
    for line in finding_lines(results):
        print(line)
    try:
        if options.output is not None:
            options.output.write_text(json_document(results), encoding="utf-8")
        if options.summary is not None:
            with options.summary.open("a", encoding="utf-8") as stream:
                stream.write(summary)
    except OSError as error:
        print(f"corpus: error: cannot write {error.filename}: {error.strerror}", file=sys.stderr)
        return FAILED
    return FAILED if any(result.error is not None for result in results) else OK


if __name__ == "__main__":
    sys.exit(main())
