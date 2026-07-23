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

__all__ = ["AUDIT_HASH_SCHEMA_VERSION", "compute_audit_hash", "compute_deals_sha256"]

# The `audit_results` schema version (migration 009) this hash is bound
# to. Deliberately decoupled from `rtb.storage.schema.latest_version()`
# (`jd-fix-round-8`, NaN/idempotency hardening): an UNRELATED later migration
# that bumps the DB's overall schema version must NOT silently change
# this idempotency key -- only a real change to the `audit_results`
# schema itself (requiring a coordinated bump of this constant) should.
AUDIT_HASH_SCHEMA_VERSION = 9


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
    deal_count: int,
    schema_version: int,
    active_baseline_identity: str | None = None,
    blocked_stage: str | None = None,
    blocked_reason: str | None = None,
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
    DIFFERENT actual failure over an identical re-audit.

    `blocked_reason` (`jd-fix-round-8`, NaN/idempotency hardening) binds the
    actual failure DETAIL into the key, not just its `blocked_stage`:
    two materially-different failures that share the SAME
    `blocked_stage` (e.g. two distinct `adapter_failure` causes -- a
    duplicate ticket vs. an unmapped deal type) would otherwise collide
    on an identical hash and silently return each other's stale
    `blocked_reason` on a later, different failure.

    `deal_count` (`jd-fix-round-8`, NaN/idempotency hardening) binds the
    full audited-window deal count into the key -- without it, a window
    that later gains or loses an in-window cash-flow deal (which does
    not change `deals_sha256`, since that only reflects the trading-only
    analytics input) would silently collide on a stale `deal_count`.

    ACCEPTED TRADEOFF, D1 (`jd-fix-round-8`, documented not fixed):
    binding `blocked_reason` into the hash means the two MT5-transport
    BLOCKED paths (`history_unavailable`, `account_info_unavailable`,
    see `rtb.audit.runner.run_audit()`) embed `last_error()` text, so a
    FLAPPING link can produce distinct BLOCKED rows for what is, in
    substance, one logical failing audit. This is deliberate: excluding
    that text from the hash would reintroduce the exact stale-wrong-
    reason collision this round exists to fix (see `blocked_reason`
    above), and a few extra BLOCKED rows over a flapping link are
    strictly safer than ever silently returning a stale, WRONG
    `blocked_reason` for a different current failure.

    ACCEPTED TRADEOFF, D2 (`jd-fix-round-8`, documented not fixed): this
    round changed the `audit_hash` RECIPE itself (added `deal_count` and
    `blocked_reason` to the payload above) -- `audit_results` rows
    written BEFORE this delta deployed can therefore never be
    recomputed to the SAME hash again. The first logically-identical
    re-audit after deploy, for any given pre-existing identity, inserts
    ONE duplicate row (a fresh hash under the new recipe) rather than
    matching the old row via `get_by_hash()`. No data loss (the old row
    stays readable; `audit_results` is write-once/append-only by design)
    and no repeated duplication (every re-audit AFTER that first one
    idempotently matches the new hash going forward) -- a known,
    accepted one-time migration consequence, not an ongoing defect."""
    payload = {
        "package_sha256": package_sha256,
        "terminal_id": terminal_id,
        "account_login": account_login,
        "account_kind": account_kind,
        "window_start_utc": window_start_utc,
        "window_end_utc": window_end_utc,
        "threshold_config_json": threshold_config_json,
        "deals_sha256": deals_sha256,
        "deal_count": deal_count,
        "schema_version": schema_version,
        "active_baseline_identity": active_baseline_identity,
        "blocked_stage": blocked_stage,
        "blocked_reason": blocked_reason,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
