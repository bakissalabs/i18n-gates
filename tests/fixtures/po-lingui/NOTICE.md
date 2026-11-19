# Sources of the po-lingui fixture

- Repository: https://github.com/lingui/js-lingui
- Commit: `40791a4e0052dc6133f2f77b1052cb811592c238`
- Original paths: `examples/nextjs-swc/src/locales/en.po`, `es.po`, `sr.po` and `pseudo.po`,
  copied whole; two comment lines at the top of each file name its source. Lingui writes ICU
  MessageFormat messages in gettext catalogs (`placeholders = "icu"`), fills the source
  catalog's `msgstr` with its `msgid`, and leaves `Plural-Forms` empty. `pseudo.po` is the
  pseudo-locale the example generates: its name is not a locale, so it is not read.
- License: MIT. Copyright (c) 2017-2022 Tomáš Ehrlich, (c) 2022-2023 Crowdin.

Its license text follows, as the original `LICENSE` file gives it.

```text
The MIT License (MIT)

Copyright (c) 2017-2022 Tomáš Ehrlich, (c) 2022-2023 Crowdin.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```
