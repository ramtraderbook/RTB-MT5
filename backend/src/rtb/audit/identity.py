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
) -> str:
    """sha256 hex digest identifying one audit run -- the idempotency
    key `rtb.storage.audits.AuditResultRepository.record()` looks up
    FIRST via `get_by_hash()`. An identical re-audit (same package,
    terminal, account, window, threshold config, and deal history)
    ALWAYS produces the SAME hash; any change to any input produces a
    different one."""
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
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
