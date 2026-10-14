"""Synthetic D5 fixtures, not native receipt/operational/joint robustness proof."""
import ast
import builtins
import itertools
import json
import math
import socket
import sqlite3
import subprocess
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

import rtb.reporting.profile_neighbours as module
from rtb.reporting.profile_evidence import (
    AxisLevels,
    MetricObservation,
    PopulationInput,
    PopulationKey,
)
from rtb.reporting.profile_neighbours import NeighbourIdentity, build_profile_neighbours

KEY = PopulationKey("optimization-screening", "1", ("2020-01-01", "2021-01-01"))


def fixture(values, *, levels=None, axes=None, coordinates=None):
    ids = tuple(f"p{i}" for i in range(len(values)))
    axes = axes if axes is not None else (AxisLevels("x", levels or tuple(range(len(values)))),)
    coordinates = (coordinates if coordinates is not None else
                   tuple((i,) for i in range(len(values))))
    pop = PopulationInput(KEY, ids, ids, ids, math.prod(len(a.values) for a in axes), axes,
                          tuple(zip(ids, coordinates, strict=True)))
    rows = tuple(MetricObservation(pid, "net_profit", KEY, value)
                 for pid, value in zip(ids, values, strict=True))
    return pop, rows


def describe(pop, rows, **kwargs):
    return build_profile_neighbours(pop, rows, metrics=("net_profit",), **kwargs).document()


def center(result, pid="p1", metric="net_profit"):
    return next(row for row in result["metrics"][metric]["centers"]
                if row["center"]["point_id"] == pid)


@pytest.mark.parametrize("values,status", [
    ([1, 5, 2], "isolated_local_peak"), ([5, 5, 2], "tied_top"), ([5, 5, 5], "tied_top"),
    ([6, 5, 5], "not_local_peak"), ([-3, -1, -2], "isolated_local_peak"),
    ([1, math.nextafter(1, math.inf), 1], "isolated_local_peak"),
])
def test_supported_exact_peak_flat_tie_higher_without_epsilon(values, status):
    result = describe(*fixture(values))
    row = center(result)
    assert result["method"] == "immediate-lattice-neighbours-v1"
    assert row["status"] == status and row["insufficient_reasons"] == []
    assert row["support"] == {"expected": "2", "planned": "2", "valid_completed": "2"}
    assert len(row["missing_neighbours"]) == 0


def test_neighbor_summary_and_gaps_use_population_statistics():
    row = center(describe(*fixture([1, 5, 3])))
    stats = row["summary"]["statistics"]
    assert (stats["minimum"], stats["median"], stats["maximum"]) == (1, 2, 3)
    assert stats["population_variance"] == stats["population_sd"] == stats["mad"] == 1
    assert row["gaps"]["center_minus_neighbour_max"]["value"] == 2
    assert row["gaps"]["center_minus_neighbour_median"]["value"] == 3
    assert row["summary_basis"] == "valid_completed_neighbours_only"


def test_exact_unrounded_midpoint_gap_does_not_double_the_difference():
    high = math.nextafter(1, math.inf)
    row = center(describe(*fixture([1, high, high])))
    assert row["status"] == "tied_top"
    assert row["gaps"]["center_minus_neighbour_median"]["value"] == (high - 1) / 2


def test_one_dimensional_boundary_and_zero_or_one_neighbor_insufficient():
    boundary = center(describe(*fixture([5, 1, 0])), "p0")
    assert boundary["status"] == "insufficient_neighbour_evidence"
    assert boundary["support"]["expected"] == boundary["support"]["valid_completed"] == "1"
    assert boundary["summary"]["state"] == "singleton"
    assert boundary["summary"]["statistics"]["population_sd"] is None
    for axes, coordinates in (((AxisLevels("fixed", (42,)),), ((0,),)), ((), ((),))):
        row = center(describe(*fixture([5], axes=axes, coordinates=coordinates)), "p0")
        assert row["support"]["expected"] == "0"
        assert row["status"] == "insufficient_neighbour_evidence"
        assert row["summary"]["state"] == "unavailable"


def test_two_dimensional_interior_corner_edge_and_constant_axes():
    coordinates = tuple(itertools.product(range(3), repeat=2))
    values = tuple(10 if coordinate == (1, 1) else 0 for coordinate in coordinates)
    pop, rows = fixture(values, axes=(AxisLevels("x", (0, 1, 2)), AxisLevels("y", (0, 1, 2))),
                        coordinates=coordinates)
    result = describe(pop, rows)
    assert center(result, "p4")["status"] == "isolated_local_peak"
    assert center(result, "p4")["support"]["expected"] == "4"
    assert center(result, "p0")["status"] == "tied_top"
    assert center(result, "p0")["support"]["expected"] == "2"
    assert center(result, "p1")["status"] == "not_local_peak"
    assert center(result, "p1")["support"]["expected"] == "3"
    pop, rows = fixture([1, 5, 2], axes=(AxisLevels("x", (0, 1, 2)), AxisLevels("fixed", (42,))),
                        coordinates=((0, 0), (1, 0), (2, 0)))
    assert center(describe(pop, rows))["support"]["expected"] == "2"


