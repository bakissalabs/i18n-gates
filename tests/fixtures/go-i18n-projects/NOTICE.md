# Sources of the go-i18n-projects fixture

Two real Go projects that localize with `nicksnyder/go-i18n` v2 and its `goi18n` tool. Each
TOML file names its source in a comment on its first lines; only those comment lines were
added, and the entries are kept verbatim.

## example

- Repository: https://github.com/nicksnyder/go-i18n
- Commit: `93061b1f8a26732db0079c195b3927291f3e72c0`
- Original paths: `example/active.en.toml` and `example/active.es.toml`, copied whole.
- License: MIT. Copyright (c) 2014 Nick Snyder https://github.com/nicksnyder

## automuteus

- Repository: https://github.com/automuteus/automuteus
- Commit: `91bd04e6e8c5a4554f8b4d6c60e68aec1da80092`
- Original paths: `locales/active.en.toml` (the source, `locales/locales.go`),
  `active.fr.toml`, `active.ja.toml` and `active.ru.toml`, trimmed to the lines of the
  entries below, in their original order (an entry a file does not have is absent from it):
  `commands.deadlock`, `commands.debug.clear.error`, `commands.debug.clear.user.success`,
  `commands.debug.view.error`, `commands.debug.view.user.empty`,
  `commands.debug.view.user.success`, `commands.error`, `commands.error.reinvite`,
  `commands.info.footer`, `commands.link.nogamedata`, `commands.link.noplayer`,
  `commands.link.success`, `commands.new.lockout`, `commands.new.maintenance`,
  `commands.new.success.connectSteps`, `commands.privacy.opt.error`,
  `commands.privacy.opt.success`, `commands.settings.dashboard`, `commands.stats.dashboard`,
  `commands.unlink.noplayer`, `commands.unlink.success`,
  `eventHandler.gameOver.deleteMessageFooter`, `eventHandler.gameOver.matchID`,
  `locale.translateHint`, `notices.critical.gameEnded`, `processplayer.error`,
  `reminders.dismiss.button`, `reminders.dismiss.done`, `reminders.missingWorkers.desc`,
  `reminders.slowMutes.desc`, `responses.lobbyMessage.Footer.Text`,
  `responses.premiumInviteResponse.desc`, `responses.premiumInviteResponseNoAccess.desc`,
  `responses.premiumResponse.FreeDescription`, `responses.premiumResponse.PremiumDescription`,
  `responses.premiumResponse.PremiumDescriptionDaysRemaining`,
  `responses.premiumResponse.PremiumDescriptionExpired`, and
  `commands.stats.reset.button.cancel`, which only the translations have
- License: MIT. Copyright (c) 2020 Denver Quane

Their license texts follow, as the original `LICENSE` files give them.

## License of nicksnyder/go-i18n

```text
Copyright (c) 2014 Nick Snyder https://github.com/nicksnyder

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

## License of automuteus/automuteus

```text
MIT License

Copyright (c) 2020 Denver Quane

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
