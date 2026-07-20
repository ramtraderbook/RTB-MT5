"""`run_audit()`: the end-to-end, fail-closed on-demand demo/real audit
entry point (change `phase-7-audit-tooling`, PR3, spec `audit-verdict`,
requirement "run_audit() Wires the Vertical Fail-Closed End-to-End").

Wires: `ApprovedPackageRepository.get()` (resolve the frozen package +
its strategy identity) -> `mt5client.account.get_account_info()` +
`mt5client.history.get_deals()` (live reads) -> `adapter.
adapt_live_deals()` (running-balance reconstruction) ->
`compute_deal_analytics()` -> `compare_run_to_active_baseline()` ->
`evaluate_audit()` -> `AuditResultRepository.record()` (write-once,
idempotent persistence).

Fail-closed contract: ANY typed failure from the point the candidate's
`approved_packages` row and its account provenance (`account_login`/
`account_kind`, both `NOT NULL` audit_results columns) are resolved
onward -- adapter fail-closed error, no active baseline, zero window
deals, or a below-floor `trade_count` (the last two handled inside
`evaluate_audit()` itself) -- yields a PERSISTED `BLOCKED` row, never a
partial write and never `PASS`.

The ONE exception (design constraint, not a choice): `candidate_id` not
resolving to any `approved_packages` row, or the connected account's
`AccountInfo` not being readable/mappable at all, raises BEFORE any
persistence is attempted -- `audit_results.approved_package_id`/
`account_login`/`account_kind` are `NOT NULL` schema columns with no
"unknown" sentinel; there is no valid row to write in either case (see
`ApprovedPackageNotFoundError`'s own docstring)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

from rtb.analytics.baseline import compare_run_to_active_baseline
from rtb.analytics.deals import compute_deal_analytics
from rtb.analytics.errors import NoActiveBaselineError
from rtb.audit.adapter import adapt_live_deals
from rtb.audit.config import AuditThresholdConfig
from rtb.audit.criterion import VERDICT_BLOCKED, evaluate_audit
from rtb.audit.errors import ApprovedPackageNotFoundError, BalanceReconstructionError
from rtb.audit.identity import compute_audit_hash, compute_deals_sha256
from rtb.mt5client import account as mt5_account
from rtb.mt5client import history as mt5_history
from rtb.mt5client.account import AccountInfoUnavailableError
from rtb.mt5client.connection import MT5Connection
from rtb.storage import schema
from rtb.storage.audits import AuditResult, AuditResultRepository
from rtb.storage.campaigns import ApprovedPackageRepository
from rtb.storage.repositories import BaselineRepository, DealRepository

__all__ = ["run_audit"]

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

# MT5 `ACCOUNT_TRADE_MODE_*` constants this runner recognizes --
# ACCOUNT_TRADE_MODE_DEMO=0, ACCOUNT_TRADE_MODE_REAL=2. Anything else
# (e.g. ACCOUNT_TRADE_MODE_CONTEST=1) is refused, never guessed.
_TRADE_MODE_TO_ACCOUNT_KIND: dict[int, str] = {0: "demo", 2: "real"}


def _parse_utc(text: str) -> datetime:
    return datetime.fromisoformat(text)


def run_audit(
    conn: sqlite3.Connection,
    connection: MT5Connection,
    *,
    candidate_id: int,
    terminal_id: str,
    window_start_utc: str,
    window_end_utc: str,
    config: AuditThresholdConfig | None = None,
    now_utc: str,
) -> AuditResult:
    """Run one on-demand audit of the approved package frozen for
    `candidate_id` against the account connected via `connection`, over
    `[window_start_utc, window_end_utc]`. Persists exactly one
    `audit_results` row (idempotent -- an identical re-audit returns the
    existing row) and returns it.

    Raises `ApprovedPackageNotFoundError` if `candidate_id` has no
    `approved_packages` row, or `AccountInfoUnavailableError`/
    `AuditError` if the connected account's info cannot be read or its
    `trade_mode` does not map to a known account kind -- both BEFORE
    any persistence attempt (see module docstring). Every OTHER
    fail-closed path returns a `BLOCKED` `AuditResult`, never raises and
    never returns `PASS`."""
    effective_config = config if config is not None else AuditThresholdConfig()

    approved_package = ApprovedPackageRepository(conn).get(candidate_id)
    if approved_package is None:
        raise ApprovedPackageNotFoundError(
            f"candidate_id {candidate_id!r} has no approved_packages row -- nothing to audit"
        )

    manifest = json.loads(approved_package.manifest_json)
    strategy_id = manifest["identity"]["strategy_id"]
    strategy_version = manifest["identity"]["version"]

    account_info = mt5_account.get_account_info(connection)  # may raise AccountInfoUnavailableError
    account_kind = _TRADE_MODE_TO_ACCOUNT_KIND.get(account_info.trade_mode)
    if account_kind is None:
        raise AccountInfoUnavailableError(
            f"terminal {terminal_id!r} account_info().trade_mode={account_info.trade_mode!r} "
            "does not map to a known account kind (demo/real); refusing to guess"
        )

    def _persist(
        *,
        verdict: str,
        blocked_reason: str | None,
        comparison_json: str | None,
        deals_sha256: str,
        deal_count: int,
    ) -> AuditResult:
        audit_hash = compute_audit_hash(
            package_sha256=approved_package.package_sha256,
            terminal_id=terminal_id,
            account_login=account_info.login,
            account_kind=account_kind,
            window_start_utc=window_start_utc,
            window_end_utc=window_end_utc,
            threshold_config_json=effective_config.to_json(),
            deals_sha256=deals_sha256,
            schema_version=schema.latest_version(),
        )
        return AuditResultRepository(conn).record(
            approved_package_id=approved_package.id,
            audit_hash=audit_hash,
            deals_sha256=deals_sha256,
            terminal_id=terminal_id,
            account_login=account_info.login,
            account_kind=account_kind,
            window_start_utc=window_start_utc,
            window_end_utc=window_end_utc,
            verdict=verdict,
            blocked_reason=blocked_reason,
            comparison_json=comparison_json,
            threshold_config_json=effective_config.to_json(),
            deal_count=deal_count,
            recorded_at_utc=now_utc,
        )

    _empty_deals_sha256 = compute_deals_sha256(())

    full_history = mt5_history.get_deals(connection, _EPOCH, _parse_utc(window_end_utc))
    try:
        adapted = adapt_live_deals(
            full_history,
            terminal_balance=account_info.balance,
            balance_tolerance=effective_config.balance_tolerance,
        )
    except BalanceReconstructionError as exc:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=f"live-deal adaptation failed: {exc}",
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=0,
        )

    window_deals = [d for d in adapted if window_start_utc <= d.time_utc <= window_end_utc]
    if not window_deals:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=(
                f"zero deals in audit window [{window_start_utc!r}, {window_end_utc!r}]"
            ),
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=0,
        )

    deals_sha256 = compute_deals_sha256(window_deals)
    current = compute_deal_analytics(window_deals)

    try:
        comparison = compare_run_to_active_baseline(
            baseline_repo=BaselineRepository(conn),
            deal_repo=DealRepository(conn),
            strategy_id=strategy_id,
            strategy_version=strategy_version,
            current=current,
        )
    except NoActiveBaselineError as exc:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=f"no active baseline: {exc}",
            comparison_json=None,
            deals_sha256=deals_sha256,
            deal_count=len(window_deals),
        )

    evaluation = evaluate_audit(comparison, effective_config)
    return _persist(
        verdict=evaluation.verdict,
        blocked_reason=evaluation.blocked_reason,
        comparison_json=evaluation.comparison.to_json(),
        deals_sha256=deals_sha256,
        deal_count=len(window_deals),
    )
