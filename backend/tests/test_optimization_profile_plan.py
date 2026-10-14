"""Synthetic T0 proof: planner, engine adapter and frozen identity, never real execution."""
from __future__ import annotations

import builtins
import hashlib
import json
import socket
import subprocess
import sys
import types
from dataclasses import asdict, replace
from datetime import date
from unittest.mock import Mock

import pytest

from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.errors import OptimizationError, OptimizationGridError
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.profile_config import (
    AutomaticProfileConfig,
    EligibleParameter,
    parse_optimization_config,
)
from rtb.optimization.profile_plan import (
    METHOD,
    _full_rank,
    _HashStream,
    build_profile_plan,
    canonical,
    frozen_profile_plan,
    validate_profile_document,
    validate_profile_envelope,
)
from rtb.optimization.runner import run_optimization
from rtb.serialization import canonical_config_json


@pytest.fixture(autouse=True)
def forbid_external_execution(monkeypatch):
    calls = []

    def forbidden(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("external/provider execution forbidden in T0 fixture")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    for name in ("openai", "anthropic", "MetaTrader5"):
        module = types.ModuleType(name)
        module.__getattr__ = forbidden
        monkeypatch.setitem(sys.modules, name, module)
    yield calls
    assert calls == []


def configuration(axes=2, budget=7, *, levels=5):
    names = tuple(f"p{i:02}" for i in range(axes))
    half = levels // 2
    base = dict.fromkeys(names, half)
    config = AutomaticProfileConfig(
        axes=tuple(OptimizationAxis(name, 1, half) for name in names),
        eligible_parameters=tuple(EligibleParameter(name, "int", half, 0, 2 * half)
                                  for name in names),
        strategy_id="approved-strategy", strategy_revision="revision-1", max_grid_points=budget,
    )
    return base, config


@pytest.mark.parametrize("budget", [500, 1000])
def test_seven_axis_bounded_distinct_points_and_marginal_accounting(budget):
    base, config = configuration(7, budget)
    plan = build_profile_plan(base, config)
    raw = plan.envelope()
    assert raw["N"] == "78125" and raw["P"] == budget and raw["selection"] == "sampled"
    assert len(plan.grid()) == budget
    assert len({point["point_id"] for point in raw["points"]}) == budget
    assert len({canonical(point["parameters"]) for point in raw["points"]}) == budget
    assert raw["points"][0]["parameters"] == base
    assert raw["points"][1]["parameters"] == dict.fromkeys(base, 0)
    assert all(sum(hits) == budget and sum(hit > 0 for hit in hits) >= 2
               for hits in raw["planned_hits"].values())


@pytest.mark.parametrize("budget,total", [(1, 25), (24, 25), (25, 25), (26, 25)])
def test_budget_one_and_below_exact_above_cartesian_cap(budget, total):
    base, config = configuration(2, budget)
    raw = build_profile_plan(base, config).envelope()
    assert raw["P"] == min(total, budget)
    assert raw["selection"] == ("full" if budget >= total else "sampled")
    assert raw["points"][0]["parameters"] == base
    assert len(raw["domains"]) == 2


def test_empty_and_conversion_singleton_axes_keep_provenance():
    base, config = configuration(0, 1)
    assert build_profile_plan(base, config).envelope()["N"] == "1"
    config = AutomaticProfileConfig(
        (OptimizationAxis("p", 0.01),),
        (EligibleParameter("p", "real", 1e16, 1e16, 1e16, "price"),),
        "strategy", "r1", 1,
    )
    plan = build_profile_plan({"p": 1e16, "fixed": False}, config)
    raw = plan.envelope()
    assert raw["N"] == "1" and len(raw["domains"]) == 1
    assert raw["domains"][0]["duplicate_count"] == 4
    assert raw["domains"][0]["reason"] == "conversion_collision"
    assert plan.normalization_bounds() == {}
    assert raw["points"][0]["parameters"]["fixed"] is False


@pytest.mark.parametrize("axes,levels,budget", [(15, 37, 500), (50, 129, 7)])
def test_huge_space_does_not_scan_or_allocate_product(monkeypatch, axes, levels, budget):
    base, config = configuration(axes, budget, levels=levels)
    counts = []

    def bounded_range(*args):
        value = builtins.range(*args)
        assert len(value) <= 1000
        counts.append(len(value))
        return value

    monkeypatch.setattr("rtb.optimization.profile_plan.range", bounded_range, raising=False)
    raw = build_profile_plan(base, config).envelope()
    assert int(raw["N"]) == levels ** axes > 2 ** 64
    assert raw["P"] == budget and max(counts) <= 1000
    assert any(int(point["rank"]) > 2 ** 64 for point in raw["points"])


def test_reordering_changes_provenance_not_points_seed_or_domain():
    base, config = configuration()
    a = build_profile_plan(base, config).envelope()
    reordered = replace(config, axes=tuple(reversed(config.axes)),
                        eligible_parameters=tuple(reversed(config.eligible_parameters)))
    b = build_profile_plan(dict(reversed(list(base.items()))), reordered).envelope()
    assert a["points"] == b["points"]
    assert a["seed_hex"] == b["seed_hex"] and a["domain_digest"] == b["domain_digest"]
    assert a["plan_digest"] != b["plan_digest"]
    assert build_profile_plan(base, config).envelope() == a
    changed = build_profile_plan(base, replace(config, seed_label="other")).envelope()
    assert changed["points"] != a["points"]


def test_independent_small_space_floyd_and_stream_vector():
    base, config = configuration()
    raw = build_profile_plan(base, config).envelope()
    # Independent explicit small complement, unlike production skip-rank mapping.
    domains = [{"name": "p00", "type": "int", "values": [0, 1, 2, 3, 4]},
               {"name": "p01", "type": "int", "values": [0, 1, 2, 3, 4]}]
    material = {"method": METHOD, "baseline": {key: {"type": "int", "value": 2} for key in base},
                "domains": domains, "budget": 7, "seed_label": "0"}
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
    seed = hashlib.sha256(encoded).digest()
    complement = [rank for rank in range(25) if rank not in (0, 12)]
    counter = 0
    selected = set()
    draws = []
    for upper in range(18, 23):
        bits = upper.bit_length()
        while True:
            block = hashlib.sha256(seed + b":draw:" + str(counter).encode()).digest()
            counter += 1
            draw = int.from_bytes(block[:1], "big") & (2 ** bits - 1)
            if draw <= upper:
                break
        draws.append(draw)
        selected.add(upper if draw in selected else draw)
    expected = [12, *sorted({0, *(complement[index] for index in selected)})]
    assert [int(point["rank"]) for point in raw["points"]] == expected
    assert raw["seed_hex"] == seed.hex()
    stream = _HashStream(seed)
    assert [stream.randbelow(upper + 1) for upper in range(18, 23)] == draws
    assert _full_rank(0, (0, 1)) == 2 and _full_rank(9, (0, 12)) == 10


@pytest.mark.parametrize("budget", [True, None, 0, 1001, 1.0])
def test_budget_is_explicit_integer_and_never_silently_expanded(budget):
    _, config = configuration()
    with pytest.raises(OptimizationError):
        replace(config, max_grid_points=budget)
    raw = asdict(config)
    raw.pop("max_grid_points")
    with pytest.raises(OptimizationError):
        parse_optimization_config(raw)


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), "2", 2.0])
def test_typed_candidate_baseline_mismatch_refuses(value):
    base, config = configuration()
    base["p00"] = value
    with pytest.raises(OptimizationGridError):
        build_profile_plan(base, config)


