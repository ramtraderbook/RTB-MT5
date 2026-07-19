"""Mode-derived capability/permissions model.

A single factory function (`build_toolset`) derives a terminal's
allowed `Capability` set from its declared mode. No `Capability` enum
member for trade/order-mutation exists in this project — the
capability is structurally absent, not flag-disabled (spec
`terminal-permissions`).
"""

from __future__ import annotations

from rtb.permissions.capabilities import MODE_CAPABILITIES, Capability
from rtb.permissions.factory import CapabilityIntegrityError, ConfigError, ToolSet, build_toolset

__all__ = [
    "MODE_CAPABILITIES",
    "Capability",
    "CapabilityIntegrityError",
    "ConfigError",
    "ToolSet",
    "build_toolset",
]
