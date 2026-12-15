# i18n-gates

**Catch broken translations before your users do.** One CI gate for iOS, Android, Flutter, Go
and web catalogs — exact CLDR plurals, cross-checked placeholders, zero dependencies.

[![CI](https://github.com/bakissalabs/i18n-gates/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/bakissalabs/i18n-gates/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/i18n-gates)](https://pypi.org/project/i18n-gates/)
[![Python](https://img.shields.io/pypi/pyversions/i18n-gates)](https://pypi.org/project/i18n-gates/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/bakissalabs/i18n-gates/blob/main/LICENSE)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/bakissalabs/i18n-gates/badge)](https://scorecard.dev/viewer/?uri=github.com/bakissalabs/i18n-gates)

Cross-platform parity for iOS, Android, Go and web, in three gates:

- **`i18n`**: every language of every surface — the catalogs of an app, a backend or a site —
  complete and safe to display: keys, placeholders, plural forms, typography.
- **`constants`**: the values your clients share with your server, such as error codes,
  identical in Go, Swift, Kotlin, TypeScript and Dart.
- **`a11y`**: SwiftUI and Compose code that breaks at large text sizes or hides actions from
  screen readers.

It runs in production on our own 13-language iOS, Android, Go and web app,
[Vukassa](https://vukassa.com).

![i18n-gates check on the example app: a Polish plural that lacks few and many](https://raw.githubusercontent.com/bakissalabs/i18n-gates/main/docs/demo.svg)

## Why

Three bugs that reached production, each in a single language, each invisible to the people
who reviewed the change:

- **A crash in Polish only.** A Polish translation of an iOS string added a `%2$@` that the
  English source did not have. The code passed one argument, and the app read a second one
  that did not exist. I101 and I102 compare every placeholder with the source.
- **A plural form CLDR requires, missing.** French, Spanish and Italian catalogs declared `one`
  and `other`, the forms every tutorial shows. CLDR 49 also gives them `many`, for exact
  millions ("1 million de jours"), which showed the wrong form. I201 knows the exact categories
  of every locale.
- **Every e-mail in one language broken.** A translated Go template lost its `{{end}}`. The
  template no longer parsed, and every e-mail sent in that language failed, while the English
  ones went out fine. I104 checks the actions of every template, the source included.

## Getting started

Add a configuration (`i18n-gates init` writes one for you, see below), then run it in CI.

**GitHub Actions.** The Action runs with the runner's own Python (3.11 or later, as on the
`-latest` runners; elsewhere, run `actions/setup-python` first) and downloads nothing. It
annotates the pull request and lists the findings in the job summary.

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

Its inputs, all optional: `config`, `gates`, `baseline`, `format` (default `github`),
`strict`, `preview`, `sarif-file` and `working-directory`; its outputs: `exit-code`, `errors`,
`warnings` and `sarif-file`. To send the findings to code scanning as well:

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

**Anywhere else.** It needs Python 3.11 or later, and nothing else.

```bash
uvx i18n-gates init          # detect the catalogs, write i18n-gates.toml, run a first check
uvx i18n-gates@1.0.0 check   # or: pipx install i18n-gates, brew install bakissalabs/tap/i18n-gates
```

`init` recognizes String Catalogs, Android `res/values*/strings.xml`, `messages/*.json`,
`locales/*/translation.json`, gettext catalogs and Flutter projects (it reads `l10n.yaml`).

**Pin the version in CI**: `i18n-gates@1.0.0` with uvx, a full commit SHA for the Action
(`uses: bakissalabs/i18n-gates@<sha> # v1.0.0`). A minor release may ship a newer CLDR, which
can require a plural form that passed before; you then upgrade on purpose.

**pre-commit.** The hook runs on the whole project when a catalog, the configuration, or a Go,
Swift, Kotlin, TypeScript, JavaScript or Dart file changes.

```yaml
repos:
  - repo: https://github.com/bakissalabs/i18n-gates
    rev: v1.0.0
    hooks:
      - id: i18n-gates
```

**An existing project.** `i18n-gates baseline` records the current findings in
`i18n-gates.baseline.json`; from then on `check` fails on new findings only, and tells you how
many recorded ones are fixed. A file that cannot be read (G001) or an input that matches
nothing (G002) is never recorded: it always fails. Expect I201 on French, Spanish, Italian and
Portuguese catalogs written with `one` and `other` only: add their `many` form, or set the
categories you choose with `[i18n] plurals`.

### The example app

[`examples/`](https://github.com/bakissalabs/i18n-gates/tree/main/examples) is a small wallet
app with an iOS app, an Android app, a Go backend and a web app, in English, French and Polish,
each with a few deliberate defects. Run in that folder, `i18n-gates check` prints the
following; paths start at the root of the repository, wherever you run it:

<!-- examples-output: generated by tools/demo.py, checked by tests/test_examples.py -->
```text
examples/android/app/src/main/java/com/acme/wallet/BalanceText.kt:10:5  error  A001  numeric text is clipped (maxLines = 1 with TextOverflow.Clip): at a large font size it shows a cut, wrong number without any sign; let it wrap, or end it with overflow = TextOverflow.Ellipsis
examples/android/app/src/main/res/values-fr/strings.xml:5:29  error  I105  "discount": bare % in a formatted string: write %% for a literal percent sign (the value ends with '%')
examples/android/app/src/main/res/values/strings.xml:7:5  error  I001  "card_frozen" is missing from pl (examples/android/app/src/main/res/values-pl/strings.xml)
examples/backend/apperr/codes.go:11:27  error  C001  "session_expired" is missing from source "kotlin" (set "error-codes"); declared here by "go"
examples/backend/i18n/active.fr.toml:8:10  error  I102  "email_payment_reminder" lost {{end}} of its source
examples/backend/i18n/active.fr.toml:8:10  error  I104  "email_payment_reminder": Go template: {{if .Overdue}} has no {{end}}
examples/ios/AcmeWallet/BalanceHeaderView.swift:13:24  error  A004  .system(size: 34) is a fixed point size: the text ignores Dynamic Type and stays small for people who enlarge it; use a text style (.body, .headline), or a @ScaledMetric size
examples/ios/AcmeWallet/Localizable.xcstrings:65:24  error  I101  "transfer.received" has %3$@, which its source does not have
examples/ios/AcmeWallet/Localizable.xcstrings:65:24  error  I102  "transfer.received" lost %2$@ of its source
examples/web/messages/fr.json:4:15  error  I102  "account.owner" lost {name} of its source
examples/web/messages/fr.json:4:15  error  I106  "account.owner": ICU: the apostrophe before {name} quotes it out of the message; write ’ (U+2019) or ''
examples/web/messages/pl.json:8:15  error  I201  "transactions.count": plural {count} has [one, other]; pl needs [one, few, many] (CLDR 49): add few, many

Found 12 errors and 0 warnings.
```
<!-- /examples-output -->

### Commands

| Command | What it does |
|---|---|
| `i18n-gates check` | Runs the gates; the default command. `--gate i18n,constants` runs some of them, `--config PATH` reads another file, `--strict` fails on warnings too, `--preview` enables the preview rules, `--fix` applies the safe fixes (I301), `--no-baseline` reports every finding |
| `--format` | `text` (default), `github` (pull request annotations), `sarif` (code scanning), `gitlab` (Code Quality), `junit` (Bitrise, Jenkins, CircleCI, Azure DevOps) or `json` |
| `i18n-gates init` | Detects the catalogs, writes a commented `i18n-gates.toml`, runs `check`; `--force` overwrites |
| `i18n-gates baseline` | Records the current findings, so that `check` fails on new ones only |
| `i18n-gates explain I201` | Prints the page of a rule, offline |
| `i18n-gates plurals pl` | Prints the CLDR plural categories of a locale, with sample numbers |

Exit codes: 0 no error (warnings pass, unless `--strict`), 1 at least one error, 2 a
configuration or usage error, 3 an internal error (with the version and where to report it).

## Formats

| `format =` | Platform | Plurals | Placeholders |
|---|---|---|---|
| `json` | Key-value bundles, flat or nested; go-i18n JSON | `.one`… suffixes or `{"one": …}` leaves | set by `placeholders` |
| `json` + `placeholders = "icu"` | next-intl, FormatJS (react-intl) | ICU, inline | `icu` |
| `android-strings` | Android, Compose Multiplatform | `<plurals>` | `printf` |
| `xcstrings` | iOS, macOS (Xcode 15 and later) | `variations.plural`, `%#@x@` substitutions | `apple-printf` |
| `strings`, `stringsdict` | iOS, macOS before String Catalogs | `.stringsdict` | `apple-printf` |
| `i18next` | Web, React, React Native | `_one`, `_other`… suffixes | `i18next` |
| `arb` | Flutter `gen_l10n` | ICU, inline | `icu`, and the `@key` placeholders |
| `go-i18n-toml` | Go `goi18n` | `one`, `other`… fields | `go-template` |
| `po` | gettext: GNU projects, Django, Lingui | `msgstr[n]`, against `Plural-Forms` | from `#, c-format`, `python-format`…; `icu` for Lingui |

`placeholders` takes `printf` (the full Java grammar: index, flags, width, precision, `%%`),
`apple-printf`, `icu` (nested `plural`, `select`, `selectordinal`, apostrophes),
`go-template`, `i18next` or `python-brace`. Android files are read with their attributes
(`translatable`, `formatted`, `tools:ignore`), `<string-array>`, `xliff:g` and resource
qualifiers (`values-es-rMX`, `values-b+sr+Latn`). Locale tags follow BCP 47, and the CLDR
lookup tries the full tag before the language (`pt-PT` before `pt`).

The `constants` gate reads Go `const`, Swift `static let` and `enum` raw values, Kotlin
`const val`, TypeScript and JavaScript `export const`, Dart `const`, or any file through a
regular expression.

## Rules

Every rule has a page: what it refuses, the bug it comes from, an example, its options and how
to suspend it.

| Rule | Slug | Default | What it refuses |
|---|---|---|---|
| [G001](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/G001.md) | `parse-error` | error | A file or an entry that cannot be read, reported at its position instead of stopping the run |
| [G002](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/G002.md) | `empty-input` | error | A surface, a source or an a11y entry that matches no file, or a catalog without a key |
| [I001](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I001.md) | `missing-key` | error | A key of the source locale missing from a locale |
| [I002](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I002.md) | `orphan-key` | error | A key of a locale absent from the source locale |
| [I003](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I003.md) | `empty-value` | error | An empty or whitespace-only value |
| [I004](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I004.md) | `duplicate-key` | error | A key defined twice in a file, or in two files of one locale |
| [I005](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I005.md) | `locale-mismatch` | error | Locales declared for a surface, in the configuration or in its code, that differ from its catalogs; with `same-locales`, surfaces that serve different locales |
| [I006](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I006.md) | `partial-namespace` | error | Keys listed in `partial` that a locale translates only in part: all or none |
| [I101](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I101.md) | `placeholder-unknown` | error | A placeholder that the source does not have |
| [I102](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I102.md) | `placeholder-missing` | error | A placeholder of the source lost; in a plural family, a form may leave it out ("Last day") if another has it |
| [I103](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I103.md) | `icu-syntax` | error | An invalid ICU message: unbalanced braces, malformed `plural` or `select` |
| [I104](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I104.md) | `template-syntax` | error | A Go template with `{{if}}`, `{{range}}` or `{{with}}` and no `{{end}}`, or a stray `{{end}}` |
| [I105](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I105.md) | `printf-invalid` | error | A format string its runtime refuses: Java or C printf, Python `%` or `str.format` |
| [I106](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I106.md) | `icu-apostrophe` | error | An apostrophe before `{` in ICU, which quotes the argument out of the message |
| [I201](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I201.md) | `plural-categories` | error | Plural categories that differ from the CLDR 49 categories of the locale |
| [I202](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I202.md) | `icu-missing-other` | error | An ICU `plural`, `select` or `selectordinal` without `other` |
| [I203](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I203.md) | `plural-unknown-locale` | error | A locale unknown to CLDR, in a catalog that has plurals |
| [I204](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I204.md) | `ordinal-categories` | error | `selectordinal` categories that differ from the CLDR ordinal categories |
| [I301](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I301.md) | `romanian-cedilla` | error | Romanian ş and ţ with a cedilla instead of a comma below; `--fix` repairs them |
| [I302](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I302.md) | `brand-inflected` | error | An inflection glued to a configured brand name |
| [I401](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I401.md) | `length-ratio` | warning | A translation much longer than its source, which may not fit on screen |
| [I402](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I402.md) | `untranslated` | off | A translation identical to its source, outside the allowed exceptions |
| [I403](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I403.md) | `xcstrings-state` | warning | A String Catalog entry that is new, needs review or is stale |
| [I404](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/I404.md) | `edge-whitespace` | warning | Leading or trailing whitespace that differs from the source |
| [C001](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/C001.md) | `constant-missing` | error | A source that lacks a value the others declare, or an expected one |
| [C002](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/C002.md) | `constant-extra` | error | A source that declares a value the others lack, or an unexpected one |
| [A001](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/A001.md) | `compose-clipped-number` | error | Numeric text clipped in Compose instead of wrapping or ending with an ellipsis |
| [A002](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/A002.md) | `fixed-height-text` | error, preview | Text in a fixed height that large text sizes overflow, in Compose and SwiftUI |
| [A003](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/A003.md) | `compose-semantics-erased` | error | `clearAndSetSemantics` that erases an action screen readers need |
| [A004](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/A004.md) | `swiftui-fixed-font-size` | error | A SwiftUI font size that does not scale with Dynamic Type |
| [A005](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/A005.md) | `swiftui-fixed-width-symbol` | error | An SF Symbol that grows with the text in a width that does not |
| [A006](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/A006.md) | `middle-truncated-single-line` | error | An identifier cut in the middle on a single line, in SwiftUI and Compose |
| [A007](https://github.com/bakissalabs/i18n-gates/blob/main/docs/rules/A007.md) | `header-title-overlay` | error, off until `title-overlay` is set | A header title laid over the controls of its row |

A preview rule runs with `--preview`, or when `[rules]` names it. `--strict` makes warnings
fail too. `[rules]`, `ignore` and `explain` accept the ID or the slug. A rule ID is never
reused; new rules take the next number of their family.

## Configuration

`i18n-gates.toml`, at the root of the repository (or anywhere with `--config`). An unknown key
is an error, with a suggestion. The JSON Schema is
[`schema/i18n-gates.schema.json`](https://github.com/bakissalabs/i18n-gates/blob/main/schema/i18n-gates.schema.json).

```toml
version = 1

[i18n]
source-locale = "en-US"
brand-names = ["Acme"]

[[i18n.surfaces]]
name = "ios"
format = "xcstrings"
files = "ios/Acme/Localizable.xcstrings"

[[i18n.surfaces]]
name = "android"
format = "android-strings"
files = "android/app/src/main/res/values{android}/strings.xml"
# The locales the app serves, read from its code instead of copied here.
locales = { from = "android/app/src/main/java/com/acme/SupportedLocales.kt", pattern = '"([a-z]{2}-[A-Z]{2})"' }

[[i18n.surfaces]]
name = "backend"
format = "json"
placeholders = "go-template"
files = "backend/i18n/{locale}.json"

[[i18n.surfaces]]
name = "web"
format = "json"
placeholders = "icu"
files = "web/messages/{locale}.json"
partial = [{ keys = "legal.*", locales = ["en-US", "fr-FR"] }]
ignore = [{ rule = "I002", keys = "debug.*", reason = "debug strings are English-only" }]

[[constants.sets]]
name = "error-codes"
sources = [
  { name = "go", files = "backend/internal/apperr/*.go" },
  { name = "swift", files = "ios/Acme/Core/ServerError.swift" },
  { name = "kotlin", files = "android/app/src/main/java/com/acme/ServerError.kt" },
]

[a11y]
compose = "android/app/src/main/java"
swiftui = "ios/Acme"
numeric-text = ['formatMoney\(', 'formatPrice\(']

[rules]
I402 = "warn"
```

| Section | Key | Meaning | Default |
|---|---|---|---|
| | `version` | The configuration format: `1` | required |
| `[i18n]` | `source-locale` | The locale every other locale is compared with | required, unless each surface sets its own |
| | `brand-names` | Names written identically in every language (I302) | `[]` |
| | `brand-apostrophe` | `"forbid"` also reports a suffix after an apostrophe (`Acme'yı`) (I302) | `"allow"` |
| | `same-locales` | Every surface serves the same locales (I005) | `false` |
| | `plurals` | Categories to require per language instead of CLDR's (I201), or for a locale CLDR does not know (I203) | `{}` |
| | `length-ratio`, `length-ratio-min-length` | The longest translation, as a multiple of its source, and the source length under which it does not apply (I401) | `1.6`, `12` |
| | `untranslated-allow` | Values allowed to stay identical to the source (I402) | `[]` |
| | `ignore` | Rules suspended for some keys or locales: `{ rule, keys, locales, reason }`; also accepted in a surface | `[]` |
| `[[i18n.surfaces]]` | `name`, `format`, `files` | A set of catalogs. `files` takes `*`, `**`, `{locale}`, or `{android}` for a resource folder qualifier | required |
| | `placeholders` | The placeholder syntax, when it is not the format's own | the format's |
| | `source-locale` | The source locale of this surface | `[i18n]`'s |
| | `locales` | The locales served: a list, or `{ from, pattern }` to read them from code | the catalogs found |
| | `partial` | Keys only some locales translate, all or none: `{ keys, locales }` (I006) | `[]` |
| `[[constants.sets]]` | `name`, `sources` | Values to compare: each source is `{ name, files }`, with `language` or `pattern` when the extension does not tell | required |
| | `expected` | The values every source must declare; without it, every source declares the same set | none |
| `[a11y]` | `compose`, `swiftui` | Directories or files of Compose and SwiftUI code | `[]` |
| | `numeric-text` | Regular expressions of the calls that produce numeric text (A001) | `[]` |
| | `numeric-hero` | Regular expressions that mark a Compose hero amount, searched in the whole call: it must shrink with `autoSize` before it ends with an ellipsis (A001) | `[]` |
| | `numeric-style` | Regular expressions of the text styles of amounts, searched in the `style` of a Compose text (A001) | `[]` |
| | `interactive-composables` | Names of the project's composables that are actions given as a trailing lambda (A003) | `[]` |
| | `fixed-metrics` | Regular expressions of values that never scale, such as density tokens: a SwiftUI width (A005) or a Compose height (A002) | `[]` |
| | `title-overlay` | `{ markers, container }`: the views that mark a header title, and the view that lays a header out (A007) | none |
| `[rules]` | | Severity by rule: `"error"`, `"warn"` (reported as a warning) or `"off"` | the rule's default |

In Kotlin and Swift, an a11y finding is suspended on its line, or alone on the line above,
with a reason: `// i18n-gates: ignore A003 -- decorative chart`. A suppression without a
reason suspends nothing.

## Compared with other tools

As of November 2026 (formatjs CLI 6.20).

| Tool | What it does | What it does not |
|---|---|---|
| formatjs CLI `verify` | Keys, ICU, Java and Apple printf syntax; reads `.xcstrings`, `.strings`, `.stringsdict`, `strings.xml` | One format per run; no exact CLDR categories, brands or typography; no Go |
| Asana/locheck | Keys, printf, iOS and Android plurals | `.xcstrings` plurals fixed to `one`/`other`; does not compare iOS with Android; no web, no Go |
| Android Lint | `MissingQuantity`, `StringFormatMatches`, `MissingTranslation` | Android only |
| compare-locales, pofilter | Mozilla formats and gettext | No `.xcstrings`, ICU, Go or CLDR categories |
| @lingual/i18n-check, i18next-cli | Web: keys, i18next suffixes | Web only |
| Lokalise, Crowdin, Phrase… | Checks inside their platform | Commercial; the checks run in the platform, not in your CI |
| SwiftLint, compose-lints, Accessibility Test Framework | SwiftLint: two accessibility rules; compose-lints: Compose API conventions; ATF: checks at runtime | No static check of fixed heights or clipped text |

What i18n-gates adds: one run and one configuration for every surface, the exact CLDR
categories of each locale, Go template actions, the Romanian comma below, inflected brand
names, values shared across languages (`constants`) and static accessibility patterns.
Already on formatjs for one web app? Keep it: i18n-gates is for the whole product.

## FAQ

**What does it not do?** It is not a translation management system and translates nothing.
It changes no content, except the deterministic fixes of `--fix` (I301). It does not extract
keys from your code or look for unused keys (i18next-parser and SwiftGen do). It opens no
network connection, sends no telemetry and runs no third-party code.

**Why Python?** The standard library reads JSON, XML, TOML and property lists, and every CI
runner has a Python 3. There is no dependency to install, audit or update, and no Node in the
CI of an iOS or Go project.

**Which CLDR version?** CLDR 49, generated from its data rather than copied; every plural
finding names it. A newer CLDR ships in a minor release, since it may require a category
that passed before. `[i18n] plurals` sets the categories by language when a product decides
otherwise.

**A key is wrong on purpose.** Suspend the rule for that key or locale with `ignore` and a
reason, in `[i18n]` or in the surface. `[rules]` changes a rule's severity for the whole
project.

**Monorepo?** Each surface has its own files, format, source locale and locales. Paths in the
output start at the repository root, so annotations land on the right lines.

**Does it run on Windows?** Yes: Python 3.11 to 3.15 on Linux, macOS and Windows, tested on
each. It reads UTF-8 with or without a BOM and CRLF line endings; patterns in the
configuration use `/` on every system.

**How fast is it?** Checking four surfaces of 13 locales and 2,000 keys each takes under
1.5 s on a GitHub runner, Python's start-up aside; a CI job enforces it.

**A false positive?** Open an issue with the smallest file that shows it. The a11y rules are
measured on a corpus of open-source Compose and SwiftUI apps, and a rule that reports what is
not a defect stays in preview.

## Contributing

See [CONTRIBUTING.md](https://github.com/bakissalabs/i18n-gates/blob/main/CONTRIBUTING.md).
Security issues: [SECURITY.md](https://github.com/bakissalabs/i18n-gates/blob/main/SECURITY.md).
Changes: [CHANGELOG.md](https://github.com/bakissalabs/i18n-gates/blob/main/CHANGELOG.md).

---

Built by [Bakissa](https://bakissa.com). MIT licensed.
