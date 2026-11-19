# Sources of the i18next-actual fixture

i18next JSON takes no comment, so the source of the catalogs is listed here.

- Project: Actual Budget, a local-first personal finance app whose web client localizes with
  i18next (natural-language keys, `keySeparator: false`, `nsSeparator: false`).
- Repository: https://github.com/actualbudget/translations (the catalogs the app loads as
  `packages/desktop-client/locale/{lng}.json` in https://github.com/actualbudget/actual)
- Commit: `8c2b54ca84f41edaa850238708384846a330251e`
- Original paths: `en.json` (the source locale), `de.json`, `fr.json`, `pl.json`, `ru.json`.
- Trimmed to a subset of the entries, each line kept verbatim (indentation included) and in
  its original order; only the comma after the last entry is removed. The subset is: every
  plural family of `en.json` that each of the four translations translates (French writes
  `_one`, `_many` and `_other`; Polish and Russian `_one`, `_few` and `_many`), then the first
  20 entries of `en.json` with an interpolation and the first 5 without, among those that
  each translation translates.
- License: MIT. Copyright (c) 2024 Actual.

## License of actualbudget/translations

```text
MIT License

Copyright (c) 2024 Actual

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
