# Commands

The commands of `i18n-gates`, their options, the report formats and the exit codes.

| Command | What it does |
|---|---|
| `i18n-gates check` | Runs the gates; the default command. `--gate i18n,constants` runs some of them, `--config PATH` reads another file, `--strict` fails on warnings too, `--preview` enables the preview rules, `--fix` applies the safe fixes ([I301](rules/I301.md)), `--no-baseline` reports every finding |
| `--format` | `text` (default), `github` (pull request annotations), `sarif` (code scanning), `gitlab` (Code Quality), `junit` (Bitrise, Jenkins, CircleCI, Azure DevOps) or `json` |
| `i18n-gates init` | Detects the catalogs, writes a commented `i18n-gates.toml`, runs `check`; `--force` overwrites |
| `i18n-gates baseline` | Records the current findings, so that `check` fails on new ones only |
| `i18n-gates explain I201` | Prints the page of a rule, offline |
| `i18n-gates plurals pl` | Prints the CLDR plural categories of a locale, with sample numbers |

Exit codes: 0 no error (warnings pass, unless `--strict`), 1 at least one error, 2 a
configuration or usage error, 3 an internal error (with the version and where to report it).
