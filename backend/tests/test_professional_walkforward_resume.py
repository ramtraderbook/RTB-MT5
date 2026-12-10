from __future__ import annotations

import hashlib
import json
import sqlite3
from types import SimpleNamespace

import pytest

from rtb.orchestrator.bootstrap import load_pipeline_configs
from rtb.storage.schema import apply_migrations
from rtb.walkforward.errors import FoldExecutionError, FoldWindowError
from rtb.walkforward.professional import (
    ForwardMetrics,
    ForwardValidationOutcome,
    FrozenSelection,
    ProfessionalWalkForwardConfig,
    TrainingTrialOutcome,
    TrueWalkForwardCheckpointRepository,
    WalkForwardMode,
    build_forward_windows,
    run_resumable_true_walk_forward,
    run_true_walk_forward,
    true_walk_forward_criterion,
    true_walk_forward_measurements,
    true_walk_forward_verdict,
)


def _connection() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    return conn


def _config(mode: WalkForwardMode = WalkForwardMode.ANCHORED):
    return ProfessionalWalkForwardConfig(mode, 2, 20, 5, 5)


def _run(conn, *, config=None, train=None, select=None, validate=None):
    config = config or _config()
    windows = build_forward_windows("2025-01-01", "2025-03-01", config)

    def trial_plan(window):
        return ({"period": 10}, {"period": 20})

    train = train or (
        lambda window, parameters: TrainingTrialOutcome(
            ForwardMetrics(float(parameters["period"]), 3),
            ("a" if parameters["period"] == 10 else "b") * 64,
        )
    )
    select = select or (
        lambda window, trials: FrozenSelection(
            trials[-1].parameters,
            window.train_from,
            window.train_to,
            ("c" if window.index == 0 else "d") * 64,
        )
    )
    validate = validate or (
        lambda window, parameters: ForwardValidationOutcome(
            ForwardMetrics(float(parameters["period"]), 10),
            ("e" if window.index == 0 else "f") * 64,
        )
    )
    return run_resumable_true_walk_forward(
        conn,
        campaign_id=1,
        candidate_id=11,
        config=config,
        windows=windows,
        trial_plan_fn=trial_plan,
        train_trial_fn=train,
        select_fn=select,
        evaluate_fn=validate,
        now_fn=lambda: "2026-08-18T00:00:00Z",
    )


def test_opt_in_shortlist_crash_resume_reuses_committed_validation() -> None:
    conn = _connection()
    config = ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED, 2, 20, 5, 5, funnel_stage=True,
    )
    windows = build_forward_windows("2025-01-01", "2025-03-01", config)
    shortlist = ({"period": 10}, {"period": 20})
    binding = {"promotion_sha256": "a" * 64, "shortlist": list(shortlist),
               "staged_plan_sha256": "b" * 64}
    training, validations = [], []
    crash = [True]
    def train(window, parameters):
        training.append((window.index, parameters["period"]))
        return TrainingTrialOutcome(ForwardMetrics(float(parameters["period"]), 10), "c" * 64)
    def select(window, trials):
        if window.index == 1 and crash[0]:
            crash[0] = False
            raise RuntimeError("crash after first validation")
        return FrozenSelection(trials[-1].parameters, window.train_from, window.train_to, "d" * 64)
    def validate(window, _parameters):
        validations.append(window.index)
        return ForwardValidationOutcome(ForwardMetrics(10.0, 10), "e" * 64)
    def run():
        return run_resumable_true_walk_forward(
            conn, campaign_id=1, candidate_id=11, config=config, windows=windows,
            trial_plan_fn=lambda _: shortlist, train_trial_fn=train, select_fn=select,
            evaluate_fn=validate, now_fn=lambda: "2026-08-18T00:00:00Z", plan_binding=binding,
        )
    with pytest.raises(RuntimeError, match="crash after first validation"):
        run()
    assert training == [(0, 10), (0, 20), (1, 10), (1, 20)]
    assert validations == [0]
    run()
    assert training == [(0, 10), (0, 20), (1, 10), (1, 20)]
    assert validations == [0, 1]
    assert conn.execute("SELECT verdict FROM true_walk_forward_results").fetchone() == ("PASS",)


