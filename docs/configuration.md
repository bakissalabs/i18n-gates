# Configuration

`i18n-gates.toml`, at the root of the repository (or anywhere with `--config`). An unknown key
is an error, with a suggestion. The JSON Schema is
[`schema/i18n-gates.schema.json`](https://github.com/bakissalabs/i18n-gates/blob/main/schema/i18n-gates.schema.json).

## An example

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

## Every key

| Section | Key | Meaning | Default |
|---|---|---|---|
| | `version` | The configuration format: `1` | required |
| `[i18n]` | `source-locale` | The locale every other locale is compared with | required, unless each surface sets its own |
| | `brand-names` | Names written identically in every language ([I302](rules/I302.md)) | `[]` |
| | `brand-apostrophe` | `"forbid"` also reports a suffix after an apostrophe (`Acme'yı`) ([I302](rules/I302.md)) | `"allow"` |
| | `same-locales` | Every surface serves the same locales ([I005](rules/I005.md)) | `false` |
| | `plurals` | Categories to require per language instead of CLDR's ([I201](rules/I201.md)), or for a locale CLDR does not know ([I203](rules/I203.md)) | `{}` |
| | `length-ratio`, `length-ratio-min-length` | The longest translation, as a multiple of its source, and the source length under which it does not apply ([I401](rules/I401.md)) | `1.6`, `12` |
| | `untranslated-allow` | Values allowed to stay identical to the source ([I402](rules/I402.md)) | `[]` |
| | `ignore` | Rules suspended for some keys or locales: `{ rule, keys, locales, reason }`; also accepted in a surface | `[]` |
| `[[i18n.surfaces]]` | `name`, `format`, `files` | A set of catalogs. `files` takes `*`, `**`, `{locale}`, or `{android}` for a resource folder qualifier | required |
| | `placeholders` | The placeholder syntax, when it is not the format's own | the format's |
| | `source-locale` | The source locale of this surface | `[i18n]`'s |
| | `locales` | The locales served: a list, or `{ from, pattern }` to read them from code | the catalogs found |
| | `partial` | Keys only some locales translate, all or none: `{ keys, locales }` ([I006](rules/I006.md)) | `[]` |
| `[[constants.sets]]` | `name`, `sources` | Values to compare: each source is `{ name, files }`, with `language` or `pattern` when the extension does not tell | required |
| | `expected` | The values every source must declare; without it, every source declares the same set | none |
| `[a11y]` | `compose`, `swiftui` | Directories or files of Compose and SwiftUI code | `[]` |
| | `numeric-text` | Regular expressions of the calls that produce numeric text ([A001](rules/A001.md)) | `[]` |
| | `numeric-hero` | Regular expressions that mark a Compose hero amount, searched in the whole call: it must shrink with `autoSize` before it ends with an ellipsis ([A001](rules/A001.md)) | `[]` |
| | `numeric-style` | Regular expressions of the text styles of amounts, searched in the `style` of a Compose text ([A001](rules/A001.md)) | `[]` |
| | `interactive-composables` | Names of the project's composables that are actions given as a trailing lambda ([A003](rules/A003.md)) | `[]` |
| | `fixed-metrics` | Regular expressions of values that never scale, such as density tokens: a SwiftUI width ([A005](rules/A005.md)) or a Compose height ([A002](rules/A002.md)) | `[]` |
| | `title-overlay` | `{ markers, container }`: the views that mark a header title, and the view that lays a header out ([A007](rules/A007.md)) | none |
| `[rules]` | | Severity by rule: `"error"`, `"warn"` (reported as a warning) or `"off"` | the rule's default |

## Suspend an a11y finding

In Kotlin and Swift, an a11y finding is suspended on its line, or alone on the line above,
with a reason: `// i18n-gates: ignore A003 -- decorative chart`. A suppression without a
reason suspends nothing.
