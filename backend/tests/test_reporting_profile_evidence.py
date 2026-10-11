"""Synthetic pure D4 checks: not live execution or end-to-end authentication proof."""
import ast
import builtins
import json
import math
import socket
import sqlite3
import subprocess
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

import rtb.reporting.profile_evidence as evidence
from rtb.reporting.profile_evidence import (
    METRICS,
    STATISTICS,
    AxisLevels,
    MetricObservation,
    PopulationInput,
    PopulationKey,
    build_profile_statistics,
)

KEY = PopulationKey("optimization-screening", "1", ("2020-01-01", "2021-01-01"))


def population(size, **kwargs):
    return PopulationInput(KEY, tuple(f"p{i}" for i in range(size)), **kwargs)


def observation(pid, value=None, metric="net_profit", **kwargs):
    return MetricObservation(pid, metric, KEY, value, **kwargs)


def project(values, **kwargs):
    rows = tuple(observation(f"p{i}", value) for i, value in enumerate(values))
    return build_profile_statistics(population(len(values), **kwargs), rows,
                                    metrics=("net_profit",)).document()


def summary(values):
    return project(values)["metrics"]["net_profit"]["summary"]


def test_manual_type7_population_arithmetic():
    actual = summary([1, 2, 3, 4])
    assert actual["statistics"] == {
        "minimum": 1, "maximum": 4, "median": 2.5, "mean": 2.5, "q1": 1.75, "q3": 3.25,
        "range": 3, "iqr": 1.5, "mad": 1, "population_variance": 1.25,
        "population_sd": math.sqrt(1.25),
    }
    assert set(actual["statistics"]) == set(STATISTICS)
    assert set(actual["unavailable_reasons"].values()) == {None}


@pytest.mark.parametrize("values,median,q1,q3,mad", [
    ([5, 1, 3], 3, 2, 4, 2), ([4, 2, 1, 3], 2.5, 1.75, 3.25, 1),
    ([-4, -3, -2, -1], -2.5, -3.25, -1.75, 1), ([2, 2, 2, 2], 2, 2, 2, 0),
    ([0, 0, 10], 0, 0, 5, 0),
])
def test_odd_even_negative_ties(values, median, q1, q3, mad):
    stats = summary(values)["statistics"]
    assert (stats["median"], stats["q1"], stats["q3"], stats["mad"]) == (median, q1, q3, mad)


def test_empty_singleton_and_no_stable_zero_dispersion_claim():
    empty = summary([])
    assert empty["state"] == "unavailable" and empty["n"] == "0" and empty["cdf"] == []
    assert all(v is None for v in empty["statistics"].values())
    assert set(empty["unavailable_reasons"].values()) == {"no_observations"}
    single = summary([7])
    observed = {"minimum", "maximum", "median", "mean"}
    assert single["state"] == "singleton"
    for name in STATISTICS:
        assert single["statistics"][name] == (7 if name in observed else None)
        assert single["unavailable_reasons"][name] == (None if name in observed else "singleton")
    assert single["cdf"] == [{"value": 7, "numerator": "1", "denominator": "1"}]


def test_cdf_is_empirical_inclusive_and_sorted_by_value_then_identity():
    pop = replace(population(3), planned_ids=("z", "a", "b"))
    rows = (observation("z", 2), observation("a", 2), observation("b", -1))
    first = build_profile_statistics(pop, rows, metrics=("net_profit",))
    second = build_profile_statistics(pop, tuple(reversed(rows)), metrics=("net_profit",))
    assert first.json_document == second.json_document
    result = first.document()["metrics"]["net_profit"]["summary"]
    assert result["observations"] == [
        {"point_id": "b", "value": -1}, {"point_id": "a", "value": 2},
        {"point_id": "z", "value": 2},
    ]
    assert [r["numerator"] for r in result["cdf"]] == ["1", "3", "3"]
    assert {r["denominator"] for r in result["cdf"]} == {"3"}


