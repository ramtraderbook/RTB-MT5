"""Write-once persistence for funnel fidelity and calibration evidence."""

from __future__ import annotations

import dataclasses
import json
import math
import sqlite3
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rtb.fidelity import ExecutionFidelityPolicy, RevalidationOutcome
from rtb.storage.db import transaction

if TYPE_CHECKING:
    from rtb.tester.receipt import TesterExecutionReceipt


@dataclass(frozen=True, slots=True)
class RevalidationAttempt:
    candidate_id: int
    shortlist_position: int
    model1_ordinal: int
    parameters_json: str
    model1_objective: float
    professional_attempt_id: str
    model4_objective: float | None
    verdict: str
    receipt_sha256: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class CalibrationSummary:
    """Global rates whose common denominator is every policy observation.

    ``first_choice_pass_rate`` remains coherent across mixed shortlist widths:
    every campaign tests a first choice, including a singleton's only choice.
    ``second_choice_pass_rate`` is unconditional, so its denominator includes
    singletons that could never produce ``SECOND_PASS``. ``no_pass_rate`` mixes
    a singleton's sole-choice failure with both choices failing at width two.
    """

    observations: int
    first_passes: int
    second_passes: int
    failures: int
    first_choice_pass_rate: float | None
    second_choice_pass_rate: float | None
    no_pass_rate: float | None
    status: str


class ExecutionFidelityRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def pin(
        self,
        *,
        campaign_id: int,
        policy: ExecutionFidelityPolicy,
        recorded_at_utc: str,
    ) -> str:
        with transaction(self._conn):
            return self._pin_once(
                campaign_id=campaign_id,
                policy=policy,
                recorded_at_utc=recorded_at_utc,
            )

    def _pin_once(
        self,
        *,
        campaign_id: int,
        policy: ExecutionFidelityPolicy,
        recorded_at_utc: str,
    ) -> str:
        """Pin or verify within a caller-owned transaction."""
        policy_json = policy.canonical_json()
        policy_sha256 = policy.canonical_sha256()
        row = self._conn.execute(
            "SELECT policy_json,policy_sha256 FROM "
            "campaign_execution_fidelity_policies WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        if row is not None:
            if tuple(row) != (policy_json, policy_sha256):
                raise ValueError("campaign execution fidelity policy is immutable")
            return policy_sha256
        self._conn.execute(
            "INSERT INTO campaign_execution_fidelity_policies "
            "(campaign_id,policy_json,policy_sha256,recorded_at_utc) VALUES (?,?,?,?)",
            (campaign_id, policy_json, policy_sha256, recorded_at_utc),
        )
        return policy_sha256

    def require(self, campaign_id: int) -> ExecutionFidelityPolicy:
        row = self._conn.execute(
            "SELECT policy_json,policy_sha256 FROM "
            "campaign_execution_fidelity_policies WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        if row is None:
            raise ValueError("campaign execution fidelity policy is unavailable")
        policy = ExecutionFidelityPolicy()
        if (row[0], row[1]) != (policy.canonical_json(), policy.canonical_sha256()):
            raise ValueError("campaign execution fidelity policy is invalid")
        return policy


class FunnelCalibrationRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append_attempt(
        self,
        *,
        candidate_id: int,
        shortlist_position: int,
        model1_ordinal: int,
        parameters_json: str,
        model1_objective: float,
        professional_attempt_id: str,
        model4_objective: float | None,
        verdict: str,
        receipt: TesterExecutionReceipt,
        recorded_at_utc: str,
    ) -> RevalidationAttempt:
        receipt.require_decisive()
        if receipt.reservation_identity.model != 4:
            raise ValueError("revalidation evidence must be produced by Model4")
        if shortlist_position not in (1, 2) or verdict not in {"PASS", "FAIL"}:
            raise ValueError("revalidation position or verdict is invalid")
        if not math.isfinite(float(model1_objective)):
            raise ValueError("Model1 objective must be finite")
        if model4_objective is not None and not math.isfinite(float(model4_objective)):
            raise ValueError("Model4 objective must be finite when observable")
        canonical_parameters = json.dumps(
            json.loads(parameters_json),
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        if canonical_parameters != parameters_json:
            raise ValueError("revalidation parameters must be canonical JSON")
        expected_parameters = json.loads(receipt.reservation_identity.requested_parameters_json)
        if json.loads(parameters_json) != expected_parameters:
            raise ValueError("revalidation parameters differ from decisive reservation")
        receipt_sha256 = receipt.canonical_sha256()
        existing = self.get_attempt(candidate_id, shortlist_position)
        record = RevalidationAttempt(
            candidate_id,
            shortlist_position,
            model1_ordinal,
            parameters_json,
            float(model1_objective),
            professional_attempt_id,
            None if model4_objective is None else float(model4_objective),
            verdict,
            receipt_sha256,
            recorded_at_utc,
        )
        if existing is not None:
            if existing != dataclasses.replace(record, recorded_at_utc=existing.recorded_at_utc):
                raise ValueError("revalidation attempt is immutable")
            return existing
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO decisive_revalidation_attempts "
                "(candidate_id,shortlist_position,model1_ordinal,parameters_json,"
                "model1_objective,professional_attempt_id,model4_objective,verdict,"
                "receipt_sha256,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    record.candidate_id,
                    record.shortlist_position,
                    record.model1_ordinal,
                    record.parameters_json,
                    record.model1_objective,
                    record.professional_attempt_id,
                    record.model4_objective,
                    record.verdict,
                    record.receipt_sha256,
                    record.recorded_at_utc,
                ),
            )
        return record

    def get_attempt(self, candidate_id: int, shortlist_position: int) -> RevalidationAttempt | None:
        row = self._conn.execute(
            "SELECT candidate_id,shortlist_position,model1_ordinal,parameters_json,"
            "model1_objective,professional_attempt_id,model4_objective,verdict,"
            "receipt_sha256,recorded_at_utc FROM decisive_revalidation_attempts "
            "WHERE candidate_id=? AND shortlist_position=?",
            (candidate_id, shortlist_position),
        ).fetchone()
        return None if row is None else RevalidationAttempt(*row)

    def finalize(
        self,
        *,
        campaign_id: int,
        candidate_id: int,
        outcome: str,
        policy: ExecutionFidelityPolicy,
        recorded_at_utc: str,
    ) -> None:
        promotion = self._conn.execute(
            "SELECT policy_json,shortlist_json FROM staged_promotions WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone()
        if promotion is None:
            raise ValueError("calibration requires the frozen promotion shortlist")
        promotion_policy = json.loads(promotion[0])
        width = len(json.loads(promotion[1])["shortlist"])
        if (
            not 1 <= promotion_policy["minimum_k"] <= width <= policy.shortlist_size
            or promotion_policy["shortlist_k"] != policy.shortlist_size
        ):
            raise ValueError("calibration shortlist is outside frozen promotion bounds")
        attempts = tuple(
            attempt
            for position in (1, 2)
            if (attempt := self.get_attempt(candidate_id, position)) is not None
        )
        expected_count = width if outcome == "NONE_PASS" else 1 if outcome == "FIRST_PASS" else 2
        if (
            expected_count > width or len(attempts) != expected_count
            or tuple(a.shortlist_position for a in attempts) != tuple(range(1, expected_count + 1))
        ):
            raise ValueError("calibration outcome does not match attempted shortlist")
        if outcome == "FIRST_PASS" and attempts[0].verdict != "PASS":
            raise ValueError("FIRST_PASS requires a passing first attempt")
        if outcome == "SECOND_PASS" and [a.verdict for a in attempts] != ["FAIL", "PASS"]:
            raise ValueError("SECOND_PASS requires first FAIL and second PASS")
        if outcome == "NONE_PASS" and any(a.verdict != "FAIL" for a in attempts):
            raise ValueError("NONE_PASS requires every shortlisted attempt to fail")
        rank: int | None = None
        relative_loss: float | None = None
        if len(attempts) == 2 and all(a.model4_objective is not None for a in attempts):
            first, second = attempts
            assert first.model4_objective is not None and second.model4_objective is not None
            rank = 1 if first.model4_objective >= second.model4_objective else 2
            scale = max(abs(first.model4_objective), abs(second.model4_objective), 1e-12)
            relative_loss = max(0.0, second.model4_objective - first.model4_objective) / scale
        selected = 1 if outcome == "FIRST_PASS" else 2 if outcome == "SECOND_PASS" else None
        selected_parameters = (
            attempts[selected - 1].parameters_json if selected is not None else None
        )
        projected_candidate_parameters = selected_parameters
        if selected_parameters is not None:
            candidate = self._conn.execute(
                "SELECT candidate_id,campaign_id FROM candidates WHERE id=?",
                (candidate_id,),
            ).fetchone()
            if candidate is None or candidate[1] != campaign_id:
                raise ValueError("calibration candidate does not belong to its campaign")
            from rtb.strategy_library.materialization import (
                StrategyMagicBindingRefusedError,
                StrategyReuseMagicAuthority,
            )

            try:
                projected = StrategyReuseMagicAuthority(self._conn).project_selected_parameters(
                    candidate_id=candidate_id,
                    campaign_row_id=campaign_id,
                    selected_parameters=json.loads(selected_parameters),
                )
            except (StrategyMagicBindingRefusedError, TypeError, ValueError) as exc:
                raise ValueError(
                    "decisive selected parameters cannot be projected against linked authority"
                ) from exc
            projected_candidate_parameters = json.dumps(
                projected, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
        policy_sha = ExecutionFidelityRepository(self._conn).pin(
            campaign_id=campaign_id,
            policy=policy,
            recorded_at_utc=recorded_at_utc,
        )
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO funnel_calibration_results "
                "(candidate_id,campaign_id,outcome,selected_shortlist_position,"
                "selected_parameters_json,model1_winner_model4_rank,"
                "first_choice_relative_loss,policy_sha256,recorded_at_utc) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    candidate_id,
                    campaign_id,
                    outcome,
                    selected,
                    selected_parameters,
                    rank,
                    relative_loss,
                    policy_sha,
                    recorded_at_utc,
                ),
            )
            if selected_parameters is not None:
                current = self._conn.execute(
                    "SELECT state FROM candidates WHERE id=?",
                    (candidate_id,),
                ).fetchone()
                if current is None or current[0] != "OPTIMIZED":
                    raise ValueError("revalidation can select parameters only while OPTIMIZED")
                self._conn.execute(
                    "UPDATE candidates SET params_json=? WHERE id=?",
                    (projected_candidate_parameters, candidate_id),
                )

    def selected_parameters(self, candidate_id: int) -> str | None:
        row = self._conn.execute(
            "SELECT selected_parameters_json FROM funnel_calibration_results WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone()
        return None if row is None else row[0]

    def outcome(self, candidate_id: int) -> RevalidationOutcome | None:
        row = self._conn.execute(
            "SELECT outcome,selected_shortlist_position,selected_parameters_json "
            "FROM funnel_calibration_results WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone()
        if row is None:
            return None
        return RevalidationOutcome("FAIL" if row[0] == "NONE_PASS" else "PASS", row[2], row[1])

    def summary(self, policy: ExecutionFidelityPolicy) -> CalibrationSummary:
        rows = self._conn.execute(
            "SELECT outcome,COUNT(*) FROM funnel_calibration_results "
            "WHERE policy_sha256=? GROUP BY outcome",
            (policy.canonical_sha256(),),
        ).fetchall()
        counts = {row[0]: int(row[1]) for row in rows}
        first = counts.get("FIRST_PASS", 0)
        second = counts.get("SECOND_PASS", 0)
        failures = counts.get("NONE_PASS", 0)
        observations = first + second + failures
        # A rate based on fewer than the policy's minimum observations is
        # intentionally not exposed: counts are useful while calibrating,
        # but an apparent success rate would imply unsupported precision.
        rate = (
            None
            if observations < policy.calibration_minimum_observations
            else first / observations
        )
        if observations < policy.calibration_minimum_observations:
            status = "CALIBRATING"
        elif rate is not None and rate < policy.calibration_minimum_first_choice_pass_rate:
            status = "REVIEW_REQUIRED"
        else:
            status = "ACCEPTABLE"
        return CalibrationSummary(
            observations,
            first,
            second,
            failures,
            rate,
            None if rate is None else second / observations,
            None if rate is None else failures / observations,
            status,
        )


__all__ = [
    "CalibrationSummary",
    "ExecutionFidelityRepository",
    "FunnelCalibrationRepository",
    "RevalidationAttempt",
]
