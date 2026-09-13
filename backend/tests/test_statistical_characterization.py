"""Predeclared numerical characterization of significance and Sharpe APIs.

This is measurement-only evidence: it deliberately asserts shapes, arithmetic
agreement, and replayability, but no calibration threshold or operational gate.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import statistics
import time
from pathlib import Path

import numpy as np
import pytest

from rtb.analytics.sharpe import (
    deflated_sharpe_ratio,
    expected_maximum_sharpe,
    probabilistic_sharpe_ratio,
    sample_moments,
    sharpe_ratio,
)
from rtb.reporting.significance import Z_95, assess_edge, assess_net_results

SEEDS = tuple(range(20260301, 20260311))
SIGNIFICANCE_N = (2, 3, 5, 10, 20, 50, 100, 250)
SHARPE_N = (20, 50, 100)
SHARPE_M = (1, 5, 20, 100)
DEPENDENCE = (("iid", 1), ("block5", 5), ("block20", 20))
NORMAL = statistics.NormalDist()


def _wilson(successes: int, total: int) -> list[float] | None:
    if not total:
        return None
    p = successes / total
    denominator = 1.0 + Z_95**2 / total
    centre = (p + Z_95**2 / (2 * total)) / denominator
    half = Z_95 * math.sqrt(
        p * (1 - p) / total + Z_95**2 / (4 * total**2)
    ) / denominator
    return [centre - half, centre + half]


def _significance_reference(values: list[float]) -> dict[str, float | bool | None]:
    n = len(values)
    wins = [x for x in values if x > 0]
    losses = [x for x in values if x < 0]
    observed = 100 * len(wins) / n if n else None
    average_win = math.fsum(wins) / len(wins) if wins else None
    average_loss = math.fsum(losses) / len(losses) if losses else None
    ratio = (
        average_win / -average_loss
        if average_win is not None and average_loss not in (None, 0)
        else None
    )
    breakeven = (
        100 / (1 + ratio)
        if ratio is not None and math.isfinite(ratio) and ratio > -1
        else None
    )
    se = None if observed is None else 100 * math.sqrt(
        (observed / 100) * (1 - observed / 100) / n
    )
    usable = se if se and se > 0 else None
    low = None if usable is None else max(0.0, observed - Z_95 * usable)
    high = None if usable is None else min(100.0, observed + Z_95 * usable)
    crosses = None if low is None or breakeven is None else low <= breakeven <= high
    return {
        "observed": observed, "ratio": ratio, "breakeven": breakeven,
        "margin": None if observed is None or breakeven is None else observed - breakeven,
        "se": se, "low": low, "high": high, "crosses": crosses,
        "adequate": None if observed is None else len(wins) >= 5 and n - len(wins) >= 5,
    }


def _moments_reference(values: list[float]) -> tuple[float, float] | None:
    if len(values) < 2 or not all(math.isfinite(x) for x in values):
        return None
    mean = math.fsum(values) / len(values)
    pop_sd = math.sqrt(math.fsum((x - mean) ** 2 for x in values) / len(values))
    if not pop_sd:
        return None
    z = [(x - mean) / pop_sd for x in values]
    return math.fsum(x**3 for x in z) / len(z), math.fsum(x**4 for x in z) / len(z)


def _sharpe_reference(values: list[float]) -> float | None:
    if len(values) < 2 or not all(math.isfinite(x) for x in values):
        return None
    mean = math.fsum(values) / len(values)
    sd = math.sqrt(math.fsum((x - mean) ** 2 for x in values) / (len(values) - 1))
    return None if not sd else mean / sd


def _expected_reference(m: int, dispersion: float) -> float | None:
    if m < 1 or not math.isfinite(dispersion) or dispersion < 0:
        return None
    if m == 1:
        return 0.0
    upper, lower = 1 - 1 / m, 1 - 1 / (m * math.e)
    if upper >= 1 or lower >= 1:
        return None
    gamma = 0.5772156649015329
    return dispersion * ((1 - gamma) * NORMAL.inv_cdf(upper) + gamma * NORMAL.inv_cdf(lower))


def _psr_reference(
    observed: float, benchmark: float, n: int, skew: float, kurt: float
) -> float | None:
    variance = 1 - skew * observed + (kurt - 1) * observed**2 / 4
    if n < 2 or variance <= 0 or not math.isfinite(variance):
        return None
    statistic = (observed - benchmark) * math.sqrt(n - 1) / math.sqrt(variance)
    return NORMAL.cdf(statistic)


def _assert_optional_close(actual: float | None, expected: float | None) -> None:
    if expected is None:
        assert actual is None
    else:
        assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12)


def test_independent_references_match_public_statistics() -> None:
    fixtures = (
        [1.0, -0.5, 2.0, 0.5, -1.0], [-2.0, 1.0, 3.0, -1.0, 2.0], [1.0], [2.0, 2.0],
    )
    fields = (
        ("observed_win_rate_percent", "observed"), ("payoff_ratio", "ratio"),
        ("breakeven_win_rate_percent", "breakeven"), ("margin_percentage_points", "margin"),
        ("standard_error_percentage_points", "se"), ("confidence_low_percent", "low"),
        ("confidence_high_percent", "high"),
    )
    for values in fixtures:
        reference = _significance_reference(values)
        actual = assess_net_results(values)
        for field, key in fields:
            _assert_optional_close(getattr(actual, field), reference[key])
        assert actual.crosses_breakeven is reference["crosses"]
        assert actual.normal_approximation_adequate is reference["adequate"]
        moments = _moments_reference(values)
        if moments is None:
            assert sample_moments(values) is None
        else:
            assert sample_moments(values) == pytest.approx(moments, rel=1e-12, abs=1e-12)
        _assert_optional_close(sharpe_ratio(values), _sharpe_reference(values))
    for m in (0, 1, 5, 100):
        reference = _expected_reference(m, 0.5)
        actual = expected_maximum_sharpe(trial_count=m, sharpe_dispersion=0.5)
        _assert_optional_close(actual, reference)
    values = [1.0, -0.5, 2.0, 0.5, -1.0]
    sr, moments = _sharpe_reference(values), _moments_reference(values)
    assert sr is not None and moments is not None
    for benchmark in (0.0, _expected_reference(5, math.sqrt(1 / 4))):
        actual = probabilistic_sharpe_ratio(
            observed=sr, benchmark=benchmark, sample_size=5,
            skewness=moments[0], kurtosis=moments[1],
        )
        assert actual == pytest.approx(
            _psr_reference(sr, benchmark, 5, *moments), rel=1e-12, abs=1e-12
        )
    assessment = deflated_sharpe_ratio(values, trial_count=5)
    assert assessment.deflated == pytest.approx(
        _psr_reference(sr, assessment.selection_bar, 5, *moments),
        rel=1e-12,
        abs=1e-12,
    )
    assert assessment.undeflated == pytest.approx(
        _psr_reference(sr, 0.0, 5, *moments), rel=1e-12, abs=1e-12
    )
    assert not assess_edge(
        trade_count=1, win_count=1, observed_win_rate_percent=100,
        average_win=1, average_loss=None,
    ).measurable


def _significance_samples(
    *, seed: int, repetitions: int, n: int, payoff: str, p: float, block: int
) -> np.ndarray:
    """Generate one predeclared significance batch in the matrix seed order."""
    rng = np.random.Generator(np.random.PCG64(seed))
    shape = (repetitions // 10, math.ceil(n / block))
    signs = np.repeat(rng.random(shape) < p, block, axis=1)[:, :n]
    magnitude: float | np.ndarray = 1.0
    if payoff == "lognormal":
        magnitude = np.repeat(rng.lognormal(-0.5, 1.0, shape), block, axis=1)[:, :n]
    return np.where(signs, magnitude, -magnitude)


def _optional(values: np.ndarray, valid: np.ndarray) -> np.ndarray:
    result = np.empty(len(values), dtype=object)
    result[:] = None
    result[valid] = values[valid]
    return result


def _significance_sample_metrics(values: np.ndarray) -> dict[str, np.ndarray]:
    """Vectorized harness-side counterpart for bounded differential samples."""
    n = values.shape[1]
    finite = np.isfinite(values).all(axis=1)
    wins, losses = values > 0.0, values < 0.0
    win_count, loss_count = wins.sum(axis=1), losses.sum(axis=1)
    observed = 100.0 * win_count / n if n else np.full(len(values), np.nan)
    empty = np.full(len(values), np.nan)
    average_win = np.divide(
        (values * wins).sum(axis=1), win_count, out=empty.copy(), where=win_count != 0
    )
    average_loss = np.divide(
        (values * losses).sum(axis=1), loss_count, out=empty.copy(), where=loss_count != 0
    )
    payoff_valid = finite & (win_count > 0) & (loss_count > 0)
    payoff = np.divide(average_win, -average_loss, out=empty.copy(), where=payoff_valid)
    breakeven = 100.0 / (1.0 + payoff)
    se = 100.0 * np.sqrt((observed / 100.0) * (1.0 - observed / 100.0) / n) if n else observed
    usable = finite & (se > 0.0)
    low, high = np.maximum(0.0, observed - Z_95 * se), np.minimum(100.0, observed + Z_95 * se)
    measurable = payoff_valid & usable
    margin = observed - breakeven
    margin_in_se = np.divide(margin, se, out=np.full(len(values), np.nan), where=usable)
    crosses = np.empty(len(values), dtype=object)
    crosses[:] = None
    crosses[measurable] = ((low <= breakeven) & (breakeven <= high))[measurable]
    verdict = np.empty(len(values), dtype=object)
    verdict[:] = None
    verdict[measurable] = np.where(
        crosses[measurable], "CROSSES", np.where(margin[measurable] > 0.0, "ABOVE", "BELOW")
    )
    return {
        "observed": _optional(observed, finite), "payoff": _optional(payoff, payoff_valid),
        "breakeven": _optional(breakeven, payoff_valid), "margin": _optional(margin, payoff_valid),
        "se": _optional(se, finite), "low": _optional(low, usable), "high": _optional(high, usable),
        "margin_in_se": _optional(margin_in_se, measurable), "measurable": measurable,
        "crosses": crosses, "verdict": verdict, "adequate": (win_count >= 5) & (loss_count >= 5),
        "trade_count": np.full(len(values), n), "win_count": win_count,
    }


def _significance_rows(repetitions: int) -> list[dict[str, object]]:
    rows = []
    count_names = ("coverage", "above", "crosses", "below", "unmeasurable", "adequate")
    for n in SIGNIFICANCE_N:
        for payoff in ("fixed", "lognormal"):
            for p in (0.5, 0.6):
                for dependence, block in DEPENDENCE:
                    counts = dict.fromkeys(count_names, 0)
                    for seed in SEEDS:
                        values = _significance_samples(
                            seed=seed, repetitions=repetitions, n=n, payoff=payoff, p=p, block=block
                        )
                        metrics = _significance_sample_metrics(values)
                        low = np.asarray(metrics["low"], dtype=float) / 100.0
                        high = np.asarray(metrics["high"], dtype=float) / 100.0
                        breakeven = np.asarray(metrics["breakeven"], dtype=float) / 100.0
                        measurable = metrics["measurable"]
                        counts["coverage"] += int(((low <= p) & (p <= high) & measurable).sum())
                        counts["above"] += int(((low > breakeven) & measurable).sum())
                        counts["crosses"] += int(
                            ((low <= breakeven) & (breakeven <= high) & measurable).sum()
                        )
                        counts["below"] += int(((high < breakeven) & measurable).sum())
                        counts["unmeasurable"] += int((~measurable).sum())
                        counts["adequate"] += int(metrics["adequate"].sum())
                    rates = {
                        key: {"value": value / repetitions, "wilson95": _wilson(value, repetitions)}
                        for key, value in counts.items()
                    }
                    rows.append({
                        "n": n, "payoff": payoff, "p": p,
                        "dependence": dependence, "denominator": repetitions, "rates": rates,
                    })
    return rows


def _correlated_latents(
    rng: np.random.Generator, *, repetitions: int, n: int, m: int, rho: float
) -> np.ndarray:
    common = rng.standard_normal((repetitions, n, 1))
    idiosyncratic = rng.standard_normal((repetitions, n, m))
    return math.sqrt(rho) * common + math.sqrt(1 - rho) * idiosyncratic


def _signed_lognormal_returns(
    sign_latent: np.ndarray, magnitude_latent: np.ndarray, *, p: float
) -> np.ndarray:
    signs = sign_latent < NORMAL.inv_cdf(p)
    magnitude = np.exp(-0.5 + magnitude_latent)
    return np.where(signs, magnitude, -magnitude)


def test_signed_lognormal_uses_independent_sign_and_magnitude_latents() -> None:
    sign_latent = np.array([[-0.5, 0.5]])
    magnitude_latent = np.array([[2.0, -1.0]])
    values = _signed_lognormal_returns(sign_latent, magnitude_latent, p=0.6)
    assert np.allclose(values, [[math.exp(1.5), -math.exp(-1.5)]], rtol=1e-12, atol=1e-12)
    changed_signs = _signed_lognormal_returns(-sign_latent, magnitude_latent, p=0.6)
    assert np.allclose(np.abs(changed_signs), np.abs(values), rtol=1e-12, atol=1e-12)


def _sharpe_samples(
    *, seed: int, repetitions: int, n: int, m: int, rho: float, mechanism: str, edge: str
) -> np.ndarray:
    """Generate one predeclared Sharpe batch in the matrix seed order."""
    rng = np.random.Generator(np.random.PCG64(seed))
    if mechanism == "gaussian":
        latent = _correlated_latents(rng, repetitions=repetitions, n=n, m=m, rho=rho)
        return latent + (0.15 if edge == "positive" else 0.0)
    sign_latent = _correlated_latents(rng, repetitions=repetitions, n=n, m=m, rho=rho)
    magnitude_latent = _correlated_latents(rng, repetitions=repetitions, n=n, m=m, rho=rho)
    return _signed_lognormal_returns(
        sign_latent, magnitude_latent, p=0.6 if edge == "positive" else 0.5
    )


def _sharpe_sample_metrics(values: np.ndarray, *, trial_count: int) -> dict[str, np.ndarray]:
    """Vectorized harness-side selected-trial metrics for bounded samples."""
    repetitions, n, _ = values.shape
    finite = np.isfinite(values).all(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        means = values.mean(axis=1)
        sd = values.std(axis=1, ddof=1) if n >= 2 else np.full_like(means, np.nan)
        sharpes = means / sd
    valid = finite & np.isfinite(sharpes) & (sd > 0.0)
    selected_index = np.argmax(np.where(valid, sharpes, -np.inf), axis=1)
    index = np.arange(repetitions)
    observed = sharpes[index, selected_index]
    with np.errstate(divide="ignore", invalid="ignore"):
        population_sd = values.std(axis=1, ddof=0)
        centred = (values - means[:, None, :]) / population_sd[:, None, :]
    skew = (centred**3).mean(axis=1)[index, selected_index]
    kurt = (centred**4).mean(axis=1)[index, selected_index]
    selected_valid = valid[index, selected_index] & np.isfinite(skew) & np.isfinite(kurt)
    bar = _expected_reference(trial_count, math.sqrt(1 / (n - 1))) if n >= 2 else None
    if bar is None:
        bar_values = np.full(repetitions, np.nan)
    else:
        bar_values = np.full(repetitions, bar)
    variance = 1.0 - skew * observed + (kurt - 1.0) * observed**2 / 4.0
    psr_valid = selected_valid & np.isfinite(variance) & (variance > 0.0)
    deflated = np.array([
        NORMAL.cdf((value - bar_value) * math.sqrt(n - 1) / math.sqrt(variance_value))
        if is_valid and bar is not None else math.nan
        for value, bar_value, variance_value, is_valid in zip(
            observed, bar_values, variance, psr_valid, strict=True
        )
    ])
    undeflated = np.array([
        NORMAL.cdf(value * math.sqrt(n - 1) / math.sqrt(variance_value)) if is_valid else math.nan
        for value, variance_value, is_valid in zip(observed, variance, psr_valid, strict=True)
    ])
    clears = np.empty(repetitions, dtype=object)
    clears[:] = None
    bar_available = selected_valid & (bar_values == bar_values)
    clears[bar_available] = observed[bar_available] > bar_values[bar_available]
    return {
        "selected_index": selected_index, "observed": _optional(observed, selected_valid),
        "skewness": _optional(skew, selected_valid), "kurtosis": _optional(kurt, selected_valid),
        "selection_bar": _optional(bar_values, selected_valid & (bar_values == bar_values)),
        "deflated": _optional(deflated, psr_valid & (bar_values == bar_values)),
        "undeflated": _optional(undeflated, psr_valid), "clears": clears,
    }


def _sharpe_rows(repetitions: int) -> list[dict[str, object]]:
    rows = []
    for n in SHARPE_N:
        for m in SHARPE_M:
            for rho in (0.0, 0.8):
                for mechanism in ("gaussian", "lognormal"):
                    for edge in ("null", "positive"):
                        counts = {"dsr_ge_95": 0, "clears_bar": 0}
                        maxima: list[float] = []
                        gaps: list[float] = []
                        for seed in SEEDS:
                            values = _sharpe_samples(
                                seed=seed, repetitions=repetitions // 10, n=n, m=m, rho=rho,
                                mechanism=mechanism, edge=edge,
                            )
                            metrics = _sharpe_sample_metrics(values, trial_count=m)
                            selected = np.asarray(metrics["observed"], dtype=float)
                            bar = np.asarray(metrics["selection_bar"], dtype=float)
                            deflated = np.asarray(metrics["deflated"], dtype=float)
                            maxima.extend(selected.tolist())
                            gaps.extend((selected - bar).tolist())
                            clears = np.asarray(metrics["clears"], dtype=bool)
                            counts["clears_bar"] += int(clears.sum())
                            counts["dsr_ge_95"] += int((deflated >= 0.95).sum())
                        rates = {
                            key: {"value": value / repetitions,
                                  "wilson95": _wilson(value, repetitions)}
                            for key, value in counts.items()
                        }
                        rows.append({
                            "n": n, "m": m, "rho": rho, "mechanism": mechanism,
                            "edge": edge, "denominator": repetitions,
                            "selected_max_sharpe_mean": float(np.mean(maxima)),
                            "expected_maximum_bar_gap_mean": float(np.mean(gaps)),
                            "rates": rates,
                        })
    return rows


def _characterize(scale: float) -> dict[str, object]:
    return {
        "significance": _significance_rows(int(2000 * scale)),
        "sharpe": _sharpe_rows(int(1000 * scale)),
    }


def test_predeclared_characterization_timing_probe() -> None:
    started = time.perf_counter()
    _characterize(0.1)
    elapsed = time.perf_counter() - started
    print(json.dumps({
        "probe_repetitions": {"significance": 200, "sharpe": 100},
        "elapsed_seconds": round(elapsed, 3), "max_rss": None,
        "linear_full_forecast_seconds": round(elapsed * 10, 3),
    }, sort_keys=True))


def _digest(data: dict[str, object]) -> dict[str, object]:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    significance = data["significance"]
    sharpe = data["sharpe"]
    significance_keys = ("coverage", "above", "crosses", "below", "unmeasurable", "adequate")
    sharpe_keys = ("dsr_ge_95", "clears_bar")
    mean_significance_rates = {
        key: float(np.mean([row["rates"][key]["value"] for row in significance]))
        for key in significance_keys
    }
    mean_sharpe_rates = {
        key: float(np.mean([row["rates"][key]["value"] for row in sharpe]))
        for key in sharpe_keys
    }
    mean_gap = float(np.mean([row["expected_maximum_bar_gap_mean"] for row in sharpe]))
    return {
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "scenarios": {"significance": len(significance), "sharpe": len(sharpe)},
        "mean_rates": {"significance": mean_significance_rates, "sharpe": mean_sharpe_rates},
        "mean_selected_max_sharpe": float(
            np.mean([row["selected_max_sharpe_mean"] for row in sharpe])
        ),
        "mean_expected_maximum_bar_gap": mean_gap,
    }


def test_predeclared_characterization_matrix_replay_and_json() -> None:
    small_a, small_b = _characterize(0.1), _characterize(0.1)
    assert small_a == small_b
    assert len(small_a["significance"]) == 8 * 2 * 2 * 3
    assert len(small_a["sharpe"]) == 3 * 4 * 2 * 2 * 2
    full = _characterize(1.0)
    rows = [*small_a["significance"], *small_a["sharpe"],
            *full["significance"], *full["sharpe"]]
    for row in rows:
        assert row["denominator"] in (200, 100, 2000, 1000)
        for measurement in row["rates"].values():
            assert measurement["wilson95"] is not None
            assert len(measurement["wilson95"]) == 2
    print(json.dumps(_digest(full), sort_keys=True, separators=(",", ":")))


def test_characterization_does_not_import_operational_surfaces() -> None:
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    imports = {
        node.module for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert {name for name in imports if name.startswith("rtb.")} == {
        "rtb.analytics.sharpe",
        "rtb.reporting.significance",
    }
