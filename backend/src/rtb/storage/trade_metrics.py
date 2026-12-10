"""Insert-only persistence for derived per-backtest trade metrics."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from datetime import UTC, datetime

from rtb.analytics.trade_metrics import FORMULA_VERSION, compute_trade_metrics
from rtb.storage.db import transaction

_LOG = logging.getLogger(__name__)


def _object(raw):
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def assemble_trade_metric_inputs(conn: sqlite3.Connection, backtest_id: int) -> dict:
    """Read only evidenced execution inputs; ambiguous associations remain unavailable."""
    row = conn.execute(
        "SELECT timeframe,total_trades FROM backtests WHERE id=?", (backtest_id,)
    ).fetchone()
    if row is None:
        raise KeyError(backtest_id)
    cursor = conn.execute("SELECT * FROM deals WHERE backtest_id=? ORDER BY seq", (backtest_id,))
    names = [col[0] for col in cursor.description]
    deals = [dict(zip(names, deal, strict=True)) for deal in cursor.fetchall()]
    opening = conn.execute(
        "SELECT opening_balance FROM backtest_openings WHERE backtest_id=?", (backtest_id,)
    ).fetchone()
    provenance = dict.fromkeys(('window', 'capital', 'planned_risk', 'sessions', 'broker_clock'),
                               'absent')
    if opening:
        provenance['capital'] = 'backtest_openings.opening_balance'
    inputs = dict(deals=deals, window_start=None, window_end=None,
                  initial_capital=opening[0] if opening else None, chart_period=row[0],
                  planned_risk=None, sessions=None, timezone=None, broker_clock=None,
                  capital_conflict=False, provenance=provenance, native_trade_count=row[1],
                  context_identity=None, window_clock=None)
    links = conn.execute(
        "SELECT candidate_id,stage,inputs_json,evaluation_from_utc,evaluation_to_utc "
        "FROM candidate_backtests WHERE backtest_id=?", (backtest_id,)
    ).fetchall()
    inputs['context_identity'] = sorted([list(link) for link in links], key=repr)
    if len(links) != 1:
        return inputs
    candidate_id, stage, context_raw, start, end = links[0]
    context = _object(context_raw)
    attempt_id = context.get('attempt_id')
    if stage == 'out-of-sample':
        binding = conn.execute(
            "SELECT attempt_id FROM final_oos_bindings WHERE backtest_id=? AND candidate_id=?",
            (backtest_id, candidate_id),
        ).fetchone()
        attempt_id = binding[0] if binding else None
    attempt = None
    if attempt_id:
        attempt = conn.execute(
            "SELECT identity_json,receipt_json FROM professional_stage_attempts "
            "WHERE attempt_id=? AND candidate_id=?", (attempt_id, candidate_id)
        ).fetchone()
    identity = _object(attempt[0]) if attempt else {}
    receipt = _object(attempt[1]) if attempt else {}
    reservation = receipt.get('reservation_identity') or identity
    if not isinstance(reservation, dict):
        reservation = {}
    observed = receipt.get('post_run_evidence') or {}
    if not isinstance(observed, dict):
        observed = {}
    inputs['window_start'] = start or observed.get('actual_window_from_utc')
    inputs['window_end'] = end or observed.get('actual_window_to_utc')
    if inputs['window_start'] and inputs['window_end']:
        inputs['window_clock'] = 'utc'
        provenance['window'] = (
            'candidate_backtests.evaluation_from_utc/evaluation_to_utc'
            if start and end else 'professional_stage_attempts.receipt_json.post_run_evidence'
        )
    nested = context.get('parameters_json')
    if isinstance(nested, dict):
        nested_parameters = nested
    else:
        nested_parameters = _object(nested)
    if nested_parameters:
        parameter_source = 'candidate_backtests.inputs_json.parameters_json'
        parameters = nested_parameters
    elif context and (stage == 'in-sample' or stage.startswith('sensitivity')
                      or any(key.startswith('Inp') for key in context)):
        parameter_source = 'candidate_backtests.inputs_json'
        parameters = context
    elif receipt.get('reservation_identity'):
        parameter_source = (
            'professional_stage_attempts.receipt_json.reservation_identity.requested_parameters_json'
        )
        parameters = _object(reservation.get('requested_parameters_json'))
    else:
        parameter_source = 'professional_stage_attempts.identity_json.requested_parameters_json'
        parameters = _object(reservation.get('requested_parameters_json'))
    if not parameters:
        candidate = conn.execute(
            "SELECT params_json FROM candidates WHERE id=?", (candidate_id,)
        ).fetchone()
        parameters = _object(candidate[0]) if candidate else {}
        parameter_source = 'candidates.params_json'
    risk = parameters.get('InpRiskPerTrade')
    if isinstance(risk, (int, float)) and not isinstance(risk, bool) and risk > 0:
        inputs['planned_risk'] = risk
        provenance['planned_risk'] = parameter_source + '.InpRiskPerTrade'
    profile = conn.execute(
        "SELECT p.profile_json FROM candidates c JOIN campaign_execution_profiles cp "
        "ON cp.campaign_id=c.campaign_id JOIN tester_execution_profiles p ON p.id=cp.profile_id "
        "WHERE c.id=?", (candidate_id,)
    ).fetchall()
    if len(profile) == 1:
        profile_data = _object(profile[0][0])
        deposit = profile_data.get('deposit')
        if isinstance(deposit, dict) and deposit.get('verification') == 'verified':
            value = deposit.get('value')
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                provenance['capital'] = 'tester_execution_profiles.profile_json.deposit'
                if opening and opening[0] != value:
                    inputs['initial_capital'] = None
                    inputs['capital_conflict'] = True
                    provenance['capital'] += ' vs backtest_openings.opening_balance'
                else:
                    inputs['initial_capital'] = value
        for name in ('sessions', 'timezone', 'broker_clock'):
            fact = profile_data.get(name)
            if isinstance(fact, dict) and fact.get('verification') == 'verified':
                inputs[name] = fact.get('value')
                if name in provenance and inputs[name] is not None:
                    provenance[name] = f'tester_execution_profiles.profile_json.{name}'
    return inputs


def trade_metric_fingerprint(conn: sqlite3.Connection, backtest_id: int) -> str:
    """Fingerprint evidenced inputs without performing trade analytics."""
    inputs = assemble_trade_metric_inputs(conn, backtest_id)
    return hashlib.sha256(json.dumps(
        {'formula_version': FORMULA_VERSION, 'inputs': inputs},
        sort_keys=True, separators=(',', ':'), allow_nan=False,
    ).encode()).hexdigest()


def read_trade_metrics(conn: sqlite3.Connection, backtest_id: int) -> dict:
    """Project stored current-formula metrics or calculate without writing."""
    if conn.execute("SELECT 1 FROM backtests WHERE id=?", (backtest_id,)).fetchone() is None:
        raise KeyError(backtest_id)
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='backtest_trade_metrics'"
    ).fetchone()
    fingerprint = trade_metric_fingerprint(conn, backtest_id)
    row = _matching_row(conn, backtest_id, fingerprint) if has_table else None
    if row is not None:
        return {**json.loads(row[3]), "origin": "stored"}
    result = compute_trade_metrics(**assemble_trade_metric_inputs(conn, backtest_id))
    return {**result, "origin": "computed_on_read"}


def _matching_row(conn, backtest_id, fingerprint):
    repo = TradeMetricsRepository(conn)
    for version in (FORMULA_VERSION, FORMULA_VERSION + ':' + fingerprint):
        row = repo.get(backtest_id, version)
        if row is not None and row[2] == fingerprint:
            return row
    return None


def compute_and_store_trade_metrics(conn_or_factory, backtest_id: int) -> None:
    """Compute and insert once, without changing an existing fingerprint."""
    owned = not isinstance(conn_or_factory, sqlite3.Connection)
    conn = conn_or_factory() if owned else conn_or_factory
    try:
        result = compute_trade_metrics(**assemble_trade_metric_inputs(conn, backtest_id))
        try:
            with transaction(conn):
                repo = TradeMetricsRepository(conn)
                existing = repo.get(backtest_id, FORMULA_VERSION)
                version = FORMULA_VERSION
                if existing and existing[2] != result['input_fingerprint']:
                    version += ':' + result['input_fingerprint']
                repo.insert_if_absent(
                    backtest_id, version, result['input_fingerprint'],
                    json.dumps(result, sort_keys=True, separators=(',', ':'), allow_nan=False),
                    datetime.now(UTC).isoformat(),
                )
        except TradeMetricsConflictError:
            _LOG.exception('trade metrics fingerprint conflict for backtest %s', backtest_id)
    finally:
        if owned:
            conn.close()


class BackfillSummary(dict):
    def __init__(self):
        super().__init__(eligible=0, inserted=0, already_present=0, failed=0, skipped_no_deals=0)
        self.failures: list[str] = []


def backfill_trade_metrics(conn: sqlite3.Connection) -> dict[str, int]:
    """Insert missing current-formula metrics, isolating individual failures."""
    summary = BackfillSummary()
    rows = conn.execute(
        "SELECT b.id, EXISTS(SELECT 1 FROM deals d WHERE d.backtest_id=b.id), "
        "b.total_trades FROM backtests b ORDER BY b.id"
    ).fetchall()
    for backtest_id, has_deals, native_trades in rows:
        if not has_deals and not native_trades:
            summary['skipped_no_deals'] += 1
            continue
        summary['eligible'] += 1
        try:
            fingerprint = trade_metric_fingerprint(conn, backtest_id)
            if _matching_row(conn, backtest_id, fingerprint):
                summary['already_present'] += 1
                continue
            sessions = assemble_trade_metric_inputs(conn, backtest_id)['sessions']
            if sessions is not None and (
                not isinstance(sessions, (list, tuple))
                or any(not isinstance(item, str) for item in sessions)
            ):
                raise ValueError('malformed sessions evidence')
            compute_and_store_trade_metrics(conn, backtest_id)
            if _matching_row(conn, backtest_id, fingerprint) is None:
                raise RuntimeError('metrics computation did not insert a row')
        except Exception as exc:
            summary['failed'] += 1
            summary.failures.append(f'backtest {backtest_id}: {type(exc).__name__}: {exc}')
            _LOG.exception('trade metrics backfill failed for backtest %s', backtest_id)
        else:
            summary['inserted'] += 1
    return summary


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