def test_plan_trials_freeze_validation_and_stitch_are_persisted() -> None:
    conn = _connection()
    result = _run(conn)
    checkpoints = TrueWalkForwardCheckpointRepository(conn).list_for_candidate(11)
    assert [row.kind for row in checkpoints] == [
        "PLAN",
        "CLAIM",
        "TRIAL",
        "CLAIM",
        "TRIAL",
        "SELECTION",
        "CLAIM",
        "VALIDATION",
        "CLAIM",
        "TRIAL",
        "CLAIM",
        "TRIAL",
        "SELECTION",
        "CLAIM",
        "VALIDATION",
    ]
    assert result.total_forward_net_profit == 40.0
    assert result.total_forward_trades == 20
    assert conn.execute(
        "SELECT verdict FROM true_walk_forward_results WHERE candidate_id=11"
    ).fetchone() == ("PASS",)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("min_trades_per_forward_window", 0),
        ("min_trades_per_forward_window", True),
        ("min_trades_per_forward_window", 10.0),
        ("min_profitable_fold_fraction", 0.0),
        ("min_profitable_fold_fraction", 1.5),
        ("min_profitable_fold_fraction", True),
        ("max_fold_profit_share", 0.0),
        ("max_fold_profit_share", 1.5),
        ("max_fold_profit_share", float("nan")),
    ],
)
def test_professional_promotion_thresholds_fail_closed(field: str, value: object) -> None:
    values = {
        "mode": WalkForwardMode.ANCHORED,
        "n_windows": 2,
        "train_days": 20,
        "validation_days": 5,
        "step_days": 5,
        field: value,
    }
    with pytest.raises(FoldWindowError):
        ProfessionalWalkForwardConfig(**values)


def test_true_walk_forward_criterion_and_evidence_floor_are_distinct() -> None:
    conn = _connection()
    config = _config()
    passing = _run(conn, config=config)
    assert true_walk_forward_criterion(passing, config) is True
    assert true_walk_forward_verdict(passing, config) == "PASS"

    conn = _connection()
    dominated = _run(
        conn,
        config=config,
        validate=lambda window, _parameters: ForwardValidationOutcome(
            ForwardMetrics(100.0 if window.index == 0 else 1.0, 10), "e" * 64
        ),
    )
    assert true_walk_forward_criterion(dominated, config) is False
    assert true_walk_forward_verdict(dominated, config) == "FAIL"
    assert conn.execute(
        "SELECT verdict FROM true_walk_forward_results WHERE candidate_id=11"
    ).fetchone() == ("FAIL",)

    conn = _connection()
    thin = _run(
        conn,
        config=config,
        validate=lambda _window, _parameters: ForwardValidationOutcome(
            ForwardMetrics(10.0, 9), "e" * 64
        ),
    )
    assert true_walk_forward_criterion(thin, config) is True
    assert true_walk_forward_verdict(thin, config) == "INCONCLUSIVE"
    assert conn.execute(
        "SELECT verdict FROM true_walk_forward_results WHERE candidate_id=11"
    ).fetchone() == ("INCONCLUSIVE",)

    conn = _connection()
    overflow = (1.5e308, 3e307, 1e307)
    with pytest.raises(FoldExecutionError, match="aggregate is not finite"):
        _run(
            conn,
            config=ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 3, 20, 5, 5),
            validate=lambda window, _parameters: ForwardValidationOutcome(
                ForwardMetrics(overflow[window.index], 10), "e" * 64
            ),
        )
    assert conn.execute(
        "SELECT verdict,result_json FROM true_walk_forward_results WHERE candidate_id=11"
    ).fetchall() == []


