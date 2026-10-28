"""Stdlib-only, storage-safe validation of canonical persisted execution receipts.

This module deliberately validates only JSON-visible receipt bindings.  Tester
manifest-window and owned-process artifact semantics stay in ``rtb.tester``.
"""
# ruff: noqa: E501

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rtb.execution_receipt import (
    canonical_json,
    canonical_sha256,
    parse_canonical_object,
    parse_canonical_utc,
    valid_sha256,
)
from rtb.storage.profile_authority import (
    NATIVE_COST_FACT_FIELDS,
    validate_conversion_route,
    validate_native_cost_fact,
)

_RECEIPT_FIELDS = frozenset({"schema_version", "requested_profile_json", "requested_profile_sha256", "effective", "dataset", "report_sha256", "recorded_at_utc", "reservation_identity", "post_run_evidence"})
_EFFECTIVE_FIELDS = frozenset({"model", "deposit", "currency", "leverage", "terminal_id", "terminal_build", "tester_agent", "broker", "data_server", "account_mode", "symbol", "symbol_suffix", "symbol_digits", "point", "contract_size", "volume_min", "volume_max", "volume_step", "stops_level_points", "freeze_level_points", "spread_points", "commission_per_lot", "swap_long", "swap_short", "slippage_points", "sessions", "timezone"})
_PROFILE_FIELDS = _EFFECTIVE_FIELDS - {"timezone"} | {"schema_version", "timezone", "dataset_snapshot_json", "dataset_sha256"}
_PROFILE_CLOCK_FIELDS = _EFFECTIVE_FIELDS - {"timezone"} | {"schema_version", "broker_clock", "dataset_snapshot_json", "dataset_sha256"}
_DATASET_FIELDS = frozenset({"pinned_sha256", "pre_run_sha256", "consumed_sha256", "post_run_sha256", "window_from_utc", "window_to_utc", "pinned_window_sha256", "pinned_count", "pre_run_count", "consumed_count", "post_run_count"})
_RESERVATION_BASE_FIELDS = frozenset({"candidate_id", "code_sha256", "requested_profile_sha256", "terminal_id", "terminal_build", "dataset_sha256", "model", "requested_period", "requested_parameters_json", "requested_window_from_utc", "requested_window_to_utc", "attempt_nonce"})
_RESERVATION_PROFILE_FIELDS = frozenset({"campaign_id", "design_sha256", "campaign_profile_sha256", "causal_authority_sha256"})
_RESERVATION_GENERATION_FIELDS = frozenset({"generation_attempt_id", "generation_seed_sha256", "attestation_plan_sha256"})
_POST_BASE_FIELDS = frozenset({"reservation_sha256", "terminal_id", "terminal_build", "dataset_sha256", "model", "actual_period", "effective_parameters_json", "actual_window_from_utc", "actual_window_to_utc", "report_sha256"})
_POST_CAUSAL_FIELDS = frozenset({"causal_authority_sha256"})
_POST_STREAM_FIELDS = frozenset({"delivered_stream_count", "delivered_stream_sha256", "frame_sha256"})
_POST_OWNED_FIELDS = frozenset({"spawn_origin_json", "artifact_evidence_json", "owned_composite_sha256"})

_INT_PROFILE_FIELDS = frozenset({"schema_version", "model", "leverage", "terminal_build", "symbol_digits", "stops_level_points", "freeze_level_points"})
_FLOAT_PROFILE_FIELDS = frozenset({"deposit", "point", "contract_size", "volume_min", "volume_max", "volume_step", "spread_points", "commission_per_lot", "swap_long", "swap_short", "slippage_points"})


