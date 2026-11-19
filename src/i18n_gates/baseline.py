"""The baseline: the known findings a check tolerates, so that only new ones fail.

A finding is known by its fingerprint, which leaves its line out: an edit elsewhere in the
file keeps it known.
"""

from __future__ import annotations

import hashlib

from i18n_gates.model import Finding

_SEPARATOR = "\x1f"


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
    return hashlib.sha256(_SEPARATOR.join(parts).encode("utf-8")).hexdigest()[:32]
