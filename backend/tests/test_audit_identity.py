"""Tests for `rtb.audit.identity` (change `phase-7-audit-tooling`, PR3;
`AUDIT_HASH_SCHEMA_VERSION` and `blocked_reason`/`deal_count` binding
added `jd-fix-round-8` (NaN/idempotency hardening)).

`compute_audit_hash()`'s own idempotency/collision-avoidance behavior is
otherwise already covered end-to-end via `rtb.audit.runner.run_audit()`
in `test_audit_runner.py` (`TestAuditHashKeyedOnActiveBaselineIdentity`,
`TestAuditHashRegressionsSecondRound`) -- this file covers `compute_
audit_hash()` and `AUDIT_HASH_SCHEMA_VERSION` directly, in isolation."""

from __future__ import annotations

from rtb.audit.identity import AUDIT_HASH_SCHEMA_VERSION, compute_audit_hash

_BASE_KWARGS = {
    "package_sha256": "a" * 64,
    "terminal_id": "darwinex_demo",
    "account_login": 12345,
    "account_kind": "demo",
    "window_start_utc": "2023-11-14T22:15:00Z",
    "window_end_utc": "2023-11-14T22:16:40Z",
    "threshold_config_json": '{"min_trades":30}',
    "deals_sha256": "b" * 64,
    "deal_count": 2,
    "schema_version": AUDIT_HASH_SCHEMA_VERSION,
    "active_baseline_identity": None,
    "blocked_stage": None,
    "blocked_reason": None,
}


class TestAuditHashSchemaVersionPinned:
    """FIX-6: `AUDIT_HASH_SCHEMA_VERSION` is a fixed constant (the
    `audit_results` schema, migration 009's own version) -- NOT the
    global `rtb.storage.schema.latest_version()`.

    What this class actually proves, in isolation: the constant's value
    (`test_pinned_to_nine`) and `compute_audit_hash()`'s own referential
    stability across two calls with the same arguments
    (`test_two_calls_with_same_args_are_equal_and_stable`). It does NOT
    -- and, calling `compute_audit_hash()` directly rather than
    `run_audit()`, cannot -- prove that `runner.py`'s `_persist()` still
    passes `schema_version=AUDIT_HASH_SCHEMA_VERSION` rather than
    `schema.latest_version()`; a prior version of this class asserted
    that via a tautology (computing the hash twice with an explicit
    `schema_version` kwarg and comparing the two results), which passed
    regardless of what `run_audit()` itself does. The genuine,
    failing-capable regression test for that binding lives at the
    `run_audit()` boundary instead --
    `test_audit_runner.py::TestAuditHashSchemaVersionBoundToConstant`
    (`jd-fix-round-8`) -- since only a call through the real runner can
    observe what it actually passes."""

    def test_pinned_to_nine(self) -> None:
        assert AUDIT_HASH_SCHEMA_VERSION == 9

    def test_two_calls_with_same_args_are_equal_and_stable(self) -> None:
        first = compute_audit_hash(**_BASE_KWARGS)
        second = compute_audit_hash(**_BASE_KWARGS)
        assert first == second


class TestAuditHashBindsBlockedReasonAndDealCount:
    """`jd-fix-round-8` (NaN/idempotency hardening): `blocked_reason`
    (FIX-4) and `deal_count` (FIX-5) are both bound into the hash
    payload -- changing either, alone, changes the resulting hash."""

    def test_blocked_reason_and_deal_count_bind_jointly_not_merely_individually(
        self,
    ) -> None:
        """Replaces a prior tautological self-comparison
        (`jd-fix-round-9`, G3d): the old `test_identical_args_produce_
        identical_hash` called `compute_audit_hash(**_BASE_KWARGS)`
        twice with LITERALLY IDENTICAL arguments and asserted the two
        results were equal -- true of any deterministic function AT
        ALL, including a constant one that ignores every argument; it
        exercised neither FIX-4 (`blocked_reason`) nor FIX-5
        (`deal_count`) binding this class's name advertises, and could
        never fail regardless of what `compute_audit_hash()` actually
        does with those two fields.

        This test instead proves BOTH bind INDEPENDENTLY: three hashes
        that each change exactly one of {blocked_reason, deal_count}
        relative to a common baseline (holding the OTHER of the two, and
        everything else, fixed) are pairwise distinct -- a hash
        implementation that dropped either field from its payload would
        fail this."""
        baseline = compute_audit_hash(
            **{
                **_BASE_KWARGS,
                "blocked_stage": "adapter_failure",
                "blocked_reason": "reason A",
                "deal_count": 2,
            }
        )
        changed_reason_only = compute_audit_hash(
            **{
                **_BASE_KWARGS,
                "blocked_stage": "adapter_failure",
                "blocked_reason": "reason B",
                "deal_count": 2,
            }
        )
        changed_count_only = compute_audit_hash(
            **{
                **_BASE_KWARGS,
                "blocked_stage": "adapter_failure",
                "blocked_reason": "reason A",
                "deal_count": 3,
            }
        )

        assert baseline != changed_reason_only
        assert baseline != changed_count_only
        assert changed_reason_only != changed_count_only

    def test_changing_only_blocked_reason_changes_hash(self) -> None:
        base = compute_audit_hash(**{**_BASE_KWARGS, "blocked_stage": "adapter_failure"})
        changed = compute_audit_hash(
            **{
                **_BASE_KWARGS,
                "blocked_stage": "adapter_failure",
                "blocked_reason": "live-deal adaptation failed: duplicate deal ticket 1",
            }
        )
        assert base != changed

    def test_changing_only_deal_count_changes_hash(self) -> None:
        base = compute_audit_hash(**{**_BASE_KWARGS, "deal_count": 2})
        changed = compute_audit_hash(**{**_BASE_KWARGS, "deal_count": 3})
        assert base != changed