@pytest.mark.parametrize("mode", [None, "unknown", "percentage-oat-v1", "percent-v1"])
def test_unknown_or_unimplemented_modes_refuse(mode):
    _, config = configuration()
    with pytest.raises(OptimizationError):
        parse_optimization_config(asdict(config) | {"mode": mode})


def test_allowlist_bounds_and_unknown_fields_refuse():
    base, config = configuration()
    with pytest.raises(OptimizationError):
        replace(config, eligible_parameters=())
    with pytest.raises(OptimizationError):
        replace(config, eligible_parameters=config.eligible_parameters * 2)
    with pytest.raises(OptimizationGridError):
        build_profile_plan(base, replace(config, axes=(OptimizationAxis("p00", 2),)))
    with pytest.raises(OptimizationError):
        parse_optimization_config(asdict(config) | {"undeclared": 1})
    with pytest.raises(OptimizationError):
        EligibleParameter("p", "int", True, 0, 4)


@pytest.mark.parametrize("field", ["version", "method", "points", "seed_hex", "N", "config"])
def test_tampered_envelope_refuses_even_if_outer_digest_is_rehashed(field):
    base, config = configuration()
    raw = build_profile_plan(base, config).envelope()
    raw[field] = None
    with pytest.raises((ValueError, OptimizationError)):
        validate_profile_envelope(raw)


