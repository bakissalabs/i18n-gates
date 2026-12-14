"""The command line: ``check`` (default), ``init``, ``baseline``, ``explain``, ``plurals``.

Exit codes: 0 no finding that fails the check; 1 findings; 2 configuration or usage error;
3 internal error, reported with the version and where to report it.
"""

from __future__ import annotations

import argparse
import difflib
import os
import re
import shlex
import sys
import traceback
from collections.abc import Callable, Sequence
from importlib import resources
from pathlib import Path
from typing import NamedTuple, TextIO

from i18n_gates import __version__, baseline, config, fix, init, locales, plurals, rules, runner
from i18n_gates.gates import GATES, Project
from i18n_gates.model import Finding
from i18n_gates.report import REPORTERS, ReportOptions
from i18n_gates.rules import Severity

OK, FINDINGS, USAGE, INTERNAL = 0, 1, 2, 3
ISSUES_URL = "https://github.com/bakissalabs/i18n-gates/issues"
COMMANDS = ("check", "init", "baseline", "explain", "plurals")
#: A word that both shells of Windows take as it is.
PLAIN_ON_WINDOWS = re.compile(r"[\w.:~\\/-]+")


class _Parser(argparse.ArgumentParser):
    """Exits with the usage code on a bad command line, as argparse does, but testably."""

    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        sys.stderr.write(f"{self.prog}: error: {message}\n")
        raise SystemExit(USAGE)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="i18n-gates",
        description="Catch broken translations before your users do.",
        epilog="Without a command, i18n-gates runs check.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"i18n-gates {__version__} (CLDR {plurals.CLDR_VERSION})",
    )
    commands = parser.add_subparsers(dest="command", metavar="command", parser_class=_Parser)

    check = commands.add_parser("check", help="run the gates (default)")
    _add_run_options(check)
    check.add_argument("--strict", action="store_true", help="fail on warnings too")
    check.add_argument(
        "--fix", action="store_true", help="apply the safe fixes (I301) before reporting"
    )
    check.add_argument(
        "--format", choices=tuple(REPORTERS), default="text", help="output format (default: text)"
    )
    known = check.add_mutually_exclusive_group()
    known.add_argument(
        "--baseline",
        metavar="PATH",
        type=Path,
        help=f"hide the findings this baseline records (default: {baseline.BASELINE_FILE} "
        "next to the configuration file, when it exists)",
    )
    known.add_argument(
        "--no-baseline", action="store_true", help="report every finding, ignoring the baseline"
    )

    record = commands.add_parser(
        "baseline",
        help="record the current findings, so that check fails only on new ones",
        description="Record the current findings, warnings included, in a baseline file; "
        "check then hides them and fails only on new ones. An unreadable or empty catalog "
        "(G001, G002) is never recorded.",
    )
    _add_run_options(record)
    record.add_argument(
        "--baseline",
        metavar="PATH",
        type=Path,
        help=f"file to write (default: {baseline.BASELINE_FILE} next to the configuration file)",
    )

    init_command = commands.add_parser(
        "init", help="detect the catalogs, write a commented configuration, then run check"
    )
    init_command.add_argument(
        "root", nargs="?", type=Path, default=Path(), help="project folder (default: current)"
    )
    init_command.add_argument(
        "--force", action="store_true", help=f"replace an existing {config.CONFIG_FILE}"
    )

    explain = commands.add_parser("explain", help="show the documentation of a rule")
    explain.add_argument("rule", help="rule ID or slug, such as I001 or missing-key")

    plural_rules = commands.add_parser(
        "plurals", help="show the CLDR plural categories of a locale, with sample numbers"
    )
    plural_rules.add_argument("locale", help="locale tag, such as pl or pt-PT")
    return parser