def test_irregular_native_spacing_does_not_select_nearest_observed_points():
    result = describe(*fixture([1, 5, 2], levels=(0, 1, 100)))
    assert [s["value"] for s in result["axes"][0]["native_spacing"]] == [1, 99]
    assert result["axes"][0]["unit"] is None
    assert center(result)["status"] == "isolated_local_peak"
    pop, rows = fixture([9, 5, 8], levels=(0, 1, 2, 3, 4), coordinates=((0,), (2,), (4,)))
    result = describe(pop, rows)
    row = center(result)
    assert result["selection"] == "sampled" and result["execution"] == "complete"
    assert row["status"] == "insufficient_neighbour_evidence"
    assert row["support"] == {"expected": "2", "planned": "0", "valid_completed": "0"}
    assert [n["coordinate"] for n in row["neighbours"]] == [["1"], ["3"]]
    assert all(n["reason"] == "not_planned" and n["point_id"] is None for n in row["neighbours"])
    supplied = (NeighbourIdentity(KEY, (1,), "native-left"),
                NeighbourIdentity(KEY, (3,), "native-right"))
    known = center(describe(pop, rows, identities=supplied))
    assert {n["point_id"] for n in known["missing_neighbours"]} == {"native-left", "native-right"}
    assert known["support"] == row["support"]


@pytest.mark.parametrize("kind,reason", [
    ("not_attempted", "not_attempted"), ("incomplete", "incomplete_or_failed"),
    ("not_retained", "not_retained"), ("null", "unknown"), ("excluded", "domain"),
    ("nan", "nan"), ("inf", "positive_infinity"), ("negative_inf", "negative_infinity"),
    ("not_applicable", "not_applicable"),
])
def test_neighbor_missing_failure_exclusion_nonfinite_reason_preserved(kind, reason):
    pop, rows = fixture([1, 5, 2])
    if kind in ("not_attempted", "incomplete"):
        pop = replace(pop, completed_ids=("p0", "p1"),
                      attempted_ids=("p0", "p1") if kind == "not_attempted" else pop.attempted_ids)
    elif kind == "not_retained":
        rows = rows[:-1]
    else:
        value = {"null": None, "nan": math.nan, "inf": math.inf,
                 "negative_inf": -math.inf}.get(kind, 2)
        rows = rows[:-1] + (replace(rows[-1], value=value,
            exclusion_reason="domain" if kind == "excluded" else None,
            missing_reason="not_applicable" if kind == "not_applicable" else None),)
    row = center(describe(pop, rows))
    assert row["status"] == "insufficient_neighbour_evidence"
    assert row["support"]["valid_completed"] == "1"
    assert row["missing_neighbours"][0]["point_id"] == "p2"
    assert row["missing_neighbours"][0]["reason"] == reason
    assert row["summary"]["state"] == "singleton"


@pytest.mark.parametrize("value,excluded", [
    (None, False), (math.nan, False), (math.inf, False), (5, True),
])
def test_center_absent_nonfinite_or_excluded_cannot_classify_peak(value, excluded):
    pop, rows = fixture([1, 5, 2])
    rows = (rows[0], replace(rows[1], value=value,
                            exclusion_reason="domain" if excluded else None), rows[2])
    row = center(describe(pop, rows))
    assert row["status"] == "insufficient_neighbour_evidence"
    assert row["center"]["valid_completed"] is False
    assert all(g["value"] is None for g in row["gaps"].values())
    absent = center(describe(pop, (rows[0], rows[2])))
    assert absent["center"]["reason"] == "not_retained"


def test_unknown_completed_identity_not_inferred_from_finite_rows_or_legacy():
    pop, rows = fixture([1, 5, 2])
    row = center(describe(replace(pop, completed_ids=None), rows))
    assert row["status"] == "insufficient_neighbour_evidence"
    assert row["center"]["state"] == "valid" and row["center"]["valid_completed"] is None
    assert row["support"]["valid_completed"] is None and row["summary"] is None
    assert [n["retained_value"] for n in row["neighbours"]] == [1, 2]
    assert all(n["valid_completed"] is None for n in row["neighbours"])
    assert all(n["support_reason"] == "completion_unavailable" for n in row["missing_neighbours"])
    legacy = describe(PopulationInput(KEY), rows)
    row = center(legacy)
    assert row["support"] == {"expected": None, "planned": None, "valid_completed": None}
    assert row["status"] == "insufficient_neighbour_evidence"
    assert legacy["N"] is legacy["P"] is legacy["A"] is legacy["C"] is legacy["axes"] is None