def test_extremes_preserve_observations_and_only_affected_summaries_overflow():
    actual = summary([-1e308, 1e308])
    stats, reasons = actual["statistics"], actual["unavailable_reasons"]
    assert stats["mean"] == stats["median"] == 0
    assert stats["population_sd"] == stats["iqr"] == stats["mad"] == 1e308
    assert stats["q1"] == -5e307 and stats["q3"] == 5e307
    assert {k for k, v in reasons.items() if v == "numerical_overflow"} == {
        "range", "population_variance",
    }
    assert len(actual["observations"]) == 2
    assert summary([1e308, 1e308])["statistics"]["mean"] == 1e308
    large = summary([10**400, 10**400])
    assert all(v["value"] == str(10**400) for v in large["observations"])
    assert large["statistics"]["range"] == large["statistics"]["population_sd"] == 0
    assert large["unavailable_reasons"]["median"] == "numerical_overflow"
    json.dumps(large, allow_nan=False)


def test_tiny_variance_does_not_erase_representable_population_sd():
    actual = summary([-1e-200, 1e-200])
    assert actual["statistics"]["population_sd"] == 1e-200
    assert actual["statistics"]["mad"] == 1e-200
    assert actual["statistics"]["population_variance"] is None
    assert actual["unavailable_reasons"]["population_variance"] == "numerical_underflow"


def test_per_metric_precedence_and_every_reason_reconcile_planned_ids():
    ids = tuple(f"p{i}" for i in range(13))
    pop = PopulationInput(KEY, ids, ids[:12], ids[:11], population_size=100)
    rows = (
        observation("p0", math.nan, exclusion_reason="domain", missing_reason="not_retained"),
        observation("p1", math.inf, missing_reason="not_applicable"),
        observation("p2", -math.inf, missing_reason="not_retained"),
        observation("p3", None), observation("p4", math.nan), observation("p5", math.inf),
        observation("p6", -math.inf), observation("p7", -1), observation("p8", 0),
        observation("p9", 1),
        # p10 completed but field absent; p11 incomplete; p12 never attempted.
    )
    actual = build_profile_statistics(pop, rows, metrics=("net_profit",)).document()
    metric = actual["metrics"]["net_profit"]
    assert metric["counts"] == {"excluded": "1", "missing": "6", "nonfinite": "3", "valid": "3"}
    assert sum(map(int, metric["counts"].values())) == int(actual["P"]) == 13
    assert sum(map(int, metric["reasons"].values())) == 13
    assert set(metric["reasons"]) == {
        "excluded:domain", "missing:not_applicable", "missing:not_retained", "missing:unknown",
        "missing:incomplete_or_failed", "missing:not_attempted", "nonfinite:nan",
        "nonfinite:positive_infinity", "nonfinite:negative_infinity", "valid",
    }
    assert metric["reasons"]["missing:not_retained"] == "2"
    assert metric["summary"]["statistics"]["median"] == 0


def test_score_exclusion_never_hides_finite_net_or_drawdown():
    rows = (observation("p0", math.inf, "score", exclusion_reason="objective"),
            observation("p0", 123), observation("p0", 12, "max_drawdown"))
    actual = build_profile_statistics(population(1), rows).document()
    assert actual["metrics"]["score"]["counts"]["excluded"] == "1"
    assert actual["metrics"]["net_profit"]["counts"]["valid"] == "1"
    assert actual["metrics"]["max_drawdown"]["summary"]["statistics"]["median"] == 12
    assert actual["metrics"]["profit_factor"]["reasons"] == {"missing:unknown": "1"}
    assert actual["A"] is actual["C"] is actual["currency"] is actual["drawdown_basis"] is None
    assert all(m["unit"] is None for m in actual["metrics"].values())


