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

from i18n_gates import files

if TYPE_CHECKING:
    from i18n_gates.config import Config
    from i18n_gates.model import Finding


@dataclass(frozen=True, slots=True)
class Project:
    """Where a check runs: the folder of the configuration, and where it lies in its repository.

    ``root`` is the folder the patterns of the configuration start from, and ``config_file``
    the configuration file, relative to ``root`` with ``/`` separators: findings about the
    configuration itself point at it. Gates locate their findings relative to ``root``; the
    runner then adds ``prefix``, the path of ``root`` from the repository root with a final
    ``/`` (empty when they are the same folder), so that every output reads from the
    repository root.
    """

    root: Path
    config_file: str
    prefix: str = ""

    def shown(self, path: str) -> str:
        """A path relative to ``root``, as the outputs show it: from the repository root."""
        return self.prefix + path

    def local(self, path: str) -> str:
        """A path as the outputs show it, relative to ``root`` again."""
        return path.removeprefix(self.prefix)

    @classmethod
    def of(cls, config_path: Path) -> Project:
        """The project of a configuration file, its paths shown from its repository root.

        Without a repository around the configuration, paths start from its folder.
        """
        root = config_path.resolve().parent
        repository = files.repository_root(root)
        relative = "" if repository is None else root.relative_to(repository).as_posix()
        prefix = "" if relative in {"", "."} else f"{relative}/"
        return cls(root, config_path.name, prefix)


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
