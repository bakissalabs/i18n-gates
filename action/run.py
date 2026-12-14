"""The GitHub Action: run i18n-gates from its own checkout, then fill the job summary and outputs.

``action.yml`` starts this script with the runner's Python and passes the inputs as ``INPUT_*``
environment variables. Nothing is installed or downloaded: the package is imported from the
``src`` folder next to this one. The report the user asked for goes to the log, where GitHub
turns the ``github`` format into annotations. GitHub shows only ten annotations of each kind per
step, so every finding is also listed in the job summary, from a second, JSON run of the same
check.
"""

from __future__ import annotations

import contextlib
import html
import io
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from i18n_gates import cli

#: The exit code of a configuration or usage error, as the command line uses it.
USAGE = 2

#: Findings listed in the job summary; GitHub refuses a summary over 1 MiB.
SUMMARY_LIMIT = 500

#: Characters of a message kept in a row of the summary.
MESSAGE_LIMIT = 300

_FORMATS = ("text", "json", "sarif", "github", "gitlab", "junit")
_MARKDOWN = str.maketrans({char: f"\\{char}" for char in "\\`*_[]|~#!"})

Main = Callable[[Sequence[str]], int]


class InputError(Exception):
    """An input of the action that cannot be used as given."""


@dataclass(frozen=True)
class Inputs:
    """The inputs of the action, validated."""

    working_directory: Path
    config: str
    gates: str
    baseline: str
    format: str
    strict: bool
    preview: bool
    sarif_file: str

    @classmethod
    def from_environment(cls, environ: Mapping[str, str]) -> Inputs:
        """Read the ``INPUT_*`` variables that action.yml sets."""

        def text(name: str, default: str = "") -> str:
            return environ.get(f"INPUT_{name}", "").strip() or default

        output = text("FORMAT", "github")
        if output not in _FORMATS:
            raise InputError(f"format must be one of {', '.join(_FORMATS)}, not {output!r}")
        return cls(
            working_directory=Path(text("WORKING_DIRECTORY", ".")),
            config=text("CONFIG", "i18n-gates.toml"),
            gates=text("GATES"),
            baseline=text("BASELINE"),
            format=output,
            strict=_flag("strict", text("STRICT", "false")),
            preview=_flag("preview", text("PREVIEW", "false")),
            sarif_file=text("SARIF_FILE"),
        )

    def arguments(self, output: str) -> list[str]:
        """The command line of a check with these inputs, in the given format."""
        arguments = ["check", "--format", output, "--config", self.config]
        if self.gates:
            arguments += ["--gate", self.gates]
        if self.baseline:
            arguments += ["--baseline", self.baseline]
        if self.strict:
            arguments.append("--strict")
        if self.preview:
            arguments.append("--preview")
        return arguments


def _flag(name: str, value: str) -> bool:
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    raise InputError(f"{name} must be true or false, not {value!r}")


def quiet(main: Main, arguments: Sequence[str]) -> tuple[int, str]:
    """Run the command line with its output captured and its messages dropped.

    The messages, such as what the baseline hides, were already shown by the visible run.
    """
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
        code = main(arguments)
    return code, stdout.getvalue()


def summary(document: Mapping[str, Any], environ: Mapping[str, str]) -> str:
    """The Markdown job summary: the totals, then one row per finding."""
    errors = document["summary"]["errors"]
    warnings = document["summary"]["warnings"]
    findings: list[dict[str, Any]] = document["findings"]
    if not findings:
        return "### i18n-gates: no problems found\n"
    lines = [
        f"### i18n-gates: {_count(errors, 'error')} and {_count(warnings, 'warning')}",
        "",
        "| Severity | Rule | Where | Message |",
        "| --- | --- | --- | --- |",
    ]
    lines += [_row(finding, environ) for finding in findings[:SUMMARY_LIMIT]]
    if len(findings) > SUMMARY_LIMIT:
        rest = len(findings) - SUMMARY_LIMIT
        lines += [
            "",
            f"And {_count(rest, 'more finding')}: run `i18n-gates check` for the full list.",
        ]
    return "\n".join(lines) + "\n"


def failure_summary(code: int) -> str:
    """The job summary of a check that could not run."""
    return f"### i18n-gates could not run (exit code {code})\n\nThe log of this step says why.\n"


def _row(finding: Mapping[str, Any], environ: Mapping[str, str]) -> str:
    rule = f"[{finding['rule']}]({finding['docs']}) {_cell(finding['slug'])}"
    where = finding["path"]
    if finding["line"] is not None:
        where += f":{finding['line']}"
    where = _cell(where)
    link = _source_link(finding, environ)
    if link:
        where = f"[{where}]({link})"
    message = finding["message"]
    if len(message) > MESSAGE_LIMIT:
        message = message[: MESSAGE_LIMIT - 1] + "…"
    return f"| {finding['severity']} | {rule} | {where} | {_cell(message)} |"


def _cell(value: str) -> str:
    """A value as plain text in a Markdown table cell: no markup, no HTML, on one line."""
    flat = " ".join(value.split())
    return html.escape(flat, quote=False).translate(_MARKDOWN)


def _source_link(finding: Mapping[str, Any], environ: Mapping[str, str]) -> str | None:
    """A link to the line of the finding in the checked commit, when the run knows it."""
    server = environ.get("GITHUB_SERVER_URL")
    repository = environ.get("GITHUB_REPOSITORY")
    commit = environ.get("GITHUB_SHA")
    path: str = finding["path"]
    if not (server and repository and commit) or path.startswith("../"):
        return None
    link = f"{server}/{repository}/blob/{commit}/{quote(path)}"
    return f"{link}#L{finding['line']}" if finding["line"] is not None else link


def _count(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _append(variable: str, text: str, environ: Mapping[str, str]) -> None:
    """Append to the file a runner variable names, if the run has one."""
    target = environ.get(variable)
    if target:
        with Path(target).open("a", encoding="utf-8") as stream:
            stream.write(text)


def _enter(folder: Path) -> None:
    """Make the working directory the current one."""
    try:
        os.chdir(folder)
    except OSError as error:
        raise InputError(f"working-directory {folder}: {error.strerror}") from error


def run(environ: Mapping[str, str], main: Main = cli.main) -> int:
    """Run the action and return the exit code of the check."""
    # The runner reads the log as UTF-8, whatever the console code page of Windows.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    try:
        inputs = Inputs.from_environment(environ)
        _enter(inputs.working_directory)
    except InputError as error:
        sys.stdout.write(f"::error title=i18n-gates::{error}\n")
        _append("GITHUB_OUTPUT", f"exit-code={USAGE}\n", environ)
        return USAGE
    sys.stdout.flush()
    code = main(inputs.arguments(inputs.format))
    sys.stdout.flush()
    outputs = {"exit-code": str(code)}
    if code in {0, 1}:
        _, report = quiet(main, inputs.arguments("json"))
        document = json.loads(report)
        outputs["errors"] = str(document["summary"]["errors"])
        outputs["warnings"] = str(document["summary"]["warnings"])
        _append("GITHUB_STEP_SUMMARY", summary(document, environ), environ)
        if inputs.sarif_file:
            _, sarif = quiet(main, inputs.arguments("sarif"))
            target = Path(inputs.sarif_file).resolve()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(sarif, encoding="utf-8")
            outputs["sarif-file"] = str(target)
    else:
        _append("GITHUB_STEP_SUMMARY", failure_summary(code), environ)
    _append("GITHUB_OUTPUT", "".join(f"{k}={v}\n" for k, v in outputs.items()), environ)
    return code


if __name__ == "__main__":
    sys.exit(run(os.environ))
