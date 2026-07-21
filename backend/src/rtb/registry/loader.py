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

import yaml
from pydantic import BaseModel, ConfigDict

from rtb.registry.models import TerminalConfig

__all__ = ["DuplicateTerminalIdError", "TerminalRegistry", "load_registry"]


class DuplicateTerminalIdError(ValueError):
    """Raised when two terminal entries share the same `id`.

    Fail-closed (mirrors the registry's other strict-validation
    decisions): silently last-writer-wins would let one entry shadow
    another with the SAME id — `get(id)` and iteration would disagree on
    which terminal that id refers to. Reject the ambiguity at load time
    instead of resolving it arbitrarily."""


class _RegistryFile(BaseModel):
    """Schema shell for the parsed registry document.

    Validating through this pydantic model makes malformed shapes — a
    non-mapping document, a scalar `terminals` value, a scalar list
    entry, or a non-string `path` — raise a single documented type,
    `pydantic.ValidationError`, instead of leaking a raw
    `AttributeError`/`TypeError`/`ValueError` from ad-hoc dict access.

    `extra="forbid"` rejects any unknown top-level key (e.g. a
    misspelled `Terminals:`/`terminal:`), which would otherwise load as
    a silently-empty registry — fail closed instead."""

    model_config = ConfigDict(extra="forbid")

    terminals: list[TerminalConfig] = []


class TerminalRegistry:
    """An immutable, id-keyed collection of validated terminal entries."""

    def __init__(self, terminals: list[TerminalConfig]) -> None:
        self._terminals = tuple(terminals)
        seen: set[str] = set()
        duplicates: list[str] = []
        for terminal in self._terminals:
            if terminal.id in seen and terminal.id not in duplicates:
                duplicates.append(terminal.id)
            seen.add(terminal.id)
        if duplicates:
            raise DuplicateTerminalIdError(
                f"Duplicate terminal id(s) {sorted(duplicates)} in the registry; "
                "each terminal id must be unique — refusing to let one entry "
                "silently shadow another with the same id."
            )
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


def _with_derived_installed(entry: object) -> object:
    """Derive each entry's `installed` flag from filesystem presence of
    its declared `path`.

    Malformed entries (non-mapping, or a non-string `path`) are returned
    unchanged so `_RegistryFile` rejects them with a uniform
    `pydantic.ValidationError` rather than this helper raising a raw
    `AttributeError`/`TypeError` first. `installed` is always derived
    here, never trusted from the file itself."""
    if not isinstance(entry, dict):
        return entry
    entry = dict(entry)  # avoid mutating the parsed YAML structure in place
    declared_path = entry.get("path")
    entry["installed"] = (
        isinstance(declared_path, str)
        and bool(declared_path)
        and Path(declared_path).exists()
    )
    return entry


def load_registry(path: str | Path) -> TerminalRegistry:
    """Load and validate the terminal registry config at `path`.

    Raises `pydantic.ValidationError` for any schema violation: an
    unknown `mode`, a missing required field, a rejected credential
    field, or a malformed shape (a non-mapping document, a scalar
    `terminals` value, a scalar list entry, or a non-string `path`).
    Raises `DuplicateTerminalIdError` if two entries share an `id`. Never
    treats a declared terminal's own `path` being absent from this
    machine's filesystem as a load-time error — that presence is
    recorded as each entry's `installed` flag instead.
    """
    parsed = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if parsed is None:
        parsed = {}

    if not isinstance(parsed, dict):
        # Non-mapping top-level document: hand it straight to the model
        # so pydantic raises the documented ValidationError uniformly,
        # rather than a raw AttributeError from `.get`.
        payload: object = parsed
    else:
        # Only default to [] when `terminals` is ABSENT or explicitly
        # null. A present-but-falsy scalar (`terminals: false`, `0`, `""`)
        # must pass THROUGH to pydantic and raise, not be silently coerced
        # into a valid empty registry. The full parsed mapping is carried
        # through so `extra="forbid"` can reject unknown top-level keys.
        raw_entries = parsed.get("terminals")
        if raw_entries is None:
            raw_entries = []
        if isinstance(raw_entries, list):
            raw_entries = [_with_derived_installed(entry) for entry in raw_entries]
        payload = dict(parsed)
        payload["terminals"] = raw_entries

    registry_file = _RegistryFile.model_validate(payload)
    return TerminalRegistry(list(registry_file.terminals))
