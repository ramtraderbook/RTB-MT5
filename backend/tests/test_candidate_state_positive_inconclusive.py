from __future__ import annotations

from rtb.candidate_states import CANDIDATE_TERMINAL_STATES, CANDIDATE_TRANSITIONS, CandidateState


def test_positive_inconclusive_only_reachable_from_oos_and_terminal() -> None:
    target = CandidateState.CANDIDATE_POSITIVE_INCONCLUSIVE
    assert target in CANDIDATE_TERMINAL_STATES
    assert not CANDIDATE_TRANSITIONS[target]
    assert {source for source, targets in CANDIDATE_TRANSITIONS.items() if target in targets} == {
        CandidateState.OPTIMIZED
    }
