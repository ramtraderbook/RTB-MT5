"""Replay exact real exploratory receipts/reports; never fabricate positive metrics."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import pytest

from rtb.campaign import staged_optimization_gate as gate
from rtb.optimization.errors import AllPointsUnprofitableError, NoSelectablePointError
from rtb.optimization.staged_reconstruction import _policy
from rtb.orchestrator.staged_optimization import run_staged_optimization
from rtb.storage.evidence import StagedOptimizationRepository
from tests.test_staged_optimization_resume import _db

FIXTURE = Path(__file__).parent / "fixtures/operational_screening"


@pytest.fixture
def captured(tmp_path, monkeypatch):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn = _db()
    raw_evidence = (FIXTURE / "staged-evidence.json").read_bytes()
    provenance = json.loads((FIXTURE / "provenance.json").read_text())
    assert hashlib.sha256(raw_evidence).hexdigest() == provenance["staged_evidence_sha256"]
    data = json.loads(raw_evidence)
    for table, content in data.items():
        for row in content["rows"]:
            conn.execute(f"INSERT INTO {table} VALUES ({','.join('?' for _ in row)})", row)
    repo = StagedOptimizationRepository(conn)
    document = json.loads(repo.get_plan(1).plan_json)
    points = tuple(json.loads(raw) for raw in document["points"])
    original_receipt = None
    for dispatch in repo.list_dispatches(1):
        receipt = json.loads(repo.outcome(dispatch.dispatch_id)[2])
        if original_receipt is None:
            original_receipt = receipt
        raw = gzip.decompress((FIXTURE / f"point-{dispatch.point_ordinal}.htm.gz").read_bytes())
        assert hashlib.sha256(raw).hexdigest() == receipt["report_sha256"]
        report = tmp_path / dispatch.dispatch_id / "report.htm"
        report.parent.mkdir()
        report.write_bytes(raw)
        assert repo.sealed_outcome(dispatch.dispatch_id) == repo.outcome(dispatch.dispatch_id)[1:]
    expected = {
        key: original_receipt["reservation"][key]
        for key in (
            "candidate_id",
            "generation_attempt_id",
            "code_sha256",
            "runtime_profile_sha256",
            "symbol",
            "period",
            "window_from_utc",
            "window_to_utc",
        )
    }
    return conn, document, points, tmp_path, expected


def _replay(captured, execute=None):
    conn, document, points, root, expected = captured

    def loss():
        return gate.require_staged_screening_loss(
            conn,
            1,
            points,
            document["minimum_trades_per_point"],
            root,
            expected,
        )

    return run_staged_optimization(
        StagedOptimizationRepository(conn),
        candidate_id=1,
        points=points,
        policy=_policy(document["promotion_policy"]),
        execute=execute
        or (lambda *_: pytest.fail("a measured screening rejection must not dispatch MT5")),
        now_fn=lambda: "2026-09-05T03:23:03Z",
        decisive_context=document["decisive_context"],
        minimum_trades_per_point=document["minimum_trades_per_point"],
        screening_loss_validator=loss,
    )


def test_real_complete_signed_screening_loss_rejects_without_model4(captured):
    with pytest.raises(AllPointsUnprofitableError) as failure:
        _replay(captured)
    assert [point.total_trades for point in failure.value.point_results] == [325, 309, 305]
    assert not any(
        row.stage == "DECISIVE_MODEL4"
        for row in StagedOptimizationRepository(captured[0]).list_dispatches(1)
    )


def test_real_screening_loss_reaches_native_terminal_and_replays_without_dispatch(captured):
    from rtb.campaign.limits import CampaignUsage
    from rtb.campaign.pipeline import record_optimization_rejection
    from rtb.storage.campaigns import CampaignRepository, CandidateRepository

    conn = captured[0]
    with pytest.raises(AllPointsUnprofitableError) as failure:
        _replay(captured)
    with pytest.raises(AllPointsUnprofitableError) as replay:
        _replay(captured)
    assert replay.value.point_results == failure.value.point_results
    conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=1")
    result = record_optimization_rejection(
        conn,
        campaign=CampaignRepository(conn).get("c-1"),
        candidate=CandidateRepository(conn).get("cand-1"),
        usage=CampaignUsage(1, 1, 0, 1, 1, 1),
        point_results=failure.value.point_results,
        min_trades_per_point=10,
        now_utc="now",
    )
    assert result.state == "CANDIDATE_REJECTED"
    assert conn.execute("SELECT count(*) FROM professional_stage_attempts").fetchone() == (0,)


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_report",
        "foreign_report",
        "tampered_seal",
        "foreign_code",
        "partial_grid",
        "missing_seal",
        "tampered_signature",
        "foreign_receipt",
    ],
)
def test_screening_rejection_refuses_incomplete_or_foreign_evidence(captured, mutation):
    conn, document, points, root, expected = captured
    repo = StagedOptimizationRepository(conn)
    dispatch = repo.list_dispatches(1)[0]
    report = root / dispatch.dispatch_id / "report.htm"
    if mutation == "missing_report":
        report.unlink()
    elif mutation == "foreign_report":
        report.write_bytes(gzip.decompress((FIXTURE / "point-1.htm.gz").read_bytes()))
    elif mutation == "tampered_seal":
        conn.execute("DROP TRIGGER staged_recoveries_no_update")
        conn.execute(
            "UPDATE staged_attempt_recoveries SET payload_sha256=? WHERE dispatch_id=?",
            ("f" * 64, dispatch.dispatch_id),
        )
    elif mutation == "missing_seal":
        conn.execute("DROP TRIGGER staged_recoveries_no_delete")
        conn.execute(
            "DELETE FROM staged_attempt_recoveries WHERE dispatch_id=?", (dispatch.dispatch_id,)
        )
    elif mutation == "tampered_signature":
        raw = json.loads(
            conn.execute(
                "SELECT payload_json FROM staged_attempt_recoveries WHERE dispatch_id=?",
                (dispatch.dispatch_id,),
            ).fetchone()[0]
        )
        raw["authority_sha256"] = "f" * 64
        text = json.dumps(raw, sort_keys=True, separators=(",", ":"))
        conn.execute("DROP TRIGGER staged_recoveries_no_update")
        conn.execute(
            "UPDATE staged_attempt_recoveries SET payload_json=?,payload_sha256=? "
            "WHERE dispatch_id=?",
            (text, hashlib.sha256(text.encode()).hexdigest(), dispatch.dispatch_id),
        )
    elif mutation == "foreign_receipt":
        raw = json.loads(repo.outcome(dispatch.dispatch_id)[2])
        raw["reservation"]["candidate_id"] = "foreign"
        text = json.dumps(raw, sort_keys=True, separators=(",", ":"))
        conn.execute("DROP TRIGGER staged_outcomes_no_update")
        conn.execute(
            "UPDATE staged_attempt_outcomes SET receipt_json=?,receipt_sha256=? "
            "WHERE dispatch_id=?",
            (text, hashlib.sha256(text.encode()).hexdigest(), dispatch.dispatch_id),
        )
    elif mutation == "foreign_code":
        expected = {**expected, "code_sha256": "f" * 64}
    else:
        points = points[:2]
    with pytest.raises((ValueError, OSError)):
        gate.require_staged_screening_loss(conn, 1, points, 10, root, expected)
    assert not conn.execute("SELECT 1 FROM professional_stage_attempts").fetchall()


def _controlled_signed_report_mutation(captured, field, replacement, *, dispatch=None):
    """Negative probe: mutate captured bytes and re-seal with disposable test authority.

    `dispatch` defaults to the first screening point; a caller that needs the
    WHOLE grid mutated (the underfloor regression below) passes each point in
    turn. The trigger drops are `IF EXISTS` because a second call would
    otherwise fail on the already-dropped guard.
    """
    import re

    from rtb.storage.evidence import load_professional_evidence_authority
    from rtb.tester.report import parse_report

    conn, _, _, root, _ = captured
    repo = StagedOptimizationRepository(conn)
    dispatch = dispatch or repo.list_dispatches(1)[0]
    report = root / dispatch.dispatch_id / "report.htm"
    text = report.read_bytes().decode("utf-16")
    text, count = re.subn(
        r"(" + re.escape(field) + r":</td>\s*<td[^>]*><b>)[^<]+",
        lambda match: match[1] + replacement,
        text,
        count=1,
    )
    assert count == 1
    report.write_bytes(text.encode("utf-16"))
    metrics = parse_report(report).metrics
    status, outcome_json, receipt_json = repo.outcome(dispatch.dispatch_id)
    payload, receipt = json.loads(outcome_json), json.loads(receipt_json)
    payload.update(
        net_profit=metrics.total_net_profit,
        max_drawdown=metrics.max_drawdown,
        total_trades=metrics.total_trades,
    )
    if metrics.total_net_profit > 0:
        payload.update(selectable=True, objective=metrics.total_net_profit / metrics.max_drawdown)
    receipt["report_sha256"] = hashlib.sha256(report.read_bytes()).hexdigest()

    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

    outcome_json, receipt_json = canonical(payload), canonical(receipt)
    raw = conn.execute(
        "SELECT payload_json FROM staged_attempt_recoveries WHERE dispatch_id=?",
        (dispatch.dispatch_id,),
    ).fetchone()[0]
    sealed = json.loads(raw)
    sealed.pop("authority_sha256")
    sealed.update(
        outcome_json=outcome_json,
        receipt_json=receipt_json,
        outcome_sha256=hashlib.sha256(outcome_json.encode()).hexdigest(),
        receipt_sha256=hashlib.sha256(receipt_json.encode()).hexdigest(),
    )
    sealed["authority_sha256"] = load_professional_evidence_authority().sign(
        canonical(sealed).encode()
    )
    raw = canonical(sealed)
    conn.execute("DROP TRIGGER IF EXISTS staged_recoveries_no_update")
    conn.execute("DROP TRIGGER IF EXISTS staged_outcomes_no_update")
    conn.execute(
        "UPDATE staged_attempt_recoveries SET payload_json=?,payload_sha256=? WHERE dispatch_id=?",
        (raw, hashlib.sha256(raw.encode()).hexdigest(), dispatch.dispatch_id),
    )
    conn.execute(
        "UPDATE staged_attempt_outcomes SET outcome_json=?,outcome_sha256=?,"
        "receipt_json=?,receipt_sha256=? WHERE dispatch_id=?",
        (
            outcome_json,
            hashlib.sha256(outcome_json.encode()).hexdigest(),
            receipt_json,
            hashlib.sha256(receipt_json.encode()).hexdigest(),
            dispatch.dispatch_id,
        ),
    )


def _mutate_every_screening_point(captured, field, value):
    """Apply one signed metric mutation to EVERY captured screening point.

    The incident shape is a WHOLE grid that was measured and lost money but
    whose every point traded fewer times than the declared floor. Mutating one
    point would leave the other two adequately measured, so the verdict would
    then be decided by the wrong clause.
    """
    for dispatch in StagedOptimizationRepository(captured[0]).list_dispatches(1):
        _controlled_signed_report_mutation(captured, field, value, dispatch=dispatch)


def test_authenticated_underfloor_finite_loss_is_typed_insufficient_evidence(captured):
    """The production incident, reproduced at the gate's own vocabulary.

    An authenticated exploratory grid was executed; every point lost money and
    every point traded 6 times against a declared floor of 30. The guard
    CORRECTLY refused an economic rejection, but raised a plain `ValueError`, so
    the caller could not classify it and the whole drive surfaced as a
    technical failure instead of typed insufficient evidence.

    Shape fidelity, and where this fixture deliberately differs: its sealed plan
    declares `minimum_trades_per_point = 10`, not 30. That floor lives inside
    the plan document whose digest AND per-dispatch reservation binding the
    gate re-checks, so rewriting it here would fail a DIFFERENT assertion
    (`screening loss grid differs from its plan` / `... reservation binding
    differs`) and prove nothing about the branch under test. `6 < 10` drives the
    identical predicate clause (`total_trades >= min_trades_per_point`) that
    `6 < 30` drove in production, and no production criterion changes: the
    floor still comes from the sealed evidence.

    The reports are synthetic TEMP copies re-sealed with a disposable test
    authority (`RTB_PROFESSIONAL_EVIDENCE_KEY`). They are never native evidence
    and no operational artifact is read or written.
    """
    conn = captured[0]
    _mutate_every_screening_point(captured, "Total Trades", "6")

    with pytest.raises(NoSelectablePointError) as failure:
        _replay(captured)

    # The distinction the typed split exists for: absence of evidence, never the
    # economic-rejection verdict (which is its SUBCLASS).
    assert not isinstance(failure.value, AllPointsUnprofitableError)
    # ... and nothing downstream was reached on the way to that stop.
    assert conn.execute("SELECT count(*) FROM staged_promotions").fetchone() == (0,)
    assert conn.execute("SELECT count(*) FROM professional_stage_attempts").fetchone() == (0,)
    assert not [
        row for row in StagedOptimizationRepository(conn).list_dispatches(1)
        if row.stage == "DECISIVE_MODEL4"
    ]


@pytest.mark.parametrize(
    "field,value",
    [
        ("Total Trades", "0"),
        ("Balance Drawdown Maximal", "0.00 (0.00%)"),
    ],
)
def test_degraded_metrics_land_on_typed_inconclusive(captured, field, value):
    """A zero-trade or zero-drawdown point is UNMEASURED evidence, not a loss.

    Both mutations land on the SAME logical branch as the underfloor grid above:
    `whole_grid_unprofitable()` refuses to claim a verdict (zero trades cannot
    clear a floor of 10; a non-positive drawdown is internally inconsistent), so
    this is the base `NoSelectablePointError`, never its
    `AllPointsUnprofitableError` subclass.

    The non-finite metrics stay out of this tuple on purpose: they are degraded
    REPORTS, and the sibling test below keeps them failing at parse/integrity
    time rather than relabelling them as typed insufficient evidence.
    """
    with pytest.raises(NoSelectablePointError) as failure:
        _controlled_signed_report_mutation(captured, field, value)
        _replay(captured)
    assert not isinstance(failure.value, AllPointsUnprofitableError)
    assert not captured[0].execute("SELECT 1 FROM professional_stage_attempts").fetchall()


@pytest.mark.parametrize("value", ["nan", "inf"])
def test_nonfinite_captured_metrics_keep_their_parse_refusal(captured, value):
    """The other half of the old exception tuple, kept EXACTLY as strict.

    A non-finite metric is a degraded report, not an under-measured grid, so it
    must keep failing at parse/integrity time instead of being loosened into a
    typed inconclusive stop.
    """
    from rtb.tester.report import ReportParseError

    with pytest.raises((ValueError, ReportParseError)):
        _controlled_signed_report_mutation(captured, "Total Net Profit", value)
        _replay(captured)
    assert not captured[0].execute("SELECT 1 FROM professional_stage_attempts").fetchall()


def test_selectable_survivor_uses_ordinary_promotion_not_rejection(captured):
    _controlled_signed_report_mutation(captured, "Total Net Profit", "100.00")
    calls = []

    def boundary(stage, point, dispatch):
        calls.append((stage, point))
        raise RuntimeError("Ordinary Model4 boundary reached; no live execution")

    with pytest.raises(RuntimeError, match="Ordinary Model4"):
        _replay(captured, execute=boundary)
    assert len(calls) == 1 and calls[0][0] == "DECISIVE_MODEL4"
    assert captured[0].execute("SELECT count(*) FROM staged_promotions").fetchone() == (1,)
