"""Integration test: the shipped `config/terminals.yaml` must agree with the
tester launch guard.

This closes the loop on a real defect the Phase 2 integration surfaced: the
registry config and `rtb.tester.guard.DEFAULT_RESEARCH_PREFIX` had drifted
(lowercase `research_01` paths vs. the `C:/MT5/Research-` prefix), so every
research terminal was refused for a path-prefix mismatch. Fail-closed is the
safe direction, but it silently disabled the whole runner. These assertions
would have caught it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.registry.loader import load_registry
from rtb.tester.errors import GuardRefusal
from rtb.tester.guard import ApprovedTarget, approve

_CONFIG = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"


def _registry():
    return load_registry(str(_CONFIG))


@pytest.mark.parametrize("terminal_id", ["research_01", "research_02"])
def test_shipped_research_terminals_are_approved(terminal_id: str) -> None:
    """Every research-mode terminal in the shipped config passes the guard."""
    approved = approve(_registry(), terminal_id)
    assert isinstance(approved, ApprovedTarget)
    assert approved.terminal_id == terminal_id


@pytest.mark.parametrize("terminal_id", ["darwinex_demo", "darwinex_real"])
def test_shipped_audit_terminals_are_refused(terminal_id: str) -> None:
    """Demo/real (audit_readonly) terminals are refused, fail-closed."""
    with pytest.raises(GuardRefusal):
        approve(_registry(), terminal_id)
