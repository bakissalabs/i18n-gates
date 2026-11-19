"""The command line: ``i18n-gates check`` (the default command), ``init``, ``explain``, ``plurals``.

Exit codes: 0 no finding that fails the check; 1 findings; 2 configuration or usage error;
3 internal error, reported with the version and where to report it.
"""

from __future__ import annotations

import argparse
import difflib
import os
import sys
import traceback
from collections.abc import Sequence
from importlib import resources
from pathlib import Path
from typing import TextIO

from i18n_gates import __version__, config, fix, init, locales, plurals, rules, runner
from i18n_gates.gates import GATES, Project
from i18n_gates.report import REPORTERS, ReportOptions
from i18n_gates.rules import Severity

OK, FINDINGS, USAGE, INTERNAL = 0, 1, 2, 3
ISSUES_URL = "https://github.com/bakissalabs/i18n-gates/issues"
COMMANDS = ("check", "init", "explain", "plurals")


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
    check.add_argument(
        "--gate",
        metavar="NAMES",
        help=f"comma-separated gates to run ({', '.join(GATES)}); default: every configured one",
    )
    check.add_argument(
        "--config",
        metavar="PATH",
        type=Path,
        default=Path(config.CONFIG_FILE),
        help=f"configuration file (default: {config.CONFIG_FILE})",
    )
    check.add_argument("--strict", action="store_true", help="fail on warnings too")
    check.add_argument("--preview", action="store_true", help="enable the preview rules")
    check.add_argument(
        "--fix", action="store_true", help="apply the safe fixes (I301) before reporting"
    )
    check.add_argument(
        "--format", choices=tuple(REPORTERS), default="text", help="output format (default: text)"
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
        if options.command == "explain":
            return _explain(options.rule)
        if options.command == "plurals":
            return _plurals(options.locale)
        if options.command == "init":
            return _init(options.root, force=options.force)
        return _check(options)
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


def _check(options: argparse.Namespace) -> int:
    config_path: Path = options.config
    try:
        settings = config.load(config_path)
    except config.ConfigError as error:
        sys.stderr.write(f"{error}\n")
        return USAGE
    try:
        gates = runner.select_gates(settings, _gate_names(options.gate))
    except runner.UsageError as error:
        sys.stderr.write(f"i18n-gates: error: {error}\n")
        return USAGE
    root = config_path.resolve().parent
    project = Project(root, config_path.name)
    findings = runner.run(settings, project, gates, preview=options.preview)
    if options.fix:
        outcome = fix.apply(settings, project, findings)
        for skipped in outcome.skipped:
            sys.stderr.write(f"i18n-gates: not fixed: {skipped}\n")
        sys.stderr.write(f"{outcome.summary()}\n")
        if outcome.files:
            findings = runner.run(settings, project, gates, preview=options.preview)
    report = REPORTERS[options.format](
        findings, ReportOptions(version=__version__, color=color_enabled(sys.stdout))
    )
    sys.stdout.write(report)
    failing = {Severity.ERROR, Severity.WARNING} if options.strict else {Severity.ERROR}
    return FINDINGS if any(finding.severity in failing for finding in findings) else OK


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