def test_legacy_null_measured_only_denominator_never_infers_planning_or_attempts():
    unknown = PopulationKey()
    pop = PopulationInput(unknown)
    rows = (MetricObservation("old", "net_profit", unknown, None),)
    actual = build_profile_statistics(pop, rows, metrics=("net_profit",)).document()
    assert all(actual[k] is None for k in ("N", "P", "A", "C"))
    assert actual["population"] == {"stage": None, "model": None, "window": None}
    assert actual["coverage"] == {"planned": None, "completed": None}
    assert actual["selection"] == actual["execution"] == "unknown"
    assert actual["axis_hits"] is None
    metric = actual["metrics"]["net_profit"]
    assert metric["denominator_basis"] == "measured_rows_only" and metric["denominator"] == "1"
    assert metric["reasons"] == {"missing:unknown": "1"}
    assert actual["binding"] == "upstream_required_not_verified_here"


@pytest.mark.parametrize("total,completed,selection,execution", [
    (2, ("p0", "p1"), "full", "complete"), (10, ("p0",), "sampled", "partial"),
    (10**400, (), "sampled", "not_started"), (None, None, "unknown", "unknown"),
])
def test_exact_full_partial_sample_huge_coverage(total, completed, selection, execution):
    actual = project([1, 2], population_size=total, attempted_ids=("p0", "p1"),
                     completed_ids=completed)
    assert actual["selection"] == selection and actual["execution"] == execution
    assert actual["N"] == (None if total is None else str(total))
    assert actual["A"] == actual["P"] == "2"
    assert actual["coverage"]["planned"] == (
        None if total is None else {"numerator": "2", "denominator": str(total)})
    assert actual["coverage"]["completed"] == (
        None if completed is None else {"numerator": str(len(completed)), "denominator": "2"})


def test_no_rounded_partial_100_and_available_count_order_with_gaps():
    pop = PopulationInput(KEY, population_size=10**100,
                          completed_ids=("p0",), raw_launches=10**100 - 1)
    actual = build_profile_statistics(pop, (), metrics=()).document()
    assert actual["P"] is actual["A"] is None and actual["C"] == "1"
    assert actual["raw_counts"]["raw_launches"] == str(10**100 - 1)
    assert actual["coverage"]["completed"] is None
    with pytest.raises(ValueError, match="count order"):
        replace(pop, population_size=0)
    with pytest.raises(ValueError, match="count order"):
        population(2, population_size=1)


def test_axis_hit_accounting_retains_every_effective_level_and_never_infills():
    pop = population(2, completed_ids=("p0",), population_size=9,
        axes=(AxisLevels("x", (10, 20, 30)), AxisLevels("y", (-1, 0, 1))),
        coordinates=(("p0", (0, 2)), ("p1", (2, 0))))
    actual = build_profile_statistics(pop, (), metrics=()).document()["axis_hits"]
    assert [a["planned_hits"] for a in actual] == [["1", "0", "1"], ["1", "0", "1"]]
    assert [a["completed_hits"] for a in actual] == [["1", "0", "0"], ["0", "0", "1"]]
    assert [a["unvisited_levels"] for a in actual] == [["1", "2"], ["0", "1"]]
    assert all((a["hit_min"], a["hit_max"]) == ("0", "1") for a in actual)
    assert all(sum(map(int, a["planned_hits"])) == 2 for a in actual)
    assert all(sum(map(int, a["completed_hits"])) == 1 for a in actual)
    absent = build_profile_statistics(replace(pop, coordinates=None), (), metrics=()).document()
    assert all(a["planned_hits"] is a["completed_hits"] is a["unvisited_levels"] is None
               for a in absent["axis_hits"])
    incomplete = build_profile_statistics(
        replace(pop, completed_ids=None), (), metrics=()).document()
    assert all(a["planned_hits"] is not None and a["completed_hits"] is None
               for a in incomplete["axis_hits"])


