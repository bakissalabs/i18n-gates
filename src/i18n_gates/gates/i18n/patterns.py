"""Key patterns of the configuration: ``*`` matches any run of characters, ``?`` one."""

from __future__ import annotations

import re


class KeyPattern:
    """One or more key patterns, matched as a whole key."""

    __slots__ = ("_regex", "patterns")

    def __init__(self, patterns: tuple[str, ...]) -> None:
        self.patterns = patterns
        alternatives = "|".join(
            re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") for pattern in patterns
        )
        self._regex = re.compile(f"(?s:{alternatives})")

    def matches(self, key: str) -> bool:
        """Whether a key matches one of the patterns."""
        return self._regex.fullmatch(key) is not None

    def __str__(self) -> str:
        return ", ".join(f'"{pattern}"' for pattern in self.patterns)
