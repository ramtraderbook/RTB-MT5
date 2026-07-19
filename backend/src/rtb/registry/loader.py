"""Terminal registry loader.

Parses and validates `config/terminals.yaml` (or an equivalent file)
into `TerminalConfig` objects. Schema and mode are validated strictly —
fail closed, see `registry/models.py`. The declared `path` is NOT
required to exist on this machine: a declared-but-not-installed
terminal still loads successfully, marked `installed=False`, rather
than failing the whole registry (design's "Registry paths" decision;
spec `terminal-registry`, requirement "Registry Tolerates Non-Installed
Terminal Paths").
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from rtb.registry.models import TerminalConfig

__all__ = ["TerminalRegistry", "load_registry"]


class TerminalRegistry:
    """An immutable, id-keyed collection of validated terminal entries."""

    def __init__(self, terminals: list[TerminalConfig]) -> None:
        self._terminals = tuple(terminals)
        self._by_id = {terminal.id: terminal for terminal in self._terminals}

    def __iter__(self):
        return iter(self._terminals)

    def __len__(self) -> int:
        return len(self._terminals)

    def get(self, terminal_id: str) -> TerminalConfig:
        """Look up one terminal by id. Raises `KeyError` if unknown."""
        return self._by_id[terminal_id]

    @property
    def terminals(self) -> tuple[TerminalConfig, ...]:
        return self._terminals


def load_registry(path: str | Path) -> TerminalRegistry:
    """Load and validate the terminal registry config at `path`.

    Raises `pydantic.ValidationError` for any schema violation: an
    unknown `mode`, a missing required field, or a rejected credential
    field. Never treats a declared terminal's own `path` being absent
    from this machine's filesystem as a load-time error — that presence
    is recorded as each entry's `installed` flag instead.
    """
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    entries: list[dict[str, Any]] = raw.get("terminals") or []

    terminals: list[TerminalConfig] = []
    for entry in entries:
        entry = dict(entry)  # avoid mutating the parsed YAML structure in place
        declared_path = entry.get("path")
        # `installed` is always derived here, never trusted from the file
        # itself — overwrites any value a user may have hand-written.
        entry["installed"] = bool(declared_path) and Path(declared_path).exists()
        terminals.append(TerminalConfig(**entry))

    return TerminalRegistry(terminals)
