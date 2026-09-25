"""Per-native-dispatch provenance guards for linked strategy reuse."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from rtb.orchestrator.errors import InputBindingError
from rtb.storage.campaigns import CandidateRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.strategy_library.materialization import (
    StrategyMagicBindingRefusedError,
    StrategyReuseMagicAuthority,
)


class ReuseGuardedBoundary:
    """Wrap both tester dispatch methods without replacing budget callbacks."""

    def __init__(self, boundary, verify_dispatch):
        self._boundary = boundary
        self._verify_dispatch = verify_dispatch

    def __getattr__(self, name):
        return getattr(self._boundary, name)

    def _guard_callback(self, callback, kwargs):
        def guarded():
            if callback is not None:
                callback()
            self._verify_dispatch(kwargs)

        return guarded

    def execute_exploratory(self, **kwargs):
        kwargs["before_dispatch"] = self._guard_callback(
            kwargs.get("before_dispatch"), kwargs,
        )
        return self._boundary.execute_exploratory(**kwargs)

    def __call__(self, **kwargs):
        kwargs["before_dispatch"] = self._guard_callback(
            kwargs.get("before_dispatch"), kwargs,
        )
        return self._boundary(**kwargs)


def candidate_has_linked_reuse(
    conn: sqlite3.Connection, candidate_id: str,
) -> bool:
    """Return whether the candidate currently resolves to a provisioned reuse."""
    candidate = CandidateRepository(conn).get(candidate_id)
    if candidate is None:
        raise InputBindingError("linked reuse dispatch candidate no longer exists")
    record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
    if record is None:
        return False
    try:
        return StrategyReuseMagicAuthority(conn).dispatch_binding(
            design_id=record.design_id,
            campaign_row_id=candidate.campaign_id,
        ) is not None
    except StrategyMagicBindingRefusedError as exc:
        raise InputBindingError(str(exc)) from exc


def verify_linked_reuse_dispatch(
    conn: sqlite3.Connection,
    *,
    workspace_root: Path,
    call_kwargs: dict[str, object],
    expected_candidate_id: str | None = None,
) -> None:
    """Re-authenticate current immutable source/link and the staged EX5."""
    candidate_arg = call_kwargs.get("candidate")
    candidate_id = getattr(candidate_arg, "candidate_id", None)
    if candidate_id is None:
        reservation = call_kwargs.get("reservation")
        candidate_id = getattr(reservation, "candidate_id", None)
    if not isinstance(candidate_id, str) or not candidate_id:
        raise InputBindingError("linked reuse dispatch has no candidate identity")
    if expected_candidate_id is not None and candidate_id != expected_candidate_id:
        raise InputBindingError("linked reuse dispatch candidate identity changed")

    candidate = CandidateRepository(conn).get(candidate_id)
    if candidate is None:
        raise InputBindingError("linked reuse dispatch candidate no longer exists")
    record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
    if record is None:
        raise InputBindingError("linked reuse candidate-to-design identity is unavailable")
    authority = StrategyReuseMagicAuthority(conn)
    try:
        binding = authority.dispatch_binding(
            design_id=record.design_id, campaign_row_id=candidate.campaign_id,
        )
    except StrategyMagicBindingRefusedError as exc:
        raise InputBindingError(str(exc)) from exc
    if binding is None:
        raise InputBindingError("linked reuse dispatch no longer has its provisioned identity")

    artifacts = call_kwargs.get("artifacts")
    staged_ex5_path = getattr(artifacts, "ex5_path", None)
    if staged_ex5_path is None:
        raise InputBindingError("linked reuse has no staged EX5 path to authenticate")
    from rtb.strategy_library.service import (
        ProvenanceMismatchError,
        ProvenanceUnavailableError,
        verify_reuse_dispatch_provenance,
    )

    try:
        authority.require_candidate_link(
            design_id=record.design_id,
            candidate_id=candidate.candidate_id,
            campaign_row_id=candidate.campaign_id,
        )
        verify_reuse_dispatch_provenance(
            conn,
            workspace_root=workspace_root,
            design_id=record.design_id,
            candidate_id=candidate.candidate_id,
            staged_ex5_path=staged_ex5_path,
        )
    except (StrategyMagicBindingRefusedError, ProvenanceMismatchError,
            ProvenanceUnavailableError) as exc:
        raise InputBindingError(str(exc)) from exc
