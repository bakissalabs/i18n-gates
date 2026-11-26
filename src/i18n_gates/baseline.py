r"""The baseline: the known findings a check tolerates, so that only new ones fail.

A finding is known by its fingerprint, which leaves its line out: an edit elsewhere in the
file keeps it known. The baseline file counts the findings of each fingerprint; a check hides
as many findings of a fingerprint as the baseline counts, reports the others, and counts the
recorded ones it no longer finds as fixed.

The file is JSON, ASCII only, written byte for byte the same from the same findings:

```json
{
  "schema": 1,
  "tool": {"name": "i18n-gates", "version": "0.1.0"},
  "findings": [
    {
      "fingerprint": "…32 hexadecimal digits…",
      "count": 1,
      "rule": "I001",
      "path": "web/messages/fr.json",
      "message": "\"cart.title\" is missing from fr (web/messages/fr.json)"
    }
  ]
}
```

A check matches on ``fingerprint`` and ``count``. ``rule`` tells whether a run checked the
entry at all: a run limited to some gates, or without the preview rules, neither counts the
entries of the other rules as fixed nor drops them when it records. ``path`` and ``message``
(those of the first occurrence) help a reviewer read the file.

A catalog that cannot be read (G001) or holds nothing (G002) is never recorded: nothing in it
is checked, so a check always fails on it, whatever the baseline says.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from i18n_gates import config, rules, runner
from i18n_gates.model import Finding

#: The file name of the baseline, next to the configuration file.
BASELINE_FILE = "i18n-gates.baseline.json"
#: Version of the baseline file layout, raised on any incompatible change.
SCHEMA_VERSION = 1

_SEPARATOR = "\x1f"
_FINGERPRINT = re.compile(r"[0-9a-f]{32}")

#: The rules a baseline never records nor hides: what they report leaves the rest unchecked.
NEVER_RECORDED = frozenset({"G001", "G002"})

#: Whether a run checks a rule, by rule ID.
Scope = Callable[[str], bool]


class BaselineError(Exception):
    """A baseline file that cannot be read or written, or that is not a baseline."""


def fingerprint(finding: Finding) -> str:
    """The identity of a finding without its line or column, as 32 hexadecimal digits.

    It covers the rule, the file, the surface, the locale, the key and the anchor. Two
    findings may share a fingerprint (two unknown placeholders in one message): a baseline
    counts them.
    """
    parts = (
        finding.rule,
        finding.location.path,
        finding.surface or "",
        finding.locale or "",
        finding.key or "",
        finding.anchor or "",
    )
    # A lone surrogate (an undecodable file name, a ``"\ud800"`` JSON key) is kept, not fatal.
    data = _SEPARATOR.join(parts).encode("utf-8", "surrogatepass")
    return hashlib.sha256(data).hexdigest()[:32]


@dataclass(frozen=True, slots=True)
class Entry:
    """The findings of one fingerprint: how many, and the rule, file and message of the first."""

    fingerprint: str
    count: int
    rule: str
    path: str
    message: str


def recordable(findings: Sequence[Finding]) -> list[Finding]:
    """The findings a baseline may record: all but those of :data:`NEVER_RECORDED`."""
    return [finding for finding in findings if finding.rule not in NEVER_RECORDED]


def entries(findings: Sequence[Finding]) -> list[Entry]:
    """Group the recordable findings by fingerprint, sorted by file, rule, then fingerprint."""
    counts: Counter[str] = Counter()
    first: dict[str, Finding] = {}
    for finding in sorted(recordable(findings), key=Finding.sort_key):
        identity = fingerprint(finding)
        counts[identity] += 1
        first.setdefault(identity, finding)
    grouped = [
        Entry(identity, counts[identity], found.rule, found.location.path, found.message)
        for identity, found in first.items()
    ]
    return _sorted(grouped)


def _sorted(recorded: Sequence[Entry]) -> list[Entry]:
    return sorted(recorded, key=lambda entry: (entry.path, entry.rule, entry.fingerprint))


def scope(settings: config.Config, gates: Sequence[str], *, preview: bool) -> Scope:
    """Which rules a run of ``gates`` checks.

    A rule is checked when it is enabled (not ``off``; stable, or preview with ``preview``
    or named in ``[rules]``) and its gate runs. A general rule (G001, G002), which every gate
    reports, is checked only when every configured gate runs. A rule this version does not
    know is never checked.
    """
    ran = set(gates)
    every_gate = ran >= set(settings.configured_gates())

    def checks(rule_id: str) -> bool:
        rule = rules.BY_ID.get(rule_id)
        if rule is None or not runner.enabled(settings, rule, preview=preview):
            return False
        return every_gate if rule.gate is None else rule.gate in ran

    return checks


def render(recorded: Sequence[Entry], *, version: str) -> str:
    """The baseline file for these entries: indented JSON, ASCII only, one final newline."""
    document = {
        "schema": SCHEMA_VERSION,
        "tool": {"name": "i18n-gates", "version": version},
        "findings": [
            {
                "fingerprint": entry.fingerprint,
                "count": entry.count,
                "rule": entry.rule,
                "path": entry.path,
                "message": entry.message,
            }
            for entry in recorded
        ],
    }
    return json.dumps(document, indent=2) + "\n"


def merge(findings: Sequence[Finding], previous: Sequence[Entry], checked: Scope) -> list[Entry]:
    """The entries of a new baseline: the findings, and the previous entries left unchecked.

    A previous entry whose rule this run did not check (another gate, a preview rule) is
    kept as it was; the others give way to what the run found. Neither the findings nor the
    previous entries of :data:`NEVER_RECORDED` are recorded.
    """
    recorded = entries(findings)
    fresh = {entry.fingerprint for entry in recorded}
    kept = [
        entry
        for entry in previous
        if not checked(entry.rule)
        and entry.rule not in NEVER_RECORDED
        and entry.fingerprint not in fresh
    ]
    return _sorted(recorded + kept)


def write(path: Path, recorded: Sequence[Entry], *, version: str) -> None:
    """Write the baseline file; :class:`BaselineError` when it cannot be written."""
    try:
        path.write_text(render(recorded, version=version), encoding="utf-8", newline="\n")
    except OSError as error:
        raise BaselineError(f"{path}: cannot write the baseline: {error.strerror}") from None


def load(path: Path) -> list[Entry]:
    """The entries of the baseline file at ``path``.

    Raise :class:`BaselineError` on a file that cannot be read or is not a baseline of this
    schema.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise BaselineError(f"{path}: the baseline is not UTF-8 text") from None
    except OSError as error:
        raise BaselineError(f"{path}: cannot read the baseline: {error.strerror}") from None
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise BaselineError(
            f"{path}:{error.lineno}:{error.colno}: the baseline is not valid JSON ({error.msg})"
        ) from None
    if not isinstance(document, dict) or "schema" not in document:
        raise BaselineError(f"{path}: not an i18n-gates baseline")
    schema = document["schema"]
    if schema != SCHEMA_VERSION or isinstance(schema, bool):
        raise BaselineError(
            f"{path}: baseline schema {json.dumps(schema)} is not supported (this version "
            f"reads schema {SCHEMA_VERSION})"
        )
    findings = document.get("findings")
    if not isinstance(findings, list):
        raise BaselineError(f'{path}: "findings" must be a list')
    return _entries(path, findings)


