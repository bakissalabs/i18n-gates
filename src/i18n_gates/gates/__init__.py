"""The registry of gates.

A gate names its entry point as ``"module:function"``, ``None`` while this version declares
the gate without running it yet. The entry point takes the validated configuration and the
project, and returns its findings.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from i18n_gates.config import Config
    from i18n_gates.model import Finding


@dataclass(frozen=True, slots=True)
class Project:
    """Where a check runs: the root every path is relative to, and the configuration file.

    ``config_file`` is relative to ``root`` with ``/`` separators; findings about the
    configuration itself point at it.
    """

    root: Path
    config_file: str


GateRunner = Callable[["Config", Project], "list[Finding]"]


@dataclass(frozen=True, slots=True)
class Gate:
    """A gate: a family of rules run over one section of the configuration."""

    name: str
    runner: str | None
    summary: str

    @property
    def available(self) -> bool:
        """Whether this version can run the gate."""
        return self.runner is not None

    def load(self) -> GateRunner:
        """Import the entry point."""
        if self.runner is None:
            raise LookupError(f"gate {self.name!r} has no runner")
        module, _, function = self.runner.partition(":")
        return cast("GateRunner", getattr(importlib.import_module(module), function))


GATES: dict[str, Gate] = {
    gate.name: gate
    for gate in (
        Gate(
            "i18n",
            runner="i18n_gates.gates.i18n:run",
            summary="every locale of every surface is complete and safe to display",
        ),
        Gate(
            "constants",
            runner="i18n_gates.gates.constants:run",
            summary="values that must be identical across languages are",
        ),
        Gate(
            "a11y",
            runner="i18n_gates.gates.a11y:run",
            summary="SwiftUI and Compose patterns that break large text or screen readers",
        ),
    )
}
