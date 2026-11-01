"""Write-once campaign OOS-promotion policy selections."""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass

from rtb.oos_metrics import (
    OOSPromotionPolicy,
    canonical_oos_promotion_policy,
    parse_canonical_oos_promotion_policy,
)
from rtb.storage.db import transaction


@dataclass(frozen=True, slots=True)
class OOSPromotionPolicyPin:
    campaign_id: int
    policy_json: str
    policy_sha256: str
    recorded_at_utc: str
    policy: OOSPromotionPolicy | None

    @property
    def selection_label(self) -> str:
        if self.policy is None:
            return "none/v1"
        return f"professional/v{self.policy.version}"


def _selection_label(policy: OOSPromotionPolicy | None) -> str:
    return "none/v1" if policy is None else f"professional/v{policy.version}"


class OOSPromotionPolicyRepository:
    """Persist exact canonical policy bytes; absent row is legacy, never none."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, campaign_id: int) -> OOSPromotionPolicyPin | None:
        row = self._conn.execute(
            "SELECT campaign_id,policy_json,policy_sha256,recorded_at_utc "
            "FROM campaign_oos_promotion_policies WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        if row is None:
            return None
        policy_json = row[1]
        expected = hashlib.sha256(policy_json.encode("utf-8")).hexdigest()
        if row[2] != expected:
            raise ValueError("persisted OOS promotion policy hash is invalid")
        policy = parse_canonical_oos_promotion_policy(policy_json)
        return OOSPromotionPolicyPin(*row, policy)

    def pin(
        self, *, campaign_id: int, policy: OOSPromotionPolicy | None, recorded_at_utc: str
    ) -> str:
        with transaction(self._conn):
            return self._pin_once(
                campaign_id=campaign_id, policy=policy, recorded_at_utc=recorded_at_utc
            )

    def _pin_once(
        self, *, campaign_id: int, policy: OOSPromotionPolicy | None, recorded_at_utc: str
    ) -> str:
        """Pin or verify inside a caller-owned transaction."""
        policy_json = canonical_oos_promotion_policy(policy)
        policy_sha256 = hashlib.sha256(policy_json.encode("utf-8")).hexdigest()
        existing = self.get(campaign_id)
        if existing is not None:
            if (existing.policy_json, existing.policy_sha256) != (policy_json, policy_sha256):
                raise ValueError(
                    "campaign OOS promotion policy is immutable: persisted "
                    f"{existing.selection_label} ({existing.policy_json}) differs from supplied "
                    f"{_selection_label(policy)} ({policy_json})"
                )
            return policy_sha256
        self._conn.execute(
            "INSERT INTO campaign_oos_promotion_policies "
            "(campaign_id,policy_json,policy_sha256,recorded_at_utc) VALUES (?,?,?,?)",
            (campaign_id, policy_json, policy_sha256, recorded_at_utc),
        )
        return policy_sha256

    def require_match(self, campaign_id: int, policy: OOSPromotionPolicy | None) -> None:
        """Verify a configured policy against a pin; legacy schemas and isolated seams pass through.

        Production uses a concrete sqlite3.Connection and checks the additive
        table explicitly, so database failures remain visible. Lightweight legacy
        launcher seams do not model this newly additive table and deliberately have
        no policy authority to verify.
        """
        if not isinstance(self._conn, sqlite3.Connection):
            return
        table = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            ("campaign_oos_promotion_policies",),
        ).fetchone()
        if table is None:
            return
        existing = self.get(campaign_id)
        if existing is None:
            return
        supplied_json = canonical_oos_promotion_policy(policy)
        if policy is not None and existing.policy is not None:
            # The named `professional` profile resolves to the CURRENT version at
            # creation; a campaign is always evaluated with its own pinned
            # professional version (see effective_policy), so a version
            # difference within the professional family is not a mismatch.
            return
        if existing.policy_json != supplied_json:
            raise ValueError(
                "campaign OOS promotion policy mismatch: persisted "
                f"{existing.selection_label} ({existing.policy_json}) differs from supplied "
                f"{_selection_label(policy)} ({supplied_json})"
            )


def effective_oos_promotion_policy(
    conn: object, campaign_id: int, configured: OOSPromotionPolicy | None
) -> OOSPromotionPolicy | None:
    """The policy that actually decides a campaign's OOS: its own pin when present.

    A persisted pin is authoritative whatever was configured: a professional pin
    (v3 or v4) returns that exact policy and an explicit none/v1 pin returns None.
    A campaign with NO pin predates migration 064 and is legacy: a configured
    professional policy is evaluated as v3, the behaviour it was created under,
    so the v4 positive-inconclusive outcome never reaches a campaign that cannot
    record it. Family mismatches are refused earlier by require_match; this never
    swaps one family for another. Non-sqlite seams return the configured policy.
    """
    if not isinstance(conn, sqlite3.Connection):
        return configured
    table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        ("campaign_oos_promotion_policies",),
    ).fetchone()
    pin = OOSPromotionPolicyRepository(conn).get(campaign_id) if table is not None else None
    if pin is not None:
        return pin.policy
    if configured is not None and configured.version != 3:
        return OOSPromotionPolicy.calibrated_defaults()
    return configured


__all__ = [
    "OOSPromotionPolicyPin",
    "OOSPromotionPolicyRepository",
    "effective_oos_promotion_policy",
]
