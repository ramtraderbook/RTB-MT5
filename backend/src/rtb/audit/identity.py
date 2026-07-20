"""Audit identity hashing (change `phase-7-audit-tooling`, PR3, design
decision "audit_results schema (migration 009)", "Idempotency").

`compute_deals_sha256()` and `compute_audit_hash()` mirror
`rtb.campaign.manifest.canonical_manifest_json()`/`package_sha256()`'s
recipe exactly: `json.dumps(..., sort_keys=True, separators=(",",
":"))` then `hashlib.sha256(...).hexdigest()` -- the SAME logical
content ALWAYS produces a byte-identical hash, regardless of dict/
argument insertion order."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict

from rtb.storage.repositories import Deal

__all__ = ["compute_audit_hash", "compute_deals_sha256"]


def compute_deals_sha256(deals: Sequence[Deal]) -> str:
    """sha256 hex digest of the canonical JSON of the audited window's
    adapted `Deal` rows, in the order given (callers pass them already
    ordered by `seq`)."""
    payload = [asdict(deal) for deal in deals]
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def compute_audit_hash(
    *,
    package_sha256: str,
    terminal_id: str,
    account_login: int,
    account_kind: str,
    window_start_utc: str,
    window_end_utc: str,
    threshold_config_json: str,
    deals_sha256: str,
    schema_version: int,
    active_baseline_identity: str | None = None,
    blocked_stage: str | None = None,
) -> str:
    """sha256 hex digest identifying one audit run -- the idempotency
    key `rtb.storage.audits.AuditResultRepository.record()` looks up
    FIRST via `get_by_hash()`. An identical re-audit (same package,
    terminal, account, window, threshold config, deal history, active
    baseline identity, and BLOCKED-path stage) ALWAYS produces the SAME
    hash; any change to any input produces a different one.

    `active_baseline_identity` (bugfix, `jd-fix-round-1`) is the STABLE
    identity (`str(Baseline.backtest_id)`) of the active baseline the
    EVALUATED (PASS/FAIL) comparison ran against -- `None` for every
    path that never reaches an evaluated comparison. Without this, a
    stale idempotent row would be returned unchanged after
    `BaselineRepository.approve()` swaps the active baseline for the
    SAME strategy/window/terminal/account, silently keeping the OLD
    verdict instead of re-evaluating against the new baseline.

    `blocked_stage` (bugfix, `jd-fix-round-1`) discriminates BLOCKED
    origins that would otherwise share identical hash inputs -- most
    notably the adapter-failure and zero-window-deals paths, which both
    pass the SAME empty `deals_sha256` (`compute_deals_sha256(())`) and
    no `comparison_json`. Without this, whichever of those two BLOCKED
    reasons was recorded FIRST would be returned, unchanged, for the
    other -- silently swapping the recorded `blocked_reason` for a
    DIFFERENT actual failure over an identical re-audit."""
    payload = {
        "package_sha256": package_sha256,
        "terminal_id": terminal_id,
        "account_login": account_login,
        "account_kind": account_kind,
        "window_start_utc": window_start_utc,
        "window_end_utc": window_end_utc,
        "threshold_config_json": threshold_config_json,
        "deals_sha256": deals_sha256,
        "schema_version": schema_version,
        "active_baseline_identity": active_baseline_identity,
        "blocked_stage": blocked_stage,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