def test_legacy_bytes_order_and_new_tuple_use_unchanged_engine_guard():
    from backend.tests.test_optimization_runner import _FakeTester, _metrics

    legacy = OptimizationConfig((OptimizationAxis("b", 1, 1), OptimizationAxis("a", 1, 1)))
    before = canonical_config_json(legacy)
    old_grid = generate_optimization_grid({"a": 3, "b": 2}, legacy)
    assert [dict(point.params) for point in old_grid[:3]] == [
        {"a": 2, "b": 1}, {"a": 3, "b": 1}, {"a": 4, "b": 1},
    ]
    assert json.loads(before)["max_grid_points"] == 100 and "mode" not in before
    assert parse_optimization_config(json.loads(before)) == legacy
    assert canonical_config_json(legacy) == before
    base, config = configuration(2, 7)
    grid = generate_optimization_grid(base, config)
    fake = _FakeTester([_metrics(net_profit=10)] * 7)
    kwargs = dict(base_params=base, symbol="EURUSD", period="H1", from_date=date(2020, 1, 1),
                  to_date=date(2020, 1, 2), run_backtest_fn=fake.run_backtest_fn,
                  parse_report_fn=fake.parse_report_fn)
    run_optimization(object(), "fake.ex5", grid, config, **kwargs)
    assert len(fake.run_backtest_calls) == 7
    with pytest.raises(OptimizationGridError, match="exceeding"):
        run_optimization(object(), "fake.ex5", grid * 2, config, **kwargs)
    assert len(fake.run_backtest_calls) == 7


def test_frozen_resume_requires_exact_envelope_and_uses_frozen_tuple():
    base, config = configuration()
    plan = build_profile_plan(base, config)
    document = {"schema_version": 3,
                "points": [canonical(dict(point.params)) for point in plan.grid()],
                "profile_plan": plan.envelope(), "promotion_policy": {
                    "normalization_bounds": {key: list(value) for key, value
                                             in plan.normalization_bounds().items()}}}
    raw = canonical(document)
    repository = Mock()
    repository.get_plan.return_value = types.SimpleNamespace(
        plan_json=raw, plan_sha256=hashlib.sha256(raw.encode()).hexdigest(),
    )
    assert frozen_profile_plan(repository, 1, base, config).envelope() == plan.envelope()
    with pytest.raises(ValueError, match="resume identity"):
        frozen_profile_plan(repository, 1, base, replace(config, seed_label="changed"))
    document["points"].reverse()
    with pytest.raises(ValueError, match="staged points"):
        validate_profile_document(document)
    assert validate_profile_document({"schema_version": 3}) is None