def test_retries_reuse_failures_stay_separate_and_baseline_has_single_weight():
    a = project([10, -10], attempted_ids=("p0", "p1"), completed_ids=("p0", "p1"),
                raw_launches=9, retries=7, reuse=12, failures=3)
    b = project([10, -10], attempted_ids=("p0", "p1"), completed_ids=("p0", "p1"))
    assert a["metrics"] == b["metrics"] and a["P"] == a["A"] == a["C"] == "2"
    assert a["raw_counts"] == {"raw_launches": "9", "retries": "7", "reuse": "12", "failures": "3"}
    with pytest.raises(ValueError, match="duplicate observation"):
        build_profile_statistics(population(1), (observation("p0", 10), observation("p0", 10)))


@pytest.mark.parametrize("field,value", [
    ("stage", "sensitivity-oat"), ("stage", "walk-forward"),
    ("model", "4"), ("window", ("2021-01-01", "2022-01-01")),
])
def test_populations_never_pool_stage_model_or_window(field, value):
    foreign = replace(observation("p0", 1), key=replace(KEY, **{field: value}))
    with pytest.raises(ValueError, match="foreign population"):
        build_profile_statistics(population(1), (foreign,))
    pop = replace(population(1), key=foreign.key)
    assert build_profile_statistics(pop, (foreign,)).document()["population"] == {
        "stage": pop.key.stage, "model": pop.key.model, "window": list(pop.key.window),
    }


@pytest.mark.parametrize("kwargs", [
    {"planned_ids": ("p0", "p0")}, {"attempted_ids": ("p0", "p0")},
    {"completed_ids": ("foreign",)}, {"attempted_ids": ("foreign",)},
    {"attempted_ids": (), "completed_ids": ("p0",)}, {"population_size": True},
    {"population_size": -1}, {"population_size": 1.5}, {"raw_launches": -1},
    {"axes": (AxisLevels("x", (1, 2)),), "coordinates": (("p0", (2,)),)},
    {"coordinates": ()}, {"coordinates": (("p0", ()), ("p0", ()))},
    {"axes": (AxisLevels("x", (1,)),), "coordinates": (("p0", ()),)},
    {"axes": (AxisLevels("x", (1,)), AxisLevels("x", (1,)))},
])
def test_malformed_counts_id_membership_and_coordinates_rejected(kwargs):
    with pytest.raises(ValueError):
        replace(population(1), **kwargs)


@pytest.mark.parametrize("value", [True, "1", [], {}])
def test_malformed_metric_value_rejected(value):
    with pytest.raises(ValueError):
        observation("p0", value)


def test_foreign_metric_identity_units_mutability_and_upstream_boundary():
    pop = population(1)
    with pytest.raises(ValueError, match="foreign planned"):
        build_profile_statistics(pop, (observation("foreign", 1),))
    with pytest.raises(ValueError):
        observation("p0", 1, metric="sharpe")
    with pytest.raises(ValueError):
        build_profile_statistics(pop, (), metrics=("net_profit", "net_profit"))
    with pytest.raises(ValueError):
        build_profile_statistics(pop, (), units=(("net_profit", "USD"), ("net_profit", "pips")))
    with pytest.raises(ValueError):
        build_profile_statistics(pop, (), units=(("unknown", "ratio"),))
    with pytest.raises(ValueError):
        replace(pop, planned_ids=["p0"])
    with pytest.raises(ValueError, match="population binding"):
        PopulationInput(PopulationKey(), completed_ids=("p0",))
    with pytest.raises(TypeError):
        PopulationInput(KEY, authenticated=True)
    with pytest.raises(FrozenInstanceError):
        pop.key = PopulationKey()
    result = build_profile_statistics(replace(pop, currency="GBP", drawdown_basis="native-balance"),
        (observation("p0", 1),), metrics=("net_profit",), units=(("net_profit", "GBP"),))
    first = result.document()
    first["metrics"].clear()
    assert result.document()["metrics"]["net_profit"]["unit"] == "GBP"
    assert result.document()["currency"] == "GBP"
    assert result.document()["drawdown_basis"] == "native-balance"