def _add_run_options(command: argparse.ArgumentParser) -> None:
    """The options that decide what the gates find, shared by check and baseline."""
    command.add_argument(
        "--gate",
        metavar="NAMES",
        help=f"comma-separated gates to run ({', '.join(GATES)}); default: every configured one",
    )
    command.add_argument(
        "--config",
        metavar="PATH",
        type=Path,
        default=Path(config.CONFIG_FILE),
        help=f"configuration file (default: {config.CONFIG_FILE})",
    )
    command.add_argument("--preview", action="store_true", help="enable the preview rules")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return its exit code."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments or (arguments[0] not in COMMANDS and arguments[0] not in _TOP_LEVEL):
        arguments.insert(0, "check")
    for stream in (sys.stdout, sys.stderr):
        # Catalog text reaches the output; a legacy console encoding must not crash on it.
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")
    try:
        options = _parser().parse_args(arguments)
        return _COMMANDS.get(options.command, _check)(options)
    except SystemExit as exit_:
        return exit_.code if isinstance(exit_.code, int) else USAGE
    except Exception:  # noqa: BLE001 - the last resort turns any bug into exit code 3
        sys.stderr.write(
            f"i18n-gates {__version__}: internal error. Please report it at {ISSUES_URL} "
            "with the traceback below.\n\n"
        )
        traceback.print_exc(file=sys.stderr)
        return INTERNAL


_TOP_LEVEL = ("-h", "--help", "--version")


class _Run(NamedTuple):
    """A configuration loaded and its gates selected, ready to run."""

    settings: config.Config
    project: Project
    gates: list[str]
    preview: bool

    def findings(self) -> list[Finding]:
        return runner.run(self.settings, self.project, self.gates, preview=self.preview)

    def scope(self) -> baseline.Scope:
        return baseline.scope(self.settings, self.gates, preview=self.preview)


def _prepare(options: argparse.Namespace) -> _Run:
    """Load the configuration and select the gates; :class:`_UsageExit` on an error."""
    config_path: Path = options.config
    try:
        settings = config.load(config_path)
    except config.ConfigError as error:
        raise _UsageExit(str(error)) from None
    try:
        gates = runner.select_gates(settings, _gate_names(options.gate))
    except runner.UsageError as error:
        raise _UsageExit(f"i18n-gates: error: {error}") from None
    return _Run(settings, Project.of(config_path), gates, options.preview)


class _UsageExit(Exception):  # noqa: N818 - a control-flow signal, not an error
    """Stop with exit code 2 after writing this message on standard error."""


def _baseline_path(options: argparse.Namespace) -> Path:
    """The baseline file: the one named by ``--baseline``, else the one by the configuration."""
    named: Path | None = options.baseline
    return named if named is not None else options.config.parent / baseline.BASELINE_FILE


def _baseline(options: argparse.Namespace) -> int:
    try:
        run = _prepare(options)
    except _UsageExit as error:
        sys.stderr.write(f"{error}\n")
        return USAGE
    path = _baseline_path(options)
    previous: list[baseline.Entry] = []
    if path.is_file():
        try:
            previous = baseline.load(path)
        except baseline.BaselineError as error:  # nothing to keep from it: rewrite it whole
            sys.stderr.write(f"i18n-gates: replacing an unreadable baseline: {error}\n")
    findings = run.findings()
    recorded = baseline.merge(findings, previous, run.scope())
    try:
        baseline.write(path, recorded, version=__version__)
    except baseline.BaselineError as error:
        sys.stderr.write(f"i18n-gates: error: {error}\n")
        return USAGE
    recordable = len(baseline.recordable(findings))
    kept = sum(entry.count for entry in recorded) - recordable
    note = f"; kept {_count(kept, 'finding')} of rules this run did not check" if kept else ""
    sys.stdout.write(f"Recorded {_count(recordable, 'finding')} in {path}{note}.\n")
    unrecorded = len(findings) - recordable
    if unrecorded:
        sys.stderr.write(
            f"i18n-gates: {_count(unrecorded, 'finding')} of unreadable or empty catalogs "
            "(G001, G002) not recorded: check fails on them until they are fixed\n"
        )
    return OK