def test_exactly_cancelling_forward_profit_is_a_fail_not_a_scaled_epsilon() -> None:
    config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 5, 20, 5, 5)
    nets = (1.0, 1.0, 1.0, -0.5, -2.5)
    result = run_true_walk_forward(
        build_forward_windows("2025-01-01", "2026-06-01", config),
        select_fn=lambda window: FrozenSelection(
            {}, window.train_from, window.train_to, "a" * 64
        ),
        evaluate_fn=lambda window, _parameters: ForwardMetrics(nets[window.index], 10),
    )

    measured = true_walk_forward_measurements(result)

    assert measured.total_forward_net_profit == 0.0
    assert measured.profitable_forward_fraction == pytest.approx(0.6)
    assert measured.max_forward_profit_share == pytest.approx(1 / 3)
    assert true_walk_forward_verdict(result, config) == "FAIL"


@pytest.mark.parametrize(
    ("nets", "expected_total"),
    [
        ((0.0, 0.0, 0.0), 0.0),
        ((2.0, -5.0, 1.0), -2.0),
    ],
    ids=("all-zero", "negative-dominant"),
)
def test_finite_forward_totals_are_stable_for_zero_and_negative_inputs(
    nets: tuple[float, ...], expected_total: float
) -> None:
    config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, len(nets), 20, 5, 5)

    def run_once():
        return run_true_walk_forward(
            build_forward_windows("2025-01-01", "2026-06-01", config),
            select_fn=lambda window: FrozenSelection(
                {}, window.train_from, window.train_to, "a" * 64
            ),
            evaluate_fn=lambda window, _parameters: ForwardMetrics(nets[window.index], 10),
        )

    first = run_once()
    second = run_once()
    assert first.total_forward_net_profit == expected_total
    assert first.canonical_json() == second.canonical_json()
    assert true_walk_forward_verdict(first, config) == "FAIL"


