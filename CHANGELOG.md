# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html): the configuration file, the
command line, the JSON output and the rule IDs are its public API. A newer CLDR release ships in
a minor version, since it may require a plural category that passed before.

## [Unreleased]

## [1.1.2] - 2026-12-24

### Fixed

- `docs/configuration.md` was empty in 1.1.1; it describes every key again.

## [1.1.1] - 2026-12-24

### Changed

- The documentation has its own pages, `docs/getting-started.md`, `docs/configuration.md` and
  `docs/commands.md`, also read on
  [bakissa.com](https://bakissa.com/kits/i18n-gates/docs); the README keeps the essentials.

## [1.1.0] - 2026-12-15

### Added

- A005 `swiftui-fixed-width-symbol`: an SF Symbol sized by `.font` in a `.frame(width:)` that
  does not scale; the option `fixed-metrics` names the values of a project that never scale.
- A006 `middle-truncated-single-line`: `.truncationMode(.middle)` with `.lineLimit(1)` in
  SwiftUI, `maxLines = 1` with `TextOverflow.MiddleEllipsis` in Compose.
- A007 `header-title-overlay`: a header title laid in a `ZStack` or aligned with
  `Modifier.align`; it reports nothing until `[a11y] title-overlay` names the views that mark a
  title.
- The options `[a11y] numeric-style` (A001), `interactive-composables` (A003) and
  `fixed-metrics` (A002 on Compose heights, A005), so that a project's own typography,
  action composables and design tokens are read.
- The option `[a11y] numeric-hero`: a Compose hero amount that ends with an ellipsis without
  `autoSize` is reported as A001.

## [1.0.1] - 2026-12-14

### Fixed

- The GitHub Action's description fits the GitHub Marketplace limit, so the Action can be
  listed there.

### Known limitations

- The I105 limitation of 1.0.0 remains.

## [1.0.0] - 2026-12-14

The first release.

### Added

- `check`, `init`, `baseline`, `explain` and `plurals` commands; reports as text, JSON, SARIF,
  GitHub annotations, GitLab Code Quality and JUnit.
- The `i18n` gate over nine catalog formats: JSON (flat, nested, ICU), Android
  `strings.xml`, String Catalogs (`.xcstrings`), `.strings` and `.stringsdict`, i18next, ARB,
  go-i18n TOML and gettext `.po`; six placeholder syntaxes.
- Exact CLDR 49 plural categories, cardinal and ordinal, for every locale CLDR knows.
- The `constants` gate: values shared across Go, Swift, Kotlin, TypeScript, JavaScript and
  Dart, or any file through a regular expression.
- The `a11y` gate: four SwiftUI and Compose patterns that break at large text sizes or under
  a screen reader (A002 in preview).
- 30 rules, each documented in `docs/rules/` and by `i18n-gates explain`.
- A baseline, so that an existing project fails on new findings only.
- A JSON Schema of the configuration, `schema/i18n-gates.schema.json`.
- The example app in `examples/`.
- A GitHub Action that runs with the runner's own Python and lists every finding in the job
  summary, with an optional SARIF file for code scanning; a pre-commit hook; a Homebrew
  formula in `bakissalabs/tap`.

### Known limitations

- I105 misses a percent sign followed by a space and a conversion letter, as in
  `Save 50% on %1$s`: Java reads `% o` as an octal conversion with the space flag and throws
  at runtime. A fix is planned for the next patch release.

[Unreleased]: https://github.com/bakissalabs/i18n-gates/compare/v1.1.2...HEAD
[1.1.2]: https://github.com/bakissalabs/i18n-gates/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/bakissalabs/i18n-gates/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/bakissalabs/i18n-gates/compare/v1.0.1...v1.1.0
[1.0.1]: https://github.com/bakissalabs/i18n-gates/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/bakissalabs/i18n-gates/releases/tag/v1.0.0