def _known(options: argparse.Namespace) -> tuple[Path, list[baseline.Entry]] | None:
    """The baseline a check applies, and its entries; ``None`` when it applies none."""
    if options.no_baseline:
        return None
    path = _baseline_path(options)
    if options.baseline is None and not path.is_file():
        return None
    if not path.exists():
        advice = f'run "{_record_command(options)}" to write it'
        raise _UsageExit(f"i18n-gates: error: {path}: no such baseline; {advice}")
    try:
        return path, baseline.load(path)
    except baseline.BaselineError as error:
        advice = f'run "{_record_command(options)}" to write it again'
        raise _UsageExit(f"i18n-gates: error: {error}; {advice}") from None


def _check(options: argparse.Namespace) -> int:
    try:
        run = _prepare(options)
        known = _known(options)
    except _UsageExit as error:
        sys.stderr.write(f"{error}\n")
        return USAGE
    findings = run.findings()
    if options.fix:
        outcome = fix.apply(run.settings, run.project, findings)
        for skipped in outcome.skipped:
            sys.stderr.write(f"i18n-gates: not fixed: {skipped}\n")
        sys.stderr.write(f"{outcome.summary()}\n")
        if outcome.files:
            findings = run.findings()
    if known is not None:
        findings = _apply_baseline(options, run, findings, *known)
    report = REPORTERS[options.format](
        findings, ReportOptions(version=__version__, color=color_enabled(sys.stdout))
    )
    if options.format == "github":
        # The runner reads workflow commands as UTF-8, whatever the console code page.
        reconfigure = getattr(sys.stdout, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    sys.stdout.write(report)
    failing = {Severity.ERROR, Severity.WARNING} if options.strict else {Severity.ERROR}
    return FINDINGS if any(finding.severity in failing for finding in findings) else OK


def _apply_baseline(
    options: argparse.Namespace,
    run: _Run,
    findings: list[Finding],
    path: Path,
    known: list[baseline.Entry],
) -> list[Finding]:
    """The findings the baseline does not know; what it hides and what is fixed, on stderr.

    Standard error, so that a machine-readable report on standard output stays valid.
    """
    comparison = baseline.compare(findings, known, run.scope())
    if comparison.known:
        sys.stderr.write(
            f"i18n-gates: {_count(comparison.known, 'known finding')} hidden by the "
            f"baseline {path}\n"
        )
    if comparison.fixed:
        verb = "is" if comparison.fixed == 1 else "are"
        sys.stderr.write(
            f"i18n-gates: {_count(comparison.fixed, 'finding')} recorded in {path} {verb} "
            f'fixed; run "{_record_command(options)}" to refresh it\n'
        )
    return comparison.new


def _record_command(options: argparse.Namespace) -> str:
    """The baseline command that records what this check looked at, in the same file."""
    words = ["i18n-gates", "baseline"]
    if options.config != Path(config.CONFIG_FILE):
        words.extend(("--config", str(options.config)))
    if options.gate is not None:
        words.extend(("--gate", options.gate))
    if options.preview:
        words.append("--preview")
    if options.baseline is not None:
        words.extend(("--baseline", str(options.baseline)))
    return _command_line(words)


def _command_line(words: list[str]) -> str:
    """``words`` as one line to paste in a shell of this platform.

    cmd.exe keeps the single quotes of POSIX as part of the word; no Windows file name holds a
    double quote.
    """
    return (
        shlex.join(words)
        if sys.platform != "win32"
        else " ".join(word if PLAIN_ON_WINDOWS.fullmatch(word) else f'"{word}"' for word in words)
    )


def _count(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _init(root: Path, *, force: bool) -> int:
    try:
        path = init.run(root, force=force, out=sys.stdout)
    except init.InitError as error:
        sys.stderr.write(f"i18n-gates: error: {error}\n")
        return USAGE
    return _check(_parser().parse_args(["check", "--config", str(path)]))


def _gate_names(value: str | None) -> list[str] | None:
    if value is None:
        return None
    names = [name.strip() for name in value.split(",") if name.strip()]
    for name in names:
        if name not in GATES:
            match = difflib.get_close_matches(name, GATES, n=1)
            hint = f"; did you mean {match[0]!r}?" if match else ""
            raise runner.UsageError(f"unknown gate {name!r}{hint}")
    if not names:
        raise runner.UsageError("--gate needs at least one gate name")
    return names


def color_enabled(stream: TextIO) -> bool:
    """Color only on a terminal, and never when NO_COLOR is set (https://no-color.org)."""
    return stream.isatty() and not os.environ.get("NO_COLOR")


def _explain(name: str) -> int:
    rule = rules.find(name)
    if rule is None:
        hint = rules.suggest(name)
        suffix = f"; did you mean {hint}?" if hint else ""
        sys.stderr.write(f"i18n-gates: error: unknown rule {name!r}{suffix}\n")
        return USAGE
    page = rule_page(rule.id)
    if page is None:
        maturity = "" if rule.maturity is rules.Maturity.STABLE else ", preview"
        page = (
            f"# {rule.id} {rule.slug}\n\n"
            f"Default: {rule.severity.value}{maturity}.\n\n{rule.summary}\n"
        )
    sys.stdout.write(f"{page.rstrip()}\n\n{rule.docs_url}\n")
    return OK


def rule_page(rule_id: str) -> str | None:
    """The documentation page of a rule as shipped in the package, if it is there."""
    page = resources.files("i18n_gates").joinpath("rules_docs", f"{rule_id}.md")
    try:
        return page.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return None


_KIND_TITLES = {
    plurals.Kind.CARDINAL: "Cardinal: the form of a count (I201)",
    plurals.Kind.ORDINAL: "Ordinal: the form of a rank, ICU selectordinal (I204)",
}


def _plurals(tag: str) -> int:
    try:
        locale = locales.normalize(tag)
    except locales.LocaleError as error:
        sys.stderr.write(f"i18n-gates: error: {error}\n")
        return USAGE
    found = plurals.lookup(locale)
    if found is None:
        sys.stderr.write(
            f"i18n-gates: error: CLDR {plurals.CLDR_VERSION} has no plural rules for {locale}\n"
        )
        return USAGE
    sys.stdout.write(describe_plurals(locale, found))
    return OK


def describe_plurals(locale: str, found: plurals.PluralRules) -> str:
    """The plural categories of a locale, required or not, with CLDR sample numbers."""
    origin = "" if found.locale == locale else f", the rules of {found.locale}"
    lines = [f"{locale} (CLDR {plurals.CLDR_VERSION}{origin})"]
    for kind in plurals.Kind:
        lines.extend(("", _KIND_TITLES[kind]))
        for category in found.of(kind):
            status = "required" if category.required else "optional"
            samples = [
                f"{label} {values}"
                for label, values in (
                    ("integers", category.integers),
                    ("decimals", category.decimals),
                )
                if values
            ]
            lines.append(f"  {category.name:<6} {status:<9} {samples[0]}")
            lines.extend(f"  {'':<6} {'':<9} {sample}" for sample in samples[1:])
    lines.extend(
        (
            "",
            "A category is required when some integer selects it. In the samples, 2~4 is a range,",
            "1c6 is 1000000 in compact notation, and … means the list goes on.",
        )
    )
    return "\n".join(lines) + "\n"


#: The command each subcommand runs; ``check`` is the default.
_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "init": lambda options: _init(options.root, force=options.force),
    "baseline": _baseline,
    "explain": lambda options: _explain(options.rule),
    "plurals": lambda options: _plurals(options.locale),
}
