"""Write the Homebrew formula of a version published on PyPI or TestPyPI.

    python tools/homebrew_formula.py pypi 1.0.0 <sha256 of the sdist> Formula/i18n-gates.rb

The formula installs the source distribution that the index serves, into a virtualenv of
Homebrew's python@3.13. The index is asked for its file, waiting while a fresh upload propagates,
and the file must be the one the release built: same SHA-256.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

PROJECT = "i18n-gates"

INDEXES = {"pypi": "https://pypi.org", "testpypi": "https://test.pypi.org"}

#: Attempts and seconds between them while a new release reaches the index's JSON API.
ATTEMPTS = 20
DELAY = 15

TEMPLATE = """\
# Written by the release workflow of https://github.com/bakissalabs/i18n-gates: do not edit.
class I18nGates < Formula
  include Language::Python::Virtualenv

  desc "Catch broken translations before your users do"
  homepage "https://github.com/bakissalabs/i18n-gates"
  url "{url}"
  sha256 "{sha256}"
  license "MIT"

  depends_on "python@3.13"

  def install
    virtualenv_install_with_resources
  end

  test do
    assert_match version.to_s, shell_output("#{{bin}}/i18n-gates --version")
    assert_match "few", shell_output("#{{bin}}/i18n-gates plurals pl")
  end
end
"""


class ReleaseError(Exception):
    """The index does not serve the expected source distribution."""


def formula(url: str, sha256: str) -> str:
    """The formula that installs the source distribution at this URL."""
    return TEMPLATE.format(url=url, sha256=sha256)


def sdist(release: dict[str, Any], sha256: str) -> str:
    """The URL of the source distribution of a release, checked against its SHA-256."""
    files = [file for file in release["urls"] if file["packagetype"] == "sdist"]
    if len(files) != 1:
        raise ReleaseError(f"expected one source distribution, found {len(files)}")
    served = files[0]["digests"]["sha256"]
    if served != sha256:
        raise ReleaseError(f"the index serves a source distribution of SHA-256 {served}")
    url: str = files[0]["url"]
    return url


def fetch(index: str, version: str) -> dict[str, Any]:
    """The JSON description of a release, once the index serves it."""
    url = f"{INDEXES[index]}/pypi/{PROJECT}/{version}/json"
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310 - fixed https
                release: dict[str, Any] = json.load(response)
        except (OSError, ValueError) as error:
            if attempt == ATTEMPTS:
                raise ReleaseError(f"{url} is not served: {error}") from error
            print(f"{url}: {error}; retrying in {DELAY} s", file=sys.stderr)
            time.sleep(DELAY)
        else:
            return release
    raise AssertionError


def main() -> int:
    """Write the formula, or explain on standard error why it cannot be written."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("index", choices=tuple(INDEXES))
    parser.add_argument("version")
    parser.add_argument("sha256", help="SHA-256 of the source distribution the release built")
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    try:
        url = sdist(fetch(options.index, options.version), options.sha256)
    except (KeyError, TypeError) as error:
        print(f"homebrew_formula: unexpected answer from the index: {error!r}", file=sys.stderr)
        return 1
    except ReleaseError as error:
        print(f"homebrew_formula: {error}", file=sys.stderr)
        return 1
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(formula(url, options.sha256), encoding="utf-8")
    print(f"{options.output}: {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
