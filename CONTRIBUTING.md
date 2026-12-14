# Contributing

Thank you for helping. i18n-gates stays small on purpose: every format, syntax and rule it
reads is one more thing that must stay exact, so new ones enter on real demand, backed by real
files.

## Before you open an issue

- **A question, an idea, "how do I…"**: open a
  [Discussion](https://github.com/bakissalabs/i18n-gates/discussions). Issues are for bugs.
- **A bug**: the [bug template](https://github.com/bakissalabs/i18n-gates/issues/new?template=bug.yml)
  asks for the smallest configuration and catalog that show it, the command, what it printed
  and what you expected. A false positive or a missed defect is a bug.
- **A new format or placeholder syntax**: the
  [format template](https://github.com/bakissalabs/i18n-gates/issues/new?template=format.yml)
  asks for a link to the format's specification, real files from a real project (or a public
  repository that uses it) and the defects it should catch. A format comes with its fixture.
- **A security issue**: never in a public issue; see [SECURITY.md](SECURITY.md).

## Development

You need [uv](https://docs.astral.sh/uv/). The package has no runtime dependency; the
development tools are pinned in `uv.lock`, exported with hashes to `requirements-dev.txt`.

```bash
uv sync                                   # the locked development tools
uv run pytest                             # the tests
uv run coverage run -m pytest && uv run coverage report   # branch coverage, 95 % at least
uv run ruff check . && uv run ruff format --check .
uv run mypy                               # strict
PYTHONPATH=src uv run python -m i18n_gates check --config examples/i18n-gates.toml
```

CI runs the same on Python 3.11 to 3.15, on Linux, macOS and Windows.

The code follows a few rules that the review checks:

- **Standard library only** at runtime, and in the package no network, no subprocess, no
  `eval`. Scripts in `tools/` are outside the package.
- **Positions everywhere**: every finding has a file, a line and a column when the format
  gives them. A malformed file is a G001 at its position, never a traceback.
- **Deterministic**: the same input gives the same output, byte for byte.
- **One model**: each reader in `src/i18n_gates/formats/` returns a `Catalog`; the gates never
  know the format.
- **The registry is the single list of rules** (`src/i18n_gates/rules.py`): severity,
  maturity, documentation and `explain` derive from it.

## Adding a format, a syntax or a rule

1. A fixture under `tests/fixtures/` with real files, their license in a `NOTICE.md` when they
   come from another project, and a reference output next to it.
2. The reader or the rule, with tests for each case it accepts and refuses, and a regression
   test named after the bug it prevents.
3. For a rule: its line in the registry, the next free ID of its family (G general, I0 keys, I1
   placeholders, I2 plurals, I3 language, I4 quality, C constants, A accessibility; an ID is
   never reused), and its page `docs/rules/<ID>.md` with the same plan as the others: what it
   refuses, why, an example with the exact output, options, how to suspend it.
4. An accessibility rule is measured on the corpus of open-source apps in `tools/corpus.toml`
   (`python tools/corpus.py`); one that reports something that is not a defect ships in
   preview.
5. An entry under `Unreleased` in [CHANGELOG.md](CHANGELOG.md).

If the output of `examples/` changes, `python tools/demo.py` rewrites the README block and the
demo, and `tests/test_examples.py` checks both. The reference outputs of the other tests are
rewritten with `I18N_GATES_UPDATE_REFERENCES=1 uv run pytest`; review the diff before
committing.

## Pull requests

One change per pull request, with its tests. The title becomes the commit, in the
[Conventional Commits](https://www.conventionalcommits.org/) form `type(scope): subject`, in the
imperative: `fix(formats): read escaped quotes in .strings values`. Scopes: `cli`, `config`,
`i18n`, `plurals`, `formats`, `constants`, `a11y`, `report`, `docs`, `ci`, `deps`, `release`.

By contributing, you agree that your contribution is licensed under the [MIT license](LICENSE),
and you follow the [code of conduct](CODE_OF_CONDUCT.md).