def test_full_domain_bounds_not_sampled_extrema_and_even_conversion_levels():
    base, config = configuration(1, 2)
    plan = build_profile_plan(base, config)
    assert max(point.params["p00"] for point in plan.grid()) == 2
    assert plan.normalization_bounds() == {"p00": ("0", "4")}
    anchor = float(2 ** 53)
    config = AutomaticProfileConfig(
        (OptimizationAxis("p", 1, 1),),
        (EligibleParameter("p", "real", anchor, anchor - 2, anchor + 2),),
        "strategy", "r1", 7,
    )
    raw = build_profile_plan({"p": anchor}, config).envelope()
    assert raw["N"] == "2" and raw["P"] == 2
    assert raw["domains"][0]["duplicate_count"] == 1


@pytest.mark.parametrize("anchor", [0, -2, -2.0])
def test_zero_negative_and_typed_absolute_baselines(anchor):
    config = AutomaticProfileConfig(
        (OptimizationAxis("p", 1, 2),),
        (EligibleParameter("p", "int" if type(anchor) is int else "real",
                           anchor, anchor - 2, anchor + 2),),
        "strategy", "r1", 5,
    )
    raw = build_profile_plan({"p": anchor}, config).envelope()
    assert raw["points"][0]["parameters"] == {"p": anchor}
    assert type(raw["points"][0]["parameters"]["p"]) is type(anchor)
    assert raw["N"] == "5"


@pytest.mark.parametrize("schema", [None, True, 1, 4])
def test_new_envelope_unknown_outer_schema_refuses(schema):
    base, config = configuration()
    plan = build_profile_plan(base, config)
    with pytest.raises(ValueError, match="schema"):
        validate_profile_document({"schema_version": schema, "profile_plan": plan.envelope()})


@pytest.mark.parametrize("axes,budget,expected", [
    (0, 1, "a1199894c226567f771fbde7bef5aeadefbdf643b5e26cec14a3e83919d412f7"),
    (2, 7, "e530bdea1d806066f4ae6018bce66f3ba4758bd521fecdcf195acde2da27d13f"),
    (7, 500, "a3520477fecd2d2a47fb6f0a47e6eb36def84de2ab9ed1a3894a1214a1f1e9d6"),
    (7, 1000, "79cd43d4c4a12ab60550c3931a9e3f0edaf17ad25c9c418bf8d7fd6d94529e70"),
])
def test_committed_t0_absolute_envelope_golden_bytes_and_ids(axes, budget, expected):
    # Golden vectors derived from committed d3ebb278 planner, not the current implementation.
    base, config = configuration(axes, budget)
    plan = build_profile_plan(base, config)
    assert hashlib.sha256(plan.envelope_json.encode()).hexdigest() == expected
    assert validate_profile_envelope(plan.envelope()).envelope_json == plan.envelope_json


@pytest.mark.parametrize("budget", [1, 500, 1000])
def test_joint_percent_all_axes_reordering_seed_bounds_and_legacy_truncation(budget):
    from rtb.optimization.profile_config import PercentAxis

    names = tuple(f"p{i:02}" for i in range(7))
    base = dict.fromkeys(names, 10)
    config = AutomaticProfileConfig(
        tuple(PercentAxis(name) for name in names),
        tuple(EligibleParameter(name, "int", 10, 0, 100) for name in names),
        "strategy", "r1", budget,
    )
    plan = build_profile_plan(base, config)
    raw = plan.envelope()
    assert raw["N"] == "78125" and raw["P"] == budget
    assert len(raw["domains"]) == 7 and len({p["point_id"] for p in raw["points"]}) == budget
    assert all(sum(hits) == budget for hits in raw["planned_hits"].values())
    assert raw["points"][0]["parameters"] == base
    reordered = build_profile_plan(dict(reversed(list(base.items()))), replace(
        config, axes=tuple(reversed(config.axes)),
        eligible_parameters=tuple(reversed(config.eligible_parameters)),
    )).envelope()
    assert reordered["points"] == raw["points"]
    assert reordered["domain_digest"] == raw["domain_digest"]
    assert build_profile_plan(base, replace(config, seed_label="different")).envelope() != raw
    assert plan.normalization_bounds() == dict.fromkeys(names, ("8", "12"))
    assert validate_profile_envelope(raw).envelope_json == plan.envelope_json
    malformed = json.loads(plan.envelope_json)
    malformed["config"]["axes"][0]["mode"] = "percent-v2"
    with pytest.raises(ValueError):
        validate_profile_envelope(malformed)


