"""The registry of output formats.

A reporter turns the sorted findings into the text written on standard output.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from i18n_gates.model import Finding
from i18n_gates.report import json, text


@dataclass(frozen=True, slots=True)
class ReportOptions:
    """What a reporter may need beyond the findings."""

    version: str
    color: bool = False


Reporter = Callable[[list[Finding], ReportOptions], str]

REPORTERS: dict[str, Reporter] = {
    "text": lambda findings, options: text.render(findings, color=options.color),
    "json": lambda findings, options: json.render(findings, version=options.version),
}