@dataclass(frozen=True, slots=True)
class ExecutionReceiptSnapshot:
    """Canonical receipt bytes and reservation binding safe for storage projections."""

    canonical_json: str
    canonical_sha256: str
    schema_version: int
    recorded_at_utc: str
    reservation_identity_json: str | None
    reservation_identity_sha256: str | None

    @classmethod
    def from_json(cls, value: str) -> ExecutionReceiptSnapshot:
        payload = parse_canonical_object(value)
        _require_exact_fields(payload, _RECEIPT_FIELDS, "receipt")
        version = payload["schema_version"]
        if type(version) is not int or version not in {1, 3, 4, 5, 6}:
            raise ValueError("receipt schema version is unsupported")
        profile_json = payload["requested_profile_json"]
        if not isinstance(profile_json, str) or not valid_sha256(payload["requested_profile_sha256"]):
            raise ValueError("receipt profile binding is malformed")
        profile = parse_canonical_object(profile_json)
        if canonical_sha256(profile_json) != payload["requested_profile_sha256"]:
            raise ValueError("receipt profile digest differs")
        _require_exact_fields(payload["effective"], _EFFECTIVE_FIELDS, "effective receipt")
        _require_exact_fields(payload["dataset"], _DATASET_FIELDS, "dataset receipt")
        _validate_decisive_profile(profile, payload["effective"], payload["dataset"], version)
        if not valid_sha256(payload["report_sha256"]):
            raise ValueError("receipt report digest is malformed")
        parse_canonical_utc(payload["recorded_at_utc"])
        reservation = payload["reservation_identity"]
        observed = payload["post_run_evidence"]
        if version == 1:
            if reservation is not None or observed is not None:
                raise ValueError("legacy receipt has unexpected decisive evidence")
            reservation_json = None
            reservation_sha256 = None
        else:
            if not isinstance(reservation, dict) or not isinstance(observed, dict):
                raise ValueError("decisive receipt evidence is missing")
            reservation_json = _validate_reservation(reservation, version)
            _validate_post_run(observed, version)
            reservation_sha256 = canonical_sha256(reservation_json)
            _validate_cross_fields(payload, profile, reservation, observed, version, reservation_sha256)
        return cls(value, canonical_sha256(value), version, payload["recorded_at_utc"], reservation_json, reservation_sha256)


def _validate_decisive_profile(
    profile: dict[str, Any], effective: dict[str, Any], dataset: dict[str, Any], version: int,
) -> None:
    fields = _PROFILE_CLOCK_FIELDS if "broker_clock" in profile else _PROFILE_FIELDS
    if "commondata_path" in profile:
        fields = fields | {"commondata_path"}
        root = profile["commondata_path"]
        if not isinstance(root, str) or not root or root.strip() != root:
            raise ValueError("receipt profile commondata_path must be non-empty trimmed text")
    # T3a: optional observed native cost facts, validated by the same shared rule
    # as the profile itself; absent facts leave the exact legacy field set.
    for name in NATIVE_COST_FACT_FIELDS:
        if name in profile:
            fields = fields | {name}
            try:
                validate_native_cost_fact(name, profile[name])
            except ValueError as exc:
                raise ValueError(f"receipt profile {name} is invalid") from exc
    # FX4a: an observed conversion route must connect the receipt profile's own
    # currencies exactly as the shared resolver would; absent, nothing changes.
    try:
        validate_conversion_route(profile)
    except ValueError as exc:
        raise ValueError("receipt profile currency_conversion_route is invalid") from exc
    _require_exact_fields(profile, fields, "receipt profile")
    if type(profile["schema_version"]) is not int or profile["schema_version"] != 1 or type(profile["model"]) is not int or profile["model"] != 4:
        raise ValueError("receipt profile is not decisive Model4 evidence")
    for field in _INT_PROFILE_FIELDS - {"schema_version", "model"}:
        if type(profile[field]) is not int:
            raise ValueError("receipt profile has an invalid integer field")
    for field in _FLOAT_PROFILE_FIELDS:
        if isinstance(profile[field], bool) or not isinstance(profile[field], (int, float)) or not math.isfinite(profile[field]):
            raise ValueError("receipt profile has an invalid numeric field")
    for field in _EFFECTIVE_FIELDS - {"sessions", "timezone"} - _INT_PROFILE_FIELDS - _FLOAT_PROFILE_FIELDS:
        if not isinstance(profile[field], str):
            raise ValueError("receipt profile has an invalid text field")
    if not isinstance(profile["sessions"], list) or not all(isinstance(item, str) for item in profile["sessions"]):
        raise ValueError("receipt profile sessions are malformed")
    if not isinstance(profile["dataset_snapshot_json"], str) or not valid_sha256(profile["dataset_sha256"]):
        raise ValueError("receipt profile dataset identity is malformed")
    try:
        json.loads(profile["dataset_snapshot_json"])
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("receipt profile dataset snapshot is malformed") from exc
    if hashlib.sha256(profile["dataset_snapshot_json"].encode()).hexdigest() != profile["dataset_sha256"]:
        raise ValueError("receipt profile dataset digest differs")
    timezone = _profile_clock_reference(profile)
    for field in _EFFECTIVE_FIELDS:
        expected = timezone if field == "timezone" else profile[field]
        if effective[field] != expected:
            raise ValueError(f"effective tester {field} mismatch")
    for field in _INT_PROFILE_FIELDS - {"schema_version"}:
        if type(effective[field]) is not int:
            raise ValueError("effective receipt has an invalid integer field")
    for field in _FLOAT_PROFILE_FIELDS:
        if isinstance(effective[field], bool) or not isinstance(effective[field], (int, float)) or not math.isfinite(effective[field]):
            raise ValueError("effective receipt has an invalid numeric field")
    if not isinstance(effective["sessions"], list) or not all(isinstance(item, str) for item in effective["sessions"]):
        raise ValueError("effective receipt sessions are malformed")
    scoped = bool(dataset["pinned_window_sha256"])
    identities = (
        ("pinned_window_sha256", "pre_run_sha256", "consumed_sha256", "post_run_sha256")
        if scoped
        else ("pinned_sha256", "pre_run_sha256", "consumed_sha256", "post_run_sha256")
    )
    if any(not valid_sha256(dataset[field]) for field in identities):
        raise ValueError(
            "dataset pre-run, consumed, post-run, and pinned digests must all match"
        )
    if len({dataset[field] for field in identities}) != 1:
        raise ValueError("receipt dataset identity drifted")
    if scoped:
        for field in ("pinned_count", "pre_run_count", "consumed_count", "post_run_count"):
            if type(dataset[field]) is not int or dataset[field] < 0:
                raise ValueError("receipt dataset count is malformed")
        if len({dataset[field] for field in ("pinned_count", "pre_run_count", "consumed_count", "post_run_count")}) != 1:
            raise ValueError("receipt dataset count drifted")
        _window(dataset["window_from_utc"], dataset["window_to_utc"], "dataset")
    elif version >= 5 and any(dataset[field] != -1 for field in ("pinned_count", "pre_run_count", "consumed_count", "post_run_count")):
        raise ValueError("receipt dataset scope is malformed")
    elif any(dataset[field] != "" for field in ("window_from_utc", "window_to_utc")):
        raise ValueError("receipt dataset scope is malformed")
    if dataset["pinned_sha256"] != profile["dataset_sha256"]:
        raise ValueError("dataset attestation does not match the requested profile dataset")