def test_zero_external_io_or_provider_calls_in_scoped_synthetic_computation(monkeypatch):
    calls = []

    def forbidden(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("external boundary called")

    imports = ast.parse(Path(evidence.__file__).read_text(encoding="utf-8"))
    roots = {node.names[0].name.split(".")[0] if isinstance(node, ast.Import) else node.module
             for node in ast.walk(imports) if isinstance(node, (ast.Import, ast.ImportFrom))}
    assert roots <= {"__future__", "bisect", "json", "math", "collections", "dataclasses",
                     "decimal", "fractions"}
    real_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name.split(".")[0] in {"openai", "anthropic", "MetaTrader5", "rtb"}:
            return forbidden(name)
        return real_import(name, *args, **kwargs)

    with monkeypatch.context() as scoped:
        for module, name in ((socket, "socket"), (socket, "create_connection"),
                             (subprocess, "Popen"), (sqlite3, "connect"), (builtins, "open")):
            scoped.setattr(module, name, forbidden)
        scoped.setattr(builtins, "__import__", guarded_import)
        actual = project([1, 2, 3, 4])
    assert actual["metrics"]["net_profit"]["summary"]["statistics"]["median"] == 2.5
    assert calls == []
    assert set(actual["metrics"]) <= set(METRICS)
    json.dumps(actual, allow_nan=False)


@pytest.mark.parametrize("metric", METRICS)
def test_every_native_metric_uses_same_empirical_method_without_unit_inference(metric):
    rows = tuple(observation(f"p{i}", i + 1, metric) for i in range(4))
    result = build_profile_statistics(population(4), rows, metrics=(metric,)).document()
    assert result["method"] == "empirical-type7-population-v1"
    assert result["metrics"][metric]["summary"]["statistics"]["median"] == 2.5
    assert result["metrics"][metric]["unit"] is None
    assert result["metrics"][metric]["counts"]["valid"] == "4"
    assert result["metrics"][metric]["dispositions"] == [
        {"point_id": f"p{i}", "state": "valid", "reason": None} for i in range(4)]


def test_exclusion_precedes_incomplete_and_missing_precedes_present_nonfinite():
    pop = population(2, attempted_ids=("p0",), completed_ids=())
    rows = (observation("p0", math.nan, exclusion_reason="domain"), observation("p1", math.inf))
    result = build_profile_statistics(pop, rows, metrics=("net_profit",)).document()
    metric = result["metrics"]["net_profit"]
    assert metric["dispositions"] == [
        {"point_id": "p0", "state": "excluded", "reason": "domain"},
        {"point_id": "p1", "state": "missing", "reason": "not_attempted"},
    ]
    assert metric["summary"]["state"] == "unavailable"
    assert metric["counts"] == {"valid": "0", "missing": "1", "excluded": "1", "nonfinite": "0"}


def test_explicit_zero_axes_differs_from_unknown_axis_metadata():
    pop = population(1, axes=(), population_size=1, coordinates=(("p0", ()),))
    result = build_profile_statistics(pop, (), metrics=()).document()
    assert result["axis_hits"] == [] and result["N"] == result["P"] == "1"
    assert build_profile_statistics(replace(pop, axes=None, coordinates=None), (),
                                    metrics=()).document()["axis_hits"] is None
    with pytest.raises(ValueError, match="population size disagrees"):
        replace(pop, population_size=2)
    with pytest.raises(ValueError, match="duplicate lattice point"):
        population(2, axes=(AxisLevels("x", (1, 2)),), population_size=2,
                   coordinates=(("p0", (0,)), ("p1", (0,))))


@pytest.mark.parametrize("values", [(2, 1), (1, 1), (True,), (math.inf,), (math.nan,), ()])
def test_malformed_axis_levels_rejected(values):
    with pytest.raises(ValueError):
        AxisLevels("x", values)


@pytest.mark.parametrize("kwargs", [{"stage": ""}, {"model": True}, {"window": ("start", None)},
                                    {"window": ["start", "end"]}])
def test_malformed_population_labels_rejected(kwargs):
    with pytest.raises(ValueError):
        replace(KEY, **kwargs)