def test_score_exclusion_independent_of_net_and_other_native_fields():
    pop, rows = fixture([1, 5, 2])
    scores = tuple(replace(row, metric="score", exclusion_reason="objective" if row.point_id == "p1"
                           else None) for row in rows)
    dd = MetricObservation("p1", "max_drawdown", KEY, 1)
    result = build_profile_neighbours(pop, rows + scores + (dd,)).document()
    assert center(result)["status"] == "isolated_local_peak"
    assert center(result, metric="score")["status"] == "insufficient_neighbour_evidence"
    assert center(result, metric="score")["center"]["reason"] == "objective"


def test_gap_overflow_preserves_finite_neighbors_and_classification():
    row = center(describe(*fixture([-1e308, 1e308, -1e308])))
    assert row["status"] == "isolated_local_peak"
    assert all(g == {"value": None, "unavailable_reason": "numerical_overflow"}
               for g in row["gaps"].values())
    assert row["summary"]["statistics"]["median"] == -1e308
    assert len(row["summary"]["observations"]) == 2
    json.dumps(row, allow_nan=False)


def test_reorder_immutability_raw_retry_reuse_counts_do_not_weight_neighbors():
    pop, rows = fixture([1, 5, 2])
    first = build_profile_neighbours(pop, rows)
    reordered = replace(pop, planned_ids=tuple(reversed(pop.planned_ids)),
                        attempted_ids=tuple(reversed(pop.attempted_ids)),
                        completed_ids=tuple(reversed(pop.completed_ids)),
                        coordinates=tuple(reversed(pop.coordinates)),
                        raw_launches=20, retries=15, reuse=9, failures=3)
    second = build_profile_neighbours(reordered, tuple(reversed(rows)))
    assert first.json_document == second.json_document
    changed = first.document()
    changed["metrics"].clear()
    assert first.document()["metrics"]
    with pytest.raises(FrozenInstanceError):
        first.json_document = "{}"


@pytest.mark.parametrize("axes_count", [8, 700])
def test_all_axes_huge_N_neighbor_generation_bounded_not_cartesian(axes_count, monkeypatch):
    axes = tuple(AxisLevels(f"x{i}", (0, 1, 2)) for i in range(axes_count))
    pop, rows = fixture([5], axes=axes, coordinates=((1,) * axes_count,))
    calls = []
    original = module._adjacent

    def bounded(coordinate, supplied_axes):
        count = 0
        for item in original(coordinate, supplied_axes):
            count += 1
            assert count <= 2 * axes_count
            calls.append(item)
            yield item

    def forbidden(*args, **kwargs):
        raise AssertionError("Cartesian scan invoked")

    monkeypatch.setattr(module, "_adjacent", bounded)
    monkeypatch.setattr(itertools, "product", forbidden)
    result = describe(pop, rows)
    row = center(result, "p0")
    assert result["N"] == str(3**axes_count) and result["P"] == result["C"] == "1"
    assert len(result["axes"]) == axes_count and len(calls) == 2 * axes_count
    assert row["support"]["expected"] == str(2 * axes_count)
    assert row["support"]["planned"] == "0" and row["status"] == "insufficient_neighbour_evidence"


@pytest.mark.parametrize("key", [replace(KEY, stage="sensitivity-oat"), replace(KEY, model="4"),
                                 replace(KEY, window=("2022-01-01", "2023-01-01"))])
def test_foreign_stage_model_window_rejected(key):
    pop, rows = fixture([1, 5, 2])
    with pytest.raises(ValueError, match="foreign population"):
        describe(pop, (replace(rows[0], key=key),) + rows[1:])
    with pytest.raises(ValueError, match="foreign neighbour identity"):
        describe(pop, rows, identities=(NeighbourIdentity(key, (0,), "p0"),))


@pytest.mark.parametrize("identities", [
    (NeighbourIdentity(KEY, (0,), "other"),), (NeighbourIdentity(KEY, (1,), "p0"),),
    (NeighbourIdentity(KEY, (3,), "off"),),
    (NeighbourIdentity(KEY, (0,), "p0"), NeighbourIdentity(KEY, (0,), "p0")),
    (NeighbourIdentity(KEY, (0,), "x"), NeighbourIdentity(KEY, (1,), "x")),
])
def test_duplicate_foreign_substituted_identity_rejected(identities):
    pop, rows = fixture([1, 5, 2])
    with pytest.raises(ValueError):
        describe(pop, rows, identities=identities)


