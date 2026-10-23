"""Read-only, explicitly rooted report recovery; no guessed database links."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict
from datetime import date, datetime, time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from rtb.analytics.errors import AnalyticsError
from rtb.backtest_snapshot_contract import (
    CALCULATION_VERSION,
    METRIC_DEFINITIONS,
    RICH_CALCULATION_VERSION,
    RICH_METRIC_DEFINITIONS,
    SCHEMA_VERSION,
)
from rtb.native_report import (
    BacktestReport,
    _decode_report_bytes,
    _parse_html_rows,
    parse_report_bytes,
)
from rtb.native_report_analysis import _extremes
from rtb.native_report_performance import summarize_backtest_report
from rtb.native_report_trades import (
    build_paired_trades,
    count_concurrent_same_side,
    pair_report_deals,
)
from rtb.report_archive_binding import read_binding, safe_archive_path
from rtb.report_errors import ReportParseError

MAX_BYTES = 32 * 1024 * 1024


class ReportDataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[str] = []
        self.active = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("id") == "report-data":
            self.active = True
            self.blocks.append("")

    def handle_data(self, data: str) -> None:
        if self.active:
            self.blocks[-1] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.active = False


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate report-data JSON key")
        result[key] = value
    return result


_SUMMARY_FIELDS = (
    "net_profit", "gross_profit", "gross_loss", "profit_factor",
    "return_to_max_drawdown", "trade_count", "deal_count", "max_drawdown",
    "max_drawdown_percent", "max_stagnation_days", "expected_payoff",
    "win_rate_percent", "average_win", "average_loss", "final_balance",
)
_SIGNIFICANCE_DEFINITIONS = {
    "breakeven_win_rate_percent": "breakeven_win_rate_percent",
    "confidence_high_percent": "significance_confidence_high_percent",
    "confidence_low_percent": "significance_confidence_low_percent",
    "margin_in_standard_errors": "significance_margin_in_standard_errors",
    "margin_percentage_points": "significance_margin_percentage_points",
    "observed_win_rate_percent": "observed_win_rate_percent",
    "payoff_ratio": "payoff_ratio",
    "standard_error_percentage_points": "significance_standard_error_percentage_points",
    "trade_count": "trade_count",
    "win_count": "paired_win_count",
}
_BOOLEAN_FIELDS = {
    "crosses_breakeven", "measurable", "normal_approximation_adequate",
    "is_free", "survives", "has_unchargeable_volume",
}
_COST_MODEL_UNITS = {
    "slippage_pips_per_side": "pips", "pip_value_per_lot": "account_currency_per_pip_per_lot",
    "commission_per_lot_per_order": "account_currency_per_lot_per_order",
    "declared_spread_pips": "pips", "is_free": "boolean",
}
_COST_UNITS = {
    "trade_count": "count", "total_cost": "account_currency",
    "mean_cost_per_trade": "account_currency_per_trade",
    "reported_net_profit": "account_currency", "adjusted_net_profit": "account_currency",
    "reported_expectancy": "account_currency_per_trade",
    "adjusted_expectancy": "account_currency_per_trade",
    "reported_profit_factor": "ratio", "adjusted_profit_factor": "ratio",
    "reported_win_rate_percent": "percent", "adjusted_win_rate_percent": "percent",
    "reported_payoff_ratio": "ratio", "adjusted_payoff_ratio": "ratio",
    "reported_breakeven_win_rate_percent": "percent",
    "adjusted_breakeven_win_rate_percent": "percent",
    "trades_flipped_to_loss": "count", "trades_with_unchargeable_volume": "count",
    "has_unchargeable_volume": "boolean", "expectancy_cost_share_percent": "percent",
    "survives": "boolean",
}


def _typed_metric_value(identifier: str, value: Any, unit: str) -> tuple[bool, Any]:
    """Accept only the scalar type declared by this report surface."""
    if identifier.rsplit(".", 1)[-1] in _BOOLEAN_FIELDS:
        return (isinstance(value, bool), value if isinstance(value, bool) else None)
    if value is None or isinstance(value, (str, bool)) or not finite(value):
        return False, None
    if unit == "count" and (not isinstance(value, int) or value < 0):
        return False, None
    return True, value


_EXTRA_SEMANTICS = {
    "observed_win_rate_percent": (
        "percent", "historical_report_data", "reported_significance", "paired_net_slices"
    ),
    "payoff_ratio": (
        "ratio", "historical_report_data", "reported_significance", "paired_net_slices"
    ),
}


def _semantics(identifier: str) -> tuple[str, str, str, str]:
    extra = _EXTRA_SEMANTICS.get(identifier)
    if extra is not None:
        return extra
    native_drawdown = {
        "max_drawdown": "balance_drawdown_maximal_amount",
        "max_drawdown_percent": "balance_drawdown_maximal_percent",
    }
    definition = RICH_METRIC_DEFINITIONS.get(identifier)
    if definition is not None:
        return (
            definition.unit.value,
            definition.source,
            definition.basis,
            definition.count_basis,
        )
    native = METRIC_DEFINITIONS[native_drawdown[identifier]]
    return (native.unit, native.source, native.basis, "not_applicable")
_SUMMARY_TIMES = (
    ("first_trade_at", "first_trade_at"),
    ("last_trade_at", "last_trade_at"),
    ("balance_series_starts_at", "balance_series_starts_at"),
    ("balance_series_ends_at", "balance_series_ends_at"),
)


def _metric_item(
    identifier: str, value: Any, unit: str, source: str, basis: str, population: str,
    *, present: bool = True,
) -> dict[str, Any]:
    available, typed_value = _typed_metric_value(identifier, value, unit)
    return {
        "identifier": identifier,
        "field": identifier,
        "population": population,
        "meaning": identifier,
        "value": typed_value if available else None,
        "status": "available" if available else "unavailable",
        "unit": unit,
        "source": source,
        "basis": basis,
        "formula_version": "reported_native_or_existing_summary",
        "count_basis": population,
        "sample_basis": population,
        "sample_size": None,
        "reason": (None if available else
                   "historical report contains an invalid value for this field" if present else
                   "historical report did not document this field"),
    }


def _documented_metrics(data: dict[str, Any]) -> dict[str, Any]:
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    values = [
        _metric_item(key, summary.get(key), *_semantics(key), present=key in summary)
        for key in _SUMMARY_FIELDS
    ]
    timestamps = [{
        "field": key,
        "value": summary.get(source) if isinstance(summary.get(source), str) else None,
        "status": "available" if isinstance(summary.get(source), str) else "unavailable",
        "clock": "report_timestamp_without_utc_relabeling",
        "reason": (
            None if isinstance(summary.get(source), str)
            else "historical report did not document this timestamp"
        ),
    } for key, source in _SUMMARY_TIMES]
    groups: list[dict[str, Any]] = []
    for key, label, source in (
        ("extremes", "Extremos, rachas y duración", "extremes"),
        ("significance", "Significancia descriptiva", "significance"),
    ):
        source_values = data.get(source) if isinstance(data.get(source), dict) else {}
        groups.append({
            "key": key,
            "label": label,
            "metrics": [],
        })
        if key == "significance":
            for name, value in source_values.items():
                if not isinstance(name, str):
                    continue
                if name in _BOOLEAN_FIELDS:
                    groups[-1]["metrics"].append(_metric_item(
                        f"{key}.{name}", value, "boolean", "historical_report_data",
                        "typed_conclusion", "not_applicable",
                    ))
                    continue
                identifier = _SIGNIFICANCE_DEFINITIONS.get(name)
                if identifier is not None:
                    semantics = _semantics(identifier)
                    population = (
                        "paired_net_slices"
                        if name in {"trade_count", "win_count"}
                        else semantics[3]
                    )
                    groups[-1]["metrics"].append(_metric_item(
                        f"{key}.{name}", value, semantics[0], semantics[1], semantics[2], population
                    ))
        else:
            for name, value in source_values.items():
                if isinstance(name, str) and name in RICH_METRIC_DEFINITIONS:
                    groups[-1]["metrics"].append(_metric_item(
                        f"{key}.{name}", value, *_semantics(name)
                    ))
    for key, label in (
        ("by_side", "Desglose por lado"),
        ("by_duration", "Desglose por duración"),
        ("by_weekday", "Desglose por día"),
        ("by_year", "Desglose por año"),
    ):
        rows = data.get(key) if isinstance(data.get(key), list) else []
        metrics: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            row_key = str(row.get("key", "sin-clave"))
            for field, identifier in (
                ("n", "trade_count"), ("net", "net_profit"), ("wins", "paired_win_count")
            ):
                if field in row:
                    semantics = _semantics(identifier)
                    population = "paired_net_slices" if field in {"n", "wins"} else semantics[3]
                    metrics.append(_metric_item(
                        f"{key}.{row_key}.{field}",
                        row.get(field),
                        semantics[0], semantics[1], semantics[2], population,
                    ))
        groups.append({"key": key, "label": label, "metrics": metrics})
    costs = data.get("costs") if isinstance(data.get("costs"), dict) else {}
    model = costs.get("model") if isinstance(costs.get("model"), dict) else {}
    cost_metrics = [
        _metric_item(
            f"costs.model.{name}", model[name], unit, "historical_report_data",
            "declared_cost_assumption", "not_applicable",
        ) for name, unit in _COST_MODEL_UNITS.items() if name in model
    ]
    cost_metrics.extend(
        _metric_item(
            f"costs.{name}", costs[name], unit, "historical_report_data",
            "reported_tester_net" if name.startswith("reported_") else
            "hypothetical_slippage_adjustment" if name.startswith("adjusted_") else
            "declared_cost_adjustment",
            "paired_net_slices" if name != "trade_count" else "trades",
        ) for name, unit in _COST_UNITS.items() if name in costs
    )
    groups.append({"key": "costs", "label": "Costes declarados", "metrics": cost_metrics})
    trade_records = []
    for trade in data.get("trades", []) if isinstance(data.get("trades"), list) else []:
        if not isinstance(trade, dict):
            continue
        trade_records.append({key: trade.get(key) for key in (
            "number", "side", "entry_time", "exit_time", "hold_days", "gross", "net",
            "commission", "swap", "volume", "is_orphan"
        ) if key in trade})
    histogram = data.get("histogram") if isinstance(data.get("histogram"), list) else []
    breakdowns = {
        key: data.get(key)
        for key in ("monthly", "by_side", "by_duration", "by_weekday", "by_year")
        if data.get(key) is not None
    }
    return {
        "available": True,
        "summary": {
            "available": True, "values": values, "timestamps": timestamps,
            "time_context": {
                "clock": "report_timestamp_without_utc_relabeling",
                "window_status": "available",
                "window_from": data.get("identity", {}).get("window_from"),
                "window_to": data.get("identity", {}).get("window_to"),
                "window_reason": "copied from the report identity",
            },
        },
        "groups": groups,
        "records": {"trades": trade_records, "histogram": histogram, "breakdowns": breakdowns},
        "availability": {"costs": "available" if any(
            metric["status"] == "available" for metric in cost_metrics
        ) else "unavailable"},
    }


def confined(root: Path, *parts: str) -> Path:
    base = root.resolve()
    target = base.joinpath(*parts).resolve()
    target.relative_to(base)
    return target


def read_bytes(path: Path) -> bytes:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("report exceeds bounded reader size")
    raw = path.read_bytes()
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("report is empty or oversized")
    return raw


def finite(value: object) -> bool:
    try:
        return (
            isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        )
    except OverflowError:
        return False


def finite_json_number(value: str) -> float | int:
    parsed = float(value) if any(marker in value for marker in ".eE") else int(value)
    if not finite(parsed):
        raise ValueError("non-finite or oversized JSON number")
    return parsed


def _parse_report_time(
    value: Any, *, label: str, upper_date_is_inclusive: bool = False
) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{label} is not a timestamp")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        parsed_date = date.fromisoformat(value)
        return datetime.combine(
            parsed_date,
            time.max if upper_date_is_inclusive else time.min,
        )
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None and parsed.utcoffset() is None:
        raise ValueError(f"{label} has an invalid timezone")
    return parsed


def opened_operation_count(
    snapshot: object, *, candidate_id: str, role: str,
) -> dict[str, Any]:
    """Count evidenced position births, never closing rows or current positions."""
    absent = {
        "status": "unavailable", "value": None, "role": role,
        "count_basis": "opening_position_lifecycles",
        "reason": "opening_lifecycle_evidence_unavailable",
    }
    if not isinstance(snapshot, dict) or snapshot.get("available") is not True:
        return absent
    identity = snapshot.get("identity")
    if (not isinstance(identity, dict)
            or identity.get("candidate_id") != candidate_id or identity.get("role") != role
            or not isinstance(identity.get("run_identity"), str) or not identity["run_identity"]
            or type(identity.get("schema_version")) is not int
            or identity.get("schema_version") != SCHEMA_VERSION
            or identity.get("calculation_version") != CALCULATION_VERSION
            or identity.get("rich_calculation_version") != RICH_CALCULATION_VERSION):
        return absent
    groups = snapshot.get("groups")
    if not isinstance(groups, list):
        return absent
    metrics = [
        metric for group in groups if isinstance(group, dict)
        for metric in (group.get("metrics") if isinstance(group.get("metrics"), list) else [])
        if isinstance(metric, dict)
    ]
    counts = []
    for identifier in ("completed_trade_count", "incomplete_trade_count"):
        matches = [metric for metric in metrics if metric.get("identifier") == identifier]
        if len(matches) != 1:
            return absent
        metric, definition = matches[0], METRIC_DEFINITIONS[identifier]
        value = metric.get("value")
        if (metric.get("status") != "available" or type(value) is not int
                or not 0 <= value <= 2**53 - 1 or metric.get("unit") != definition.unit
                or metric.get("source") != definition.source
                or metric.get("basis") != definition.basis
                or metric.get("count_basis") != definition.count_basis
                or metric.get("formula_version") != definition.algorithm
                or metric.get("window_basis") != "full_report_window"):
            return absent
        counts.append(value)
    total = sum(counts)
    if total > 2**53 - 1:
        return absent
    return {**absent, "status": "available", "value": total, "reason": None,
            "candidate_id": candidate_id, "run_identity": identity.get("run_identity")}


def _historical_openings(data: dict[str, Any], binding: object) -> dict[str, Any]:
    identity = data.get("identity", {})
    role = {"in-sample": "initial_is", "out-of-sample": "final_oos"}.get(identity.get("stage"))
    unavailable = opened_operation_count(None, candidate_id=identity.get("candidate_id"), role=role)
    block = data.get("role_snapshot")
    if (not isinstance(binding, dict) or not isinstance(block, dict)
            or block.get("available") is not True):
        return unavailable
    entry = block.get("entry")
    if not isinstance(entry, dict) or not isinstance(entry.get("snapshot"), dict):
        return unavailable
    snapshot = entry["snapshot"]
    own = snapshot.get("identity")
    if (not isinstance(own, dict) or entry.get("role") != role or binding.get("role") != role
            or entry.get("stage") != identity.get("stage")
            or own.get("stage") != identity.get("stage")
            or entry.get("scoped_candidate_id") != identity.get("candidate_id")):
        return unavailable
    for field in ("run_identity", "attempt_identity"):
        if own.get(field) != entry.get(field) or entry.get(field) != binding.get(field):
            return unavailable
    context = snapshot.get("context")
    if not isinstance(context, dict):
        return unavailable
    for field, reported in (("report_window_start", "window_from"),
                            ("report_window_end", "window_to")):
        fact = context.get(field)
        if (not isinstance(fact, dict) or fact.get("status") != "available"
                or fact.get("value") != identity.get(reported)):
            return unavailable
    # The report's byte/identity binding is not upgraded to execution authentication.
    return opened_operation_count(snapshot, candidate_id=identity["candidate_id"], role=role)


def historical_report(root: Path | None, expected: dict[str, Any]) -> dict[str, Any]:
    """Read one identity-matched HTML report without authenticating an execution.

    The report-data block is a documented historical artifact.  It may enrich the
    existing role view, but it never supplies an execution key, model or receipt and
    therefore never replaces a persisted professional run.
    """
    absent = {
        "available": False,
        "unavailable_reason": "identity-bound historical report is unavailable",
    }
    if root is None or not isinstance(expected, dict):
        return absent
    try:
        candidate = expected.get("candidate_id")
        stage = expected.get("stage")
        if not isinstance(candidate, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", candidate):
            return absent
        if stage not in {"in-sample", "out-of-sample"}:
            return absent
        directory = root / "reports" / candidate
        safe_archive_path(root, directory)
        matches = []
        for path in sorted(directory.glob(f"{stage}-*.html")):
            safe_archive_path(root, path)
            path = confined(root, str(path.relative_to(root)))
            raw = read_bytes(path)
            binding = read_binding(root / "reports", path, raw)
            bound_identity = binding["identity"] if binding is not None else None
            proven_foreign = bool(bound_identity and any(
                value is not None and expected.get(key) is not None and value != expected[key]
                for key, value in bound_identity.items() if key in expected
            ))
            parser = ReportDataParser()
            if proven_foreign:
                # Classify readable identity without letting unrelated nonfinite
                # numeric fields hide a contradiction with the byte binding.
                number = object()
                try:
                    parser.feed(raw.decode("utf-8-sig"))
                    if len(parser.blocks) != 1:
                        continue
                    preview = json.loads(
                        parser.blocks[0], object_pairs_hook=_reject_duplicate_keys,
                        parse_float=lambda _, marker=number: marker,
                        parse_int=lambda _, marker=number: marker,
                        parse_constant=lambda _, marker=number: marker,
                    )
                except (UnicodeDecodeError, ValueError, TypeError, IndexError):
                    continue  # Genuinely unreadable foreign report, byte-bound elsewhere.
                embedded = preview.get("identity") if isinstance(preview, dict) else None
                if not isinstance(embedded, dict):
                    continue
                if any(embedded.get(key) != value for key, value in bound_identity.items()):
                    return absent
                continue
            try:
                parser.feed(raw.decode("utf-8-sig"))
                if len(parser.blocks) != 1:
                    return absent
                data = json.loads(
                    parser.blocks[0],
                    object_pairs_hook=_reject_duplicate_keys,
                    parse_float=finite_json_number,
                    parse_int=finite_json_number,
                    parse_constant=lambda value: float(value),
                )
            except (UnicodeDecodeError, ValueError, TypeError, IndexError):
                return absent
            if not isinstance(data, dict) or not isinstance(data.get("identity"), dict):
                return absent
            identity = data["identity"]
            if bound_identity is not None and any(
                identity.get(key) != value for key, value in bound_identity.items()
            ):
                return absent
            if any(identity.get(key) != value for key, value in expected.items()):
                continue
            summary, curve = data.get("summary"), data.get("curve")
            if not isinstance(summary, dict) or not isinstance(curve, list) or not curve:
                return absent
            window_from = _parse_report_time(identity.get("window_from"), label="window_from")
            window_to = _parse_report_time(
                identity.get("window_to"),
                label="window_to",
                upper_date_is_inclusive=True,
            )
            if window_from > window_to:
                return absent
            samples = []
            previous = None
            for point in curve:
                if not isinstance(point, list) or len(point) != 3 or not isinstance(point[0], str):
                    return absent
                if not finite(point[1]) or not finite(point[2]):
                    return absent
                instant = _parse_report_time(point[0], label="curve sample")
                if (instant.tzinfo is not None) != (window_from.tzinfo is not None):
                    return absent
                if instant < window_from or instant > window_to:
                    return absent
                if previous is not None and instant < previous:
                    return absent
                previous = instant
                samples.append({"time_utc": point[0], "balance": point[1], "drawdown": point[2]})
            initial = (
                identity.get("deposit")
                if finite(identity.get("deposit"))
                else samples[0]["balance"]
            )
            if (
                samples[0]["balance"] != initial
                or samples[-1]["balance"] != summary.get("final_balance")
            ):
                return absent
            metric_keys = {
                "total_net_profit": "net_profit", "total_trades": "trade_count",
                "gross_profit": "gross_profit", "gross_loss": "gross_loss",
                "profit_factor": "profit_factor", "expected_payoff": "expected_payoff",
                "max_drawdown": "max_drawdown", "max_drawdown_percent": "max_drawdown_percent",
                "return_to_max_drawdown": "return_to_max_drawdown",
                "final_balance": "final_balance",
            }
            metrics = {}
            for target, source in metric_keys.items():
                unit, _, _, _ = _semantics(source)
                available, typed_value = _typed_metric_value(target, summary.get(source), unit)
                metrics[target] = typed_value if available else None
            matches.append({
                "available": True,
                "label": (
                    "IS histórico documentado"
                    if stage == "in-sample" else "OOS histórico documentado"
                ),
                "kind": (
                    "historical_reported_is"
                    if stage == "in-sample" else "historical_reported_oos"
                ),
                "backtest_id": None,
                "model": None,
                "authentication": {"status": "recorded_only", "available": False},
                "curve_authentication": {"status": "artifact_identity_only", "available": True},
                "receipt_context": {"available": False},
                "metrics": metrics,
                "balance": {"available": True, "kind": "realized_balance", "samples": samples},
                "capital": {
                    "available": True, "initial": initial,
                    "at_utc": samples[0]["time_utc"],
                    "source": (
                        "reported_deposit"
                        if finite(identity.get("deposit"))
                        else "first_recorded_curve_sample"
                    ),
                },
                "window": {
                    "from_utc": identity.get("window_from"),
                    "to_utc": identity.get("window_to"),
                    "clock": "historical_report_timestamp_as_recorded",
                    "timezone_status": "unknown",
                },
                "currency": {
                    "status": "unknown",
                    "value": None,
                    "reason": "historical report does not declare currency",
                },
                "documented_metrics": _documented_metrics(data),
                "opened_operations": _historical_openings(data, binding),
                "artifact_provenance": {
                    "kind": "candidate_identity_bound_historical_report",
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "identity": identity,
                    "execution_key_available": False,
                    "limitation": (
                        "Identidad y bytes del informe; no es un recibo de "
                        "ejecución autenticado ni un enlace de backtest."
                    ),
                },
            })
        return matches[0] if len(matches) == 1 else absent
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return absent


def run_scalar_detail(metrics: dict[str, Any]) -> dict[str, Any]:
    """One scalar display mapping for resolved recorded runs and verified archives.

    No pairing, new statistic, authentication or persistence happens here. Native
    MT5 counts are not closing slices or completed lifecycles. The caller attaches
    its resolved source/role identity separately; this mapping grants no authority.
    """
    fields = (
        ("net_profit", "total_net_profit"), ("gross_profit", "gross_profit"),
        ("gross_loss", "gross_loss"), ("profit_factor", "profit_factor"),
        ("expected_payoff", "expected_payoff"), ("max_drawdown", "max_drawdown"),
        ("max_drawdown_percent", "max_drawdown_percent"),
        ("return_to_max_drawdown", "return_to_max_drawdown"), ("final_balance", "final_balance"),
        ("max_stagnation_days", None), ("win_rate_percent", None),
        ("average_win", None), ("average_loss", None),
    )
    values = []
    for field, key in fields:
        unit = _semantics(field)[0]
        derived = field in {"return_to_max_drawdown", "final_balance"}
        item = _metric_item(
            field, metrics.get(key) if key else None, unit,
            "rtb_derived" if derived else "native_mt5",
            "existing_run_projection" if derived else "native_report_summary", "not_applicable",
        )
        if item["status"] != "available":
            item["reason"] = (
                "La ejecución no aporta este análisis; no se reconstruye ni se sustituye por cero."
            )
        values.append(item)
    for field, key, population in (
        ("native_total_trades", "total_trades", "native_mt5_trades"),
        ("native_total_deals", "total_deals", "native_mt5_deals"),
    ):
        item = _metric_item(
            field, metrics.get(key), "count", "native_mt5", "native_report_summary", population,
        )
        if item["status"] != "available":
            item["reason"] = "El informe nativo no documenta este recuento."
        values.append(item)
    return {
        "available": True,
        "summary": {"available": True, "values": values, "timestamps": []},
        "groups": [],
    }


def archived_selected_report(
    root: Path | None,
    attempt: dict[str, Any],
    context: dict[str, Any],
    outcome: dict[str, Any],
    *,
    symbol: str,
) -> BacktestReport | None:
    """The caller first authenticates the selected candidate/stage/receipt context."""
    if (
        root is None
        or not context.get("available")
        or not re.fullmatch(r"[0-9a-f]{64}", str(attempt.get("attempt_id", "")))
    ):
        return None
    try:
        path = confined(root, "tester_jobs", "professional", attempt["attempt_id"], "report.htm")
        raw = read_bytes(path)
        digest = hashlib.sha256(raw).hexdigest()
        if (
            digest != context.get("report_sha256")
            or digest != outcome.get("report_sha256")
            or outcome.get("accepted") is not True
            or outcome.get("status") != "completed"
        ):
            return None
        rows = _parse_html_rows(_decode_report_bytes(raw, path=path), path=path)
        cells = [cell for row in rows for cell in row]
        settings = {row[0]: row[1] for row in rows if len(row) == 2 and row[0]}
        if (
            settings.get("Symbol:") != symbol
            or f"InpAttestationAttemptId={attempt['attempt_id']}" not in cells
        ):
            return None
        window = context["effective_window"]
        period = attempt["identity"]["requested_period"]
        start = window["from_utc"][:10].replace("-", ".")
        end = window["to_utc"][:10].replace("-", ".")
        expected_period = f"{period} ({start} - {end})"
        if settings.get("Period:") != expected_period:
            return None
        for key, value in context["effective_parameters"].items():
            values = [cell.split("=", 1)[1] for cell in cells if cell.startswith(key + "=")]
            if len(values) != 1:
                return None
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if float(values[0]) != value:
                    return None
            elif values[0].lower() != str(value).lower():
                return None
        report = parse_report_bytes(raw)
        if (
            report.metrics.total_net_profit != outcome.get("net_profit")
            or report.metrics.total_trades != outcome.get("total_trades")
            or report.metrics.max_drawdown != outcome.get("max_drawdown")
            or report.opening_balance != context.get("capital")
        ):
            return None
        return report
    except OSError, ValueError, TypeError, KeyError, IndexError, ReportParseError:
        return None


def archived_run_detail(report: BacktestReport, metrics: dict[str, Any]) -> dict[str, Any]:
    """Read-only analysis of the already admitted OWN native archive, not a snapshot.

    The caller retains the receipt/hash/attempt admission and attaches its role.
    Gross closing-deal summary and net paired slices use the same pure helpers
    as reporting; rejected pairing never acquires plausible net-slice values.
    Invalid summary inputs retain the existing scalars rather than losing the run.
    """
    detail = run_scalar_detail(metrics)
    try:
        summary = asdict(summarize_backtest_report(report))
    except (AnalyticsError, ValueError):
        summary = None
    if summary is not None:
        native_counts = [v for v in detail["summary"]["values"]
                         if v["field"].startswith("native_total_")]
        values = [_metric_item(key, summary[key], *_semantics(key)) for key in _SUMMARY_FIELDS]
        for item in values:
            definition = RICH_METRIC_DEFINITIONS.get(item["field"])
            if definition is not None:
                item["formula_version"] = definition.formula_version
            if item["status"] != "available":
                item["reason"] = "own native archive does not support this summary value"
        detail["summary"]["values"] = values + native_counts
        detail["summary"]["timestamps"] = [{
            "field": key, "value": summary[key].isoformat() if summary[key] else None,
            "status": "available" if summary[key] else "unavailable",
            "clock": "broker_server_naive_unknown_offset",
        } for key, _ in _SUMMARY_TIMES]
    pairing = pair_report_deals(report)
    trades = build_paired_trades(report, pairing)
    extremes = asdict(_extremes(trades))
    paired_values = [
        _metric_item(
            f"extremes.{key}", value if pairing.pairing_ok and trades else None, *_semantics(key)
        )
        for key, value in extremes.items()
    ]
    paired_values.append(_metric_item(
        "paired_win_count",
        sum(trade.net > 0 for trade in trades) if pairing.pairing_ok and trades else None,
        *_semantics("paired_win_count"),
    ))
    for item in paired_values:
        key = item["identifier"].removeprefix("extremes.")
        item["formula_version"] = RICH_METRIC_DEFINITIONS[key].formula_version
        if item["status"] != "available":
            item["reason"] = ("ambiguous_pairing_attribution" if not pairing.pairing_ok
                              else "own native archive has no matching paired sample")
    detail["groups"] = [{"key": "extremes", "label": "Extremos, rachas y duración",
                         "metrics": paired_values}]
    detail["integrity"] = {
        "pairing_ok": pairing.pairing_ok,
        "ambiguous_deal_count": pairing.ambiguous_deal_count,
        "concurrent_same_side_closes": count_concurrent_same_side(report),
        "limitation": "paired slices use FIFO; the native report carries no position identity",
    }
    return detail