def test_legacy_five_key_plan_and_result_replay_with_current_defaults(
) -> None:
    conn = _connection()
    config = _config()
    expected = _run(conn, config=config)
    legacy = {
        "mode": "ANCHORED",
        "n_windows": 2,
        "train_days": 20,
        "validation_days": 5,
        "step_days": 5,
    }
    plan = json.loads(
        conn.execute(
            "SELECT payload_json FROM true_walk_forward_checkpoints "
            "WHERE candidate_id=11 AND kind='PLAN' AND fold_index=-1 AND ordinal=0"
        ).fetchone()[0]
    )
    plan["config"] = legacy
    plan_json = json.dumps(plan, sort_keys=True, separators=(",", ":"))
    plan_digest = json.dumps(
        {
            "candidate_id": 11,
            "fold_index": -1,
            "kind": "PLAN",
            "ordinal": 0,
            "payload": json.loads(plan_json),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    conn.execute("DROP TRIGGER true_walk_forward_checkpoints_no_update")
    conn.execute(
        "UPDATE true_walk_forward_checkpoints SET payload_json=?,payload_sha256=? "
        "WHERE candidate_id=11 AND kind='PLAN' AND fold_index=-1 AND ordinal=0",
        (plan_json, hashlib.sha256(plan_digest.encode()).hexdigest()),
    )
    conn.execute("DROP TRIGGER true_walk_forward_results_no_update")
    conn.execute(
        "UPDATE true_walk_forward_results SET config_json=? WHERE candidate_id=11",
        (json.dumps(legacy, sort_keys=True, separators=(",", ":")),),
    )

    assert ProfessionalWalkForwardConfig.from_persisted_json(legacy) == config
    assert config.matches_persisted_json(legacy)
    assert not config.matches_persisted_json(
        {**json.loads(config.canonical_json()), "max_fold_profit_share": 0.7}
    )
    assert _run(conn, config=config) == expected


def test_checkpoint_schema_is_append_only_and_migration_41_is_current() -> None:
    from rtb.storage import schema

    conn = _connection()
    repo = TrueWalkForwardCheckpointRepository(conn)
    repo.append(
        candidate_id=11,
        kind="PLAN",
        fold_index=-1,
        ordinal=0,
        payload={"config": {"mode": "ANCHORED"}},
        recorded_at_utc="2026-08-18T00:00:00Z",
    )
    assert schema.current_version(conn) == schema.latest_version()
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE true_walk_forward_checkpoints SET payload_json='{}'")
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("DELETE FROM true_walk_forward_checkpoints")


def test_plan_config_is_pinned_across_candidates_in_one_campaign() -> None:
    from rtb.storage.campaigns import CampaignRepository, CandidateRepository

    conn = _connection()
    campaign = CampaignRepository(conn).create(
        campaign_id="campaign",
        spec_json="{}",
        limits={
            "max_candidates": 3,
            "max_generations": 3,
            "max_optimization_passes": 3,
            "max_campaign_runtime_seconds": 3600,
            "max_parameter_count": 3,
            "max_strategy_complexity_score": 3.0,
        },
        train_start_utc="2025-01-01T00:00:00Z",
        train_end_utc="2025-02-01T00:00:00Z",
        validation_start_utc="2025-02-02T00:00:00Z",
        validation_end_utc="2025-02-10T00:00:00Z",
        oos_start_utc="2025-03-01T00:00:00Z",
        oos_end_utc="2025-04-01T00:00:00Z",
        created_at_utc="2025-01-01T00:00:00Z",
    )
    candidates = CandidateRepository(conn)
    rows = [
        candidates.create(
            campaign_id=campaign.id,
            candidate_id=f"candidate-{index}",
            state="IDEA",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2025-01-01T00:00:00Z",
        )
        for index in (1, 2)
    ]
    repo = TrueWalkForwardCheckpointRepository(conn)
    repo.append(
        candidate_id=rows[0].id,
        kind="PLAN",
        fold_index=-1,
        ordinal=0,
        payload={"config": {"mode": "ANCHORED"}},
        recorded_at_utc="2026-08-18T00:00:00Z",
    )
    with pytest.raises(FoldWindowError, match="write-once"):
        repo.append(
            candidate_id=rows[1].id,
            kind="PLAN",
            fold_index=-1,
            ordinal=0,
            payload={"config": {"mode": "ROLLING"}},
            recorded_at_utc="2026-08-18T00:00:01Z",
        )


def test_crash_after_freeze_refuses_until_explicit_recovery_without_retraining() -> None:
    conn = _connection()
    config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 1, 20, 5, 5)
    training_calls = 0
    validation_calls = 0

    def train(window, parameters):
        nonlocal training_calls
        training_calls += 1
        return TrainingTrialOutcome(ForwardMetrics(1.0, 2), "a" * 64)

    def crash(window, parameters):
        nonlocal validation_calls
        validation_calls += 1
        raise FoldExecutionError("crash after freeze")

    with pytest.raises(FoldExecutionError, match="crash after freeze"):
        _run(conn, config=config, train=train, validate=crash)
    assert training_calls == 2
    assert validation_calls == 1

    with pytest.raises(FoldExecutionError, match="explicit recovery"):
        _run(conn, config=config, train=lambda *_: pytest.fail("completed trials replayed"))
    windows = build_forward_windows("2025-01-01", "2025-03-01", config)
    result = run_resumable_true_walk_forward(
        conn,
        campaign_id=1,
        candidate_id=11,
        config=config,
        windows=windows,
        trial_plan_fn=lambda _window: ({"period": 10}, {"period": 20}),
        train_trial_fn=lambda *_: pytest.fail("completed trials replayed"),
        select_fn=lambda *_: pytest.fail("selection replayed"),
        evaluate_fn=lambda _window, parameters: ForwardValidationOutcome(
            ForwardMetrics(float(parameters["period"]), 4), "e" * 64
        ),
        now_fn=lambda: "2026-08-18T00:00:02Z",
        recovery_fn=lambda _claim: "9" * 64,
    )
    assert result.total_forward_trades == 4


def test_partial_resume_authenticates_every_persisted_trial_before_validation() -> None:
    conn = _connection()
    config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 1, 20, 5, 5)
    with pytest.raises(FoldExecutionError, match="crash"):
        _run(
            conn,
            config=config,
            train=lambda window, parameters: TrainingTrialOutcome(
                ForwardMetrics(1.0, 2),
                ("a" if parameters["period"] == 10 else "b") * 64,
                f"foreign-{parameters['period']}",
            ),
            validate=lambda *_: (_ for _ in ()).throw(FoldExecutionError("crash")),
        )

    class RejectForeignAttempt:
        calls = 0

        def require_passing_attempt(self, **_kwargs):
            self.calls += 1
            raise ValueError("foreign attempt")

    authority = RejectForeignAttempt()
    windows = build_forward_windows("2025-01-01", "2025-03-01", config)
    with pytest.raises(FoldExecutionError, match="authenticated PASS"):
        run_resumable_true_walk_forward(
            conn,
            campaign_id=1,
            candidate_id=11,
            config=config,
            windows=windows,
            trial_plan_fn=lambda _window: ({"period": 10}, {"period": 20}),
            train_trial_fn=lambda *_: pytest.fail("persisted trials redispatched"),
            select_fn=lambda *_: pytest.fail("selection replayed"),
            evaluate_fn=lambda *_: pytest.fail("validation dispatched"),
            now_fn=lambda: "2026-08-18T00:00:02Z",
            attempt_repository=authority,  # type: ignore[arg-type]
        )
    assert authority.calls == 1
    assert conn.execute(
        "SELECT count(*) FROM true_walk_forward_results WHERE candidate_id=11"
    ).fetchone() == (0,)


