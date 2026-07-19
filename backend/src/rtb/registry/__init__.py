"""Terminal registry.

Config-driven terminal definitions (`config/terminals.yaml`), validated
at load time. Configs hold only `id`, `path`, `mode` — never
credentials (spec `terminal-registry`, requirement "Config Schema
Excludes Credentials").
"""

from __future__ import annotations

from rtb.registry.loader import TerminalRegistry, load_registry
from rtb.registry.models import Mode, TerminalConfig

__all__ = ["Mode", "TerminalConfig", "TerminalRegistry", "load_registry"]
