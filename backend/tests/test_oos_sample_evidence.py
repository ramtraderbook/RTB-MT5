"""Shared read-only in-sample evidence for the pre-OOS sample advisory."""

from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import db
from rtb.storage.ingest import CandidateStageBinding, StrategyBinding, ingest_report
from rtb.storage.oos_sample_evidence import (
    in_sample_net_results,
    oos_sample_advisory_for_candidate,
)
from tests.test_orchestrator_driver import (
    _make_campaign,
    _make_candidate,
    _make_significance_oos_report,
    _register_strategy,
    _stable_magic,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _candidate_with_in_sample(conn: sqlite3.Connection, *, wins: int, trades: int):
    campaign = _make_campaign(conn, campaign_id="camp_sample_evidence")
    strategy = _register_strategy(
        conn, strategy_id="strat_sample_evidence", magic=_stable_magic("sample_evidence")
    )
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_sample_evidence", strategy=strategy
    )
    binding = StrategyBinding(
        strategy.strategy_id, strategy.version, strategy.magic_number, "EURUSD", "M15"
    )
    ingest_report(
        conn,
        _make_significance_oos_report(n_trades=trades, wins=wins),
        binding,
        ingested_at_utc="2020-01-03T00:00:00Z",
        candidate_stage=CandidateStageBinding(candidate.id, "in-sample", "2020-01-03T00:00:00Z"),
    )
    return candidate


def test_without_in_sample_evidence_nothing_is_reported(conn: sqlite3.Connection) -> None:
    campaign = _make_campaign(conn, campaign_id="camp_no_evidence")
    strategy = _register_strategy(conn, strategy_id="strat_no_evidence", magic=_stable_magic("ne"))
    candidate = _make_candidate(
        conn, campaign=campaign, candidate_id="cand_no_evidence", strategy=strategy
    )
    assert in_sample_net_results(conn, candidate.id) is None
    assert oos_sample_advisory_for_candidate(conn, candidate.id) is None


def test_in_sample_nets_and_advisory_come_from_persisted_rows(conn: sqlite3.Connection) -> None:
    candidate = _candidate_with_in_sample(conn, wins=24, trades=40)
    nets = in_sample_net_results(conn, candidate.id)
    assert nets is not None and len(nets) == 40
    assert sum(1 for net in nets if net > 0) == 24
    changes_before = conn.total_changes
    advisory = oos_sample_advisory_for_candidate(conn, candidate.id)
    assert advisory is not None and advisory.in_sample_trades == 40
    assert advisory.status in {
        "likely_conclusive", "likely_inconclusive", "no_in_sample_edge", "unavailable"
    }
    assert conn.total_changes == changes_before  # SELECT-only