def test_partial_resume_refuses_self_consistent_trial_metric_substitution() -> None:
    conn = _connection()
    config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 1, 20, 5, 5)
    with pytest.raises(FoldExecutionError, match="crash"):
        _run(
            conn,
            config=config,
            train=lambda _window, parameters: TrainingTrialOutcome(
                ForwardMetrics(float(parameters["period"]), 3),
                ("a" if parameters["period"] == 10 else "b") * 64,
                f"attempt-{parameters['period']}",
            ),
            validate=lambda *_: (_ for _ in ()).throw(FoldExecutionError("crash")),
        )
    row = conn.execute(
        "SELECT candidate_id,kind,fold_index,ordinal,payload_json FROM "
        "true_walk_forward_checkpoints WHERE kind='TRIAL' ORDER BY ordinal LIMIT 1"
    ).fetchone()
    payload = json.loads(row[4])
    payload["metrics"] = {"net_profit": 999.0, "total_trades": 999}
    substituted = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    conn.execute("DROP TRIGGER true_walk_forward_checkpoints_no_update")
    conn.execute(
        "UPDATE true_walk_forward_checkpoints SET payload_json=?,payload_sha256=? "
        "WHERE candidate_id=? AND kind=? AND fold_index=? AND ordinal=?",
        (substituted, hashlib.sha256(substituted.encode()).hexdigest(), *row[:4]),
    )

    class ExactAttempts:
        def require_passing_attempt(self, *, attempt_id, **_kwargs):
            period = int(attempt_id.rsplit("-", 1)[1])
            return SimpleNamespace(
                receipt_sha256=("a" if period == 10 else "b") * 64,
                outcome_json=json.dumps(
                    {"net_profit": float(period), "total_trades": 3},
                    sort_keys=True, separators=(",", ":"),
                ),
            )

    windows = build_forward_windows("2025-01-01", "2025-03-01", config)
    with pytest.raises(FoldExecutionError, match="metrics differ"):
        run_resumable_true_walk_forward(
            conn,
            campaign_id=1,
            candidate_id=11,
            config=config,
            windows=windows,
            trial_plan_fn=lambda _window: ({"period": 10}, {"period": 20}),
            train_trial_fn=lambda *_: pytest.fail("trial redispatched"),
            select_fn=lambda *_: pytest.fail("selection replayed"),
            evaluate_fn=lambda *_: pytest.fail("validation dispatched"),
            now_fn=lambda: "2026-08-18T00:00:02Z",
            attempt_repository=ExactAttempts(),  # type: ignore[arg-type]
        )


