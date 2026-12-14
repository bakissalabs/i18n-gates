# Acme Wallet, the example app

A small wallet app on four surfaces, translated into English (the source), French and Polish,
with a few deliberate defects. Run `i18n-gates check` in this folder: it reports each of them,
and nothing else. The configuration is [`i18n-gates.toml`](i18n-gates.toml).

| Surface | Files | Deliberate defects |
|---|---|---|
| iOS | `ios/AcmeWallet/` (String Catalog, SwiftUI) | The Polish `transfer.received` has `%3$@` instead of `%2$@` (I101, I102); the balance uses `.font(.system(size: 34))`, which ignores Dynamic Type (A004) |
| Android | `android/app/src/main/` (`strings.xml`, Compose) | The French `discount` ends with a bare `%`, which throws when formatted (I105); the Polish file lacks `card_frozen` (I001); the balance is clipped with `TextOverflow.Clip` (A001) |
| Go backend | `backend/` (go-i18n TOML) | The French payment reminder lost the `{{end}}` of its `{{if}}` (I104, I102) |
| Web | `web/` (next-intl, ICU) | The Polish `transactions.count` has `one` and `other`, while Polish needs `one`, `few` and `many` (I201); the French `Compte d'{name}` quotes the name out of the message (I106, I102) |
| Constants | `apperr/codes.go`, `ServerError.swift`, `ServerError.kt`, `errors.ts` | The Kotlin client lacks the `session_expired` error code (C001) |

Everything else is correct on purpose, such as the French `many` plural form, the Polish
`few` and `many` forms on iOS, Android and the backend, the `translatable="false"` app name,
and the web locales read from `web/src/i18n/routing.ts`.