def test_mixed_absolute_percent_and_zero_axes_retain_every_declaration():
    from rtb.optimization.profile_config import PercentAxis

    config = AutomaticProfileConfig(
        (OptimizationAxis("absolute", 1, 1), PercentAxis("percent"), PercentAxis("constant")),
        (EligibleParameter("absolute", "int", 10, 0, 100),
         EligibleParameter("percent", "real", -10.0, -100, 0),
         EligibleParameter("constant", "int", 0, 0, 100)),
        "strategy", "r1", 500,
    )
    base = {"absolute": 10, "percent": -10.0, "constant": 0, "fixed": "untouched"}
    plan = build_profile_plan(base, config)
    assert plan.envelope()["N"] == "15"
    assert len(plan.envelope()["domains"]) == 3
    assert "constant" not in plan.normalization_bounds()
    assert all(point.params["fixed"] == "untouched" for point in plan.grid())
    clipped = replace(config, axes=(PercentAxis("absolute", min_value=9, max_value=11),))
    assert build_profile_plan(base, clipped).envelope()["domains"][0]["invalid_count"] == 2
    absolute = replace(config, axes=(OptimizationAxis("absolute", 1, 2, 9, 11),))
    with pytest.raises(OptimizationGridError, match="bounds"):
        build_profile_plan(base, absolute)
    with pytest.raises(OptimizationGridError, match="baseline"):
        build_profile_plan({**base, "absolute": 20}, clipped)


def test_percentage_huge_space_has_only_domain_and_budget_iterations(monkeypatch):
    import rtb.optimization.profile_domains as domains_module
    import rtb.optimization.profile_plan as planner_module
    from rtb.optimization.profile_config import PercentAxis

    def bounded_range(*args):
        result = range(*args)
        assert len(result) <= 1000
        return result

    monkeypatch.setattr(planner_module, "range", bounded_range, raising=False)
    monkeypatch.setattr(domains_module, "range", bounded_range, raising=False)
    names = tuple(f"p{i:02}" for i in range(15))
    config = AutomaticProfileConfig(
        tuple(PercentAxis(name, percent=18, requested_levels=37) for name in names),
        tuple(EligibleParameter(name, "int", 100, 0, 200) for name in names),
        "strategy", "r1", 500,
    )
    raw = build_profile_plan(dict.fromkeys(names, 100), config).envelope()
    assert raw["N"] == str(37**15) and int(raw["N"]) > 2**64
    assert raw["P"] == 500 and len(raw["domains"]) == 15


def test_percentage_joint_native_runner_uses_bounded_fake_outcomes_with_zero_external_calls():
    from backend.tests.test_optimization_runner import _FakeTester, _metrics

    from rtb.optimization.profile_config import PercentAxis

    config = AutomaticProfileConfig(
        (PercentAxis("p"),), (EligibleParameter("p", "int", 10, 0, 100),),
        "strategy", "r1", 5,
    )
    base = {"p": 10}
    plan = build_profile_plan(base, config)
    fake = _FakeTester([_metrics(net_profit=100.0)] * 5)
    result = run_optimization(
        object(), "fake.ex5", plan.grid(), config, base_params=base,
        symbol="EURUSD", period="H1", from_date=date(2020, 1, 1), to_date=date(2020, 2, 1),
        run_backtest_fn=fake.run_backtest_fn, parse_report_fn=fake.parse_report_fn,
    )
    assert len(fake.run_backtest_calls) == 5
    assert len(result.point_results) == 5
    assert [dict(call["inputs"]) for call in fake.run_backtest_calls] == [
        dict(point.params) for point in plan.grid()
    ]
