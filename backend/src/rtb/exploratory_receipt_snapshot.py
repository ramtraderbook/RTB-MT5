"""Stdlib-only canonical snapshot for non-decisive exploratory receipts."""

from __future__ import annotations

from dataclasses import dataclass

from rtb.execution_receipt import (
    canonical_json,
    canonical_sha256,
    parse_canonical_object,
    parse_canonical_utc,
    valid_sha256,
)

_RECEIPT_FIELDS = frozenset({
    "schema_version", "reservation", "model", "modelling", "pre_identity_sha256",
    "consumed_identity_sha256", "post_identity_sha256", "report_sha256",
    "spawn_origin_sha256", "owned_composite_sha256", "recorded_at_utc",
})
_RESERVATION_FIELDS = frozenset({
    "candidate_id", "dispatch_id", "plan_sha256", "generation_attempt_id", "code_sha256",
    "runtime_profile_sha256", "parameters_json", "symbol", "period", "window_from_utc",
    "window_to_utc", "dataset_sha256",
})


@dataclass(frozen=True, slots=True)
class ExploratoryReceiptSnapshot:
    """Canonical receipt and reservation bindings usable without tester imports."""

    canonical_json: str
    canonical_sha256: str
    dispatch_id: str
    plan_sha256: str
    reservation_json: str

    @classmethod
    def from_json(cls, value: str) -> ExploratoryReceiptSnapshot:
        payload = parse_canonical_object(value)
        _exact(payload, _RECEIPT_FIELDS, "exploratory receipt")
        reservation = payload["reservation"]
        _exact(reservation, _RESERVATION_FIELDS, "exploratory reservation")
        if (
            type(payload["schema_version"]) is not int
            or type(payload["model"]) is not int
            or payload["schema_version"] != 1
            or payload["model"] != 1
            or payload["modelling"] != "M1_OHLC"
        ):
            raise ValueError("exploratory receipt is not non-decisive Model1 evidence")
        for name in (
            "pre_identity_sha256", "consumed_identity_sha256", "post_identity_sha256",
            "report_sha256", "spawn_origin_sha256", "owned_composite_sha256",
        ):
            if not valid_sha256(payload[name]):
                raise ValueError("exploratory receipt digest is malformed")
        if not isinstance(reservation["candidate_id"], str) or not reservation["candidate_id"]:
            raise ValueError("exploratory reservation candidate is malformed")
        if (
            reservation["period"] != "M1"
            or not isinstance(reservation["symbol"], str)
            or not reservation["symbol"]
        ):
            raise ValueError("exploratory reservation market is malformed")
        for name in (
            "dispatch_id", "plan_sha256", "generation_attempt_id", "code_sha256",
            "runtime_profile_sha256", "dataset_sha256",
        ):
            if not valid_sha256(reservation[name]):
                raise ValueError("exploratory reservation digest is malformed")
        parameters = reservation["parameters_json"]
        if not isinstance(parameters, str):
            raise ValueError("exploratory reservation parameters are malformed")
        parsed_parameters = parse_canonical_object(parameters)
        if canonical_json(parsed_parameters) != parameters:
            raise ValueError("exploratory reservation parameters are not canonical")
        parse_canonical_utc(reservation["window_from_utc"])
        parse_canonical_utc(reservation["window_to_utc"])
        parse_canonical_utc(payload["recorded_at_utc"])
        dataset = reservation["dataset_sha256"]
        identities = (
            payload["pre_identity_sha256"],
            payload["consumed_identity_sha256"],
            payload["post_identity_sha256"],
        )
        if identities != (dataset,) * 3:
            raise ValueError("exploratory dataset identity drifted")
        return cls(
            canonical_json=value,
            canonical_sha256=canonical_sha256(value),
            dispatch_id=reservation["dispatch_id"],
            plan_sha256=reservation["plan_sha256"],
            reservation_json=canonical_json(reservation),
        )


def _exact(value: object, expected: frozenset[str], label: str) -> None:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    if frozenset(value) != expected:
        raise ValueError(f"{label} fields are not exact")
