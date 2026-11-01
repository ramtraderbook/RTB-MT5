"""Leaf candidate-state graph shared by API admission and campaign machinery.

This module intentionally imports nothing from :mod:`rtb`, so importing the
FastAPI application cannot execute ``rtb.campaign``'s package facade, which
reaches the tester-backed campaign pipeline.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

__all__ = [
    "CANDIDATE_TERMINAL_STATES",
    "CANDIDATE_TRANSITIONS",
    "CandidateState",
    "candidate_states_requiring_oos_confirmation",
]


class CandidateState(StrEnum):
    """The fixed, enumerable candidate states."""

    IDEA = "IDEA"
    GENERATED = "GENERATED"
    COMPILED = "COMPILED"
    SMOKE_TEST_PASSED = "SMOKE_TEST_PASSED"
    BACKTESTED = "BACKTESTED"
    OPTIMIZED = "OPTIMIZED"
    OUT_OF_SAMPLE_PASSED = "OUT_OF_SAMPLE_PASSED"
    WALK_FORWARD_PASSED = "WALK_FORWARD_PASSED"
    SENSITIVITY_PASSED = "SENSITIVITY_PASSED"
    MONTE_CARLO_PASSED = "MONTE_CARLO_PASSED"
    APPROVED_FOR_DEMO = "APPROVED_FOR_DEMO"
    CANDIDATE_REJECTED = "CANDIDATE_REJECTED"
    CANDIDATE_POSITIVE_INCONCLUSIVE = "CANDIDATE_POSITIVE_INCONCLUSIVE"


CANDIDATE_TERMINAL_STATES: frozenset[CandidateState] = frozenset(
    {
        CandidateState.APPROVED_FOR_DEMO,
        CandidateState.CANDIDATE_REJECTED,
        CandidateState.CANDIDATE_POSITIVE_INCONCLUSIVE,
    }
)

_S = CandidateState
CANDIDATE_TRANSITIONS: Mapping[CandidateState, frozenset[CandidateState]] = MappingProxyType(
    {
        _S.IDEA: frozenset({_S.GENERATED, _S.CANDIDATE_REJECTED}),
        _S.GENERATED: frozenset({_S.COMPILED, _S.CANDIDATE_REJECTED}),
        _S.COMPILED: frozenset({_S.SMOKE_TEST_PASSED, _S.CANDIDATE_REJECTED}),
        _S.SMOKE_TEST_PASSED: frozenset({_S.BACKTESTED, _S.CANDIDATE_REJECTED}),
        _S.BACKTESTED: frozenset({_S.OPTIMIZED, _S.CANDIDATE_REJECTED}),
        _S.OPTIMIZED: frozenset(
            {
                _S.OPTIMIZED, _S.OUT_OF_SAMPLE_PASSED, _S.CANDIDATE_REJECTED,
                _S.CANDIDATE_POSITIVE_INCONCLUSIVE,
            }
        ),
        _S.OUT_OF_SAMPLE_PASSED: frozenset({_S.WALK_FORWARD_PASSED, _S.CANDIDATE_REJECTED}),
        _S.WALK_FORWARD_PASSED: frozenset({_S.SENSITIVITY_PASSED, _S.CANDIDATE_REJECTED}),
        _S.SENSITIVITY_PASSED: frozenset({_S.MONTE_CARLO_PASSED, _S.CANDIDATE_REJECTED}),
        _S.MONTE_CARLO_PASSED: frozenset({_S.APPROVED_FOR_DEMO, _S.CANDIDATE_REJECTED}),
        _S.APPROVED_FOR_DEMO: frozenset(),
        _S.CANDIDATE_REJECTED: frozenset(),
        _S.CANDIDATE_POSITIVE_INCONCLUSIVE: frozenset(),
    }
)


def candidate_states_requiring_oos_confirmation() -> frozenset[CandidateState]:
    """Return nonterminal states that can still reach the OOS transition."""
    target = CandidateState.OUT_OF_SAMPLE_PASSED
    reverse: dict[CandidateState, set[CandidateState]] = {state: set() for state in CandidateState}
    for source, destinations in CANDIDATE_TRANSITIONS.items():
        for destination in destinations:
            reverse[destination].add(source)
    reachable = {target}
    pending = [target]
    while pending:
        destination = pending.pop()
        for source in reverse[destination]:
            if source not in reachable:
                reachable.add(source)
                pending.append(source)
    return frozenset(
        state
        for state in reachable
        if state not in CANDIDATE_TERMINAL_STATES and state is not target
    )
