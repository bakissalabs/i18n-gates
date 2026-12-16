"""Print the notes of a version from CHANGELOG.md, for its GitHub release.

    python tools/release_notes.py CHANGELOG.md 1.1.0 > notes.md

A final version must have its own section, `## [1.1.0] - <date>`: a release without notes is
refused rather than published empty. A pre-release (1.2.0rc1) takes its own section when it has
one, else the `## [Unreleased]` section it previews.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

#: A version heading, `## [1.1.0] - 2026-12-15` or `## [Unreleased]`.
HEADING = re.compile(r"^## \[(?P<name>[^\]]+)\]")

#: A link reference definition, `[1.1.0]: https://…`: it belongs to no section's notes.
LINK_DEFINITION = re.compile(r"^\[[^\]]+\]: ")

PRERELEASE = re.compile(r"^\d+\.\d+\.\d+(a|b|rc)\d+$")


class NotesError(Exception):
    """The changelog holds no notes for the version."""


def sections(changelog: str) -> dict[str, str]:
    """Return the body of each version section, keyed by the name in its heading."""
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in changelog.splitlines():
        heading = HEADING.match(line)
        if heading:
            current = found.setdefault(heading["name"], [])
        elif current is not None and not LINK_DEFINITION.match(line):
            current.append(line)
    return {name: "\n".join(lines).strip() for name, lines in found.items()}


def notes(changelog: str, version: str) -> str:
    """Return the notes of `version`, or raise NotesError when it has none."""
    found = sections(changelog)
    body = found.get(version, "")
    if not body and PRERELEASE.match(version):
        body = found.get("Unreleased", "")
    if not body:
        raise NotesError(f"CHANGELOG.md has no notes for {version}")
    return body + "\n"


def main() -> int:
    """Print the notes, or explain on standard error why there are none."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("changelog", type=Path)
    parser.add_argument("version")
    options = parser.parse_args()
    try:
        text = notes(options.changelog.read_text(encoding="utf-8"), options.version)
    except NotesError as error:
        print(f"release_notes: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
