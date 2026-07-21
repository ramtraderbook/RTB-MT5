"""Capability-set factory.

`build_toolset` is the SINGLE place in this codebase that turns a
terminal's declared `mode` into its allowed `Capability` set. There is
no flag, override, or config field that can add capabilities outside
the mode's mapped set — a terminal's toolset IS
`MODE_CAPABILITIES[mode]`, verbatim, constructed once at call time
(spec `terminal-permissions`, requirement "Permissions Are Derived
From Mode via a Single Factory").

The `MODE_CAPABILITIES[cfg.mode]` lookup below is DIRECT dict
indexing — never `.get(cfg.mode, _READ_ONLY_DEFAULT)`. An unmapped
mode raises `ConfigError` immediately; it never silently degrades to a
"safe" read-only default (design's "Fail closed" decision; spec
`terminal-permissions` implies no config path may widen or substitute
capabilities).
"""

from __future__ import annotations

from typing import Protocol

from rtb.permissions.capabilities import MODE_CAPABILITIES, Capability
from rtb.registry.models import Mode

__all__ = ["CapabilityIntegrityError", "ConfigError", "ToolSet", "build_toolset"]


class ConfigError(RuntimeError):
    """Raised when a terminal's declared mode has no entry in
    `MODE_CAPABILITIES`. Fail-closed: raised instead of defaulting to
    any capability set, permissive or restrictive."""


class CapabilityIntegrityError(RuntimeError):
    """Raised when a `ToolSet` is constructed with a `capabilities` set
    that does not equal `MODE_CAPABILITIES[mode]` exactly.

    Defense in depth (risk-review finding
    `rtb-mt5/safety-readonly-runtime-enforcement`): `build_toolset` is
    documented as the single place that should ever construct a
    `ToolSet`, but nothing previously stopped other code — e.g. a future
    PR5 MCP-wiring mistake — from constructing `ToolSet(...)` directly
    with a hand-picked or widened capability set. This check makes that
    mistake fail loudly at construction time instead of silently
    granting capabilities outside the mode's mapped set.
    """


class _ModeAndId(Protocol):
    """The minimal shape `build_toolset` needs: an `id` and a `mode`.
    Satisfied by `rtb.registry.models.TerminalConfig`."""

    id: str
    mode: Mode


class ToolSet:
    """An immutable capability set granted to one terminal, derived
    structurally from its mode at construction time.

    No method on this class can add a capability after construction —
    there is no `grant()`/`add()`/`enable()` method. `capabilities` is
    a `frozenset`, so even direct attribute access cannot be mutated
    in place.

    `__init__` itself is defense in depth (risk-review finding
    `rtb-mt5/safety-readonly-runtime-enforcement`): `build_toolset` is
    the documented single-factory entry point, but nothing previously
    stopped a caller from constructing `ToolSet(...)` directly with a
    different capability set. `__init__` now re-derives the expected
    set from `MODE_CAPABILITIES[mode]` and raises
    `CapabilityIntegrityError` on any mismatch — a future PR5 (or any
    other) caller that bypasses `build_toolset` fails loudly instead of
    silently granting the wrong capabilities.
    """

    def __init__(
        self, terminal_id: str, mode: Mode, capabilities: frozenset[Capability]
    ) -> None:
        # Coerce to `frozenset` BEFORE the equality check and before
        # storing: a mutable `set` that merely equals the expected set
        # would otherwise pass the check and remain mutable on
        # `.capabilities`, defeating the "no capability can be added
        # after construction" guarantee. `.capabilities` must always be
        # immutable regardless of what container the caller passed.
        capabilities = frozenset(capabilities)
        try:
            expected = MODE_CAPABILITIES[mode]
        except KeyError as exc:
            raise CapabilityIntegrityError(
                f"ToolSet for terminal {terminal_id!r} constructed with mode "
                f"{mode!r}, which has no entry in MODE_CAPABILITIES; ToolSet "
                "must only be constructed via build_toolset()."
            ) from exc

        if capabilities != expected:
            raise CapabilityIntegrityError(
                f"ToolSet for terminal {terminal_id!r} (mode {mode!r}) was "
                f"constructed with capabilities={sorted(capabilities)}, but "
                f"MODE_CAPABILITIES[{mode!r}]={sorted(expected)}; ToolSet "
                "must only be constructed via build_toolset(), never "
                "directly with a hand-picked or widened capability set."
            )

        self._terminal_id = terminal_id
        self._mode = mode
        self._capabilities = capabilities

    @property
    def terminal_id(self) -> str:
        return self._terminal_id

    @property
    def mode(self) -> Mode:
        return self._mode

    @property
    def capabilities(self) -> frozenset[Capability]:
        return self._capabilities

    def has(self, capability: Capability) -> bool:
        return capability in self._capabilities

    def __repr__(self) -> str:
        return (
            f"ToolSet(terminal_id={self._terminal_id!r}, mode={self._mode!r}, "
            f"capabilities={sorted(self._capabilities)})"
        )


def build_toolset(cfg: _ModeAndId) -> ToolSet:
    """Derive `cfg`'s allowed `Capability` set from its declared mode.

    Raises `ConfigError` if `cfg.mode` has no entry in
    `MODE_CAPABILITIES` — the fail-closed path (spec
    `terminal-permissions`; tasks.md task 4.7). There is no
    `.get(cfg.mode, default)` fallback anywhere in this function.
    """
    try:
        capabilities = MODE_CAPABILITIES[cfg.mode]
    except KeyError as exc:
        raise ConfigError(
            f"No capability mapping for mode {cfg.mode!r} (terminal "
            f"{cfg.id!r}); refusing to build a toolset with any default "
            "fallback, permissive or restrictive."
        ) from exc

    return ToolSet(terminal_id=cfg.id, mode=cfg.mode, capabilities=capabilities)