def _entries(path: Path, findings: list[object]) -> list[Entry]:
    recorded: list[Entry] = []
    where: dict[str, int] = {}
    for number, item in enumerate(findings):
        prefix = f"{path}: findings[{number}]"
        if not isinstance(item, dict):
            raise BaselineError(f"{prefix}: must be an object")
        identity, count = item.get("fingerprint"), item.get("count")
        if not isinstance(identity, str) or not _FINGERPRINT.fullmatch(identity):
            raise BaselineError(f'{prefix}: "fingerprint" must be 32 lowercase hexadecimal digits')
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise BaselineError(f'{prefix}: "count" must be a positive integer')
        texts: dict[str, str] = {}
        for name in ("rule", "path", "message"):
            value = item.get(name)
            if not isinstance(value, str):
                raise BaselineError(f'{prefix}: "{name}" must be a string')
            texts[name] = value
        if identity in where:
            raise BaselineError(f"{prefix}: the fingerprint of findings[{where[identity]}] again")
        where[identity] = number
        recorded.append(Entry(identity, count, texts["rule"], texts["path"], texts["message"]))
    return recorded


@dataclass(frozen=True, slots=True)
class Comparison:
    """Findings measured against a baseline.

    ``new``: the findings the baseline does not cover, sorted. ``known``: how many it hides.
    ``fixed``: how many of the recorded findings of the checked rules were not found.
    """

    new: list[Finding]
    known: int
    fixed: int


def compare(findings: Sequence[Finding], recorded: Sequence[Entry], checked: Scope) -> Comparison:
    """Hide the known findings: as many of each fingerprint as the baseline counts.

    Findings of one fingerprint are taken in file order, so that the ones a baseline cannot
    cover are the last ones, whatever the order given. A recorded finding of a rule the run
    did not check is not fixed: it was not looked for. A finding of :data:`NEVER_RECORDED` is
    always new, and an entry of one of them, written by hand, is ignored.
    """
    recorded = [entry for entry in recorded if entry.rule not in NEVER_RECORDED]
    left = {entry.fingerprint: entry.count for entry in recorded}
    new: list[Finding] = []
    hidden = 0
    for finding in sorted(findings, key=Finding.sort_key):
        identity = fingerprint(finding)
        if finding.rule not in NEVER_RECORDED and left.get(identity, 0) > 0:
            left[identity] -= 1
            hidden += 1
        else:
            new.append(finding)
    fixed = sum(left[entry.fingerprint] for entry in recorded if checked(entry.rule))
    return Comparison(new, hidden, fixed)
