# Sources of the arb-flutter fixture

ARB files are JSON and take no comment, so their sources are listed here. Entries are kept
verbatim; only the gallery files are trimmed to a subset of their entries (and the comma after
the last one removed).

## gen_l10n_example

- Repository: https://github.com/flutter/website
- Commit: `68cbbe6654765ff11ac9054276f0453460c7f12b`
- Original paths: `examples/internationalization/gen_l10n_example/lib/l10n/app_en.arb` and
  `app_es.arb`, copied whole (`l10n.yaml`: `template-arb-file: app_en.arb`).
- License: code samples under the BSD License. Copyright 2012, the project authors. All rights
  reserved.

## gallery

- Repository: https://github.com/flutter/gallery
- Commit: `d12640d4b08ee6e706fd8c64a83fba0620c9aa8d`
- Original paths: `lib/l10n/intl_en.arb`, `intl_fr.arb`, `intl_ru.arb`, `intl_pl.arb`,
  `intl_ar.arb` (`l10n.yaml`: `template-arb-file: intl_en.arb`), trimmed to the entries
  `githubRepo`, `rallyAlertsMessageATMFees`, `shrineProductChambrayShirt` (written twice in
  `intl_en.arb`, lines 2725 and 2757), `shrineScreenReaderCart`, `craneFlightDuration`,
  `craneFlyStops` and `demoTwoPaneItemDetails`, in their original order.
- License: BSD-3-Clause. Copyright (c) 2020, Flutter. All rights reserved.

Their license texts follow, as the original `LICENSE` files give them.

## License of flutter/website code samples

```text
Copyright 2012, the project authors. All rights reserved. Redistribution and use
in source and binary forms, with or without modification, are permitted provided
that the following conditions are met:

    * Redistributions of source code must retain the above copyright
      notice, this list of conditions and the following disclaimer.
    * Redistributions in binary form must reproduce the above
      copyright notice, this list of conditions and the following
      disclaimer in the documentation and/or other materials provided
      with the distribution.
    * Neither the name of Google Inc. nor the names of its
      contributors may be used to endorse or promote products derived
      from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## License of flutter/gallery

```text
BSD 3-Clause License

Copyright (c) 2020, Flutter
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```
