"""Insert-only persistence for derived per-backtest trade metrics."""

from __future__ import annotations

import sqlite3


class TradeMetricsConflictError(ValueError):
    """An existing formula identity was computed from different inputs."""


class TradeMetricsRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, backtest_id: int, formula_version: str) -> tuple | None:
        return self._conn.execute(
            "SELECT backtest_id, formula_version, input_fingerprint, metrics_json, "
            "computed_at_utc FROM backtest_trade_metrics "
            "WHERE backtest_id=? AND formula_version=?",
            (backtest_id, formula_version),
        ).fetchone()

    def insert_if_absent(
        self, backtest_id: int, formula_version: str, input_fingerprint: str,
        metrics_json: str, computed_at_utc: str,
    ) -> bool:
        existing = self.get(backtest_id, formula_version)
        if existing is None:
            try:
                self._conn.execute(
                    "INSERT INTO backtest_trade_metrics "
                    "(backtest_id, formula_version, input_fingerprint, metrics_json, "
                    "computed_at_utc) VALUES (?,?,?,?,?)",
                    (backtest_id, formula_version, input_fingerprint, metrics_json,
                     computed_at_utc),
                )
                return True
            except sqlite3.IntegrityError:
                existing = self.get(backtest_id, formula_version)
                if existing is None:
                    raise
        if existing[2] != input_fingerprint:
            raise TradeMetricsConflictError(
                f"backtest {backtest_id} formula {formula_version} "
                "has a different input fingerprint"
            )
        return False
