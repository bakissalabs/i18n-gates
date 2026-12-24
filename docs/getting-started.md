# Getting started

Check the catalogs of an app, a backend or a site in a minute, then on every pull request with
GitHub Actions, any other CI or pre-commit.

You need Python 3.11 or later, and nothing else.

## Write a configuration

```bash
uvx i18n-gates init
```

Without uv, install it first with `pipx install i18n-gates` or
`brew install bakissalabs/tap/i18n-gates`, then run `i18n-gates init`.

`init` detects the catalogs, writes a commented `i18n-gates.toml` and runs a first check. It
recognizes String Catalogs, Android `res/values*/strings.xml`, `messages/*.json`,
`locales/*/translation.json`, gettext catalogs and Flutter projects (it reads `l10n.yaml`).
[Configuration](configuration.md) explains every key of the file, and [Commands](commands.md)
every option.

## GitHub Actions

The Action runs with the runner's own Python (3.11 or later, as on the `-latest` runners;
elsewhere, run `actions/setup-python` first) and downloads nothing. It annotates the pull
request and lists the findings in the job summary.

```yaml
# .github/workflows/i18n.yml
name: i18n
on: [pull_request]
permissions:
  contents: read
jobs:
  i18n-gates:
    runs-on: ubuntu-latest  # macos-latest and windows-latest work too
    steps:
      - uses: actions/checkout@v7
      - uses: bakissalabs/i18n-gates@v1
```

Its inputs, all optional: `config`, `gates`, `baseline`, `format` (default `github`), `strict`,
`preview`, `sarif-file` and `working-directory`; its outputs: `exit-code`, `errors`, `warnings`
and `sarif-file`. To send the findings to code scanning as well:

```yaml
# .github/workflows/i18n.yml
name: i18n
on: [pull_request]
jobs:
  i18n-gates:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      security-events: write
    steps:
      - uses: actions/checkout@v7
      - id: i18n
        uses: bakissalabs/i18n-gates@v1
        with:
          sarif-file: i18n-gates.sarif
      - if: ${{ !cancelled() && steps.i18n.outputs.sarif-file }}
        uses: github/codeql-action/upload-sarif@v4
        with:
          sarif_file: ${{ steps.i18n.outputs.sarif-file }}
          category: i18n-gates
```

## Any other CI

```bash
uvx i18n-gates@1.1.1 check
```

`--format` prints what the CI displays: `gitlab` for GitLab Code Quality, `junit` for Bitrise,
Jenkins, CircleCI and Azure DevOps, `sarif` for code scanning.

## Pin the version

In CI, use `i18n-gates@1.1.1` with uvx, a full commit SHA for the Action (`uses:
bakissalabs/i18n-gates@<sha> # v1.1.1`). A minor release may ship a newer CLDR, which can
require a plural form that passed before; you then upgrade on purpose.

## pre-commit

The hook runs on the whole project when a catalog, the configuration, or a Go, Swift, Kotlin,
TypeScript, JavaScript or Dart file changes.

```yaml
repos:
  - repo: https://github.com/bakissalabs/i18n-gates
    rev: v1.1.1
    hooks:
      - id: i18n-gates
```

## An existing project

`i18n-gates baseline` records the current findings in `i18n-gates.baseline.json`; from then on
`check` fails on new findings only, and tells you how many recorded ones are fixed. A file that
cannot be read ([G001](rules/G001.md)) or an input that matches nothing ([G002](rules/G002.md))
is never recorded: it always fails. Expect [I201](rules/I201.md) on French, Spanish, Italian
and Portuguese catalogs written with `one` and `other` only: add their `many` form, or set the
categories you choose with `[i18n] plurals`.