def test_frozen_selection_cannot_mutate_on_resume() -> None:
    conn = _connection()
    with pytest.raises(FoldExecutionError):
        _run(conn, validate=lambda *_: (_ for _ in ()).throw(FoldExecutionError("crash")))
    repo = TrueWalkForwardCheckpointRepository(conn)
    with pytest.raises(FoldWindowError, match="write-once"):
        repo.append(
            candidate_id=11,
            kind="SELECTION",
            fold_index=0,
            ordinal=0,
            payload={"parameters": {"period": 99}},
            recorded_at_utc="2026-08-18T00:00:01Z",
        )


def test_incomplete_or_future_informed_training_fails_closed() -> None:
    conn = _connection()
    with pytest.raises(FoldExecutionError, match="receipt"):
        _run(conn, train=lambda *_: TrainingTrialOutcome(ForwardMetrics(1.0, 1), "bad"))
    assert conn.execute("SELECT count(*) FROM true_walk_forward_results").fetchone() == (0,)

    conn = _connection()
    with pytest.raises(FoldWindowError, match="future-informed"):
        _run(
            conn,
            select=lambda window, trials: FrozenSelection(
                trials[0].parameters, window.train_from, "2025-12-31", "c" * 64
            ),
        )


def test_exact_completed_replay_runs_zero_trials_or_validation() -> None:
    conn = _connection()
    expected = _run(conn)
    actual = _run(
        conn,
        train=lambda *_: pytest.fail("trial replayed"),
        select=lambda *_: pytest.fail("selection replayed"),
        validate=lambda *_: pytest.fail("forward validation replayed"),
    )
    assert actual == expected


def test_staged_shortlist_binding_refuses_expansion_before_dispatch() -> None:
    conn = _connection()
    windows = build_forward_windows("2025-01-01", "2025-03-01", _config())
    binding = {
        "promotion_sha256": "a" * 64,
        "shortlist": [{"period": 10}],
        "staged_plan_sha256": "b" * 64,
    }
    with pytest.raises(FoldWindowError, match="frozen staged shortlist"):
        run_resumable_true_walk_forward(
            conn, campaign_id=1, candidate_id=11, config=_config(), windows=windows,
            trial_plan_fn=lambda _window: ({"period": 10}, {"period": 20}),
            train_trial_fn=lambda *_: pytest.fail("expanded point dispatched"),
            select_fn=lambda *_: pytest.fail("selection reached"),
            evaluate_fn=lambda *_: pytest.fail("validation reached"),
            now_fn=lambda: "2026-08-19T00:00:00Z", plan_binding=binding,
        )


def test_completed_replay_revalidates_staged_binding_without_callbacks() -> None:
    conn = _connection()
    binding = {
        "promotion_sha256": "a" * 64,
        "shortlist": [{"period": 10}, {"period": 20}],
        "staged_plan_sha256": "b" * 64,
    }
    config = _config()
    windows = build_forward_windows("2025-01-01", "2025-03-01", config)
    kwargs = dict(
        campaign_id=1, candidate_id=11, config=config, windows=windows,
        trial_plan_fn=lambda _window: ({"period": 10}, {"period": 20}),
        train_trial_fn=lambda _w, p: TrainingTrialOutcome(
            ForwardMetrics(float(p["period"]), 3), "a" * 64
        ),
        select_fn=lambda w, trials: FrozenSelection(
            trials[-1].parameters, w.train_from, w.train_to, "c" * 64
        ),
        evaluate_fn=lambda _w, p: ForwardValidationOutcome(
            ForwardMetrics(float(p["period"]), 4), "e" * 64
        ), now_fn=lambda: "2026-08-19T00:00:00Z",
    )
    run_resumable_true_walk_forward(conn, **kwargs, plan_binding=binding)
    changed = dict(binding, promotion_sha256="f" * 64)
    with pytest.raises(FoldWindowError, match="staged shortlist binding"):
        run_resumable_true_walk_forward(
            conn, **dict(kwargs, trial_plan_fn=lambda *_: pytest.fail("planner replayed"),
                         train_trial_fn=lambda *_: pytest.fail("trial replayed"),
                         evaluate_fn=lambda *_: pytest.fail("validation replayed")),
            plan_binding=changed,
        )


