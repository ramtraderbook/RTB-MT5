"""Versioned zone promotion preserves historical policies."""

import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from rtb.optimization.config import PromotionPolicyV1
from rtb.optimization.models import ScreeningPointV1
from rtb.optimization.promotion import promote_stable_diverse


def policy(**kwargs):
    return PromotionPolicyV1("0.000001", {"x": ("0", "10")}, "0.5", "0", 0, 2, 1,
                             "score", plateau_version="zone-median-v2",
                             diversity_version="normalized-farthest-floor-v2",
                             second_floor_fraction="0.5", **kwargs)


def points(values):
    return tuple(
        ScreeningPointV1(i, json.dumps({"x": x}, separators=(",", ":")), str(score), selectable)
        for i, (x, score, selectable) in enumerate(values)
    )


def selected(values):
    return promote_stable_diverse(points(values), policy())


def test_zone_beats_isolated_peak_and_excludes_unselectable():
    result = selected([(0, 100, True), (8, 20, True), (9, 20, True), (4, 200, False)])
    assert [p.ordinal for p in result.shortlist] == [1, 0]
    assert result.eligible_ordinals == (0, 1, 2)
    assert result.shortlist[0].plateau_median == "20.000000"


def test_exact_inclusive_radius_with_repeating_normalized_coordinates():
    p = replace(policy(), normalization_bounds={"x": ("0", "26"), "y": ("0", "13")})
    grid = tuple(ScreeningPointV1(i, json.dumps({"x": x, "y": y}, separators=(",", ":")),
                                  str(score), True)
                 for i, (x, y, score) in enumerate(((0, 0, 100), (17, 1, 20), (22, 7, 30))))
    assert [point.ordinal for point in promote_stable_diverse(grid, p).shortlist] == [2, 0]


@pytest.mark.parametrize("field,value", [("plateau_epsilon", "0.1"), ("minimum_neighbours", 1)])
def test_v2_raw_policy_rejects_v1_only_controls(field, value):
    with pytest.raises(ValueError):
        replace(policy(), **{field: value})


def test_all_isolated_falls_back_to_objective():
    assert [p.ordinal for p in selected([(0, 5, True), (10, 10, True)]).shortlist] == [1, 0]


def test_v2_policy_freezes_actual_tie_order():
    assert json.loads(policy().canonical_json())["tie_order"] == [
        "median", "objective", "parameters"]
    v1 = PromotionPolicyV1("0.000001", {"x": ("0", "10")}, "1", "0", 0, 2, 1, "score")
    assert json.loads(v1.canonical_json())["tie_order"] == [
        "worst", "median", "objective", "parameters"]


def test_reference_like_supported_zone():
    result = selected([(0, 11, True), (4, 0, True), (7, 10, True), (8, 10, True),
                       (10, 10, True)])
    assert [p.ordinal for p in result.shortlist] == [4, 0]


def test_singleton_and_floor_boundary():
    assert [p.ordinal for p in selected([(0, 10, True), (10, 5, True)]).shortlist] == [0, 1]
    assert len(selected([(0, 10, True), (10, 4, True)]).shortlist) == 1
    assert len(selected([(0, 0, True), (10, -5, True)]).shortlist) == 2


def test_tie_breaks_by_canonical_parameters():
    assert [p.ordinal for p in selected([(10, 1, True), (0, 1, True)]).shortlist] == [1, 0]


@pytest.mark.parametrize("field,value", [
    ("promotion_minimum_neighbours", 1), ("promotion_plateau_epsilon", "0.1"),
])
def test_plain_v2_config_rejects_v1_only_controls_and_v1_keeps_them(field, value):
    from rtb.optimization.config import OptimizationConfig, ZoneOptimizationConfig
    from rtb.optimization.errors import OptimizationError

    assert getattr(OptimizationConfig((), **{field: value}), field) == value
    with pytest.raises(OptimizationError):
        ZoneOptimizationConfig((), promotion_plateau_radius="0.5", **{field: value})


def test_v2_policy_rejects_other_radius_and_floor():
    with pytest.raises(ValueError):
        replace(policy(), plateau_radius="0.6")
    with pytest.raises(ValueError):
        replace(policy(), second_floor_fraction="0.6")


def test_unknown_versions_fail_closed():
    with pytest.raises(ValueError):
        replace(policy(), plateau_version="unknown")


def test_funnel_persists_and_reconstructs_v2(monkeypatch):
    from rtb.campaign.staged_optimization_gate import reconstruct_funnel_selection
    from rtb.storage.evidence import StagedOptimizationRepository
    from tests import test_staged_optimization_resume as support

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    v2 = replace(support._policy(), plateau_radius="0.5", plateau_version="zone-median-v2",
                 diversity_version="normalized-farthest-floor-v2", second_floor_fraction="0.5",
                 plateau_epsilon="0", minimum_neighbours=0, tie_order=None)
    monkeypatch.setattr(support, "_policy", lambda: v2)
    conn = support._db()
    result = support._funnel_grid(conn, [], (0, 1, 2))
    record = StagedOptimizationRepository(conn).get_plan(1)
    assert json.loads(record.plan_json)["promotion_policy"]["second_floor_fraction"] == "0.5"
    reconstructed = reconstruct_funnel_selection(conn, 1, result)
    assert reconstructed is not None
    conn.close()