def _profile_clock_reference(profile: dict[str, Any]) -> str:
    if "timezone" in profile:
        timezone = profile["timezone"]
        _require_iana_timezone(timezone)
        return timezone
    clock = profile["broker_clock"]
    fields = frozenset({
        "kind", "timezone", "standard_utc_offset_minutes",
        "daylight_utc_offset_minutes", "daylight_schedule_timezone",
    })
    _require_exact_fields(clock, fields, "receipt profile broker clock")
    if clock["kind"] == "iana":
        if any(clock[field] is not None for field in (
            "standard_utc_offset_minutes", "daylight_utc_offset_minutes",
            "daylight_schedule_timezone",
        )):
            raise ValueError("receipt profile broker clock mixes active variants")
        _require_iana_timezone(clock["timezone"])
        return clock["timezone"]
    if clock["kind"] != "dst_schedule" or clock["timezone"] is not None:
        raise ValueError("receipt profile broker clock mixes active variants")
    standard = clock["standard_utc_offset_minutes"]
    daylight = clock["daylight_utc_offset_minutes"]
    if (
        type(standard) is not int or type(daylight) is not int
        or not -1440 < standard < 1440 or not -1440 < daylight < 1440
        or standard == daylight
    ):
        raise ValueError("receipt profile broker clock is malformed")
    _require_iana_timezone(clock["daylight_schedule_timezone"])
    return canonical_json({key: value for key, value in clock.items() if value is not None})


def _require_iana_timezone(value: object) -> None:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError("receipt profile broker clock is malformed")
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError as exc:
        raise ValueError("receipt profile broker clock is malformed") from exc


def _validate_reservation(payload: dict[str, Any], version: int) -> str:
    fields = _RESERVATION_BASE_FIELDS | (_RESERVATION_PROFILE_FIELDS if version >= 4 else frozenset()) | (_RESERVATION_GENERATION_FIELDS if version >= 6 else frozenset())
    _require_exact_fields(payload, fields, "reservation identity")
    for field in ("candidate_id", "terminal_id", "requested_period", "attempt_nonce"):
        if not isinstance(payload[field], str) or not payload[field].strip():
            raise ValueError("reservation identity is malformed")
    if type(payload["terminal_build"]) is not int or type(payload["model"]) is not int or payload["model"] != 4:
        raise ValueError("reservation identity has invalid terminal or model")
    for field in frozenset({"code_sha256", "requested_profile_sha256", "dataset_sha256"}) | (_RESERVATION_PROFILE_FIELDS - {"campaign_id"} if version >= 4 else frozenset()) | (_RESERVATION_GENERATION_FIELDS if version >= 6 else frozenset()):
        if not valid_sha256(payload[field]):
            raise ValueError("reservation identity digest is malformed")
    _canonical_parameters(payload["requested_parameters_json"], "reservation identity")
    _window(payload["requested_window_from_utc"], payload["requested_window_to_utc"], "reservation identity")
    return canonical_json(payload)