def test_duplicate_rows_foreign_ids_unsupported_metric_or_mutable_lookup_rejected():
    pop, rows = fixture([1, 5, 2])
    for bad in (rows + (rows[0],), (replace(rows[0], point_id="foreign"),) + rows[1:]):
        with pytest.raises(ValueError):
            describe(pop, bad)
    with pytest.raises(ValueError):
        build_profile_neighbours(pop, rows, metrics=("profit_factor",))
    with pytest.raises(ValueError):
        build_profile_neighbours(pop, rows, metrics=("net_profit", "net_profit"))
    with pytest.raises(ValueError):
        describe(pop, rows, identities=[])
    with pytest.raises(ValueError):
        NeighbourIdentity(KEY, (True,), "bad")
    with pytest.raises(TypeError):
        NeighbourIdentity(KEY, (0,), "p0", authenticated=True)


def test_zero_scoped_external_provider_calls_and_only_public_T2_imports(monkeypatch):
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    imports = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
               and node.module == "profile_evidence"]
    assert imports and all(not name.name.startswith("_") for node in imports for name in node.names)
    calls = []

    def forbidden(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("external boundary invoked")

    real_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name.split(".")[0] in {"openai", "anthropic", "MetaTrader5", "rtb"}:
            return forbidden(name)
        return real_import(name, *args, **kwargs)

    pop, rows = fixture([1, 5, 2])
    with monkeypatch.context() as scoped:
        for target, name in ((socket, "socket"), (socket, "create_connection"),
                             (subprocess, "Popen"), (sqlite3, "connect"), (builtins, "open")):
            scoped.setattr(target, name, forbidden)
        scoped.setattr(builtins, "__import__", guarded)
        result = describe(pop, rows)
    assert center(result)["status"] == "isolated_local_peak" and calls == []
    assert result["binding"] == "upstream_required_not_verified_here"
    assert result["interpretation"] == "declared_lattice_only_not_joint_interaction_proof"


def test_unknown_topology_differs_from_known_empty_and_keeps_labels_explicit():
    pop, rows = fixture([1, 5, 2])
    for missing in (replace(pop, axes=None, coordinates=None), replace(pop, coordinates=None)):
        row = center(describe(missing, rows))
        assert row["status"] == "insufficient_neighbour_evidence"
        assert row["support"]["expected"] is row["support"]["valid_completed"] is None
        assert "topology_unavailable" in row["insufficient_reasons"]
    known = replace(pop, currency="GBP", drawdown_basis="native-balance")
    result = describe(known, rows, units=(("net_profit", "GBP"),))
    assert result["currency"] == result["metrics"]["net_profit"]["unit"] == "GBP"
    assert result["drawdown_basis"] == "native-balance"


def test_empty_explicit_plan_and_identity_lookup_require_topology():
    pop = PopulationInput(KEY, (), (), (), 1, (), ())
    result = describe(pop, ())
    assert result["metrics"]["net_profit"]["centers"] == []
    with pytest.raises(ValueError, match="explicit lattice"):
        describe(PopulationInput(KEY), (), identities=(NeighbourIdentity(KEY, (), "off"),))


def test_spacing_overflow_and_gap_underflow_remain_per_scalar_unavailable():
    result = describe(*fixture([1, 5, 2], levels=(-1e308, 0, 1e308)))
    assert all(s["value"] == 1e308 for s in result["axes"][0]["native_spacing"])
    result = describe(*fixture([1, 5], levels=(-1e308, 1e308)))
    assert result["axes"][0]["native_spacing"][0] == {
        "value": None, "unavailable_reason": "numerical_overflow"}
    tiny = math.ulp(0.0)
    row = center(describe(*fixture([0, tiny, tiny])))
    assert row["gaps"]["center_minus_neighbour_median"] == {
        "value": None, "unavailable_reason": "numerical_underflow"}
    assert row["status"] == "tied_top"


def test_huge_finite_raw_values_compare_without_parsing_json_decimal_strings():
    row = center(describe(*fixture([10**400, 10**400 + 1, 10**400])))
    assert row["status"] == "isolated_local_peak"
    assert row["gaps"]["center_minus_neighbour_max"]["value"] == 1
    assert row["gaps"]["center_minus_neighbour_median"]["value"] == 1
    assert row["summary"]["statistics"]["median"] is None
    assert row["summary"]["unavailable_reasons"]["median"] == "numerical_overflow"
    assert row["summary"]["observations"][0]["value"] == str(10**400)


def test_sibling_unused_scalar_still_undergoes_population_admission_validation():
    pop, rows = fixture([1, 5, 2])
    foreign = MetricObservation("p1", "max_drawdown", replace(KEY, model="4"), 1)
    with pytest.raises(ValueError, match="foreign population"):
        describe(pop, rows + (foreign,))