@pytest.mark.parametrize("substitution", ["metrics", "window", "selection"])
def test_completed_replay_refuses_self_consistent_substituted_summary_without_callbacks(
    substitution: str,
) -> None:
    conn = _connection()
    _run(conn)
    stored_json = conn.execute(
        "SELECT result_json FROM true_walk_forward_results WHERE candidate_id=11"
    ).fetchone()[0]
    substituted = json.loads(stored_json)
    if substitution == "metrics":
        substituted["folds"][0]["forward_metrics"] = {
            "net_profit": 999999.0,
            "total_trades": 999999,
        }
        substituted["total_forward_net_profit"] = 1000019.0
        substituted["total_forward_trades"] = 1000003
    elif substitution == "window":
        substituted["folds"][0]["window"]["validation_to"] = "2025-01-26"
    else:
        substituted["folds"][0]["selection"]["parameters"] = {"period": 10}
    substituted_json = json.dumps(substituted, sort_keys=True, separators=(",", ":"))
    conn.execute("DROP TRIGGER true_walk_forward_results_no_update")
    conn.execute(
        "UPDATE true_walk_forward_results SET result_json=?,result_sha256=? "
        "WHERE candidate_id=11",
        (substituted_json, hashlib.sha256(substituted_json.encode()).hexdigest()),
    )

    with pytest.raises(FoldExecutionError, match="checkpoint-derived summary"):
        _run(
            conn,
            train=lambda *_: pytest.fail("trial replayed"),
            select=lambda *_: pytest.fail("selection replayed"),
            validate=lambda *_: pytest.fail("forward validation replayed"),
        )


def test_rolling_plan_persists_and_completed_replay_skips_planner() -> None:
    conn = _connection()
    expected = _run(conn, config=_config(WalkForwardMode.ROLLING))
    config = _config(WalkForwardMode.ROLLING)
    actual = run_resumable_true_walk_forward(
        conn,
        campaign_id=1,
        candidate_id=11,
        config=config,
        windows=build_forward_windows("2025-01-01", "2025-03-01", config),
        trial_plan_fn=lambda *_: pytest.fail("planner replayed"),
        train_trial_fn=lambda *_: pytest.fail("trial replayed"),
        select_fn=lambda *_: pytest.fail("selection replayed"),
        evaluate_fn=lambda *_: pytest.fail("validation replayed"),
        now_fn=lambda: "2026-08-18T00:00:03Z",
    )
    assert actual == expected


def test_pipeline_config_loads_explicit_rolling_or_anchored_plan() -> None:
    base = {
        "walk_forward": {},
        "sensitivity": {"perturbations": [{"name": "period", "step": 1.0}]},
        "monte_carlo": {},
        "optimization": {"axes": [{"name": "period", "step": 1.0}], "promotion_shortlist_k": 2},
        "smoke": {"window_days": 5},
        "true_walk_forward": {
            "mode": "ROLLING",
            "n_windows": 2,
            "train_days": 20,
            "validation_days": 5,
            "step_days": 5,
        },
    }
    loaded = load_pipeline_configs(base)
    assert loaded.true_walk_forward == ProfessionalWalkForwardConfig(
        WalkForwardMode.ROLLING, 2, 20, 5, 5
    )