def _validate_post_run(payload: dict[str, Any], version: int) -> None:
    fields = _POST_BASE_FIELDS | (_POST_CAUSAL_FIELDS if version >= 4 else frozenset()) | (_POST_STREAM_FIELDS if version >= 5 else frozenset()) | (_POST_OWNED_FIELDS if version >= 6 else frozenset())
    # v3 receipts were written before stream evidence became normative; retained
    # historical bytes can include its complete triplet.
    if version == 3 and frozenset(payload) == fields | _POST_STREAM_FIELDS:
        fields |= _POST_STREAM_FIELDS
    _require_exact_fields(payload, fields, "post-run evidence")
    for field in ("terminal_id", "actual_period"):
        if not isinstance(payload[field], str) or not payload[field].strip():
            raise ValueError("post-run evidence is malformed")
    if type(payload["terminal_build"]) is not int or type(payload["model"]) is not int or payload["model"] != 4:
        raise ValueError("post-run evidence has invalid terminal or model")
    for field in frozenset({"reservation_sha256", "dataset_sha256", "report_sha256"}) | (_POST_CAUSAL_FIELDS if version >= 4 else frozenset()) | ({"delivered_stream_sha256", "frame_sha256"} if version >= 5 else frozenset()) | ({"owned_composite_sha256"} if version >= 6 else frozenset()):
        if not valid_sha256(payload[field]):
            raise ValueError("post-run evidence digest is malformed")
    _canonical_parameters(payload["effective_parameters_json"], "post-run evidence")
    _window(payload["actual_window_from_utc"], payload["actual_window_to_utc"], "post-run evidence")
    if version >= 5 and (type(payload["delivered_stream_count"]) is not int or payload["delivered_stream_count"] < 0):
        raise ValueError("post-run stream evidence is malformed")
    if version >= 6:
        for field in ("spawn_origin_json", "artifact_evidence_json"):
            if not isinstance(payload[field], str):
                raise ValueError("post-run owned evidence is malformed")
            parse_canonical_object(payload[field])


def _validate_cross_fields(receipt: dict[str, Any], profile: dict[str, Any], reservation: dict[str, Any], observed: dict[str, Any], version: int, reservation_sha256: str) -> None:
    if observed["reservation_sha256"] != reservation_sha256:
        raise ValueError("post-run reservation digest mismatch")
    pairs = {
        "profile": (reservation["requested_profile_sha256"], receipt["requested_profile_sha256"]),
        "terminal": ((reservation["terminal_id"], reservation["terminal_build"]), (observed["terminal_id"], observed["terminal_build"])),
        "effective terminal": ((observed["terminal_id"], observed["terminal_build"]), (receipt["effective"]["terminal_id"], receipt["effective"]["terminal_build"])),
        "dataset": (reservation["dataset_sha256"], observed["dataset_sha256"]),
        "profile dataset": (observed["dataset_sha256"], profile["dataset_sha256"]),
        "model": (reservation["model"], observed["model"]),
        "effective model": (observed["model"], receipt["effective"]["model"]),
        "period": (reservation["requested_period"], observed["actual_period"]),
        "parameters": (reservation["requested_parameters_json"], observed["effective_parameters_json"]),
        "window": ((reservation["requested_window_from_utc"], reservation["requested_window_to_utc"]), (observed["actual_window_from_utc"], observed["actual_window_to_utc"])),
        "report digest": (observed["report_sha256"], receipt["report_sha256"]),
    }
    if version >= 4:
        pairs["causal authority"] = (reservation["causal_authority_sha256"], observed["causal_authority_sha256"])
    for label, (expected, actual) in pairs.items():
        if actual != expected:
            raise ValueError(f"{label} mismatch")


def _canonical_parameters(value: object, label: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{label} parameters are malformed")
    payload = parse_canonical_object(value)
    if canonical_json(payload) != value:
        raise ValueError(f"{label} parameters are not canonical")


def _window(start: object, end: object, label: str) -> None:
    if parse_canonical_utc(start) >= parse_canonical_utc(end):
        raise ValueError(f"{label} window is missing or reversed")


def _require_exact_fields(value: object, fields: frozenset[str], label: str) -> None:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    actual = frozenset(value)
    if actual != fields:
        if actual - fields:
            raise ValueError(f"{label} has unknown fields")
        raise ValueError(f"{label} has missing fields")
