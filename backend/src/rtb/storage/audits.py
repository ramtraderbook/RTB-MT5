"""Repository for the write-once `audit_results` table (migration 009,
change `phase-7-audit-tooling`, Phase 7).

`AuditResultRepository.record()` is idempotent by design: it looks up
`audit_hash` via `get_by_hash()` FIRST and returns the existing row
unchanged if found, rather than attempting (and colliding with) a
second insert -- an identical re-audit is a no-op (spec `audit-verdict`,
design decision "Idempotency"). Keeps `rtb.audit` free of any SQL of
its own -- the "analytics/audit never issues SQL" boundary already
established by `rtb.analytics.deals`/`rtb.analytics.baseline`."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from rtb.storage.db import transaction

__all__ = ["AuditResult", "AuditResultRepository"]


@dataclass(frozen=True, slots=True)
class AuditResult:
    id: int
    approved_package_id: int
    audit_hash: str
    deals_sha256: str
    terminal_id: str
    account_login: int
    account_kind: str
    window_start_utc: str
    window_end_utc: str
    verdict: str
    blocked_reason: str | None
    comparison_json: str | None
    threshold_config_json: str
    deal_count: int
    recorded_at_utc: str


_AUDIT_RESULT_COLUMNS = (
    "id",
    "approved_package_id",
    "audit_hash",
    "deals_sha256",
    "terminal_id",
    "account_login",
    "account_kind",
    "window_start_utc",
    "window_end_utc",
    "verdict",
    "blocked_reason",
    "comparison_json",
    "threshold_config_json",
    "deal_count",
    "recorded_at_utc",
)


class AuditResultRepository:
    """Repository for the `audit_results` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def record(
        self,
        *,
        approved_package_id: int,
        audit_hash: str,
        deals_sha256: str,
        terminal_id: str,
        account_login: int,
        account_kind: str,
        window_start_utc: str,
        window_end_utc: str,
        verdict: str,
        blocked_reason: str | None,
        comparison_json: str | None,
        threshold_config_json: str,
        deal_count: int,
        recorded_at_utc: str,
    ) -> AuditResult:
        """Idempotently persist one audit outcome. Looks up
        `audit_hash` via `get_by_hash()` FIRST -- if a row already
        exists for this exact hash, returns it UNCHANGED (no second
        insert, no mutation of the existing row, matching the
        write-once schema). Otherwise inserts the new row. Wrapped in
        `transaction()` -- standalone, this OWNS its own `BEGIN
        IMMEDIATE`/`COMMIT`; called from a caller's own open
        transaction, it JOINS that transaction instead."""
        with transaction(self._conn):
            existing = self.get_by_hash(audit_hash)
            if existing is not None:
                return existing
            cursor = self._conn.execute(
                "INSERT INTO audit_results "
                "(approved_package_id, audit_hash, deals_sha256, terminal_id, "
                "account_login, account_kind, window_start_utc, window_end_utc, verdict, "
                "blocked_reason, comparison_json, threshold_config_json, deal_count, "
                "recorded_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    approved_package_id,
                    audit_hash,
                    deals_sha256,
                    terminal_id,
                    account_login,
                    account_kind,
                    window_start_utc,
                    window_end_utc,
                    verdict,
                    blocked_reason,
                    comparison_json,
                    threshold_config_json,
                    deal_count,
                    recorded_at_utc,
                ),
            )
        return self._get_by_row_id(cursor.lastrowid)

    def get_by_hash(self, audit_hash: str) -> AuditResult | None:
        """The persisted audit result for this exact `audit_hash`, or
        `None` if no audit with that hash has been recorded yet."""
        row = self._conn.execute(
            f"SELECT {', '.join(_AUDIT_RESULT_COLUMNS)} FROM audit_results "
            "WHERE audit_hash = ?",
            (audit_hash,),
        ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def list_for_package(self, approved_package_id: int) -> tuple[AuditResult, ...]:
        """Every audit recorded for `approved_package_id`, ordered by
        `id` ascending (insertion order) -- a package may be re-audited
        multiple times, each its own row."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_AUDIT_RESULT_COLUMNS)} FROM audit_results "
            "WHERE approved_package_id = ? ORDER BY id ASC",
            (approved_package_id,),
        ).fetchall()
        return tuple(self._row_to_record(row) for row in rows)

    def list_audit_results(self) -> tuple[AuditResult, ...]:
        """Every persisted audit result across all approved packages,
        ordered by `id` ascending, independent of `list_for_package()`'s
        filtered query. SELECT-only, additive (change
        `phase-8a-web-api`, spec `storage-list-queries`, requirement
        "AuditResultRepository.list_audit_results() Enumerates Audit
        Results")."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_AUDIT_RESULT_COLUMNS)} FROM audit_results ORDER BY id ASC"
        ).fetchall()
        return tuple(self._row_to_record(row) for row in rows)

    def _get_by_row_id(self, row_id: int) -> AuditResult:
        row = self._conn.execute(
            f"SELECT {', '.join(_AUDIT_RESULT_COLUMNS)} FROM audit_results WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row_to_record(row)

    @staticmethod
    def _row_to_record(row: tuple[object, ...]) -> AuditResult:
        (
            id_,
            approved_package_id,
            audit_hash,
            deals_sha256,
            terminal_id,
            account_login,
            account_kind,
            window_start_utc,
            window_end_utc,
            verdict,
            blocked_reason,
            comparison_json,
            threshold_config_json,
            deal_count,
            recorded_at_utc,
        ) = row
        return AuditResult(
            id=id_,
            approved_package_id=approved_package_id,
            audit_hash=audit_hash,
            deals_sha256=deals_sha256,
            terminal_id=terminal_id,
            account_login=account_login,
            account_kind=account_kind,
            window_start_utc=window_start_utc,
            window_end_utc=window_end_utc,
            verdict=verdict,
            blocked_reason=blocked_reason,
            comparison_json=comparison_json,
            threshold_config_json=threshold_config_json,
            deal_count=deal_count,
            recorded_at_utc=recorded_at_utc,
        )
