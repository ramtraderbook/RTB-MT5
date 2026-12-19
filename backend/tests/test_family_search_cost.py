"""Family search cost: read-only trial summation and deflated figures (S1-S6).

Feature ``family-search-cost``. The deflated Sharpe computed with the family
trial total is informational only; it never changes a campaign/candidate/OOS
verdict, and every campaign-only figure stays unchanged.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.analytics.family_search_cost import (
    FamilyKey,
    family_search_cost_payload,
    load_family_sources,
    parse_family_search_cost,
    resolve_campaign_family_key,
    summarize_family_trials,
)
from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.orchestrator.staged_optimization import run_funnel_selection
from rtb.reporting import ReportWriter, RunIdentity
from rtb.reporting.search_cost import search_cost_of_net_results
from rtb.reporting.sink import scan_reports
from rtb.reports_root import metrics_path_for, read_report_search_cost
from rtb.storage.db import connect
from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository
from rtb.storage.funnel import ExecutionFidelityRepository, FunnelCalibrationRepository
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from tests.test_professional_evidence import _receipt
from tests.test_report_search_cost_index import CLOCK, _report
from tests.test_staged_optimization_resume import _policy

NOW = "2026-08-27T00:00:00Z"
LIBRARY = "strategy-20261215-eurusd-m15-sd-zone-fvg-bos-002"
TRAIN = ("2022-01-01T00:00:00Z", "2025-10-31T00:00:00Z")
VALIDATION = ("2024-11-01T00:00:00Z", "2025-10-31T00:00:00Z")
NETS = [1.0, -0.5, 2.0, 0.5, -1.0, 1.5, -0.25, 0.75]


@pytest.fixture(autouse=True)
def evidence_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _campaign_row(
    conn: sqlite3.Connection,
    *,
    campaign_public: str,
    symbol: str = "EURUSD",
    timeframe: str = "M15",
    train: tuple[str, str] = TRAIN,
    validation: tuple[str, str] = VALIDATION,
) -> int:
    spec = _json({"symbol": symbol, "timeframe": timeframe, "interpretation_id": "rtb-family"})
    limits = _json({
        "max_candidates": 10, "max_generations": 10, "max_optimization_passes": 1,
        "max_campaign_runtime_seconds": 1000, "max_parameter_count": 10,
        "max_strategy_complexity_score": 10,
    })
    return conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,"
        "oos_end_utc,state,created_at_utc) VALUES (?,?,?,?,?,?,?,"
        "'2025-11-01T00:00:00Z','2026-08-30T00:00:00Z','ACTIVE','now') RETURNING id",
        (campaign_public, spec, limits, train[0], train[1], validation[0], validation[1]),
    ).fetchone()[0]


def _design_row(conn: sqlite3.Connection, *, campaign_int: int, design_id: str) -> None:
    conn.execute(
        "INSERT INTO strategy_designs (design_id,campaign_id,design_json,created_at_utc) "
        "VALUES (?,?,'{}','now')",
        (design_id, campaign_int),
    )


def _library_binding(
    conn: sqlite3.Connection,
    *,
    campaign_int: int,
    campaign_public: str,
    library: str,
    mode: str,
) -> None:
    """Attach one of the three persisted library-entry bindings a campaign can carry."""
    if mode == "authored":
        design_id = f"design-{campaign_public}"
        _design_row(conn, campaign_int=campaign_int, design_id=design_id)
        conn.execute(
            "INSERT INTO authored_revision_bindings (design_id,campaign_id,parent_version_id,"
            "expected_manifest_sha256,parent_provenance_sha256,library_strategy_id,group_name,"
            "group_description,group_created_at_utc) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                design_id, campaign_int, f"v-{campaign_public}", "a" * 64, "b" * 64,
                library, "SD Zone FVG BOS", "authored revision binding", "2026-12-15T10:10:24Z",
            ),
        )
        return
    if mode == "pending":
        design_id = f"design-{campaign_public}"
        _design_row(conn, campaign_int=campaign_int, design_id=design_id)
        missing = "[]"
        conn.execute(
            "INSERT INTO strategy_library_registration_pending (pending_id,library_strategy_id,"
            "design_id,campaign_id,candidate_id,provenance_sha256,authored_source_sha256,"
            "missing_metadata_json,missing_metadata_sha256,reason,created_at_utc) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"pending-{campaign_public}", library, design_id, campaign_public,
                f"cand-{campaign_public}", "c" * 64, "d" * 64, missing, _digest(missing),
                "metadata is incomplete", "2026-12-15T10:10:24Z",
            ),
        )
        return
    if mode == "evaluation":
        existing = conn.execute(
            "SELECT id FROM strategy_library_strategies WHERE library_strategy_id=?", (library,)
        ).fetchone()
        if existing is None:
            conn.execute(
                "INSERT INTO strategy_library_strategies (library_strategy_id,name,description,"
                "created_at_utc) VALUES (?,?,?,?)",
                (library, "SD Zone FVG BOS", "family strategy entry", "2026-12-15T10:10:24Z"),
            )
        version_id = f"v-{campaign_public}"
        source_sha = "e" * 64
        dependencies = _json({"dependencies": [], "kernel_version": "1.17.1"})
        supported = "[]"
        provenance = "f" * 64
        manifest = _json({
            "version_id": version_id,
            "library_strategy_id": library,
            "source_sha256": source_sha,
            "dependencies_sha256": _digest(dependencies),
            "supported_inputs_sha256": _digest(supported),
            "provenance_sha256": provenance,
            "manifest_version": 1,
        })
        conn.execute(
            "INSERT INTO strategy_library_versions (version_id,library_strategy_id,"
            "registration_request_id,description,source_sha256,dependencies_json,"
            "dependencies_sha256,supported_inputs_json,supported_inputs_sha256,"
            "provenance_sha256,manifest_json,manifest_sha256,created_at_utc) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                version_id, library, f"req-{campaign_public}", "published family version",
                source_sha, dependencies, _digest(dependencies), supported, _digest(supported),
                provenance, manifest, _digest(manifest), "2026-12-15T10:10:24Z",
            ),
        )
        effective = "{}"
        conn.execute(
            "INSERT INTO strategy_library_evaluation_links (evaluation_link_id,version_id,"
            "manifest_sha256,campaign_id,symbol,timeframe,effective_inputs_json,"
            "effective_inputs_sha256,created_at_utc) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                f"reuse-{campaign_public}", version_id, _digest(manifest), campaign_int,
                "EURUSD", "M15", effective, _digest(effective), "2026-12-15T10:10:24Z",
            ),
        )
        return
    raise AssertionError(mode)


def _funnel_profile_row(conn: sqlite3.Connection) -> int:
    sha = _receipt().requested_profile_sha256
    existing = conn.execute(
        "SELECT id FROM tester_execution_profiles WHERE profile_sha256=?", (sha,)
    ).fetchone()
    if existing is not None:
        return int(existing[0])
    return int(conn.execute(
        "INSERT INTO tester_execution_profiles (schema_version,model,profile_json,"
        "profile_sha256,recorded_at_utc) VALUES (2,4,'{}',?,'now') RETURNING id", (sha,),
    ).fetchone()[0])


def _complete_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_public: str,
    candidate_public: str,
    library: str = LIBRARY,
    binding_mode: str = "authored",
    symbol: str = "EURUSD",
    timeframe: str = "M15",
    train: tuple[str, str] = TRAIN,
    validation: tuple[str, str] = VALIDATION,
) -> tuple[int, int]:
    """Persist one campaign with real authenticated funnel evidence (4 trials)."""
    campaign_int = _campaign_row(
        conn, campaign_public=campaign_public, symbol=symbol, timeframe=timeframe,
        train=train, validation=validation,
    )
    _library_binding(
        conn, campaign_int=campaign_int, campaign_public=campaign_public,
        library=library, mode=binding_mode,
    )
    profile = _funnel_profile_row(conn)
    conn.execute(
        "INSERT INTO campaign_execution_profiles (campaign_id,profile_id,recorded_at_utc) "
        "VALUES (?,?,'now')",
        (campaign_int, profile),
    )
    candidate = int(conn.execute(
        "INSERT INTO candidates (campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (?,?,'IDEA','{}',1,0,1,1,'now') RETURNING id",
        (campaign_int, candidate_public),
    ).fetchone()[0])
    fidelity = ExecutionFidelityPolicy()
    ExecutionFidelityRepository(conn).pin(
        campaign_id=campaign_int, policy=fidelity, recorded_at_utc=NOW
    )

    def execute(
        stage: str, point: dict[str, object], dispatch: object
    ) -> tuple[dict[str, object], dict[str, object]]:
        reservation = ExploratoryReservation(
            candidate_public, dispatch.dispatch_id, dispatch.plan_sha256, "1" * 64,
            "a" * 64, "b" * 64, _json(point), symbol, "M1", "2025-01-01T00:00:00Z",
            "2025-02-01T00:00:00Z", "c" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1, reservation, 1, "M1_OHLC", "c" * 64, "c" * 64, "c" * 64,
            "d" * 64, "e" * 64, "f" * 64, NOW,
        )
        return (
            {"objective": 9 - point["p"], "selectable": point["p"] == 1},
            json.loads(receipt.canonical_json()),
        )

    repo = StagedOptimizationRepository(conn)
    result = run_funnel_selection(
        repo, candidate_id=candidate, points=({"p": 0}, {"p": 1}, {"p": 2}),
        policy=dataclasses.replace(_policy(), minimum_k=1), execute=execute,
        now_fn=lambda: NOW,
    )
    raw = result.canonical_json()
    conn.execute(
        "INSERT INTO staged_selection_results VALUES (?,?,?,?,?,?)",
        (candidate, result.promotion_sha256, result.selection_root_sha256, raw,
         hashlib.sha256(raw.encode()).hexdigest(), NOW),
    )
    promotion = json.loads(conn.execute(
        "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=?", (candidate,)
    ).fetchone()[0])["shortlist"]
    repository = ProfessionalAttemptRepository(conn)
    point = promotion[0]
    receipt = _receipt()
    identity = dataclasses.replace(
        receipt.reservation_identity, attempt_nonce=f"{1:032x}",
        requested_parameters_json=point["parameters_json"],
        candidate_id=candidate_public, campaign_id=campaign_public,
    )
    receipt = dataclasses.replace(
        receipt, reservation_identity=identity,
        post_run_evidence=dataclasses.replace(
            receipt.post_run_evidence, reservation_sha256=identity.canonical_sha256(),
            effective_parameters_json=point["parameters_json"],
        ),
    )
    attempt = repository.reserve_durable(
        candidate_id=candidate, stage="winner-revalidation", ordinal=1,
        shortlist_position=1, retry_ordinal=1, identity=identity,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    token = hashlib.sha256(f"claim-{candidate_public}".encode()).hexdigest()
    repository.claim_execution_durable(
        attempt.attempt_id, claim_token=token, claimed_at_utc="2026-08-14T00:00:01Z"
    )
    repository.commit(
        attempt.attempt_id,
        outcome_json=_json({
            "status": "completed", "max_drawdown": 1, "net_profit": -1, "total_trades": 30,
        }),
        verdict="PASS", receipt=receipt, committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=token,
    )
    FunnelCalibrationRepository(conn).append_attempt(
        candidate_id=candidate, shortlist_position=1, model1_ordinal=point["ordinal"],
        parameters_json=point["parameters_json"], model1_objective=1,
        professional_attempt_id=attempt.attempt_id, model4_objective=-1,
        verdict="FAIL", receipt=receipt, recorded_at_utc=NOW,
    )
    conn.execute(
        "INSERT INTO funnel_calibration_results (candidate_id,campaign_id,outcome,"
        "selected_shortlist_position,selected_parameters_json,policy_sha256,recorded_at_utc) "
        "VALUES (?,?,'NONE_PASS',NULL,NULL,?,?)",
        (candidate, campaign_int, fidelity.canonical_sha256(), NOW),
    )
    evidence = StagedOptimizationRepository(conn).funnel_search_cost(candidate)
    assert evidence["trial_count"] == 4, evidence
    return campaign_int, candidate


def _registry(repo_root: Path, relative_paths: list[str]) -> Path:
    path = repo_root / "config" / "final-results-sources.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "schema_version": 1,
        "sources": [
            {"id": f"s{index}", "label": f"Source {index}", "database": relative}
            for index, relative in enumerate(relative_paths, start=1)
        ],
    }), encoding="utf-8")
    return path


def _key(campaign_public: str) -> FamilyKey:
    conn = connect(":memory:")
    try:
        campaign_int = _campaign_row(conn, campaign_public=campaign_public)
        _library_binding(
            conn, campaign_int=campaign_int, campaign_public=campaign_public,
            library=LIBRARY, mode="authored",
        )
        key = resolve_campaign_family_key(conn, campaign_public)
        assert key is not None
        return key
    finally:
        conn.close()


def test_family_of_three_campaigns_in_two_sources_plus_current_sums_correctly(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    first = repo / "dbs" / "first.db"
    second = repo / "dbs" / "second.db"
    first.parent.mkdir(parents=True)
    conn = connect(first)
    _complete_campaign(
        conn, campaign_public="camp-a", candidate_public="cand-1", binding_mode="authored"
    )
    _complete_campaign(
        conn, campaign_public="camp-b", candidate_public="cand-2", binding_mode="evaluation"
    )
    # Excluded by symbol, timeframe, IS window, validation window or library entry.
    for name, overrides in (
        ("other-symbol", {"symbol": "GBPUSD"}),
        ("other-timeframe", {"timeframe": "H1"}),
        ("other-train", {"train": ("2021-01-01T00:00:00Z", "2025-10-31T00:00:00Z")}),
        ("other-validation", {"validation": ("2024-01-01T00:00:00Z", "2025-10-31T00:00:00Z")}),
    ):
        campaign_int = _campaign_row(conn, campaign_public=name, **overrides)
        _library_binding(
            conn, campaign_int=campaign_int, campaign_public=name, library=LIBRARY,
            mode="authored",
        )
    excluded_library = _campaign_row(conn, campaign_public="other-library")
    _library_binding(
        conn, campaign_int=excluded_library, campaign_public="other-library",
        library="strategy-20261215-eurusd-m15-sd-zone-fvg-bos-001", mode="authored",
    )
    conn.close()
    conn = connect(second)
    _complete_campaign(
        conn, campaign_public="camp-c", candidate_public="cand-1", binding_mode="pending"
    )
    conn.close()

    registry = _registry(repo, ["dbs/first.db", "dbs/second.db"])
    sources, unverified = load_family_sources(registry, repo_root=repo)
    assert unverified == ()
    summary = summarize_family_trials(
        sources,
        current_campaign_id="camp-current",
        current_key=_key("camp-current"),
        current_trial_count=7,
    )
    assert summary.status == "complete"
    assert summary.reason is None
    assert summary.family_trial_count == 4 + 4 + 4 + 7
    assert summary.campaign_trial_count == 7
    assert summary.measured_campaigns == 4
    assert summary.unmeasured_campaigns == 0
    assert summary.campaigns and {
        (item.campaign_id, item.trial_count) for item in summary.campaigns
    } == {
        ("camp-a", 4), ("camp-b", 4), ("camp-c", 4), ("camp-current", 7),
    }
    assert summary.unverified_sources == ()


def test_duplicate_campaign_id_across_sources_is_counted_once(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    first = repo / "dbs" / "first.db"
    second = repo / "dbs" / "second.db"
    first.parent.mkdir(parents=True)
    for path in (first, second):
        conn = connect(path)
        _complete_campaign(
            conn, campaign_public="camp-dup", candidate_public="cand-1", binding_mode="authored"
        )
        conn.close()
    registry = _registry(repo, ["dbs/first.db", "dbs/second.db"])
    sources, unverified = load_family_sources(registry, repo_root=repo)
    assert unverified == ()
    summary = summarize_family_trials(
        sources,
        current_campaign_id="camp-current",
        current_key=_key("camp-current"),
        current_trial_count=5,
    )
    assert summary.status == "complete"
    assert summary.family_trial_count == 4 + 5
    assert summary.measured_campaigns == 2
    assert {item.campaign_id for item in summary.campaigns} == {"camp-dup", "camp-current"}


def test_unreadable_source_is_partial_and_never_counted_as_zero(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    good = repo / "dbs" / "good.db"
    broken = repo / "dbs" / "broken.db"
    good.parent.mkdir(parents=True)
    conn = connect(good)
    _complete_campaign(
        conn, campaign_public="camp-a", candidate_public="cand-1", binding_mode="authored"
    )
    conn.close()
    broken.write_text("not sqlite", encoding="utf-8")
    registry = _registry(repo, ["dbs/good.db", "dbs/broken.db"])
    sources, unverified = load_family_sources(registry, repo_root=repo)
    assert unverified == ()
    summary = summarize_family_trials(
        sources,
        current_campaign_id="camp-current",
        current_key=_key("camp-current"),
        current_trial_count=5,
        unverified_sources=unverified,
    )
    assert summary.status == "partial"
    assert summary.family_trial_count == 4 + 5
    assert summary.measured_campaigns == 2
    assert len(summary.unverified_sources) == 1
    assert "unverified" in (summary.reason or "")
    assert summary.reason and "1 source" in summary.reason

    # A missing registry cannot be read at all: unavailable without a current
    # identity, and still a partial figure (never zero) when the current
    # campaign's own count is known.
    missing_sources, missing_unverified = load_family_sources(
        repo / "config" / "absent.json", repo_root=repo
    )
    assert missing_sources == ()
    assert len(missing_unverified) == 1
    unavailable = summarize_family_trials(
        missing_sources,
        current_campaign_id="camp-current",
        unverified_sources=missing_unverified,
    )
    assert unavailable.status == "unavailable"
    assert unavailable.family_trial_count is None
    partial = summarize_family_trials(
        missing_sources,
        current_campaign_id="camp-current",
        current_key=_key("camp-current"),
        current_trial_count=5,
        unverified_sources=missing_unverified,
    )
    assert partial.status == "partial"
    assert partial.family_trial_count == 5


def test_declared_operational_source_without_path_is_unverified_not_complete(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    isolated = repo / "dbs" / "isolated.db"
    operational = repo / "dbs" / "operational.db"
    isolated.parent.mkdir(parents=True)
    conn = connect(isolated)
    _complete_campaign(
        conn, campaign_public="camp-a", candidate_public="cand-1", binding_mode="authored"
    )
    conn.close()
    conn = connect(operational)
    _complete_campaign(
        conn, campaign_public="camp-op", candidate_public="cand-1", binding_mode="pending"
    )
    conn.close()
    registry = repo / "config" / "final-results-sources.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({
        "schema_version": 1,
        "sources": [
            {"id": "operational", "label": "Operational database", "database": "api"},
            {"id": "isolated", "label": "Isolated mission", "database": "dbs/isolated.db"},
        ],
    }), encoding="utf-8")

    # Unresolved operational api source: still skipped as a source (its path is
    # unknown) but reported unverified, so the family figure is partial and
    # never claims complete coverage.
    sources, unverified = load_family_sources(registry, repo_root=repo)
    assert {source.source_id for source in sources} == {"isolated"}
    assert len(unverified) == 1
    assert unverified[0].get("source_id") == "operational"
    assert "operational" in unverified[0]["reason"]
    summary = summarize_family_trials(
        sources,
        current_campaign_id="camp-current",
        current_key=_key("camp-current"),
        current_trial_count=5,
        unverified_sources=unverified,
    )
    assert summary.status == "partial"
    assert summary.family_trial_count == 4 + 5
    assert len(summary.unverified_sources) == 1
    assert summary.reason and "1 source" in summary.reason and "unverified" in summary.reason

    # With the operational path supplied, the same declared source is resolved
    # and read, contributing its family campaign and leaving complete coverage.
    resolved_sources, resolved_unverified = load_family_sources(
        registry, repo_root=repo, api_db_path=operational
    )
    assert resolved_unverified == ()
    assert {source.source_id for source in resolved_sources} == {"operational", "isolated"}
    resolved = summarize_family_trials(
        resolved_sources,
        current_campaign_id="camp-current",
        current_key=_key("camp-current"),
        current_trial_count=5,
    )
    assert resolved.status == "complete"
    assert resolved.family_trial_count == 4 + 4 + 5
    assert resolved.unverified_sources == ()


def test_missing_discovery_root_is_reported_unverified(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "config").mkdir(parents=True)
    registry = repo / "config" / "final-results-sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [],
        "discovery_roots": [{"root": "backend/var/missions", "database": "research.db"}],
    }), encoding="utf-8")
    sources, unverified = load_family_sources(registry, repo_root=repo)
    assert sources == ()
    assert len(unverified) == 1
    assert "discovery root" in unverified[0]["reason"]


@pytest.mark.parametrize("mode", ["authored", "pending", "evaluation"])
def test_resolve_campaign_family_key_reads_each_persisted_binding_form(
    tmp_path: Path, mode: str
) -> None:
    conn = connect(tmp_path / f"{mode}.db")
    try:
        campaign_int = _campaign_row(conn, campaign_public=f"camp-{mode}")
        _library_binding(
            conn, campaign_int=campaign_int, campaign_public=f"camp-{mode}",
            library=LIBRARY, mode=mode,
        )
        assert resolve_campaign_family_key(conn, f"camp-{mode}") == FamilyKey(
            LIBRARY, "EURUSD", "M15", TRAIN[0], TRAIN[1], VALIDATION[0], VALIDATION[1],
        )
    finally:
        conn.close()


def test_family_deflated_figure_equals_existing_function_with_family_total() -> None:
    key = _key("camp-current")
    summary = summarize_family_trials(
        (),
        current_campaign_id="camp-current",
        current_key=key,
        current_trial_count=7,
    )
    complete = dataclasses.replace(
        summary, status="complete", family_trial_count=19,
    )
    payload = family_search_cost_payload(complete, NETS)
    expected_family = search_cost_of_net_results(NETS, trial_count=19)
    expected_campaign = search_cost_of_net_results(NETS, trial_count=7)
    assert payload["source"] == "strategy-family"
    assert payload["status"] == "complete"
    assert payload["trial_count"] == 19
    assert payload["campaign_trial_count"] == 7
    assert payload["deflated_confidence"] == expected_family.deflated_confidence
    assert payload["undeflated_confidence"] == expected_family.undeflated_confidence
    assert payload["selection_bar"] == expected_family.selection_bar
    assert payload["sharpe_per_trade"] == expected_family.sharpe_per_trade
    assert payload["trade_count"] == expected_family.trade_count
    assert payload["campaign_deflated_confidence"] == expected_campaign.deflated_confidence
    assert payload["approximate"] is True
    # Informational only: no gate verdict or affirmative predicate travels here.
    assert "verdict" not in payload
    assert "confident" not in payload
    assert parse_family_search_cost(payload) == payload
    assert parse_family_search_cost({**payload, "status": "bogus"}) is None
    assert parse_family_search_cost({**payload, "trial_count": True}) is None

    # A partial total is still computed with the measured trials and says so.
    partial = dataclasses.replace(summary, status="partial", family_trial_count=11)
    partial_payload = family_search_cost_payload(partial, NETS)
    assert partial_payload["status"] == "partial"
    assert partial_payload["deflated_confidence"] == (
        search_cost_of_net_results(NETS, trial_count=11).deflated_confidence
    )
    # Without any measured total no deflated figure is invented.
    unavailable = dataclasses.replace(
        summary, status="unavailable", family_trial_count=None, campaign_trial_count=None,
    )
    empty = family_search_cost_payload(unavailable, NETS)
    assert empty["trial_count"] is None
    assert empty["deflated_confidence"] is None
    assert empty["campaign_deflated_confidence"] is None
    assert empty["approximate"] is False


def test_report_writer_renders_family_figure_and_keeps_campaign_only_fields(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    first = repo / "dbs" / "first.db"
    second = repo / "dbs" / "second.db"
    first.parent.mkdir(parents=True)
    conn = connect(first)
    _complete_campaign(
        conn, campaign_public="camp-current", candidate_public="cand-1", binding_mode="authored"
    )
    _complete_campaign(
        conn, campaign_public="camp-a", candidate_public="cand-2", binding_mode="authored"
    )
    conn.close()
    conn = connect(second)
    _complete_campaign(
        conn, campaign_public="camp-b", candidate_public="cand-1", binding_mode="pending"
    )
    conn.close()
    registry = _registry(repo, ["dbs/first.db", "dbs/second.db"])
    reports = tmp_path / "reports"
    identity = RunIdentity(
        symbol="EURUSD", period="M15", campaign_id="camp-current",
        candidate_id="cand-1", stage="in-sample", driven=True,
    )
    writer = ReportWriter(
        root=reports, clock=lambda: CLOCK, repo_root=repo, family_registry_path=registry,
    )
    page = writer.emit_backtest(_report(), identity, trial_count=3).page_path
    html = page.read_text(encoding="utf-8")
    assert 'id="family-search-cost"' in html
    assert "strategy-family" in html
    assert "12" in html and "campaign-only" not in html.split('id="family-search-cost"')[1][:400]
    assert "not a gate" in html.split('id="family-search-cost"')[1][:600]
    data = json.loads(
        page.read_text(encoding="utf-8").split('id="report-data" type="application/json">')[1]
        .split("</script>")[0]
    )
    family = data["family_search_cost"]
    assert family["status"] == "complete"
    assert family["trial_count"] == 12
    assert family["campaign_trial_count"] == 4
    assert family["measured_campaigns"] == 3
    expected = search_cost_of_net_results(
        [trade["net"] for trade in data["trades"]], trial_count=12
    )
    assert family["deflated_confidence"] == expected.deflated_confidence
    assert family["undeflated_confidence"] == expected.undeflated_confidence
    assert family["approximate"] is True
    # The campaign-only search_cost panel is untouched: baseline (no campaign
    # identity => no family block) renders the identical campaign-only fields.
    baseline_identity = dataclasses.replace(identity, campaign_id=None)
    baseline = ReportWriter(root=tmp_path / "baseline", clock=lambda: CLOCK).emit_backtest(
        _report(), baseline_identity, trial_count=3
    ).page_path
    assert read_report_search_cost(baseline) == read_report_search_cost(page)
    baseline_data = json.loads(
        baseline.read_text(encoding="utf-8").split(
            'id="report-data" type="application/json">'
        )[1].split("</script>")[0]
    )
    assert data["search_cost"] == baseline_data["search_cost"]
    assert data["significance"] == baseline_data["significance"]
    assert "family_search_cost" not in baseline_data
    assert 'id="funnel-search-cost"' not in html
    sidecar = json.loads(metrics_path_for(page).read_text(encoding="utf-8"))
    assert sidecar["family_search_cost"] == family
    entry = next(item for item in scan_reports(reports) if item.name == page.name)
    assert entry.family_search_cost == family
    assert entry.search_cost == read_report_search_cost(page)

    client = TestClient(
        create_app(ApiSettings(
            db_path=str(repo / "unused.db"), registry_path="unused.yaml", reports_root=reports,
        )),
        base_url="http://127.0.0.1",
    )
    listed = client.get("/reports")
    assert listed.status_code == 200
    assert listed.json()[0]["family_search_cost"] == family


def test_final_results_projection_attaches_family_payload_additively(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import rtb.api.routes.final_results as final_results_module
    from rtb.api import family_search_cost as api_family

    repo = tmp_path / "repo"
    current_db = repo / "dbs" / "current.db"
    other_db = repo / "dbs" / "other.db"
    current_db.parent.mkdir(parents=True)
    conn = connect(current_db)
    _complete_campaign(
        conn, campaign_public="camp-current", candidate_public="cand-1", binding_mode="authored"
    )
    conn.close()
    conn = connect(other_db)
    _complete_campaign(
        conn, campaign_public="camp-other", candidate_public="cand-1", binding_mode="pending",
        library=LIBRARY,
    )
    conn.close()
    registry = _registry(repo, ["dbs/current.db", "dbs/other.db"])
    sources, unverified = load_family_sources(registry, repo_root=repo)
    assert unverified == ()
    detail = {
        "candidate_id": "cand-1",
        "campaign_id": "camp-current",
        "verdict": "approved",
        "identity": {"symbol": "EURUSD", "timeframe": "M15"},
        "journey": [
            {"key": "exploratory_is_m1", "kind": "run"},
            {
                "key": "optimization", "kind": "optimization",
                "funnel_search_cost": {
                    "source": "funnel-grid", "status": "complete", "reason": None,
                    "trial_count": 4,
                    "selection_counts": {"screening_model1_m1_ohlc": 3,
                                         "winner_revalidation_model4": 1},
                    "validation_counts": {"wfo_validation_model4": 0, "final_oos_model4": 0},
                },
                "passes": [],
            },
        ],
        "selected_model4_is": {
            "available": True,
            "trade_ledger": {
                "status": "available",
                "trades": [{"net": value} for value in NETS],
            },
        },
        "final_oos": {"available": True, "trade_ledger": {"status": "unavailable", "trades": []}},
    }
    original_journey = json.loads(json.dumps(detail["journey"]))
    attached = api_family.attach_family_search_cost(
        detail, sources=sources, repo_root=repo, source_db_path=current_db,
    )
    assert attached["journey"][1]["family_search_cost"]["trial_count"] == 8
    assert attached["journey"][1]["family_search_cost"]["campaign_trial_count"] == 4
    family = attached["journey"][1]["family_search_cost"]
    assert family["deflated_confidence"] == (
        search_cost_of_net_results(NETS, trial_count=8).deflated_confidence
    )
    assert family["campaign_deflated_confidence"] == (
        search_cost_of_net_results(NETS, trial_count=4).deflated_confidence
    )
    # Existing journey fields are byte-identical; only the additive key appears.
    without_family = json.loads(json.dumps(attached["journey"]))
    del without_family[1]["family_search_cost"]
    assert without_family == original_journey

    # Route wiring passes the full declared source set, not only the owning root.
    from fastapi.testclient import TestClient as _Client

    monkeypatch.setattr(
        final_results_module, "get_multi_source_report_detail",
        lambda *args, **kwargs: json.loads(json.dumps(detail)),
    )
    monkeypatch.setattr(final_results_module, "_REPO_ROOT", repo)
    client = _Client(
        create_app(ApiSettings(
            db_path=str(current_db), registry_path="unused.yaml",
            reports_root=tmp_path / "reports",
            final_results_sources_path=str(registry),
        )),
        base_url="http://127.0.0.1",
    )
    response = client.get("/final-results-report/cand-1")
    assert response.status_code == 200
    assert response.json()["journey"][1]["family_search_cost"]["trial_count"] == 8
