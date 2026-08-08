from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path

from rtb.storage import db, schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.rowid_audit import audit_non_positive_rowids


ROOT = Path(__file__).resolve().parents[4]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_snapshot(path: Path) -> dict[str, str | None]:
    return {
        suffix or "db": sha256(Path(f"{path}{suffix}"))
        if Path(f"{path}{suffix}").exists()
        else None
        for suffix in ("", "-wal", "-shm")
    }


def inspect(connection: sqlite3.Connection) -> dict[str, object]:
    attestation = verify_migration_attestation(connection)
    rowids = audit_non_positive_rowids(connection)
    return {
        "schema_version": schema.current_version(connection),
        "schema_sha256": schema._canonical_schema_sha256(connection),
        "attestation": attestation.verdict,
        "rowid_verdict": rowids.verdict,
        "rowid_checked": list(rowids.checked),
        "rowid_immune": list(rowids.immune),
        "rowid_blocked": [item.table for item in rowids.blocked],
        "rowid_uncheckable": [item.table for item in rowids.uncheckable],
    }


def seed_deal_parent(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
        "timeframe, created_at_utc) VALUES ('s', 1, 1, 'EURUSD', 'H1', 'x')"
    )
    connection.execute(
        "INSERT INTO backtests (run_hash, strategy_id, strategy_version, magic_number, "
        "symbol, timeframe, ingested_at_utc, total_net_profit, gross_profit, "
        "gross_loss, total_trades) VALUES "
        "('h', 's', 1, 1, 'EURUSD', 'H1', 'x', 1, 1, 0, 1)"
    )


def insert_deal(connection: sqlite3.Connection, *, rowid: int | None, seq: int) -> None:
    columns = (
        "backtest_id, seq, time_utc, deal_ticket, symbol, type, volume, price, "
        "commission, swap, profit"
    )
    values: tuple[object, ...] = (1, seq, f"2024-01-{seq + 1:02d}", 100 + seq)
    if rowid is not None:
        columns = f"id, {columns}"
        values = (rowid, *values)
    connection.execute(
        f"INSERT INTO deals ({columns}) VALUES "
        f"({','.join('?' for _ in values)}, 'EURUSD', 'buy', 0.1, 1.1, 0, 0, 1)",
        values,
    )


def main() -> None:
    result: dict[str, object] = {"latest_version": schema.latest_version()}

    with contextlib.closing(db.connect(":memory:")) as fresh:
        result["fresh_v28"] = inspect(fresh)

    with contextlib.closing(sqlite3.connect(":memory:")) as planted:
        schema.apply_migrations(planted, target_version=27)
        seed_deal_parent(planted)
        insert_deal(planted, rowid=-1, seq=1)
        planted.commit()
        schema.apply_migrations(planted)
        insert_deal(planted, rowid=None, seq=2)
        result["planted_upgrade"] = {
            **inspect(planted),
            "deal_count_after_legitimate_insert": planted.execute(
                "SELECT COUNT(*) FROM deals"
            ).fetchone()[0],
        }

    databases = [ROOT / "research.db", ROOT / "backend" / "var" / "rtb.db"]
    before = {str(path.relative_to(ROOT)): file_snapshot(path) for path in databases}
    copies: dict[str, object] = {}
    readonly: dict[str, object] = {}
    with tempfile.TemporaryDirectory(prefix="rtb-verify-") as temporary:
        temporary_root = Path(temporary)
        for index, path in enumerate(databases):
            key = str(path.relative_to(ROOT))
            source = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                readonly[key] = inspect(source)
                copy_path = temporary_root / f"copy-{index}.db"
                destination = sqlite3.connect(copy_path)
                try:
                    source.backup(destination)
                finally:
                    destination.close()
            finally:
                source.close()
            with contextlib.closing(db.connect(copy_path)) as upgraded:
                copies[key] = inspect(upgraded)
    after = {str(path.relative_to(ROOT)): file_snapshot(path) for path in databases}
    result["readonly_originals"] = readonly
    result["upgraded_copies"] = copies
    result["original_files_unchanged"] = before == after
    result["original_file_hashes"] = after

    assert result["latest_version"] == 28
    assert result["fresh_v28"]["attestation"] == "verified"
    assert result["fresh_v28"]["rowid_verdict"] == "clean"
    assert result["planted_upgrade"]["deal_count_after_legitimate_insert"] == 2
    assert result["planted_upgrade"]["rowid_verdict"] == "clean"
    assert all(item["attestation"].startswith("verified") for item in readonly.values())
    assert all(item["rowid_verdict"] == "clean" for item in readonly.values())
    assert all(item["attestation"].startswith("verified") for item in copies.values())
    assert all(item["rowid_verdict"] == "clean" for item in copies.values())
    assert result["original_files_unchanged"] is True

    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
