"""Candidate and campaign states, and the candidate transition table, as
FROZEN DATA (task 3.1, change `phase-4-campaign-state-machine`, PR2).

`CANDIDATE_TRANSITIONS` is the sole source of truth for which candidate
state transitions succeed (spec `campaign-state-machine`, requirement
"Only Table-Defined Transitions Succeed") — `rtb.campaign.machine`
looks it up and never encodes the graph any other way. It is a frozen
`Mapping[CandidateState, frozenset[CandidateState]]`
(`types.MappingProxyType` over literal frozensets), built once at
import time and never mutated.

Phase 5 plugs pass/fail EVALUATORS for `WALK_FORWARD_PASSED`,
`SENSITIVITY_PASSED`, and `MONTE_CARLO_PASSED` — it never adds new
states or new edges to this table (design decision "Robustness Gate
States Are Occupiable, Evaluators Out of Scope").

`OPTIMIZED -> OUT_OF_SAMPLE_PASSED` is listed here as the graph's one
legitimate edge into the locked OOS state, but
`rtb.campaign.machine.transition()` unconditionally refuses to WRITE
`OUT_OF_SAMPLE_PASSED` through this generic function regardless of what
this table says (guard 2, "OOS lock") — only
`rtb.campaign.service.record_oos_result()` (PR3, the one-look OOS
service) may write it. The edge stays in the table because it is still
the correct graph shape for anything that only ever READS it (e.g. a
future graph-visualization tool), and because "sole source of truth"
means the guard sits in `machine.py`, not a second, divergent copy of
the graph.

Campaign states mirror `rtb.storage.schema`'s migration-002 CHECK
constraint on `campaigns.state` exactly: `ACTIVE`, `CAMPAIGN_REJECTED`,
`COMPLETED` — there is no persisted `OOS_CLOSED` state; "OOS closed" is
DERIVED from `oos_results` row existence
(`rtb.storage.campaigns.OOSResultRepository.locked()`), never stored
(design decision "OOS-lock source of truth").
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from rtb.candidate_states import (
    CANDIDATE_TERMINAL_STATES,
    CANDIDATE_TRANSITIONS,
    CandidateState,
    candidate_states_requiring_oos_confirmation,
)

__all__ = [
    "CAMPAIGN_TERMINAL_STATES",
    "CAMPAIGN_TRANSITIONS",
    "CANDIDATE_TERMINAL_STATES",
    "CANDIDATE_TRANSITIONS",
    "CampaignState",
    "CandidateState",
    "candidate_states_requiring_oos_confirmation",
]


class CampaignState(StrEnum):
    """The 3 fixed campaign states persisted in `campaigns.state`
    (`OOS_CLOSED` is derived, never persisted)."""

    ACTIVE = "ACTIVE"
    CAMPAIGN_REJECTED = "CAMPAIGN_REJECTED"
    COMPLETED = "COMPLETED"


CAMPAIGN_TERMINAL_STATES: frozenset[CampaignState] = frozenset(
    {CampaignState.CAMPAIGN_REJECTED, CampaignState.COMPLETED}
)

CAMPAIGN_TRANSITIONS: Mapping[CampaignState, frozenset[CampaignState]] = MappingProxyType(
    {
        CampaignState.ACTIVE: frozenset(
            {CampaignState.CAMPAIGN_REJECTED, CampaignState.COMPLETED}
        ),
        CampaignState.CAMPAIGN_REJECTED: frozenset(),  # terminal
        CampaignState.COMPLETED: frozenset(),  # terminal
    }
)
