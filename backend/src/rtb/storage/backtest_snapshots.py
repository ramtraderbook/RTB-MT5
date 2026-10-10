"""Durable, additive snapshot rows for retained backtest evidence.

This module owns BOTH halves of the extension's persistence, and it is
deliberately importable from the API read path: it depends only on the standard
library, `sqlite3`, and the PURE `rtb.backtest_snapshot_contract`. It never
imports the builder (`rtb.backtest_snapshot`), the reuse layer
(`rtb.backtest_snapshot_analysis`), `rtb.reporting`, `rtb.tester` or any
execution surface, so a GET that reads a snapshot can neither build one, ingest
one, launch a tester, migrate, backfill nor write.

The write path is the opposite side of the same coin. `record_snapshot()` is
called INSIDE the caller's already-open transaction (`rtb.storage.ingest` opens
it), so the retained raw bytes and the typed snapshot/rich payloads commit
together with the `backtests` row they describe, or not at all. Two callers
replaying the same evidence converge on ONE row: an identical replay is a
zero-write no-op that preserves the first creation timestamp, and a conflicting
replay for the same identity is refused rather than overwritten.

Two checks are refusal conditions rather than trust: the raw bytes must hash to
the digest the snapshot recorded, and the snapshot's `run_identity` must be the
`run_hash` of the exact `backtests` row this extension is being attached to. A
payload validated here can therefore not describe a different run than the one
the database already persisted.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from typing import Any

from rtb.backtest_snapshot_contract import (
    CALCULATION_VERSION,
    METRIC_DEFINITIONS,
    RICH_CALCULATION_VERSION,
    RICH_METRIC_DEFINITIONS,
    SCHEMA_VERSION,
    Availability,
    BacktestSnapshot,
    RichAnalysis,
    RunRole,
    rich_content_sha256,
    snapshot_content_sha256,
)
from rtb.storage.errors import StorageError

__all__ = [
    "SnapshotAssociation",
    "SnapshotConflictError",
    "SnapshotEvidenceError",
    "SnapshotRecord",
    "SnapshotWrite",
    "absent_summary_payload",
    "record_snapshot",
    "snapshot_identity_rows",
    "snapshot_projection",
    "validate_display_groups",
]


class SnapshotEvidenceError(StorageError):
    """Retained evidence does not correspond to the run it is bound to.

    Raised before any row is written when the raw bytes fail their own recorded
    digest, when the rich payload is bound to a different snapshot content, when
    the public candidate id disagrees with the snapshot identity, or when the
    snapshot's `run_identity` is not the persisted run's own `run_hash`.
    """


class SnapshotConflictError(StorageError):
    """A different payload already exists for this exact snapshot identity.

    The identity scope is the CANDIDATE that retained the extension plus the
    original run, role, stage, attempt and schema/calculation versions. The candidate
    is part of it because the run identity deliberately is not candidate-specific
    (see `rtb.storage.ingest.run_hash()`): one canonical run may be shared by two
    candidates, and each may retain its own extension, while the same candidate still
    carries an initial-IS, a selected-IS and a final-OOS extension at once.
    """


@dataclass(frozen=True, slots=True)
class SnapshotWrite:
    """What the build side hands the write path, before any row exists."""

    snapshot_json: str
    rich_json: str
    raw_report: bytes
    candidate_id: str

    def validate(self) -> tuple[BacktestSnapshot, RichAnalysis]:
        """Parse and cross-check both payloads against the retained raw bytes."""
        try:
            snapshot = BacktestSnapshot.model_validate_json(self.snapshot_json)
            rich = RichAnalysis.model_validate_json(self.rich_json)
        except ValueError as error:
            raise SnapshotEvidenceError(
                f"snapshot payload is not valid evidence: {error}"
            ) from error
        if not self.raw_report:
            raise SnapshotEvidenceError("retained raw report bytes are empty")
        digest = hashlib.sha256(self.raw_report).hexdigest()
        if digest != snapshot.report_sha256:
            raise SnapshotEvidenceError(
                "retained raw report bytes do not match the snapshot's recorded digest"
            )
        if snapshot.identity.candidate_id != self.candidate_id:
            raise SnapshotEvidenceError(
                "snapshot identity names a different candidate than the caller supplied"
            )
        expected = snapshot_content_sha256(snapshot)
        if rich.snapshot_content_sha256 != expected:
            raise SnapshotEvidenceError(
                "rich payload is bound to a different snapshot content than the one supplied"
            )
        return snapshot, rich


@dataclass(frozen=True, slots=True)
class SnapshotRecord:
    """One persisted extension row, as the read path sees it."""

    id: int
    backtest_id: int
    candidate_id: str
    run_identity: str
    stage: str
    attempt_identity: str | None
    role: str
    schema_version: int
    calculation_version: str
    rich_calculation_version: str
    report_sha256: str
    snapshot_content_sha256: str
    rich_content_sha256: str
    raw_report: bytes
    evidence_locator: str
    snapshot_created_at_utc: str
    recorded_at_utc: str


_COLUMNS = (
    "id,backtest_id,candidate_id,run_identity,stage,attempt_identity,role,schema_version,"
    "calculation_version,rich_calculation_version,report_sha256,snapshot_content_sha256,"
    "rich_content_sha256,raw_report,evidence_locator,snapshot_created_at_utc,recorded_at_utc"
)

_IDENTITY_PREDICATE = (
    "candidate_id=? AND backtest_id=? AND stage=? AND attempt_identity=? AND role=? "
    "AND schema_version=? AND calculation_version=? AND rich_calculation_version=?"
)


# '' in the column means "no attempt" (the contract forbids an empty attempt
# identity, so the sentinel is unambiguous). It is stored rather than NULL because
# SQLite treats NULLs as distinct in UNIQUE, which would let the initial role be
# inserted twice for one run.
def _attempt_column(value: str | None) -> str:
    return value or ""


def _record(row: tuple[Any, ...]) -> SnapshotRecord:
    attempt = str(row[5])
    return SnapshotRecord(
        id=int(row[0]), backtest_id=int(row[1]), candidate_id=str(row[2]),
        run_identity=str(row[3]), stage=str(row[4]),
        attempt_identity=attempt or None, role=str(row[6]),
        schema_version=int(row[7]), calculation_version=str(row[8]),
        rich_calculation_version=str(row[9]), report_sha256=str(row[10]),
        snapshot_content_sha256=str(row[11]), rich_content_sha256=str(row[12]),
        raw_report=bytes(row[13]), evidence_locator=str(row[14]),
        snapshot_created_at_utc=str(row[15]), recorded_at_utc=str(row[16]),
    )


def _select_identity(conn: sqlite3.Connection, values: tuple[Any, ...]) -> SnapshotRecord | None:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM backtest_snapshots WHERE {_IDENTITY_PREDICATE}", values
    ).fetchone()
    return None if row is None else _record(row)


def record_snapshot(
    conn: sqlite3.Connection,
    *,
    backtest_id: int,
    candidate_db_id: int,
    recorded_at_utc: str,
    write: SnapshotWrite,
    expected_stage: str | None = None,
) -> tuple[SnapshotRecord, bool]:
    """Append one extension row for `backtest_id`, inside the caller's transaction.

    Returns `(record, created)`. `created=False` means this exact evidence was
    already stored: the pre-existing row is returned untouched, so its first
    creation timestamp survives an identical replay whose `created_at` differs.

    Raises `SnapshotEvidenceError` when the payloads do not correspond to the
    retained bytes or to the persisted run, and `SnapshotConflictError` when a
    different payload already occupies this identity.
    """
    snapshot, rich = write.validate()
    identity = snapshot.identity
    if expected_stage is not None and identity.stage != expected_stage:
        raise SnapshotEvidenceError(
            "snapshot stage disagrees with the candidate stage association being written"
        )
    run = conn.execute("SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)).fetchone()
    if run is None:
        raise SnapshotEvidenceError(f"backtest {backtest_id} does not exist")
    if str(run[0]) != identity.run_identity:
        raise SnapshotEvidenceError(
            "snapshot identity does not name the persisted run being associated"
        )
    candidate = conn.execute(
        "SELECT candidate_id FROM candidates WHERE id=?", (candidate_db_id,)
    ).fetchone()
    if candidate is None:
        raise SnapshotEvidenceError(f"candidate {candidate_db_id} does not exist")
    if str(candidate[0]) != identity.candidate_id:
        raise SnapshotEvidenceError(
            "snapshot identity names a different candidate than the persisted run belongs to"
        )
    values = (
        identity.candidate_id, backtest_id, identity.stage,
        _attempt_column(identity.attempt_identity),
        identity.role.value, identity.schema_version, identity.calculation_version,
        rich.calculation_version,
    )
    existing = _select_identity(conn, values)
    if existing is not None:
        if (
            existing.report_sha256 != snapshot.report_sha256
            or existing.snapshot_content_sha256 != snapshot_content_sha256(snapshot)
            or existing.rich_content_sha256 != rich_content_sha256(rich)
        ):
            raise SnapshotConflictError(
                "a different snapshot payload already occupies this run/stage/attempt/role/version"
            )
        return existing, False
    try:
        cursor = conn.execute(
            "INSERT INTO backtest_snapshots ("
            "backtest_id,candidate_id,run_identity,stage,attempt_identity,role,schema_version,"
            "calculation_version,rich_calculation_version,report_sha256,snapshot_content_sha256,"
            "rich_content_sha256,raw_report,evidence_locator,snapshot_json,rich_json,"
            "snapshot_created_at_utc,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                backtest_id, identity.candidate_id, identity.run_identity, identity.stage,
                _attempt_column(identity.attempt_identity), identity.role.value,
                identity.schema_version, identity.calculation_version, rich.calculation_version,
                snapshot.report_sha256, snapshot_content_sha256(snapshot),
                rich_content_sha256(rich), write.raw_report, snapshot.evidence_locator,
                write.snapshot_json, write.rich_json,
                snapshot.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"), recorded_at_utc,
            ),
        )
    except sqlite3.IntegrityError:
        # Check-then-act, not atomic: a concurrent writer can win the race between
        # the read above and this INSERT. Its complete row is now visible, so the
        # idempotent contract still holds or the conflict is real -- either way the
        # caller's own failed statement wrote nothing.
        raced = _select_identity(conn, values)
        if raced is None:
            raise
        if (
            raced.report_sha256 != snapshot.report_sha256
            or raced.snapshot_content_sha256 != snapshot_content_sha256(snapshot)
            or raced.rich_content_sha256 != rich_content_sha256(rich)
        ):
            raise SnapshotConflictError(
                "a concurrent writer committed a different payload for this snapshot identity"
            ) from None
        return raced, False
    return _record_row(conn, int(cursor.lastrowid)), True


def _record_row(conn: sqlite3.Connection, row_id: int) -> SnapshotRecord:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM backtest_snapshots WHERE id=?", (row_id,)
    ).fetchone()
    assert row is not None
    return _record(row)


def snapshot_identity_rows(
    conn: sqlite3.Connection, backtest_id: int
) -> tuple[SnapshotRecord, ...]:
    """Every persisted extension generation for one run, newest version first."""
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM backtest_snapshots WHERE backtest_id=? "
        "ORDER BY schema_version DESC, calculation_version DESC, "
        "rich_calculation_version DESC, id DESC",
        (backtest_id,),
    ).fetchall()
    return tuple(_record(row) for row in rows)


# Display grouping of the persisted identifiers, across BOTH registries. Which
# identifier belongs beside which is a presentation decision, so it lives here
# rather than in the versioned contract -- but it is still derived and CHECKED:
# `validate_display_groups()` fails unless every registered identifier appears
# exactly once, so a metric added to either registry cannot silently vanish from
# the operator's view. The native pair and the rich alias are never both shown for
# one quantity: the risk group carries the NATIVE drawdown evidence, and the rich
# registry deliberately declares no drawdown metric of its own.
#
# EVERY GROUP LABEL NAMES ITS COUNTING UNIT, because the three populations in this
# area are genuinely different denominators and a reader must not have to guess
# which one a column is over: a completed OPERATION (a provable opening through
# full closure, counted once), a closing DEAL row (the gross column the summary
# publishes), and a paired SLICE (a prorated net, where a partial exit adds another
# slice to the SAME operation). `Estadística por operación cerrada` was the wrong
# unit name for the closing group: that group is measured over MT5 closing-deal
# rows, which is a different series from the provable completed lifecycle.
_DISPLAY_GROUPS: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    ("economy", "Economía", (
        ("rich", "net_profit"), ("rich", "gross_profit"), ("rich", "gross_loss"),
        ("rich", "profit_factor"), ("rich", "expected_payoff"),
        ("rich", "return_to_max_drawdown"), ("rich", "final_balance"),
    )),
    ("risk", "Riesgo y drawdown", (
        ("native", "balance_drawdown_maximal_amount"),
        ("native", "balance_drawdown_maximal_percent"),
        ("native", "balance_drawdown_relative_amount"),
        ("native", "balance_drawdown_relative_percent"),
        ("native", "equity_drawdown_absolute_amount"),
        ("native", "equity_drawdown_maximal_amount"),
        ("native", "equity_drawdown_maximal_percent"),
        ("native", "equity_drawdown_relative_amount"),
        ("native", "equity_drawdown_relative_percent"),
        ("rich", "max_stagnation_days"),
    )),
    ("trades", "Operaciones, deals y tramos", (
        ("native", "native_total_trades"), ("native", "native_total_deals"),
        ("rich", "trade_count"), ("rich", "deal_count"),
        ("rich", "paired_sample_count"), ("rich", "paired_win_count"),
        ("native", "completed_trade_count"), ("native", "incomplete_trade_count"),
        ("native", "paired_slice_count"),
    )),
    ("closing", "Estadística por deal de cierre (bruto)", (
        ("rich", "win_rate_percent"), ("rich", "average_win"), ("rich", "average_loss"),
    )),
    ("paired", "Estadística por tramo emparejado (neto, incluye cierres parciales)", (
        ("rich", "net_win_rate_percent"), ("rich", "average_net_win"),
        ("rich", "average_net_loss"), ("rich", "largest_win"), ("rich", "largest_loss"),
        ("rich", "average_hold_days"), ("rich", "median_hold_days"),
        ("rich", "max_win_streak"), ("rich", "max_loss_streak"),
        ("rich", "payoff_ratio"), ("rich", "breakeven_win_rate_percent"),
    )),
    ("costs", "Costos registrados", (
        ("rich", "recorded_commission_total"), ("rich", "recorded_swap_total"),
        ("rich", "recorded_cost_total"), ("rich", "cost_bearing_slice_count"),
    )),
    ("significance", "Significancia de la muestra", (
        ("rich", "significance_margin_percentage_points"),
        ("rich", "significance_standard_error_percentage_points"),
        ("rich", "significance_margin_in_standard_errors"),
        ("rich", "significance_confidence_low_percent"),
        ("rich", "significance_confidence_high_percent"),
    )),
    ("integrity", "Atribución, exposición y tramos marcados", (
        ("rich", "ambiguous_deal_count"), ("rich", "concurrent_same_side_closes"),
        ("rich", "orphan_count"), ("rich", "orphan_days"),
        ("rich", "orphan_threshold_days"), ("rich", "orphan_threshold_median_days"),
        ("rich", "net_attributed_to_orphans"), ("rich", "net_excluding_orphans"),
        ("rich", "real_exposure_percent"), ("rich", "nominal_exposure_percent"),
        ("rich", "measured_window_days"),
    )),
    ("evidence", "Evidencia nativa e historia", (
        ("native", "history_quality_percent"), ("native", "bars"), ("native", "ticks"),
        ("native", "initial_deposit"),
    )),
)


def display_groups() -> tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...]:
    return _DISPLAY_GROUPS


def validate_display_groups() -> None:
    """Fail unless every registered identifier is displayed exactly once.

    Derived from the two registries rather than hand-maintained, so a metric added
    to either registry cannot silently vanish from the operator's view; the test
    that calls this is what keeps the grouping honest across versions.
    """
    grouped: list[tuple[str, str]] = []
    for _, _, entries in _DISPLAY_GROUPS:
        grouped.extend(entries)
    rich_shown: set[str] = set()
    native_shown: set[str] = set()
    for registry, identifier in grouped:
        if registry == "rich":
            if identifier not in RICH_METRIC_DEFINITIONS:
                raise ValueError(f"display group names an unregistered rich metric: {identifier}")
            rich_shown.add(identifier)
        elif registry == "native":
            if identifier not in METRIC_DEFINITIONS:
                raise ValueError(f"display group names an unregistered native metric: {identifier}")
            native_shown.add(identifier)
        else:
            raise ValueError(f"display group names an unknown registry: {registry}")
    if len(grouped) != len(set(grouped)):
        raise ValueError("display groups repeat an identifier")
    if rich_shown != set(RICH_METRIC_DEFINITIONS) or native_shown != set(METRIC_DEFINITIONS):
        omitted = sorted(set(RICH_METRIC_DEFINITIONS) - rich_shown) + sorted(
            set(METRIC_DEFINITIONS) - native_shown
        )
        raise ValueError(f"display groups omit registered metrics: {omitted}")


def _availability(value: Availability) -> str:
    return value.value


def _native_metric_payload(metric: object) -> dict[str, Any]:
    return {
        "registry": "native_snapshot",
        "identifier": metric.definition.identifier,  # type: ignore[attr-defined]
        "meaning": metric.definition.meaning,  # type: ignore[attr-defined]
        "unit": metric.definition.unit,  # type: ignore[attr-defined]
        "source": metric.definition.source,  # type: ignore[attr-defined]
        "basis": metric.definition.basis,  # type: ignore[attr-defined]
        "formula_version": metric.definition.algorithm,  # type: ignore[attr-defined]
        "curve_basis": metric.definition.curve_basis,  # type: ignore[attr-defined]
        "count_basis": metric.definition.count_basis,  # type: ignore[attr-defined]
        "window_basis": metric.definition.window_basis,  # type: ignore[attr-defined]
        "value": metric.value,  # type: ignore[attr-defined]
        "status": _availability(metric.status),  # type: ignore[attr-defined]
        "reason": metric.reason,  # type: ignore[attr-defined]
        "currency": metric.currency,  # type: ignore[attr-defined]
        "sample_size": metric.sample_size,  # type: ignore[attr-defined]
        "sample_basis": metric.sample_basis,  # type: ignore[attr-defined]
        "quality_flags": list(metric.quality_flags),  # type: ignore[attr-defined]
        "native_traces": [
            {
                "source_label": trace.label,
                "raw_value": trace.raw_value,
                "row_index": trace.row_index,
                "cell_index": trace.cell_index,
            }
            for trace in metric.native_traces  # type: ignore[attr-defined]
        ],
    }


def _rich_metric_payload(metric: object) -> dict[str, Any]:
    return {
        "registry": "rich",
        "identifier": metric.definition.identifier,  # type: ignore[attr-defined]
        "meaning": metric.definition.meaning,  # type: ignore[attr-defined]
        "unit": metric.definition.unit.value,  # type: ignore[attr-defined]
        "source": metric.definition.source,  # type: ignore[attr-defined]
        "basis": metric.definition.basis,  # type: ignore[attr-defined]
        "formula_version": metric.definition.formula_version,  # type: ignore[attr-defined]
        "curve_basis": metric.definition.curve_basis,  # type: ignore[attr-defined]
        "count_basis": metric.definition.count_basis,  # type: ignore[attr-defined]
        "window_basis": metric.definition.window_basis,  # type: ignore[attr-defined]
        "value": metric.value,  # type: ignore[attr-defined]
        "status": _availability(metric.status),  # type: ignore[attr-defined]
        "reason": metric.reason,  # type: ignore[attr-defined]
        "currency": metric.currency,  # type: ignore[attr-defined]
        "sample_size": metric.sample_size,  # type: ignore[attr-defined]
        "sample_basis": metric.sample_basis,  # type: ignore[attr-defined]
        "quality_flags": list(metric.quality_flags),  # type: ignore[attr-defined]
        "native_traces": [],
    }


def _fact_payload(fact: object) -> dict[str, Any]:
    return {
        "value": fact.value,  # type: ignore[attr-defined]
        "status": _availability(fact.status),  # type: ignore[attr-defined]
        "reason": fact.reason,  # type: ignore[attr-defined]
        "source_ref": fact.source_ref,  # type: ignore[attr-defined]
    }


def _context_payload(snapshot: BacktestSnapshot) -> dict[str, Any]:
    context = snapshot.context
    return {
        "model": _fact_payload(context.model),
        "timeframe": _fact_payload(context.timeframe),
        "configured_start": _fact_payload(context.configured_start),
        "configured_end": _fact_payload(context.configured_end),
        "configured_clock": _fact_payload(context.configured_clock),
        "parameters_json": _fact_payload(context.parameters_json),
        "code_identity": _fact_payload(context.code_identity),
        "profile_identity": _fact_payload(context.profile_identity),
        "dataset_identity": _fact_payload(context.dataset_identity),
        "receipt_reference": _fact_payload(context.receipt_reference),
        "authentication": _fact_payload(context.authentication),
        "risk_sizing": _fact_payload(context.risk_sizing),
        "report_symbol": _fact_payload(snapshot.report_symbol),
        "report_expert": _fact_payload(snapshot.report_expert),
        "report_period": _fact_payload(snapshot.report_period),
        "report_timeframe": _fact_payload(snapshot.report_timeframe),
        "report_window_start": _fact_payload(snapshot.report_window_start),
        "report_window_end": _fact_payload(snapshot.report_window_end),
        "observed_start": _fact_payload(snapshot.observed_start),
        "observed_end": _fact_payload(snapshot.observed_end),
        "observed_clock": _fact_payload(snapshot.observed_clock),
        "currency": _fact_payload(snapshot.currency),
    }


def _panel_payload(panel: object) -> dict[str, Any]:
    return {
        "key": panel.key,  # type: ignore[attr-defined]
        "label": panel.label,  # type: ignore[attr-defined]
        "kind": panel.kind,  # type: ignore[attr-defined]
        "status": _availability(panel.status),  # type: ignore[attr-defined]
        "reason": panel.reason,  # type: ignore[attr-defined]
        "references": list(panel.references),  # type: ignore[attr-defined]
        "flags": [
            {
                "identifier": flag.identifier,
                "meaning": flag.meaning,
                "value": flag.value,
                "status": _availability(flag.status),
                "reason": flag.reason,
            }
            for flag in panel.flags  # type: ignore[attr-defined]
        ],
        "rows": [
            {
                "key": row.key,
                "label": row.label,
                "is_empty": row.is_empty,
                "measures": [
                    {
                        "name": measure.name,
                        "unit": measure.unit.value,
                        "value": measure.value,
                        "status": _availability(measure.status),
                        "reason": measure.reason,
                    }
                    for measure in row.measures
                ],
            }
            for row in panel.rows  # type: ignore[attr-defined]
        ],
    }


# The existing 19-field `PerformanceSummary` section of the read model. It is
# carried SEPARATELY from the grouped registry because it is the summary the
# program already computes and names, field by field: a reader looking for
# `final_balance` or `first_trade_at` finds the field it knows by name, while the
# grouped sections carry the same quantities under their own population basis.
# A payload written before this section existed reports it ABSENT rather than
# recomputing anything on read.
_SUMMARY_ABSENT_REASON = "this_extension_version_predates_the_summary_section"


def absent_summary_payload() -> dict[str, Any]:
    """The summary section of a run with no readable extension at all.

    Public because the initial-stage read path has TWO absence shapes (no run bound
    to the stage, and a bound run without the extension) and both present the same
    section; one definition keeps them from drifting.
    """
    return {
        "available": False,
        "unavailable_reason": _SUMMARY_ABSENT_REASON,
        "values": [],
        "timestamps": [],
        "time_context": None,
    }


def _summary_value_payload(item: object) -> dict[str, Any]:
    return {
        "field": item.field,  # type: ignore[attr-defined]
        "value": item.value,  # type: ignore[attr-defined]
        "status": _availability(item.status),  # type: ignore[attr-defined]
        "reason": item.reason,  # type: ignore[attr-defined]
        "unit": item.unit.value,  # type: ignore[attr-defined]
        "basis": item.basis,  # type: ignore[attr-defined]
        "population": item.population,  # type: ignore[attr-defined]
        "currency": item.currency,  # type: ignore[attr-defined]
    }


def _summary_timestamp_payload(item: object) -> dict[str, Any]:
    return {
        "field": item.field,  # type: ignore[attr-defined]
        "value": item.value,  # type: ignore[attr-defined]
        "status": _availability(item.status),  # type: ignore[attr-defined]
        "reason": item.reason,  # type: ignore[attr-defined]
        "clock": item.clock,  # type: ignore[attr-defined]
    }


def summary_projection(rich: RichAnalysis) -> dict[str, Any]:
    """The summary section of one persisted rich payload, verbatim or absent."""
    if not rich.summary:
        return absent_summary_payload()
    context = rich.time_context
    return {
        "available": True,
        "unavailable_reason": None,
        "values": [_summary_value_payload(item) for item in rich.summary],
        "timestamps": [_summary_timestamp_payload(item) for item in rich.timestamps],
        "time_context": None if context is None else {
            "clock": context.clock,
            "clock_reason": context.clock_reason,
            "window_from": context.window_from,
            "window_to": context.window_to,
            "window_status": _availability(context.window_status),
            "window_reason": context.window_reason,
        },
    }


@dataclass(frozen=True, slots=True)
class SnapshotAssociation:
    """The EXACT association a reader is asking about, never a guess.

    One canonical run may legitimately hold more than one extension -- an initial-IS
    run, a selected-IS run and a final-OOS run can all be bound to the same
    immutable backtest row -- and, because the run identity covers only the binding,
    the metrics and the ordered deals, TWO candidates can legitimately be bound to
    the SAME run. So "the extension of this run" is not a determined question: the
    candidate and the run have to be declared alongside the role, stage and attempt.

    Every field is a DECLARED fact the caller already holds: `candidate_id` is the
    public candidate the reader is answering for (resolved from its own candidate
    row), `run_identity` is that run's immutable persisted public identity, and the
    role/stage/attempt are the producer's own record. `attempt_identity=None` means
    the no-attempt sentinel the initial producer writes, not "any attempt";
    `stage=None` and a `None` candidate/run leave that field unconstrained, which a
    caller should only do when its own record does not name one. Nothing is ever
    inferred from row order, `created_at`, or what a retained payload claims.
    """

    role: RunRole
    stage: str | None = None
    attempt_identity: str | None = None
    candidate_id: str | None = None
    run_identity: str | None = None


def _matches_association(record: SnapshotRecord, association: SnapshotAssociation) -> bool:
    """Whether `record` carries EXACTLY the declared association."""
    if record.role != association.role.value:
        return False
    if association.stage is not None and record.stage != association.stage:
        return False
    if association.candidate_id is not None and record.candidate_id != association.candidate_id:
        return False
    if association.run_identity is not None and record.run_identity != association.run_identity:
        return False
    return record.attempt_identity == association.attempt_identity


def _absent_projection(reason: str, detail: str | None = None) -> dict[str, Any]:
    """The read model of an extension the caller cannot be given, with its reason.

    `unavailable_detail` is ALWAYS published, explicitly `None` when this refusal carries no
    further explanation. Every other key of the public contract is stated on this path too,
    so a consumer never has to tell "this refusal has no detail" apart from "the detail key
    was not published" -- and the typed API contract, which defaults the field to null,
    describes exactly the bytes this reader produced. An explicit `None` is the absence of an
    explanation; it is never a measured value.
    """
    return {
        "available": False,
        "unavailable_reason": reason,
        "unavailable_detail": detail,
        "identity": None,
        "evidence": None,
        "context": None,
        "groups": [],
        "panels": [],
        "summary": absent_summary_payload(),
        "notes": [],
    }


def _payload_identity_disagrees_with_row(
    record: SnapshotRecord, snapshot: BacktestSnapshot, rich: RichAnalysis
) -> bool:
    """Whether the payload's identity is NOT the identity the row persists.

    Compared field by field -- candidate, run, role, stage, the NORMALIZED attempt
    sentinel and all three versions -- because the identity a scoped read matched is
    the ROW's, and a payload that agrees about the candidate and run while lying about
    its role, stage, attempt or versions would otherwise be served as this
    association's evidence. The row is the authority: the writer derived these columns
    from the payload it validated at write time, so a mismatch means the bytes were
    swapped afterwards.
    """
    identity = snapshot.identity
    return (
        record.candidate_id != identity.candidate_id
        or record.run_identity != identity.run_identity
        or record.role != identity.role.value
        or record.stage != identity.stage
        or record.attempt_identity != identity.attempt_identity
        or record.schema_version != identity.schema_version
        or record.calculation_version != identity.calculation_version
        or record.rich_calculation_version != rich.calculation_version
    )


def snapshot_projection(
    conn: sqlite3.Connection,
    backtest_id: int,
    *,
    association: SnapshotAssociation | None = None,
) -> dict[str, Any]:
    """The organized read model of ONE retained extension of one run.

    `association` is the caller's DECLARED scope and is honoured EXACTLY: only a
    record matching every declared field -- role, stage, attempt, candidate and run
    identity -- is returned, so a foreign candidate, a foreign role/stage/attempt, or
    a newer row belonging to somebody else can never be served. Absent a scope
    (legacy callers), the projection answers only while the run holds exactly ONE
    record, which is the shape a single-extension run has; a run holding several is
    reported as AMBIGUOUS with its reason rather than answered with whichever row
    sorts first, and an extension written by a newer schema/calculation version is
    reported as unsupported rather than read as the newest.

    A retained row's payload never speaks for itself: the candidate and run
    identity it carries must agree with the row that persists it, or the extension
    is reported as unavailable instead of serving another candidate's identity,
    context or values.

    `persisted_generations` counts the retained versions of the DECLARED
    association, which is the scope this payload actually describes.

    SELECT-only: it never inserts, migrates, backfills or rebuilds anything. An
    absent extension -- or a scope this run does not carry -- is reported as absent
    with its reason, never synthesized and never substituted.
    """
    records = snapshot_identity_rows(conn, backtest_id)
    if association is None:
        if not records:
            return _absent_projection(
                "no_retained_extension_for_this_run",
                "legacy_run_without_the_additive_extension",
            )
        if len(records) > 1:
            return _absent_projection(
                "several_retained_extensions_share_this_run_declare_the_association"
            )
        scoped = records
    else:
        scoped = [record for record in records if _matches_association(record, association)]
        if not scoped:
            return _absent_projection("no_retained_extension_for_the_declared_association")
        if len(scoped) > 1:
            return _absent_projection(
                "several_retained_extension_versions_match_the_declared_association"
            )
    record = scoped[0]
    if (
        record.schema_version != SCHEMA_VERSION
        or record.calculation_version != CALCULATION_VERSION
        or record.rich_calculation_version != RICH_CALCULATION_VERSION
    ):
        return _absent_projection(
            "retained_extension_version_is_unsupported_by_this_build"
        )
    evidence = {
        "report_sha256": record.report_sha256,
        "retained_raw_report": True,
        "raw_report_byte_length": len(record.raw_report),
        "raw_report_sha256": hashlib.sha256(record.raw_report).hexdigest(),
        "evidence_locator": record.evidence_locator,
        "snapshot_content_sha256": record.snapshot_content_sha256,
        "rich_content_sha256": record.rich_content_sha256,
        "snapshot_created_at_utc": record.snapshot_created_at_utc,
        "recorded_at_utc": record.recorded_at_utc,
        "persisted_generations": len(scoped),
    }
    base: dict[str, Any] = {
        "available": False,
        "unavailable_reason": None,
        # The one optional field of the public contract is published here as well, so the
        # key set of a served payload is the same whether the extension was read or refused.
        "unavailable_detail": None,
        "identity": None,
        "evidence": evidence,
        "context": None,
        "groups": [],
        "panels": [],
        "summary": absent_summary_payload(),
        "notes": [],
    }
    if evidence["raw_report_sha256"] != record.report_sha256:
        base["unavailable_reason"] = "retained_raw_bytes_do_not_match_their_recorded_digest"
        return base
    try:
        snapshot = BacktestSnapshot.model_validate_json(
            conn.execute(
                "SELECT snapshot_json FROM backtest_snapshots WHERE id=?", (record.id,)
            ).fetchone()[0]
        )
        rich_row = conn.execute(
            "SELECT rich_json FROM backtest_snapshots WHERE id=?", (record.id,)
        ).fetchone()
        rich = RichAnalysis.model_validate_json(rich_row[0])
    except ValueError:
        base["unavailable_reason"] = "persisted_snapshot_payload_is_malformed"
        return base
    if record.snapshot_content_sha256 != snapshot_content_sha256(snapshot):
        base["unavailable_reason"] = "persisted_snapshot_content_digest_mismatch"
        return base
    if record.rich_content_sha256 != rich_content_sha256(rich):
        base["unavailable_reason"] = "persisted_rich_content_digest_mismatch"
        return base
    # THE PAYLOAD'S OWN CLAIMS ARE NOT AUTHORITY, and two candidates may legitimately
    # share one canonical run. EVERY field of the persisted identity -- candidate, run,
    # role, stage, the normalized attempt and all three versions -- must be the one the
    # row persists, so a swapped, re-hashed or foreign payload is reported unavailable
    # rather than served. (A scoped read has already matched the ROW against the
    # caller's declared facts; this check re-derives the same tuple from the payload
    # side, which is where a lie would have to live.)
    if _payload_identity_disagrees_with_row(record, snapshot, rich):
        base["unavailable_reason"] = (
            "retained_snapshot_payload_disagrees_with_its_persisted_row"
        )
        return base
    if rich.snapshot_content_sha256 != snapshot_content_sha256(snapshot):
        base["unavailable_reason"] = "persisted_rich_payload_is_bound_to_a_different_snapshot"
        return base
    native = {metric.definition.identifier: metric for metric in snapshot.metrics}
    derived = {metric.definition.identifier: metric for metric in rich.metrics}
    groups = [
        {
            "key": key,
            "label": label,
            "metrics": [
                _native_metric_payload(native[identifier]) if registry == "native"
                else _rich_metric_payload(derived[identifier])
                for registry, identifier in entries
            ],
        }
        for key, label, entries in _DISPLAY_GROUPS
    ]
    base.update(
        available=True,
        identity={
            "candidate_id": snapshot.identity.candidate_id,
            "run_identity": snapshot.identity.run_identity,
            "stage": snapshot.identity.stage,
            "role": snapshot.identity.role.value,
            "attempt_identity": snapshot.identity.attempt_identity,
            "schema_version": snapshot.identity.schema_version,
            "calculation_version": snapshot.identity.calculation_version,
            "rich_calculation_version": rich.calculation_version,
        },
        context=_context_payload(snapshot),
        groups=groups,
        panels=[_panel_payload(panel) for panel in rich.panels],
        summary=summary_projection(rich),
        notes=list(rich.notes),
    )
    return base
