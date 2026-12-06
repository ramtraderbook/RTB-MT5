"""Offline, explicitly requested backfill of an operational database."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from rtb.storage import isolated_upgrade
from rtb.storage.migration_cli import (
    MigrationSafetyError,
    _require_offline_regular,
    verify_database,
)
from rtb.storage.trade_metrics import backfill_trade_metrics


def backfill_operational_trade_metrics(path: str | Path) -> tuple[Path, dict[str, int]]:
    """Verify, back up, and backfill; the caller must keep all writers stopped."""
    database = _require_offline_regular(Path(path))
    report = verify_database(database)
    if report['attestation'] not in ('verified', 'verified-blessed-genesis'):
        raise MigrationSafetyError(f"migration attestation is {report['attestation']}")
    try:
        isolated_upgrade._inspect(database, immutable=True)
    except isolated_upgrade._Refused as exc:
        raise MigrationSafetyError(exc.detail) from exc
    _require_offline_regular(database)
    fingerprint = isolated_upgrade._fingerprint(database)
    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')
    for number in range(1000):
        suffix = '' if number == 0 else f'-{number}'
        backup = database.with_name(f'{database.name}.trade-metrics-backup-{stamp}{suffix}')
        try:
            isolated_upgrade._backup(database, backup, immutable=True)
            break
        except FileExistsError:
            continue
    else:
        raise MigrationSafetyError('no free trade metrics backup name')
    _require_offline_regular(database)
    if isolated_upgrade._fingerprint(database) != fingerprint:
        raise MigrationSafetyError(
            f'database changed during backup; not backfilled; backup {backup}'
        )
    try:
        isolated_upgrade._inspect(database, immutable=True)
    except isolated_upgrade._Refused as exc:
        raise MigrationSafetyError(f'{exc.detail}; backup {backup}') from exc
    conn = isolated_upgrade._open(database, readonly=False)
    try:
        conn.isolation_level = None
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA recursive_triggers=ON')
        try:
            summary = backfill_trade_metrics(conn)
        except Exception as exc:
            raise MigrationSafetyError(f'backfill failed; backup {backup}: {exc}') from exc
        return backup, summary
    finally:
        conn.close()
