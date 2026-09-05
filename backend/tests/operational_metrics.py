"""Fail-closed consumption of native durable metric rejection evidence.

No technical/operator rejection is a completed operational metrics rehearsal.
Branches without a reusable authenticated reconstruction are explicitly refused.
"""
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    TransitionLogRepository,
)


def require_metric_rejection(conn, candidate_key, campaign_key, configs):
    from rtb.orchestrator import driver

    campaign = CampaignRepository(conn).get(campaign_key)
    candidate = CandidateRepository(conn).get(candidate_key)
    assert candidate.campaign_id == campaign.id and candidate.state == "CANDIDATE_REJECTED"
    transitions = TransitionLogRepository(conn).list_for_candidate(candidate.id)
    assert transitions, "Missing terminal transition"
    last = transitions[-1]
    assert (last.campaign_id, last.candidate_id, last.to_state) == (
        campaign.id, candidate.id, "CANDIDATE_REJECTED",
    )
    if last.reason.startswith("optimization:rejected:all_points_unprofitable:"):
        import json

        from rtb.campaign.staged_optimization_gate import require_staged_unprofitable_grid
        from rtb.optimization.grid import generate_optimization_grid
        grid = generate_optimization_grid(json.loads(candidate.params_json), configs.optimization)
        measured = require_staged_unprofitable_grid(
            conn, candidate.id, tuple(dict(point.params) for point in grid),
            configs.optimization.min_trades_per_point,
        )
        assert last.from_state == "BACKTESTED"
        assert last.reason == (
            f"optimization:rejected:all_points_unprofitable:points={len(measured)}:"
            f"min_trades={configs.optimization.min_trades_per_point}"
        )
    elif last.reason.startswith("true_walk_forward:rejected:"):
        from rtb.walkforward.professional import require_authenticated_true_walk_forward_failure
        assert configs.true_walk_forward is not None
        require_authenticated_true_walk_forward_failure(
            conn, campaign_id=campaign.id, candidate_id=candidate.id,
            config=configs.true_walk_forward,
        )
    elif last.reason.startswith("sensitivity:rejected:"):
        from rtb.campaign.sensitivity_gate import require_persisted_sensitivity_failure
        result, start, end, _, passed = driver._load_persisted_sensitivity_result(
            conn, campaign=campaign, candidate=candidate, configs=configs,
        )
        assert passed is False
        require_persisted_sensitivity_failure(
            conn, campaign=campaign, candidate=candidate, result=result,
            config=configs.sensitivity, evaluation_from_utc=start, evaluation_to_utc=end,
        )
    elif last.reason.startswith("montecarlo:rejected"):
        from rtb.campaign.montecarlo_gate import (
            _validate_monte_carlo_aggregates,
            _validate_monte_carlo_evidence,
            default_monte_carlo_criterion,
        )
        result, visual, drawdown, series, config, passed = (
            driver._load_persisted_monte_carlo_result(
            conn, campaign=campaign, candidate=candidate, configs=configs,
            )
        )
        assert passed is False
        _validate_monte_carlo_evidence(
            conn, campaign=campaign, candidate=candidate, real_max_drawdown=drawdown,
            series=series, config=config, backtest_id=None,
        )
        _validate_monte_carlo_aggregates(candidate, result, visual, series, config)
        assert not default_monte_carlo_criterion(result, drawdown)
    else:
        raise AssertionError(
            f"Metric rejection not independently certified by this rehearsal: {last.reason}"
        )