def test_automatic_profile_opt_in_is_frozen_without_changing_v1():
    from dataclasses import asdict

    from rtb.optimization.errors import OptimizationError
    from rtb.optimization.profile_config import parse_optimization_config
    from rtb.optimization.profile_plan import build_profile_plan, validate_profile_envelope
    from tests.test_optimization_profile_plan import configuration

    base, legacy = configuration()
    raw = asdict(legacy)
    assert "promotion_rule" not in raw
    raw.update(promotion_rule="zone-median-v2", promotion_plateau_radius="0.5")
    config = parse_optimization_config(raw)
    plan = build_profile_plan(base, config)
    assert plan.envelope()["config"]["promotion_rule"] == "zone-median-v2"
    assert validate_profile_envelope(plan.envelope()) == plan
    raw["promotion_rule"] = "unknown"
    with pytest.raises(OptimizationError):
        parse_optimization_config(raw)


def test_v1_reference_policy_keeps_original_json_and_ranking():
    v1 = PromotionPolicyV1("0.000001", {"x": ("0", "10")}, "1", "0", 0, 2, 1, "score")
    assert "second_floor_fraction" not in v1.canonical_json()
    result = promote_stable_diverse(points([(0, 11, True), (4, 0, True), (7, 10, True),
                                            (8, 10, True), (10, 10, True)]), v1)
    assert result.canonical_json() == (
        '{"eligible_ordinals":[0,1,2,3,4],'
        '"policy_sha256":"4ea9c4660776557acf12ed9bf940aba78940714d800d5a0eb1b896d5a59deba3",'
        '"screening_root_sha256":"69675929f0c2e939fcd64fcca7904ff73999b6ef4962f31924656635580bbe2c",'
        '"shortlist":[{"ordinal":0,"parameters_json":"{\\"x\\":0}",'
        '"plateau_median":"11.000000","plateau_worst":"11.000000",'
        '"quantized_objective":"11.000000"},{"ordinal":4,"parameters_json":"{\\"x\\":10}",'
        '"plateau_median":"10.000000","plateau_worst":"10.000000",'
        '"quantized_objective":"10.000000"}]}'
    )


def test_legacy_profile_plan_matches_baseline_bytes_and_sha():
    from rtb.optimization.profile_plan import build_profile_plan
    from tests.test_optimization_profile_plan import configuration

    base, config = configuration(0, 1)
    plan = build_profile_plan(base, config).envelope_json
    assert plan == (
        '{"N":"1","P":1,"baseline":{},"budget":1,"config":{"axes":[],'
        '"eligible_parameters":[],"max_grid_points":1,"min_trades_per_point":10,'
        '"mode":"automatic-profile-v1","promotion_minimum_k":1,"promotion_minimum_neighbours":0,'
        '"promotion_plateau_epsilon":"0","promotion_plateau_radius":"1",'
        '"promotion_quantum":"0.000001","promotion_shortlist_k":3,"seed_label":"0",'
        '"strategy_id":"approved-strategy","strategy_revision":"revision-1"},'
        '"domain_digest":"4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",'
        '"domains":[],"method":"baseline-antipode-floyd-sha256-v1",'
        '"plan_digest":"decdc494b6ef3201d64bb8839fb81289ef293a8eb82171195f5da3354c1c917d",'
        '"planned_hits":{},"points":[{"parameters":{},'
        '"point_id":"f1cefe5a2752fb41f10d79b9e91fdb5faf2c4c549171e87fd8d3a107b6d9bcae",'
        '"rank":"0"}],'
        '"seed_hex":"abe849ff5911e930789b3eee61f6a2d6766756acbb64a7239ecbb2f09a14f187",'
        '"seed_material_digest":"abe849ff5911e930789b3eee61f6a2d6766756acbb64a7239ecbb2f09a14f187",'
        '"selection":"full","version":1}'
    )
    assert hashlib.sha256(plan.encode()).hexdigest() == (
        "a1199894c226567f771fbde7bef5aeadefbdf643b5e26cec14a3e83919d412f7"
    )


def test_v1_funnel_resume_reconstructs_frozen_policy(monkeypatch):
    from rtb.campaign.staged_optimization_gate import reconstruct_funnel_selection
    from rtb.optimization.config import OptimizationAxis, OptimizationConfig
    from rtb.storage.evidence import StagedOptimizationRepository
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    from tests.funnel_test_support import SyntheticFunnel
    from tests.test_staged_optimization_resume import _db

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(GenerationAttemptRepository, "selected",
                        lambda self, key: SimpleNamespace(attempt_id="1" * 64))
    monkeypatch.setattr(GenerationAttemptRepository, "code_sha256", lambda self, key: "a" * 64)
    profile = SimpleNamespace(symbol="EURUSD", canonical_sha256=lambda: "b" * 64)
    metrics = SimpleNamespace(total_net_profit=10, max_drawdown=1, total_trades=30)
    funnel = SyntheticFunnel(profile, SimpleNamespace(metrics=metrics))
    config = OptimizationConfig((OptimizationAxis("p", 1, 1),), promotion_shortlist_k=2)
    conn = _db()
    args = dict(conn=conn, candidate=SimpleNamespace(id=1, candidate_id="cand-1"),
                parameters={"p": 1}, config=config, now_fn=lambda: "2026-08-27T00:00:00Z")
    first = funnel.optimization_fn(**args)
    plan = StagedOptimizationRepository(conn).get_plan(1)
    assert json.loads(plan.plan_json)["promotion_policy"]["plateau_version"] == "plateau-v1"
    assert funnel.optimization_fn(**args) == first
    assert reconstruct_funnel_selection(conn, 1, first) is not None
    conn.close()
