"""Storage-safe authority for persisted execution profiles.

No tester, process, or MT5 import is permitted here. The API consumes these
primitives directly; execution code adapts them to ``TesterExecutionProfile``.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime

from rtb.broker_clock import BrokerClock
from rtb.evaluation_dataset import EvaluationDatasetError, parse_evaluation_dataset_manifest

V1_FIELDS = frozenset(
    (
        "schema_version model deposit currency leverage terminal_id terminal_build tester_agent "
        "broker data_server account_mode symbol symbol_suffix symbol_digits point contract_size "
        "volume_min volume_max volume_step stops_level_points freeze_level_points spread_points "
        "commission_per_lot swap_long swap_short slippage_points sessions timezone "
        "dataset_snapshot_json dataset_sha256"
    ).split()
)
V2_FIELDS = (V1_FIELDS - {"timezone"}) | {"broker_clock"}
DECLARED_FIELDS = frozenset(
    (
        "model deposit tester_agent commission_per_lot slippage_points sessions timezone "
        "broker_clock dataset_snapshot_json dataset_sha256"
    ).split()
)
DATASET_FIELDS = frozenset({"dataset_snapshot_json", "dataset_sha256"})
CORRECTABLE_OBSERVED_FIELDS = frozenset(
    (
        "currency leverage terminal_build broker data_server account_mode symbol symbol_suffix "
        "symbol_digits point contract_size volume_min volume_max volume_step stops_level_points "
        "freeze_level_points spread_points swap_long swap_short"
    ).split()
)
# Optional native symbol facts (T3a). They are CURRENT observations of the
# terminal's symbol properties, never historical conversion evidence, and they
# are observed-only: not declared, not operator-correctable. An absent fact is
# omitted from every canonical form, so older profiles keep their identity.
# `currency_conversion_route` (FX4a) is the FX1-resolved route (one or two
# instruments) observed from the broker's symbol catalog when the profit and
# account currencies differ: route metadata, never proof of historical ticks.
NATIVE_COST_FACT_FIELDS = (
    "trade_calc_mode", "currency_profit", "currency_margin", "swap_mode", "swap_rollover3days",
    "currency_conversion_route",
)
CONVERSION_ROUTE_FIELD = "currency_conversion_route"
# The numeric values published by the MetaTrader5 Python package (5.0.6090) for
# ENUM_SYMBOL_CALC_MODE, ENUM_SYMBOL_SWAP_MODE and ENUM_DAY_OF_WEEK. Values
# outside these sets are unsupported here and are left missing at capture.
SYMBOL_CALC_MODES = frozenset({0, 1, 2, 3, 4, 5, 32, 33, 34, 36, 37, 38, 39, 64})
SYMBOL_SWAP_MODES = frozenset(range(9))
DAYS_OF_WEEK = frozenset(range(7))
_NATIVE_ENUMS = {
    "trade_calc_mode": SYMBOL_CALC_MODES,
    "swap_mode": SYMBOL_SWAP_MODES,
    "swap_rollover3days": DAYS_OF_WEEK,
}


def validate_native_cost_fact(name: str, value: object) -> None:
    """Refuse a malformed or unsupported native cost fact.

    The conversion route is checked structurally here; whether it connects the
    profile's own currencies needs the whole profile (`validate_conversion_route`).
    """
    if name == CONVERSION_ROUTE_FIELD:
        from rtb.robustness.conversion import ConversionEvidenceError, parse_route_capability

        try:
            parse_route_capability(value)
        except ConversionEvidenceError as exc:
            raise ValueError(f"{name} is malformed: {exc}") from exc
        return
    if name in {"currency_profit", "currency_margin"}:
        _text(name, value)
        if value != str(value).upper():
            raise ValueError("currency_profit must be uppercase")
        return
    if type(value) is not int or value not in _NATIVE_ENUMS[name]:
        raise ValueError(f"{name} must be a supported native MetaTrader5 enumeration value")


def validate_conversion_route(values: Mapping[str, object]) -> None:
    """Refuse a route that is not the resolved route between the profile's currencies.

    No-op when the profile carries no route. The route needs an observed profit
    currency different from the account currency, and must be exactly what the
    shared FX1 resolver chooses from its own instruments.
    """
    if CONVERSION_ROUTE_FIELD not in values:
        return
    from rtb.robustness.conversion import ConversionEvidenceError, validate_route_capability

    profit, account = values.get("currency_profit"), values.get("currency")
    if not isinstance(profit, str) or not isinstance(account, str):
        raise ValueError(f"{CONVERSION_ROUTE_FIELD} needs observed profit and account currencies")
    try:
        validate_route_capability(
            values[CONVERSION_ROUTE_FIELD], profit_currency=profit, account_currency=account,
            profile_symbol=str(values.get("symbol")),
            preferred_suffix=str(values.get("symbol_suffix", "")),
        )
    except ConversionEvidenceError as exc:
        raise ValueError(f"{CONVERSION_ROUTE_FIELD} is invalid: {exc}") from exc


PROVENANCE_KEYS = frozenset(
    {"value", "source_kind", "source_identity", "captured_at", "verification"}
)


def _text(name: str, value: object) -> None:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{name} must be non-empty and have no surrounding whitespace")


def _finite(name: str, value: object, *, minimum: float | None = None) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")


def _utc(value: object) -> bool:
    if not isinstance(value, str) or not value or value.strip() != value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() == UTC.utcoffset(parsed)


def canonical_json(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def validate_runtime_profile_values(values: Mapping[str, object]) -> None:
    """Validate the canonical runtime profile shape without importing tester."""
    expected = V1_FIELDS if "timezone" in values else V2_FIELDS
    if "commondata_path" in values:
        expected = expected | {"commondata_path"}
        _text("commondata_path", values["commondata_path"])
    for name in NATIVE_COST_FACT_FIELDS:
        if name in values:
            expected = expected | {name}
            validate_native_cost_fact(name, values[name])
    if set(values) != expected or values.get("schema_version") != 1:
        raise ValueError("schema_version must be 1 with exact canonical profile fields")
    if type(values.get("model")) is not int or values["model"] not in {0, 1, 2, 4}:
        raise ValueError("model must be one of MT5 models 0, 1, 2, or 4")
    if "timezone" in values:
        _text("timezone", values["timezone"])
    else:
        clock = values.get("broker_clock")
        if not isinstance(clock, dict):
            raise ValueError("profile must declare exactly one of timezone or broker_clock")
        BrokerClock.from_mapping(clock)
    _finite("deposit", values["deposit"], minimum=0.01)
    for name in ("leverage", "terminal_build"):
        if type(values[name]) is not int or values[name] <= 0:
            raise ValueError(f"{name} must be a positive integer")
    if values["account_mode"] not in {"netting", "hedging"}:
        raise ValueError("account_mode must be 'netting' or 'hedging'")
    for name in (
        "currency",
        "terminal_id",
        "tester_agent",
        "broker",
        "data_server",
        "symbol",
        "dataset_snapshot_json",
    ):
        _text(name, values[name])
    if values["currency"] != str(values["currency"]).upper():
        raise ValueError("currency must be uppercase")
    suffix = values["symbol_suffix"]
    if not isinstance(suffix, str) or (suffix and not str(values["symbol"]).endswith(suffix)):
        raise ValueError("symbol must end with symbol_suffix")
    for name in ("symbol_digits", "stops_level_points", "freeze_level_points"):
        if type(values[name]) is not int or values[name] < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    for name in ("point", "contract_size", "volume_min", "volume_max", "volume_step"):
        _finite(name, values[name], minimum=1e-12)
    if values["volume_max"] < values["volume_min"]:
        raise ValueError("volume_max must be >= volume_min")
    for name in ("spread_points", "commission_per_lot", "slippage_points"):
        _finite(name, values[name], minimum=0.0)
    for name in ("swap_long", "swap_short"):
        _finite(name, values[name])
    sessions = values["sessions"]
    if not isinstance(sessions, (list, tuple)) or not sessions:
        raise ValueError("sessions must contain at least one declared session")
    for item in sessions:
        _text("sessions entry", item)
    snapshot = values["dataset_snapshot_json"]
    assert isinstance(snapshot, str)
    try:
        json.loads(snapshot)
    except json.JSONDecodeError as exc:
        raise ValueError("dataset_snapshot_json must be valid JSON") from exc
    if values["dataset_sha256"] != hashlib.sha256(snapshot.encode()).hexdigest():
        raise ValueError("dataset_sha256 must match the exact dataset_snapshot_json bytes")
    validate_conversion_route(values)


def validate_v2_profile_identity(model: object, payload: object) -> dict[str, object]:
    """Validate the v2 provenance envelope and return its runtime values."""
    if (
        type(model) is not int
        or model != 4
        or not isinstance(payload, dict)
        or "schema_version" not in payload
    ):
        raise ValueError("profile_json v2 authority requires MT5 Model 4")
    if any(
        not isinstance(field, dict) or set(field) != PROVENANCE_KEYS
        for field in payload.values()
    ):
        raise ValueError("profile_json v2 must contain canonical provenance fields")
    expected = V2_FIELDS if "broker_clock" in payload else V1_FIELDS
    if "commondata_path" in payload:
        expected = expected | {"commondata_path"}
    expected = expected | (set(NATIVE_COST_FACT_FIELDS) & set(payload))
    if payload["schema_version"]["value"] != 1 or set(payload) != expected:
        raise ValueError("profile_json v2 must contain the exact canonical profile fields")
    values = {name: field["value"] for name, field in payload.items()}
    if values["model"] != 4 or type(values["model"]) is not int:
        raise ValueError("profile_json v2 Model 4 disagrees with its envelope")
    validate_runtime_profile_values(values)
    terminal_id = values["terminal_id"]
    assert isinstance(terminal_id, str)
    for name, field in payload.items():
        source_identity = field["source_identity"]
        if (
            not isinstance(source_identity, str)
            or not source_identity
            or source_identity.strip() != source_identity
            or not _utc(field["captured_at"])
        ):
            raise ValueError(f"profile_json v2 field {name!r} has invalid provenance")
        observed = (
            field["source_kind"] == "observed"
            and source_identity == terminal_id
            and field["verification"] == "verified"
        )
        declared = (
            field["source_kind"] == "declared" and field["verification"] == "verified"
        )
        corrected = (
            name in CORRECTABLE_OBSERVED_FIELDS
            and field["source_kind"] == "declared"
            and field["verification"] == "operator-corrected"
        )
        valid = (
            (name in DATASET_FIELDS and observed)
            or (name in DECLARED_FIELDS and declared)
            or (name not in DECLARED_FIELDS and observed)
            or corrected
        )
        if not valid:
            raise ValueError(f"profile_json v2 field {name!r} has invalid provenance semantics")
    return values


def valid_v2_profile_record(
    *, schema_version: object, model: object, profile_json: object, profile_sha256: object
) -> bool:
    if schema_version != 2:
        return True
    if (
        not isinstance(profile_json, str)
        or not isinstance(profile_sha256, str)
        or hashlib.sha256(profile_json.encode()).hexdigest() != profile_sha256
    ):
        return False
    try:
        payload = json.loads(profile_json)
        if canonical_json(payload) != profile_json:
            return False
        validate_v2_profile_identity(model, payload)
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    return True


def require_professionally_eligible(
    *,
    schema_version: object,
    model: object,
    profile_json: object,
    profile_sha256: object,
    symbol: str | None = None,
    period: str | None = None,
    windows: Iterable[tuple[str, str]] | None = None,
) -> None:
    """Raise the exact profile or campaign-scope diagnostic for a v2 profile.

    This is deliberately storage-safe so API compatibility projections retain
    actionable diagnostics without importing the tester package.
    """
    if schema_version != 2 or not valid_v2_profile_record(
        schema_version=schema_version,
        model=model,
        profile_json=profile_json,
        profile_sha256=profile_sha256,
    ):
        raise ValueError("stored profile is not a valid schema-v2 Model-4 provenance record")
    assert isinstance(profile_json, str)
    payload = json.loads(profile_json)
    values = validate_v2_profile_identity(model, payload)
    manifest = parse_evaluation_dataset_manifest(values["dataset_snapshot_json"], decisive=True)
    if manifest.symbol_contract_sha256 != canonical_symbol_contract_sha256(values):
        raise ValueError("evaluation dataset symbol contract differs from the tester profile")
    expected = (
        ("terminal", None, manifest.terminal_id),
        ("terminal build", None, manifest.terminal_build),
        ("symbol", symbol.casefold() if symbol is not None else None, manifest.symbol),
        ("period", period, manifest.period),
    )
    for label, wanted, actual in expected:
        if wanted is not None and wanted != actual:
            raise ValueError(f"evaluation dataset {label} differs from required campaign scope")
    if windows is not None:
        actual_windows = {(item.start_utc, item.end_utc) for item in manifest.windows}
        if actual_windows != set(windows):
            raise ValueError("evaluation dataset windows differ from required campaign scope")


def profile_is_professionally_eligible(
    *,
    schema_version: object,
    model: object,
    profile_json: object,
    profile_sha256: object,
    symbol: str | None = None,
    period: str | None = None,
    windows: Iterable[tuple[str, str]] | None = None,
) -> bool:
    """Return whether persisted bytes authorize a professional Model-4 run."""
    try:
        require_professionally_eligible(
            schema_version=schema_version,
            model=model,
            profile_json=profile_json,
            profile_sha256=profile_sha256,
            symbol=symbol,
            period=period,
            windows=windows,
        )
    except (EvaluationDatasetError, TypeError, ValueError, json.JSONDecodeError):
        return False
    return True


def symbol_contract_sha256(
    *,
    name: object,
    digits: object,
    point: object,
    trade_contract_size: object,
    volume_min: object,
    volume_max: object,
    volume_step: object,
    trade_stops_level: object,
    trade_freeze_level: object,
) -> str:
    """Hash the canonical MT5 symbol-contract facts."""
    return hashlib.sha256(
        canonical_json(
            {
                "name": name,
                "digits": digits,
                "point": point,
                "trade_contract_size": trade_contract_size,
                "volume_min": volume_min,
                "volume_max": volume_max,
                "volume_step": volume_step,
                "trade_stops_level": trade_stops_level,
                "trade_freeze_level": trade_freeze_level,
            }
        ).encode()
    ).hexdigest()


def canonical_symbol_contract_sha256(values: Mapping[str, object]) -> str:
    return symbol_contract_sha256(
        name=values["symbol"],
        digits=values["symbol_digits"],
        point=values["point"],
        trade_contract_size=values["contract_size"],
        volume_min=values["volume_min"],
        volume_max=values["volume_max"],
        volume_step=values["volume_step"],
        trade_stops_level=values["stops_level_points"],
        trade_freeze_level=values["freeze_level_points"],
    )
