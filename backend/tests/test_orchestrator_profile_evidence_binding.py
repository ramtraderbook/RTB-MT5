"""T4 report-only native binding: real in-memory authorities, fake tester bytes.

External execution is never admitted. Synthetic native signatures/context and rendered
report round trips prove these bindings, not terminal attestation or a global no-AI claim.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import socket
import subprocess
import sys
import types
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from backend.tests import test_orchestrator_report_emission as support
from backend.tests.funnel_test_support import SyntheticFunnel
from backend.tests.test_backtest_snapshot import render_native_report

from rtb.campaign.staged_optimization_gate import reconstruct_funnel_selection
from rtb.optimization.config import OptimizationAxis, PromotionPolicyV1
from rtb.optimization.profile_config import AutomaticProfileConfig, EligibleParameter, PercentAxis
from rtb.optimization.profile_plan import build_profile_plan
from rtb.orchestrator.driver import _emit_robustness_page, _emit_staged_optimization_grid
from rtb.orchestrator.models import TesterDeps as Deps
from rtb.orchestrator.producers import _reservation
from rtb.orchestrator.profile_evidence_binding import (
    OatReportContext,
    bind_oat_profile_evidence,
    bind_staged_profile_evidence,
    scalar_cause_annotations,
)
from rtb.orchestrator.staged_optimization import (
    resolve_staged_attempt,
    run_funnel_selection,
    run_staged_optimization,
)
from rtb.reporting import ReportWriter, RunIdentity
from rtb.reporting.builders import grid_from_staged_evidence
from rtb.reporting.html_grid import build_grid_payload
from rtb.reporting.html_robustness import build_sensitivity_payload
from rtb.reporting.models import profile_evidence_payload
from rtb.reporting.robustness import sensitivity_view
from rtb.sensitivity.models import GridPointResult, build_sensitivity_result
from rtb.sensitivity.profile_config import PercentageOatConfig
from rtb.sensitivity.profile_plan import build_percentage_oat_plan
from rtb.storage import db
from rtb.storage.campaigns import CampaignRobustnessConfigRepository, ExecutionProfileRepository
from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from rtb.tester.report import parse_report

STAMP = datetime(2026, 8, 29, tzinfo=UTC)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _fixture(tmp_path, *, mutation=None, annotated=True, nonselectable=False, axes=1,
    budget=None, model4=False, legacy_negative_dd=False):
    conn = db.connect(":memory:")
    assert all(row[2] == "" for row in conn.execute("PRAGMA database_list"))
    campaign = support._make_campaign(conn, campaign_id="t4-campaign")
    strategy = support._register_strategy(conn, strategy_id="t4-strategy", magic=970007)
    candidate = support._make_candidate_at_compiled(
        conn, campaign=campaign, candidate_id="t4-candidate", strategy=strategy,
    )
    names = ["period", *[f"axis_{i}" for i in range(axes - 1)]]
    base = {name: 14 for name in names}
    config = AutomaticProfileConfig(
        tuple(OptimizationAxis(name, 1, 1) for name in names),
        tuple(EligibleParameter(name, "int", 14, 13, 15, "bars") for name in names),
        strategy.strategy_id, "revision-1", budget or 3**axes,
        min_trades_per_point=2, promotion_shortlist_k=2, promotion_minimum_k=2,
        promotion_quantum="0.01", promotion_plateau_epsilon="100",
    )
    plan = build_profile_plan(base, config)
    policy = PromotionPolicyV1(
        quantum="0.01", normalization_bounds=plan.normalization_bounds(),
        plateau_radius="1", plateau_epsilon="100", minimum_neighbours=0,
        shortlist_k=2, minimum_k=2, objective_name="mar-v1",
    )
    artifacts = support._artifacts(jobs_cwd=tmp_path)
    configs = support._configs(optimization=config)
    support._authenticated_deps(
        conn, campaign=campaign, candidate=candidate, artifacts=artifacts,
        configs=configs, base=Deps(),
    )
    CampaignRobustnessConfigRepository(conn).put_once(
        campaign.id, walk_forward_json="{}", sensitivity_json="{}", monte_carlo_json="{}",
        optimization_json=_json(dataclasses.asdict(config)), recorded_at_utc="2026-08-29T00:00:00Z",
    )
    runtime = ExecutionProfileRepository(conn).runtime_projection(
        ExecutionProfileRepository(conn).project_for_campaign(campaign.id).profile_id,
    )
    generation = GenerationAttemptRepository(conn).selected(candidate.candidate_id)
    repository = StagedOptimizationRepository(conn)
    root = tmp_path / "exploratory"
    calls = []

    def execute(stage, parameters, dispatch):
        calls.append(dispatch.dispatch_id)
        report = support._make_profitable_report(
            n_trades=1 if nonselectable and dispatch.point_ordinal == 2 else 40,
            max_drawdown=(-10 if legacy_negative_dd and dispatch.point_ordinal == 2
                else 0 if nonselectable and dispatch.point_ordinal == 2 else 10),
        )
        path = root / dispatch.dispatch_id / "report.htm"
        path.parent.mkdir(parents=True)
        path.write_bytes(render_native_report(report))
        # Parser and SHA see actual bytes, not a monkeypatched/hash-only surrogate.
        metrics = parse_report(path).metrics
        score = (metrics.total_net_profit / metrics.max_drawdown
                 if metrics.total_trades >= 2 and metrics.max_drawdown > 0 else None)
        reservation = ExploratoryReservation(
            candidate.candidate_id, dispatch.dispatch_id, dispatch.plan_sha256,
            generation.attempt_id, artifacts.code_sha256, runtime.runtime_profile_sha256,
            _json(parameters), runtime.runtime_profile.symbol, "M1",
            campaign.train_start_utc, campaign.oos_start_utc, "a" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1, reservation, 1, "M1_OHLC", "a" * 64, "a" * 64, "a" * 64,
            hashlib.sha256(path.read_bytes()).hexdigest(), "b" * 64, "c" * 64,
            "2026-08-29T00:00:00Z",
        )
        payload = {"net_profit": metrics.total_net_profit, "max_drawdown": metrics.max_drawdown,
                   "total_trades": metrics.total_trades,
                       "objective": score if score is not None else "0",
                   "selectable": score is not None}
        if annotated:
            if legacy_negative_dd:
                # Historical v1 metadata, generated BEFORE genuine native sealing.
                # Negative DD is nonselectable: never invent a selectable record.
                payload["report_metric_causes"] = {"schema_version": 1, "causes": (
                    {} if score is not None else {"score": {
                        "state": "excluded", "reason": "native_objective_exclusion"}})}
            else:
                payload["report_metric_causes"] = scalar_cause_annotations(
                    payload, score is not None)
        if mutation is not None and dispatch.point_ordinal == 2:
            payload, receipt = mutation(payload, receipt)
        if stage == "DECISIVE_MODEL4":
            ordinal = json.loads(dispatch.identity_json)["professional_ordinal"]
            reservation = _reservation(
                conn, campaign, candidate, artifacts, parameters,
                stage="optimization", ordinal=ordinal,
                from_date=date.fromisoformat(campaign.train_start_utc[:10]),
                to_date=date.fromisoformat(campaign.oos_start_utc[:10]) - timedelta(days=1),
            )
            receipt = SyntheticFunnel(runtime.runtime_profile, report)._receipt(
                reservation, "2026-08-29T00:00:03Z",
            )
            attempts = ProfessionalAttemptRepository(conn)
            attempt = attempts.reserve_durable(
                candidate_id=candidate.id, stage="optimization", ordinal=ordinal,
                identity=reservation, dispatched_at_utc="2026-08-29T00:00:00Z",
            )
            claim = hashlib.sha256(attempt.attempt_id.encode()).hexdigest()
            attempts.claim_execution_durable(
                attempt.attempt_id, claim_token=claim, claimed_at_utc="2026-08-29T00:00:01Z",
            )
            attempt = attempts.commit(
                attempt.attempt_id, outcome_json=_json({
                    "max_drawdown": metrics.max_drawdown, "net_profit": metrics.total_net_profit,
                    "status": "completed", "total_trades": metrics.total_trades,
                }), verdict="PASS", receipt=receipt,
                committed_at_utc="2026-08-29T00:00:04Z", execution_claim_token=claim,
            )
            payload = {"attempt_id": attempt.attempt_id,
                       "attempt_outcome_sha256": hashlib.sha256(
                           attempt.outcome_json.encode()).hexdigest(),
                       "metrics": {"net_profit": metrics.total_net_profit,
                                   "max_drawdown": metrics.max_drawdown,
                                   "total_trades": metrics.total_trades},
                       "objective": score, "selectable": score is not None,
                       "receipt_sha256": receipt.canonical_sha256(),
                       "reservation_sha256": reservation.canonical_sha256()}
            if annotated:
                payload["report_metric_causes"] = scalar_cause_annotations(
                    payload["metrics"], score is not None,
                )
            if mutation is not None:
                payload, receipt = mutation(payload, receipt)
        return payload, json.loads(receipt.canonical_json())

    run = run_staged_optimization if model4 else run_funnel_selection
    options = {"decisive_context": {
        "profile_sha256": runtime.runtime_profile_sha256,
        "window_from_utc": campaign.train_start_utc,
        "window_to_utc": (date.fromisoformat(campaign.oos_start_utc[:10]) - timedelta(days=1))
        .strftime("%Y-%m-%dT00:00:00Z"),
    }} if model4 else {}
    result = run(
        repository, candidate_id=candidate.id,
            points=tuple(p["parameters"] for p in plan.envelope()["points"]),
        policy=policy, execute=execute, now_fn=lambda: "2026-08-29T00:00:00Z",
        profile_plan=plan.envelope(), minimum_trades_per_point=2, **options,
    )
    return SimpleNamespace(conn=conn, campaign=campaign, candidate=candidate, artifacts=artifacts,
                           config=config, plan=plan, repository=repository, result=result,
                           root=root, calls=calls)


def _bound(f):
    return bind_staged_profile_evidence(f.conn, candidate_id=f.candidate.id,
                                       result=f.result, report_root=f.root)


@pytest.mark.parametrize("annotated", [False, True])
def test_native_selectable_and_nonselectable_m1_binding_preserves_separate_metric_denominators(
    tmp_path, annotated,
):
    f = _fixture(tmp_path, annotated=annotated, nonselectable=True)
    before = f.conn.total_changes
    document = json.loads(_bound(f))
    statistics = document["statistics"]
    assert document["source_plan"] == f.plan.envelope()
    assert document["binding"] == "existing_native_seal_receipt_and_context"
    assert statistics["population"] == {"stage": "SCREENING_MODEL1_M1_OHLC", "model": "1",
                                        "window": [f.campaign.train_start_utc,
                                            f.campaign.oos_start_utc]}
    assert [statistics[k] for k in ("N", "P", "A", "C")] == ["3"] * 4
    assert (
        statistics["currency"] is None and all(v is None for v in statistics["raw_counts"].values())
    )
    assert statistics["metrics"]["net_profit"]["counts"]["valid"] == "3"
    assert statistics["metrics"]["score"]["counts"]["valid"] == "2"
    assert statistics["metrics"]["score"]["reasons"] == {
        "excluded:native_objective_exclusion": "1", "valid": "2",
    }
    assert (
        statistics["metrics"]["return_to_max_drawdown"]["reasons"]
        == {"missing:not_applicable": "1", "valid": "2"}
    )
    assert statistics["metrics"]["profit_factor"]["reasons"] == {"missing:not_retained": "3"}
    assert _bound(f) == _bound(f) and len(f.calls) == 3 and f.conn.total_changes == before
    # Descriptive neighbours have no gate/promotion/approval result.
    assert (
        document["neighbours"]["interpretation"]
        == "declared_lattice_only_not_joint_interaction_proof"
    )


@pytest.mark.parametrize("nonselectable", [False, True])
@pytest.mark.parametrize("field,value", [
    ("candidate_id", "foreign"), ("generation_attempt_id", "f" * 64),
    ("code_sha256", "f" * 64), ("runtime_profile_sha256", "f" * 64),
    ("plan_sha256", "f" * 64), ("dispatch_id", "f" * 64),
    ("symbol", "GBPUSD"), ("period", "H1"),
    ("window_from_utc", "2019-01-01T00:00:00Z"), ("window_to_utc", "2020-02-01T00:00:00Z"),
    ("parameters_json", '{"period":999}'), ("dataset_sha256", "f" * 64),
])
def test_signed_m1_reservation_tampering_refuses_selectable_and_nonselectable(tmp_path, field,
    value, nonselectable):
    def mutate(payload, receipt):
        return payload, dataclasses.replace(receipt,
            reservation=dataclasses.replace(receipt.reservation, **{field: value}))

    f = _fixture(tmp_path, mutation=mutate, nonselectable=nonselectable)
    with pytest.raises(ValueError):
        _bound(f)


@pytest.mark.parametrize("nonselectable", [False, True])
@pytest.mark.parametrize("field,value", [("model", 4), ("modelling", "REAL_TICKS"),
                                        ("report_sha256", "f" * 64),
                                            ("consumed_identity_sha256", "f" * 64)])
def test_signed_m1_receipt_model_identity_and_report_hash_are_not_shape_authority(tmp_path,
    field, value, nonselectable):
    f = _fixture(tmp_path, mutation=lambda p, r: (p, dataclasses.replace(r, **{field: value})),
        nonselectable=nonselectable)
    with pytest.raises(ValueError):
        _bound(f)


@pytest.mark.parametrize("nonselectable", [False, True])
@pytest.mark.parametrize("field,value", [("net_profit", 123456), ("max_drawdown", 123456),
                                        ("total_trades", 123456), ("selectable", True),
                                            ("objective", 123456)])
def test_signed_m1_native_metrics_and_selectability_require_real_report_equality(tmp_path,
    field, value, nonselectable):
    # The selectable=True case only changes an actually nonselectable native report.
    if field == "selectable" and not nonselectable:
        value = False

    def mutate(payload, receipt):
        return {**payload, field: value}, receipt

    f = _fixture(tmp_path, mutation=mutate, nonselectable=nonselectable, annotated=False)
    with pytest.raises(ValueError):
        _bound(f)


def test_sealed_annotation_is_extra_top_level_only_and_refuses_unknown_causes(tmp_path):
    def mutate(payload, receipt):
        return {**payload, "report_metric_causes": {"schema_version": 999}}, receipt

    f = _fixture(tmp_path, mutation=mutate)
    with pytest.raises(ValueError, match="scalar causes"):
        _bound(f)


def test_actual_report_byte_tampering_and_missing_root_refuse_without_launch(tmp_path):
    f = _fixture(tmp_path)
    path = f.root / f.calls[0] / "report.htm"
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="report hash"):
        _bound(f)
    with pytest.raises(ValueError, match="root"):
        bind_staged_profile_evidence(f.conn, candidate_id=f.candidate.id, result=f.result)


@pytest.mark.parametrize("change", ["seed_hex", "budget", "P", "N", "method", "version",
    "point_id", "axis", "source"])
def test_saved_profile_schema_points_axes_counts_seed_and_source_tampering_refuse(tmp_path,
    monkeypatch, change):
    f = _fixture(tmp_path)
    original = StagedOptimizationRepository.get_plan

    def altered(self, candidate_id):
        record = original(self, candidate_id)
        document = json.loads(record.plan_json)
        envelope = document["profile_plan"]
        if change == "point_id":
            envelope["points"][0]["point_id"] = "f" * 64
        elif change == "axis":
            envelope["domains"][0]["values"][0] = 999
        elif change == "source":
            envelope["config"]["strategy_revision"] = "foreign-revision"
        else:
            envelope[change] = "foreign"
        raw = _json(document)
        return dataclasses.replace(record, plan_json=raw,
            plan_sha256=hashlib.sha256(raw.encode()).hexdigest())

    monkeypatch.setattr(StagedOptimizationRepository, "get_plan", altered)
    with pytest.raises(ValueError):
        _bound(f)


def test_native_config_binding_missing_seal_and_native_hmac_tampering_refuse(tmp_path, monkeypatch):
    f = _fixture(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(CampaignRobustnessConfigRepository, "get", lambda *a: None)
        with pytest.raises(ValueError, match="frozen config"):
            _bound(f)
    with monkeypatch.context() as patch:
        patch.setattr(StagedOptimizationRepository, "sealed_outcome", lambda *a: None)
        with pytest.raises(ValueError, match="seal"):
            _bound(f)
    # Test-only corruption of an IN-MEMORY immutable row: retain digest, invalidate HMAC.
    assert all(row[2] == "" for row in f.conn.execute("PRAGMA database_list"))
    row = f.conn.execute("SELECT payload_json FROM staged_attempt_recoveries LIMIT 1").fetchone()
    payload = json.loads(row[0])
    payload["authority_sha256"] = "f" * 64
    raw = _json(payload)
    triggers = f.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' "
        "AND tbl_name='staged_attempt_recoveries'",
    ).fetchall()
    for (trigger,) in triggers:
        f.conn.execute(f'DROP TRIGGER "{trigger}"')
    f.conn.execute("UPDATE staged_attempt_recoveries SET payload_json=?,payload_sha256=? "
                   "WHERE dispatch_id=?",
                   (raw, hashlib.sha256(raw.encode()).hexdigest(), f.calls[0]))
    with pytest.raises(ValueError, match="authentic"):
        _bound(f)


def test_many_axes_sample_keeps_saved_rank_ids_and_sparse_immediate_neighbours_only(tmp_path):
    f = _fixture(tmp_path, axes=7, budget=7)
    value = json.loads(_bound(f))
    assert value["statistics"]["N"] == str(3**7)
    assert value["statistics"]["P"] == value["statistics"]["C"] == "7"
    assert len(value["source_plan"]["domains"]) == 7
    centers = value["neighbours"]["metrics"]["net_profit"]["centers"]
    assert (
        len(centers) == 7 and all(c["status"] == "insufficient_neighbour_evidence" for c in centers)
    )
    assert len(f.calls) == 7


def _grid(evidence=None):
    return grid_from_staged_evidence(
        base_params={"period": 14}, winner_ordinal=0, identity=RunIdentity(symbol="EURUSD"),
        evidence=[{"ordinal": 0, "parameters": {"period": 14}, "net_profit": 10,
                   "max_drawdown": 2, "total_trades": 10, "objective": 5, "selectable": True}],
        profile_evidence_json=evidence,
    )


def test_optional_grid_metadata_round_trip_omission_unsupported_version_and_existing_hash_reuse(
    tmp_path,
):
    f = _fixture(tmp_path)
    raw = _bound(f)
    legacy = build_grid_payload(_grid(), STAMP)
    assert "profile_evidence" not in legacy
    payload = build_grid_payload(_grid(raw), STAMP)
    assert {k: v for k, v in payload.items() if k != "profile_evidence"} == legacy
    assert payload["profile_evidence"] == json.loads(raw)
    assert json.loads(_json(payload)) == payload
    assert profile_evidence_payload('{"schema_version":999}') == {
        "state": "unavailable", "reason": "unsupported_profile_evidence_version"}
    assert profile_evidence_payload('{"schema_version":true}') ["state"] == "unavailable"
    for malformed in ("{", "null", '{"schema_version":1}', '{"schema_version":1,"x":NaN}'):
        assert profile_evidence_payload(malformed)["state"] == "unavailable"
    writer = ReportWriter(tmp_path / "reports")
    first = writer.emit_grid(_grid(raw))
    repeated = writer.emit_grid(_grid(raw))
    assert first.page_path != repeated.page_path and repeated.page_path.is_file()
    # Grid emission retains its established always-new-page contract, unlike OAT reuse.
    assert "../index.html" in first.page_path.read_text(encoding="utf-8")
    assert "profile_evidence" in first.page_path.read_text(encoding="utf-8")
    assert writer.emit_grid(_grid()).page_path != first.page_path


def test_complete_fake_staged_emission_has_no_provider_socket_or_process_calls(tmp_path,
    monkeypatch):
    f = _fixture(tmp_path)
    calls = []

    def forbidden(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("external boundary was not admitted")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    for name in ("openai", "anthropic", "MetaTrader5"):
        module = types.ModuleType(name)
        module.__getattr__ = forbidden
        monkeypatch.setitem(sys.modules, name, module)
    sink = support.TappedReportWriter(tmp_path / "reports")
    before = f.conn.total_changes
    _emit_staged_optimization_grid(f.conn, Deps(report_sink=sink), f.result,
                                   campaign=f.campaign, candidate=f.candidate,
                                       artifacts=f.artifacts)
    assert len(sink.grid_identities) == 1
    assert (
        "profile_evidence" in next((tmp_path / "reports").rglob("optimization-*.html"))
        .read_text(encoding="utf-8")
    )
    assert not calls and f.conn.total_changes == before


def _oat():
    config = PercentageOatConfig(
        (PercentAxis("x", requested_levels=3), PercentAxis("y", requested_levels=3)),
        (EligibleParameter("x", "int", 10, 1, 20, "bars"), EligibleParameter("y", "int", 10, 1,
            20, "bars")),
        "strategy", "revision-1", min_trades_per_point=1,
    )
    context = {"source": "native-current-candidate-and-selected-params",
        "candidate_id": "candidate",
               "campaign_id": "campaign", "strategy_id": "strategy",
                   "strategy_revision_reference": "revision-1",
               "evaluation_from_utc": "2020-01-01T00:00:00Z", "evaluation_to_utc": "2021-05-31"}
    plan = build_percentage_oat_plan({"x": 10, "y": 10}, config, anchor_provenance=context)
    grid = plan.grid()
    rows = tuple(GridPointResult(p.index, p.param_name, p.offset, 100 - p.index, 2, 3, 10, 10,
        1) for p in grid)
    result = build_sensitivity_result({"x": 10, "y": 10}, grid, rows,
        max_neighbor_profit_degradation=0.5)
    return config, plan, result, OatReportContext(plan.envelope_json, "candidate", "campaign",
                                                (context["evaluation_from_utc"],
                                                    context["evaluation_to_utc"]))


def test_separate_oat_keeps_native_result_bytes_and_requested_only_scope_honest():
    config, plan, result, context = _oat()
    before = result.to_json()
    value = json.loads(bind_oat_profile_evidence(context, result))
    statistics = value["statistics"]
    assert value["kind"] == "separate_oat_profile" and value["state"] == "partial_provenance"
    assert value["source_plan"] == plan.envelope() and value["oat_population_size"] == "5"
    assert statistics["N"] is statistics["P"] is None
    assert value["source_plan"]["P"] == 5
    assert statistics["metrics"]["net_profit"]["denominator_basis"] == "measured_rows_only"
    assert statistics["A"] is statistics["C"] is None and statistics["population"]["model"] is None
    assert statistics["selection"] == statistics["execution"] == "unknown"
    assert statistics["metrics"]["net_profit"]["counts"]["valid"] == "5"
    assert all(v is None for v in statistics["raw_counts"].values())
    assert result.to_json() == before
    assert all(c["status"] == "insufficient_neighbour_evidence"
               for c in value["neighbours"]["metrics"]["net_profit"]["centers"])
    old = build_sensitivity_payload(sensitivity_view(result, config, RunIdentity("EURUSD")), STAMP)
    new = build_sensitivity_payload(sensitivity_view(result, config, RunIdentity("EURUSD"),
        profile_evidence_json=_json(value)), STAMP)
    assert (
        "profile_evidence" not in old and {k: v for k,
            v in new.items() if k != "profile_evidence"} == old
    )
    assert new["measured_count"] == 5 and result.to_json() == before


@pytest.mark.parametrize("field,value", [("candidate_id", "foreign"), ("campaign_id", "foreign"),
                                        ("window", ("different", "different"))])
def test_oat_context_identity_and_native_grid_mismatch_refuse(field, value):
    _, _, result, context = _oat()
    with pytest.raises(ValueError):
        bind_oat_profile_evidence(dataclasses.replace(context, **{field: value}), result)
    altered = dataclasses.replace(result, grid_points=result.grid_points[::-1])
    with pytest.raises(ValueError, match="grid"):
        bind_oat_profile_evidence(context, altered)


def test_oat_unknown_legacy_null_nonfinite_and_duplicate_rows_are_not_completion():
    _, _, result, context = _oat()
    rows = (dataclasses.replace(result.point_results[0], profit_factor=float("inf")),
            dataclasses.replace(result.point_results[1], profit_factor=None))
    reduced = dataclasses.replace(result, point_results=rows)
    value = json.loads(bind_oat_profile_evidence(context, reduced))
    assert value["statistics"]["C"] is None
    pf = value["statistics"]["metrics"]["profit_factor"]
    assert pf["counts"]["valid"] == "0"
    assert pf["reasons"]["nonfinite:positive_infinity"] == "1"
    assert pf["reasons"]["missing:unknown"] == "1"
    with pytest.raises(ValueError, match="duplicate"):
        bind_oat_profile_evidence(context, dataclasses.replace(result, point_results=rows + rows))


def test_oat_report_binding_failure_is_observational_and_never_mutates_result(tmp_path):
    from unittest import TestCase

    config, _, result, context = _oat()
    before = result.to_json()
    sink = support.TappedReportWriter(tmp_path / "reports")
    f = SimpleNamespace(
        campaign_id="campaign", candidate_id="candidate",
        train_start_utc=context.window[0], train_end_utc=context.window[1],
        oos_start_utc="2021-06-01T00:00:00Z", oos_end_utc="2022-01-01T00:00:00Z",
    )
    with TestCase().assertLogs("rtb.orchestrator.driver", level="ERROR") as captured:
        _emit_robustness_page(Deps(report_sink=sink), result, config=config,
                              campaign=f, candidate=f,
                              artifacts=support._artifacts(), stage="sensitivity",
                              profile_context=dataclasses.replace(context, candidate_id="foreign"))
    assert (
        result.to_json() == before and not list((tmp_path / "reports").rglob("sensitivity-*.html"))
    )
    assert "OAT report input/window context differs" in "\n".join(captured.output)


def test_native_model4_shortlist_has_own_ids_completed_denominator_currency_and_window(tmp_path):
    f = _fixture(tmp_path, model4=True)
    document = json.loads(_bound(f))
    statistics = document["statistics"]
    assert statistics["population"]["stage"] == "DECISIVE_MODEL4"
    assert statistics["population"]["model"] == "4" and statistics["currency"] == "USD"
    assert statistics["population"]["window"] == [
        f.campaign.train_start_utc, "2021-05-31T00:00:00Z",
    ]
    assert statistics["N"] is None and document["source_plan"]["N"] == "3"
    assert [statistics[k] for k in ("P", "A", "C")] == ["2"] * 3
    assert statistics["metrics"]["net_profit"]["counts"]["valid"] == "2"
    assert len(document["native_receipts"]) == 2 and len(f.calls) == 5
    before = f.conn.total_changes
    assert _bound(f) == _bound(f) and len(f.calls) == 5 and before == f.conn.total_changes


def test_oat_existing_payload_hash_reuse_changes_only_when_optional_evidence_changes(tmp_path):
    config, _, result, context = _oat()
    raw = bind_oat_profile_evidence(context, result)
    identity = RunIdentity("EURUSD", candidate_id="candidate", stage="sensitivity")
    view = sensitivity_view(result, config, identity, profile_evidence_json=raw)
    writer = ReportWriter(tmp_path / "reports")
    first = writer.emit_sensitivity(view)
    assert writer.emit_sensitivity(view).page_path == first.page_path
    assert (
        writer.emit_sensitivity(dataclasses.replace(view,
            profile_evidence_json=None)).page_path != first.page_path
    )
    assert "../index.html" in first.page_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_oat_nonfinite_inputs_never_create_a_finite_return_drawdown_surrogate(value):
    _, _, result, context = _oat()
    row = dataclasses.replace(result.point_results[0], max_drawdown=value)
    native = dataclasses.replace(result, point_results=(row,))
    statistics = json.loads(bind_oat_profile_evidence(context, native))["statistics"]
    assert statistics["metrics"]["max_drawdown"]["counts"]["nonfinite"] == "1"
    assert statistics["metrics"]["return_to_max_drawdown"]["counts"]["valid"] == "0"
    assert statistics["C"] is None


@pytest.mark.parametrize("field", ["plan_digest", "point_id", "config", "N", "seed"])
def test_oat_source_envelope_integrity_is_not_a_receipt_or_completion_grant(field):
    _, _, result, context = _oat()
    document = json.loads(context.envelope_json)
    if field == "point_id":
        document["points"][0]["point_id"] = "foreign"
    elif field == "config":
        document["declared_config"]["strategy_revision"] = "foreign"
    else:
        document[field] = "foreign"
    with pytest.raises(ValueError, match="integrity"):
        bind_oat_profile_evidence(
            dataclasses.replace(context, envelope_json=_json(document)), result,
        )


@pytest.mark.parametrize("field", ["model", "schema_version"])
def test_exploratory_signed_bool_schema_or_model_cannot_substitute_native_numeric_type(
    tmp_path, field,
):
    f = _fixture(tmp_path, mutation=lambda p, r: (p, dataclasses.replace(r, **{field: True})))
    with pytest.raises(ValueError, match="type"):
        _bound(f)


def test_signed_bool_metric_on_single_trade_is_not_native_report_count(tmp_path):
    f = _fixture(
        tmp_path, nonselectable=True,
        mutation=lambda p, r: ({**p, "total_trades": True}, r),
    )
    with pytest.raises(ValueError, match="parsed metrics"):
        _bound(f)


def test_signed_bool_cause_schema_is_not_supported_version(tmp_path):
    def mutate(payload, receipt):
        causes = {**payload["report_metric_causes"], "schema_version": True}
        return {**payload, "report_metric_causes": causes}, receipt

    f = _fixture(tmp_path, mutation=mutate)
    with pytest.raises(ValueError, match="scalar causes"):
        _bound(f)


def test_actual_oat_measurement_threads_immutable_context_to_existing_page_and_reuses_points(
    tmp_path, monkeypatch,
):
    from backend.tests.test_sensitivity_profile_plan import configuration
    from backend.tests.test_sensitivity_runner import _FakeTester, _metrics

    import rtb.orchestrator.driver as driver
    from rtb.serialization import canonical_config_json

    config = configuration(1)
    candidate = SimpleNamespace(id=1, candidate_id="candidate", campaign_id=2,
                                lineage_strategy_id="strategy", params_json='{"p00":20}')
    campaign = SimpleNamespace(id=2, campaign_id="campaign",
                               train_start_utc="2020-01-01T00:00:00Z",
                               train_end_utc="2020-06-30T00:00:00Z",
                               oos_start_utc="2020-06-30T00:00:00Z",
                               oos_end_utc="2021-01-01T00:00:00Z")
    monkeypatch.setattr(driver, "CandidateRepository",
                        lambda _: SimpleNamespace(get=lambda _: candidate))
    monkeypatch.setattr(driver, "_resolve_effective_params", lambda *_: {"p00": 20})
    monkeypatch.setattr(driver, "CampaignRobustnessConfigRepository",
                        lambda _: SimpleNamespace(get=lambda _: SimpleNamespace(
                            sensitivity_json=canonical_config_json(config))))
    monkeypatch.setattr(driver, "CampaignRepository",
                        lambda _: SimpleNamespace(get_by_row_id=lambda _: campaign))
    evidence, stored = {}, {}
    monkeypatch.setattr(driver, "CandidateBacktestRepository",
                        lambda _: SimpleNamespace(get_evidence=lambda _, s: evidence.get(s)))
    monkeypatch.setattr(driver, "BacktestRepository",
                        lambda _: SimpleNamespace(get=lambda key: stored[key]))

    def ingest(_, report, binding, *, ingested_at_utc, candidate_stage):
        key = len(stored) + 1
        stored[key] = SimpleNamespace(id=key, **dataclasses.asdict(report.metrics))
        evidence[candidate_stage.stage] = SimpleNamespace(
            backtest_id=key, inputs_json=candidate_stage.inputs_json,
            evaluation_from_utc=candidate_stage.evaluation_from_utc,
            evaluation_to_utc=candidate_stage.evaluation_to_utc,
        )
        return SimpleNamespace(backtest_id=key)

    monkeypatch.setattr(driver, "ingest_report", ingest)
    fake = _FakeTester([_metrics(net_profit=100.0)] * 5)
    kwargs = dict(
        approved=object(), campaign=campaign, candidate=candidate,
        binding=SimpleNamespace(strategy_id="strategy"), params={"p00": 20},
        artifacts=SimpleNamespace(jobs_cwd=None, ex5_path="fake.ex5", symbol="EURUSD",
                                  period="H1", backtest_kwargs={}),
        configs=SimpleNamespace(sensitivity=config, execution_fidelity=None),
        now_fn=lambda: "2020-01-01T00:00:00Z",
        deps=SimpleNamespace(run_backtest_fn=fake.run_backtest_fn,
                             parse_report_fn=fake.parse_report_fn, reserve_execution_fn=None),
    )
    contexts = []
    result, start, end = driver._measure_sensitivity(object(), **kwargs, report_contexts=contexts)
    assert len(contexts) == 1 and type(contexts[0]) is OatReportContext
    assert contexts[0].window == (campaign.train_start_utc, "2020-06-29")
    with pytest.raises(dataclasses.FrozenInstanceError):
        contexts[0].candidate_id = "foreign"
    before = result.to_json()
    sink = support.TappedReportWriter(tmp_path / "reports")
    _emit_robustness_page(
        Deps(report_sink=sink), result, config=config, campaign=campaign, candidate=candidate,
        artifacts=support._artifacts(), stage="sensitivity", profile_context=contexts[0],
    )
    pages = list((tmp_path / "reports").rglob("sensitivity-*.html"))
    assert len(pages) == 1 and '"partial_provenance"' in pages[0].read_text(encoding="utf-8")
    value = json.loads(bind_oat_profile_evidence(contexts[0], result))
    assert value["statistics"]["population"]["model"] is None
    assert value["statistics"]["A"] is value["statistics"]["C"] is None
    replay = []
    assert driver._measure_sensitivity(object(), **kwargs, report_contexts=replay) == (
        result, start, end,
    )
    assert replay == contexts and result.to_json() == before and len(fake.run_backtest_calls) == 5


# R2: source-owned synthetic external rates; real chunking, constructors and validators.
def _r2_native_identity():
    from rtb.tester.process import copy_m1_identity_chunked

    calls = []

    def rates(symbol, timeframe, start, end):
        assert symbol == "EURUSD" and timeframe == 1 and start <= end
        calls.append((start, end))
        return [{"time": int(start.timestamp()), "open": 1.0, "high": 1.1,
                 "low": 0.9, "close": 1.0, "tick_volume": 1,
                 "spread": 0, "real_volume": 0}]

    identity = copy_m1_identity_chunked(
        rates, lambda: (1, "Success"), "EURUSD", 1,
        datetime(2020, 1, 1, tzinfo=UTC), datetime(2021, 6, 1, tzinfo=UTC),
        attempts=1, sleep=lambda _: pytest.fail("unexpected native identity retry"),
        symbol_select=lambda *_: True,
    )
    assert identity.window_from_utc == "2020-01-01T00:00:00Z"
    assert identity.window_to_utc == "2021-06-01T00:00:00Z"
    assert calls and all(end < datetime(2021, 6, 1, tzinfo=UTC) for _, end in calls)
    return identity


def _r2_window_fixture(tmp_path, monkeypatch, spelling, *, mutation=None, model4=False):
    from rtb.storage.campaigns import CampaignRepository

    identity = _r2_native_identity()
    assert spelling in ("Z", "bare", "+00:00")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "isolated-local-app-data"))
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)

    def spell(day):
        return day if spelling == "bare" else day + "T00:00:00" + spelling

    def campaign_factory(conn, *, campaign_id):
        return CampaignRepository(conn).create(
            campaign_id=campaign_id, spec_json="{}", limits=support._GENEROUS_LIMITS,
            train_start_utc=spell("2020-01-01"), train_end_utc=spell("2021-01-01"),
            validation_start_utc=spell("2021-01-01"),
            validation_end_utc=spell("2021-06-01"),
            oos_start_utc=spell("2021-06-01"), oos_end_utc=spell("2022-01-01"),
            created_at_utc="2020-01-01T00:00:00Z",
        )

    # Only this test module's constructor seam and its support factory are patched.
    # Returned reservations are genuine instances; no production model is replaced.
    constructor = ExploratoryReservation

    def native_reservation(*args, **kwargs):
        args = list(args)
        args[9:11] = [identity.window_from_utc, identity.window_to_utc]
        return constructor(*args, **kwargs)

    monkeypatch.setattr(support, "_make_campaign", campaign_factory)
    monkeypatch.setattr(sys.modules[__name__], "ExploratoryReservation", native_reservation)
    f = _fixture(tmp_path, mutation=mutation, model4=model4)
    assert f.campaign.train_start_utc == spell("2020-01-01")
    assert f.campaign.oos_start_utc == spell("2021-06-01")
    return f, identity


def _r2_campaign_bytes(f):
    row = f.conn.execute("SELECT * FROM campaigns WHERE id = ?", (f.campaign.id,)).fetchone()
    assert row is not None
    return _json(tuple(row)).encode("utf-8")


class _R2GridSink:
    def __init__(self, tmp_path):
        self.calls = []
        self.page_path = tmp_path / "observational-not-written.html"

    def emit_grid(self, summary):
        self.calls.append(summary)
        return SimpleNamespace(page_path=self.page_path)


def _r2_emit(f, sink):
    _emit_staged_optimization_grid(
        f.conn, Deps(report_sink=sink), f.result, campaign=f.campaign,
        candidate=f.candidate, artifacts=f.artifacts,
    )


@pytest.mark.parametrize("spelling", ["Z", "bare", "+00:00"])
def test_r2_equivalent_calendar_windows_bind_and_emit(tmp_path, monkeypatch, spelling):
    f, identity = _r2_window_fixture(tmp_path, monkeypatch, spelling)
    try:
        stored, changes = _r2_campaign_bytes(f), f.conn.total_changes
        sink = _R2GridSink(tmp_path)
        document = json.loads(_bound(f))
        expected = [identity.window_from_utc, identity.window_to_utc]
        assert document["statistics"]["population"]["window"] == expected
        assert document["statistics"]["population"]["model"] == "1"
        _r2_emit(f, sink)
        assert len(sink.calls) == 1
        emitted = json.loads(sink.calls[0].profile_evidence_json)
        assert emitted["statistics"]["population"] == document["statistics"]["population"]
        assert _r2_campaign_bytes(f) == stored and f.conn.total_changes == changes
    finally:
        f.conn.close()


def _r2_profile_refusal_preserves_native_grid(f, tmp_path):
    stored, changes = _r2_campaign_bytes(f), f.conn.total_changes
    sink = _R2GridSink(tmp_path)
    with pytest.raises(ValueError):
        _bound(f)
    # Independent read-only reconstruction: expected grid never reads the emitted summary.
    document, promotion = reconstruct_funnel_selection(f.conn, f.candidate.id, f.result)
    repository = StagedOptimizationRepository(f.conn)
    evidence = []
    for ordinal in range(len(document["points"])):
        native = resolve_staged_attempt(
            repository, candidate_id=f.candidate.id, stage="SCREENING_MODEL1_M1_OHLC",
            ordinal=ordinal,
        )
        assert native.outcome is not None
        outcome = json.loads(native.outcome[1])
        metrics = outcome.get("metrics", outcome)
        evidence.append({"ordinal": ordinal,
            "parameters": json.loads(native.dispatch.identity_json)["parameters"],
            **{key: metrics[key] for key in ("net_profit", "max_drawdown", "total_trades")},
            "objective": outcome["objective"], "selectable": outcome["selectable"]})
    winner = promotion.shortlist[0]
    expected = grid_from_staged_evidence(
        base_params=json.loads(winner.parameters_json), evidence=evidence,
        winner_ordinal=winner.ordinal,
        identity=RunIdentity(driven=True, symbol=f.artifacts.symbol, period=f.artifacts.period,
            campaign_id=f.campaign.campaign_id, candidate_id=f.candidate.candidate_id,
            design_id=f.artifacts.design_id, code_sha256=f.artifacts.code_sha256,
            stage="optimization",
            in_sample_from=f.campaign.train_start_utc,
            in_sample_to=f.campaign.train_end_utc,
            out_of_sample_from=f.campaign.oos_start_utc,
            out_of_sample_to=f.campaign.oos_end_utc),
    )
    _r2_emit(f, sink)
    assert len(sink.calls) == 1
    assert sink.calls[0].profile_evidence_json is None
    # Dataclass equality covers identity, all point labels/params/native metrics and winner.
    assert sink.calls[0] == expected
    assert _r2_campaign_bytes(f) == stored and f.conn.total_changes == changes


def test_r2_retained_report_tamper_profile_refusal_preserves_unprofiled_native_grid(
    tmp_path, monkeypatch,
):
    f, _ = _r2_window_fixture(tmp_path, monkeypatch, "Z")
    try:
        path = f.root / f.calls[0] / "report.htm"
        path.write_bytes(path.read_bytes() + b"\nR2-TAMPER")
        _r2_profile_refusal_preserves_native_grid(f, tmp_path)
    finally:
        f.conn.close()


def test_r2_native_context_tamper_profile_refusal_preserves_unprofiled_native_grid(
    tmp_path, monkeypatch,
):
    def mutation(payload, receipt):
        return payload, dataclasses.replace(receipt, reservation=dataclasses.replace(
            receipt.reservation, code_sha256="f" * 64,
        ))

    f, _ = _r2_window_fixture(tmp_path, monkeypatch, "Z", mutation=mutation)
    try:
        _r2_profile_refusal_preserves_native_grid(f, tmp_path)
    finally:
        f.conn.close()


def test_r2_changed_native_calendar_window_profile_refusal_preserves_unprofiled_native_grid(
    tmp_path, monkeypatch,
):
    def mutation(payload, receipt):
        return payload, dataclasses.replace(receipt, reservation=dataclasses.replace(
            receipt.reservation, window_to_utc="2021-06-02T00:00:00Z",
        ))

    f, _ = _r2_window_fixture(tmp_path, monkeypatch, "Z", mutation=mutation)
    try:
        _r2_profile_refusal_preserves_native_grid(f, tmp_path)
    finally:
        f.conn.close()


def _assert_h2_native_metric_units(document, currency):
    # Existing reporting/comparison.py MetricSpec vocabulary, not inferred from readings.
    expected = {"trade_count": "count", "profit_factor": "ratio",
        "return_to_max_drawdown": "ratio", "win_rate_percent": "percent",
        "max_drawdown_percent": "percent", "max_stagnation_days": "days"}
    metrics = document["statistics"]["metrics"]
    missing = metrics["max_stagnation_days"]
    assert missing["counts"]["valid"] == "0"
    assert missing["reasons"] == {"missing:not_retained": missing["denominator"]}
    assert document["statistics"]["currency"] == currency
    assert metrics["net_profit"]["unit"] == currency
    assert metrics["max_drawdown"]["unit"] == currency
    assert metrics["score"]["unit"] is None
    # Neighbours describe only the existing net/score population, not extra metrics.
    assert set(document["neighbours"]["metrics"]) == {"net_profit", "score"}
    assert document["neighbours"]["metrics"]["net_profit"]["unit"] == currency
    assert document["neighbours"]["metrics"]["score"]["unit"] is None
    assert {name: metrics[name]["unit"] for name in expected} == expected


@pytest.mark.parametrize("model4", [False, True], ids=["m1", "m4"])
def test_h2_staged_known_units_preserve_authenticated_missing_values(tmp_path, model4):
    f = _fixture(tmp_path, model4=model4)
    try:
        before, calls = f.conn.total_changes, tuple(f.calls)
        document = json.loads(_bound(f))
        assert document["source_plan"] == f.plan.envelope()
        assert document["binding"] == "existing_native_seal_receipt_and_context"
        assert f.conn.total_changes == before and tuple(f.calls) == calls
        _assert_h2_native_metric_units(document, "USD" if model4 else None)
    finally:
        f.conn.close()


def test_h2_oat_known_units_preserve_unknown_currency_and_native_result():
    _config, plan, result, context = _oat()
    before = result.to_json()
    document = json.loads(bind_oat_profile_evidence(context, result))
    assert document["source_plan"] == plan.envelope()
    assert document["binding"] == "native_write_time_inputs_and_window_only"
    assert result.to_json() == before
    _assert_h2_native_metric_units(document, None)


@pytest.mark.parametrize("dd,reason,ratio", [
    (10, None, 10), (0, "not_applicable", None),
    (-1, "not_applicable", None), (float("nan"), "not_applicable", None),
    (float("inf"), "not_applicable", None),
    (float("-inf"), "not_applicable", None),
    ("10", "not_applicable", None), (True, "not_applicable", None),
    (None, "unknown", None),
], ids=["positive", "zero", "negative", "nan", "positive-inf", "negative-inf",
        "string", "bool", "null"])
def test_f2_retained_drawdown_applicability_matches_sealed_causes(dd, reason, ratio):
    from rtb.orchestrator.profile_evidence_binding import _observations

    metrics = {"net_profit": 100, "max_drawdown": dd, "total_trades": 10}
    annotations = scalar_cause_annotations(metrics, True)
    expected = ({"return_to_max_drawdown": {
        "state": "missing", "reason": "not_applicable"}}
        if dd == 0 else {})
    assert annotations == {"schema_version": 1, "causes": expected}
    # Invalid native scalar types remain refused, not coerced into report scalars.
    from rtb.reporting.profile_evidence import PopulationKey

    key = PopulationKey("stage", "1", ("from", "to"))
    if type(dd) not in (int, float) and dd is not None:
        with pytest.raises(ValueError, match="malformed observation"):
            _observations("point", key, metrics)
        return
    rows = _observations("point", key, metrics,
        {"selectable": True, "objective": 1, "report_metric_causes": annotations})
    row = next(row for row in rows if row.metric == "return_to_max_drawdown")
    assert row.value == ratio
    assert row.missing_reason == reason
    assert metrics["max_drawdown"] is dd


def test_f2_absent_drawdown_is_not_retained_and_net_finite_guard_survives():
    from rtb.orchestrator.profile_evidence_binding import _observations
    from rtb.reporting.profile_evidence import PopulationKey

    for metrics, reason in [({"net_profit": 100}, "not_retained"),
        ({"net_profit": float("inf"), "max_drawdown": 10}, "not_retained")]:
        assert scalar_cause_annotations(metrics, True)["causes"] == {}
        rows = _observations("point", PopulationKey("stage", "1", ("from", "to")), metrics)
        row = next(row for row in rows if row.metric == "return_to_max_drawdown")
        assert row.value is None and row.missing_reason == reason


def test_f2_legacy_authenticated_negative_drawdown_accepts_v1_score_only_causes(tmp_path):
    f = _fixture(tmp_path, legacy_negative_dd=True)
    try:
        native = resolve_staged_attempt(f.repository, candidate_id=f.candidate.id,
            stage="SCREENING_MODEL1_M1_OHLC", ordinal=2)
        assert native.outcome is not None
        sealed = f.repository.sealed_outcome(native.dispatch.dispatch_id)
        assert sealed is not None and sealed == native.outcome[1:]
        payload = json.loads(sealed[0])
        expected = {"schema_version": 1, "causes": {"score": {
            "state": "excluded", "reason": "native_objective_exclusion"}}}
        assert _json(payload["report_metric_causes"]) == _json(expected)
        assert payload["selectable"] is False and payload["max_drawdown"] == -10
        receipt = json.loads(sealed[1])
        path = f.root / native.dispatch.dispatch_id / "report.htm"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == receipt["report_sha256"]
        assert parse_report(path).metrics.max_drawdown == -10
        assert receipt["reservation"]["candidate_id"] == f.candidate.candidate_id
        before, calls = f.conn.total_changes, tuple(f.calls)
        # Expected meaningful RED is scalar-cause validation inside the real binder,
        # after native HMAC, report bytes and nonselectability checks succeeded.
        document = json.loads(_bound(f))
        pid = f.plan.envelope()["points"][2]["point_id"]
        metric = document["statistics"]["metrics"]["return_to_max_drawdown"]
        row = next(row for row in metric["dispositions"] if row["point_id"] == pid)
        assert row == {"point_id": pid, "state": "missing", "reason": "not_applicable"}
        assert f.repository.sealed_outcome(native.dispatch.dispatch_id) == sealed
        assert f.conn.total_changes == before and tuple(f.calls) == calls
    finally:
        f.conn.close()


def test_f2_sealed_applicability_annotation_tampering_refuses(tmp_path):
    def mutate(payload, receipt):
        return {**payload, "report_metric_causes": {"schema_version": 1,
            "causes": {"return_to_max_drawdown": {
                "state": "missing", "reason": "not_applicable"}}}}, receipt

    f = _fixture(tmp_path, mutation=mutate)
    try:
        with pytest.raises(ValueError, match="scalar causes"):
            _bound(f)
    finally:
        f.conn.close()


def test_r2_model4_inclusive_window_remains_distinct(tmp_path, monkeypatch):
    f, identity = _r2_window_fixture(tmp_path, monkeypatch, "Z", model4=True)
    try:
        stored, changes = _r2_campaign_bytes(f), f.conn.total_changes
        document = json.loads(_bound(f))
        population = document["statistics"]["population"]
        assert population["model"] == "4" and population["stage"] == "DECISIVE_MODEL4"
        assert population["window"] == [identity.window_from_utc, "2021-05-31T00:00:00Z"]
        assert population["window"][1] != identity.window_to_utc
        sink = _R2GridSink(tmp_path)
        _r2_emit(f, sink)
        assert len(sink.calls) == 1
        assert json.loads(sink.calls[0].profile_evidence_json)[
            "statistics"]["population"] == population
        assert _r2_campaign_bytes(f) == stored and f.conn.total_changes == changes
    finally:
        f.conn.close()
