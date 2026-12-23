"""Read-only cumulative RUN table for one EA version.

The table is projected from each mission's own persisted database, using the
same closure projection the unattended runner renders.  This script never
migrates, opens a writable SQLite connection, launches MT5 or dispatches work.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from rtb.final_results_sources import (
    FinalResultsSource,
    FinalResultsSourceError,
    load_family_registry_sources,
    unresolved_operational_sources,
    unverified_discovery_roots,
)
from rtb.reporting.pipeline_summary import project
from rtb.storage.strategy_library import StrategyLibraryPublicationRepository

SCRIPT_REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCES = SCRIPT_REPO_ROOT / "config" / "final-results-sources.json"
UNAVAILABLE = "unavailable"
DASH = "—"
PENDING = "en curso"
TECHNICAL_STOP = "parada técnica"
NO_CLOSURE = "sin cierre registrado"
HEADER = [
    "Activo",
    "TF",
    "Resultado",
    "Etapa del rechazo",
    "Profit IS (USD)",
    "PF",
    "Trades",
    "DD máx",
    "Win rate",
]
FOOTNOTE = (
    "IS metrics (Profit IS, PF, Trades, DD máx, Win rate) are the base in-sample "
    "backtest, not the optimized point."
)
_STOPPED_TRANSITIONS = frozenset({
    "NEEDS_DECISION", "INSUFFICIENT_EVIDENCE", "REJECTED", "APPROVED",
    "EXPIRED", "REVOKED",
})
_STOPPED_JOB_STATES = frozenset({"failed", "refused", "lost"})


class SourceUnavailable(ValueError):
    def __init__(self, cause: str) -> None:
        self.cause = cause
        super().__init__(cause)


@dataclass(frozen=True, slots=True)
class Diagnostic:
    category: str
    message: str
    always: bool = False


@dataclass(frozen=True, slots=True)
class EaIdentity:
    version_id: str | None
    source_sha256: str | None


@dataclass(frozen=True, slots=True)
class CampaignRecord:
    source_id: str
    source_path: Path
    campaign_id: str
    campaign_row_id: int
    created_at_utc: str
    design_id: str | None
    symbol: str
    timeframe: str
    candidate_public_id: str | None
    mission_id: str | None
    mission_expires_at_utc: str | None
    mission_last_transition: str | None
    drive_job_state: str | None
    identity: EaIdentity | None
    identity_problem: str | None


@dataclass(slots=True)
class TableRow:
    record: CampaignRecord
    outcome: str
    rejection_stage: str
    in_sample: object | None
    out_of_sample: object | None
    oos_reached: bool


def _sha256_hex(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _parse_utc(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,),
    ).fetchone() is not None


def _open_readonly(source: FinalResultsSource) -> sqlite3.Connection:
    path = source.path
    if not path.is_file():
        raise SourceUnavailable("missing")
    try:
        with path.open("rb") as handle:
            if handle.read(16) != b"SQLite format 3\x00":
                raise SourceUnavailable("not_sqlite")
    except OSError as exc:
        raise SourceUnavailable(f"unreadable ({type(exc).__name__})") from exc
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise SourceUnavailable(f"unreadable ({type(exc).__name__})") from exc
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        if not _table_exists(conn, "campaigns"):
            raise SourceUnavailable("missing_schema")
        return conn
    except (sqlite3.Error, SourceUnavailable) as exc:
        conn.close()
        if isinstance(exc, SourceUnavailable):
            raise
        raise SourceUnavailable(f"unreadable ({type(exc).__name__})") from exc


def _version_identity(conn: sqlite3.Connection, version_id: str) -> EaIdentity | None:
    if not _table_exists(conn, "strategy_library_versions"):
        return None
    row = conn.execute(
        "SELECT version_id, source_sha256, manifest_sha256 "
        "FROM strategy_library_versions WHERE version_id=?",
        (version_id,),
    ).fetchone()
    if row is None or row[0] != version_id or not _sha256_hex(row[1]):
        return None
    return EaIdentity(version_id=version_id, source_sha256=row[1])


def _campaign_identity(
    conn: sqlite3.Connection,
    *,
    campaign_row_id: int,
    campaign_public_id: str,
    design_id: str | None,
) -> tuple[EaIdentity | None, str | None]:
    try:
        if _table_exists(conn, "strategy_library_evaluation_links"):
            links = conn.execute(
                "SELECT version_id, manifest_sha256 FROM strategy_library_evaluation_links "
                "WHERE campaign_id=? ORDER BY id ASC",
                (campaign_row_id,),
            ).fetchall()
            if links:
                versions = {row[0] for row in links}
                manifests = {row[1] for row in links}
                if (
                    len(versions) != 1
                    or len(manifests) != 1
                    or not isinstance(next(iter(versions)), str)
                    or not isinstance(next(iter(manifests)), str)
                    or not _sha256_hex(next(iter(manifests)))
                ):
                    return None, "evaluation links disagree or are malformed"
                version_id = next(iter(versions))
                manifest = next(iter(manifests))
                if not _table_exists(conn, "strategy_library_versions"):
                    return None, "linked library version is absent"
                row = conn.execute(
                    "SELECT source_sha256, manifest_sha256 FROM strategy_library_versions "
                    "WHERE version_id=?",
                    (version_id,),
                ).fetchone()
                if row is None or row[1] != manifest or not _sha256_hex(row[0]):
                    return None, "linked library version manifest or source does not match"
                return EaIdentity(version_id=version_id, source_sha256=row[0]), None
    except sqlite3.Error as exc:
        return None, f"evaluation link read failed ({type(exc).__name__})"

    if design_id is None:
        return None, "no strategy design is recorded for the campaign"

    try:
        if _table_exists(conn, "strategy_library_technical_evidence"):
            bound = StrategyLibraryPublicationRepository(conn).versions_bound_to_subject(
                design_id=design_id, campaign_id=campaign_public_id,
            )
            if len(bound) > 1:
                return None, "multiple library versions are bound to this design"
            if len(bound) == 1:
                identity = _version_identity(conn, bound[0])
                if identity is None:
                    return None, "bound library version row is absent or malformed"
                return identity, None
    except (sqlite3.Error, ValueError, TypeError, KeyError):
        return None, "technical evidence binding could not be read"

    try:
        if _table_exists(conn, "strategy_library_registration_pending"):
            pending = conn.execute(
                "SELECT library_strategy_id, provenance_sha256, authored_source_sha256 "
                "FROM strategy_library_registration_pending "
                "WHERE design_id=? AND campaign_id=? ORDER BY id ASC",
                (design_id, campaign_public_id),
            ).fetchall()
            if pending:
                strategies = {row[0] for row in pending}
                provenances = {row[1] for row in pending}
                sources = {row[2] for row in pending}
                if (
                    len(strategies) != 1
                    or len(provenances) != 1
                    or len(sources) != 1
                    or not _sha256_hex(next(iter(provenances)))
                    or not _sha256_hex(next(iter(sources)))
                ):
                    return None, "pending registrations disagree or are malformed"
                strategy_id = next(iter(strategies))
                provenance = next(iter(provenances))
                source_sha = next(iter(sources))
                if _table_exists(conn, "strategy_library_versions"):
                    rows = conn.execute(
                        "SELECT version_id, source_sha256, library_strategy_id "
                        "FROM strategy_library_versions "
                        "WHERE provenance_sha256=? ORDER BY id ASC",
                        (provenance,),
                    ).fetchall()
                    if len(rows) > 1:
                        return None, "multiple library versions share this pending provenance"
                    if len(rows) == 1:
                        version_id, version_source, version_strategy = rows[0]
                        if (
                            version_source != source_sha
                            or version_strategy != strategy_id
                            or not _sha256_hex(version_source)
                        ):
                            return None, "pending identity does not match its library version"
                        return EaIdentity(version_id, version_source), None
                return EaIdentity(None, source_sha), None
    except sqlite3.Error as exc:
        return None, f"pending registration read failed ({type(exc).__name__})"

    smoke_present = False
    try:
        if _table_exists(conn, "strategy_library_native_smoke_receipts"):
            smoke_present = conn.execute(
                "SELECT 1 FROM strategy_library_native_smoke_receipts "
                "WHERE design_id=? AND campaign_id=? LIMIT 1",
                (design_id, campaign_public_id),
            ).fetchone() is not None
    except sqlite3.Error:
        smoke_present = False
    if smoke_present:
        return None, (
            "only native smoke receipts exist; subject_source_sha256 is the "
            "instrumented-source digest, not the authored-source identity"
        )
    return None, "no persisted library version or authored source binding"


def _market_from_design(design_json: object) -> tuple[str, str]:
    if not isinstance(design_json, str):
        return UNAVAILABLE, UNAVAILABLE
    try:
        document = json.loads(design_json)
        market = document.get("market") if isinstance(document, dict) else None
        symbol = market.get("symbol") if isinstance(market, dict) else None
        timeframe = market.get("timeframe") if isinstance(market, dict) else None
    except (ValueError, TypeError):
        return UNAVAILABLE, UNAVAILABLE
    if not isinstance(symbol, str) or not symbol.strip():
        symbol = UNAVAILABLE
    if not isinstance(timeframe, str) or not timeframe.strip():
        timeframe = UNAVAILABLE
    return symbol, timeframe


def _mission_details(
    conn: sqlite3.Connection,
) -> tuple[str | None, str | None, str | None]:
    if not _table_exists(conn, "unattended_missions"):
        return None, None, None
    try:
        rows = conn.execute(
            "SELECT mission_id, expires_at_utc FROM unattended_missions ORDER BY rowid ASC"
        ).fetchall()
    except sqlite3.Error:
        return None, None, None
    if not rows:
        return None, None, None
    mission_id, expires_at_utc = rows[-1]
    last_transition = None
    if _table_exists(conn, "unattended_mission_transitions"):
        try:
            transition = conn.execute(
                "SELECT to_state FROM unattended_mission_transitions "
                "WHERE mission_id=? ORDER BY ordinal DESC LIMIT 1",
                (mission_id,),
            ).fetchone()
        except sqlite3.Error:
            transition = None
        if transition is not None:
            last_transition = transition[0]
    return mission_id, expires_at_utc, last_transition


def _latest_drive_job_state(
    conn: sqlite3.Connection, *, campaign_public_id: str, candidate_public_id: str | None,
) -> str | None:
    if not _table_exists(conn, "operator_jobs"):
        return None
    try:
        row = conn.execute(
            "SELECT state FROM operator_jobs WHERE kind='drive' "
            "AND (campaign_public_id=? OR candidate_public_id=?) "
            "ORDER BY created_at_utc DESC, id DESC LIMIT 1",
            (campaign_public_id, candidate_public_id or ""),
        ).fetchone()
    except sqlite3.Error:
        return None
    return None if row is None else row[0]


def _read_campaign_records(
    conn: sqlite3.Connection,
    source: FinalResultsSource,
    *,
    target_campaign_id: str,
    diagnostics: list[Diagnostic],
) -> list[CampaignRecord]:
    records: list[CampaignRecord] = []
    try:
        campaigns = conn.execute(
            "SELECT id, campaign_id, created_at_utc FROM campaigns ORDER BY id ASC"
        ).fetchall()
    except sqlite3.Error as exc:
        diagnostics.append(Diagnostic(
            "unreadable sources",
            f"source '{source.source_id}' ({source.path.name}) unreadable: "
            f"{type(exc).__name__}",
        ))
        return records
    mission_id, mission_expires, mission_last_transition = _mission_details(conn)
    for campaign_row_id, campaign_id, created_at_utc in campaigns:
        design_id = None
        design_json = None
        if _table_exists(conn, "strategy_designs"):
            try:
                design = conn.execute(
                    "SELECT design_id, design_json FROM strategy_designs "
                    "WHERE campaign_id=? ORDER BY id ASC LIMIT 1",
                    (campaign_row_id,),
                ).fetchone()
            except sqlite3.Error:
                design = None
            if design is not None:
                design_id, design_json = design
        symbol, timeframe = _market_from_design(design_json)
        candidate_public_id = None
        if _table_exists(conn, "candidates"):
            try:
                candidate = conn.execute(
                    "SELECT candidate_id FROM candidates WHERE campaign_id=? "
                    "ORDER BY id DESC LIMIT 1",
                    (campaign_row_id,),
                ).fetchone()
            except sqlite3.Error:
                candidate = None
            if candidate is not None:
                candidate_public_id = candidate[0]
        drive_job_state = _latest_drive_job_state(
            conn,
            campaign_public_id=campaign_id,
            candidate_public_id=candidate_public_id,
        )
        identity, problem = _campaign_identity(
            conn,
            campaign_row_id=campaign_row_id,
            campaign_public_id=campaign_id,
            design_id=design_id,
        )
        record = CampaignRecord(
            source_id=source.source_id,
            source_path=source.path,
            campaign_id=campaign_id,
            campaign_row_id=campaign_row_id,
            created_at_utc=created_at_utc,
            design_id=design_id,
            symbol=symbol,
            timeframe=timeframe,
            candidate_public_id=candidate_public_id,
            mission_id=mission_id,
            mission_expires_at_utc=mission_expires,
            mission_last_transition=mission_last_transition,
            drive_job_state=drive_job_state,
            identity=identity,
            identity_problem=problem,
        )
        records.append(record)
        if identity is None:
            diagnostics.append(Diagnostic(
                "unproven identity",
                f"source '{source.source_id}' ({source.path.name}): campaign "
                f"'{campaign_id}' EA identity not proven ({problem})",
                always=campaign_id == target_campaign_id,
            ))
    return records


def _identity_matches(target: EaIdentity, other: EaIdentity) -> bool:
    if target.version_id is not None and other.version_id is not None:
        return target.version_id == other.version_id
    if (
        target.source_sha256 is not None
        and other.source_sha256 is not None
        and (target.version_id is None or other.version_id is None)
    ):
        return target.source_sha256 == other.source_sha256
    return False


def _classify_nonterminal(
    record: CampaignRecord, *, projection_outcome: str, now_utc: datetime,
) -> str:
    if projection_outcome == "error":
        return TECHNICAL_STOP
    if record.mission_last_transition in _STOPPED_TRANSITIONS:
        return TECHNICAL_STOP
    if record.drive_job_state in _STOPPED_JOB_STATES:
        return TECHNICAL_STOP
    if record.mission_id is not None:
        expires = _parse_utc(record.mission_expires_at_utc)
        if expires is None:
            return NO_CLOSURE
        if expires <= now_utc:
            return TECHNICAL_STOP
        return PENDING
    return NO_CLOSURE


def _project_record(
    record: CampaignRecord, *, now_utc: datetime, diagnostics: list[Diagnostic],
) -> TableRow:
    if record.candidate_public_id is None:
        return TableRow(
            record,
            _classify_nonterminal(record, projection_outcome="unknown", now_utc=now_utc),
            DASH,
            None,
            None,
            False,
        )
    evidence: dict[str, object] = {"status": "success"}
    if record.mission_id is not None:
        evidence["outcome"] = {"mission_id": record.mission_id}
    try:
        summary = project(
            record.source_path,
            record.candidate_public_id,
            evidence,
            run=record.campaign_id,
            symbol=record.symbol,
            timeframe=record.timeframe,
        )
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, AttributeError,
            OverflowError) as exc:
        diagnostics.append(Diagnostic(
            "projection problems",
            f"source '{record.source_id}' ({record.source_path.name}): campaign "
            f"'{record.campaign_id}' projection unavailable ({type(exc).__name__})",
            always=True,
        ))
        return TableRow(record, UNAVAILABLE, DASH, None, None, False)
    raw_outcome = summary.outcome
    if raw_outcome in {"unknown", "error"}:
        outcome = _classify_nonterminal(
            record, projection_outcome=raw_outcome, now_utc=now_utc,
        )
    else:
        outcome = raw_outcome
    rejection_stage = DASH
    if outcome == "REJECTED":
        rejection_stage = next(
            (stage.name for stage in summary.stages if stage.status == "rejected"),
            DASH,
        )
    oos = summary.out_of_sample
    oos_reached = oos.status != "not recorded" or any(
        stage.name in {"out-of-sample", "oos"}
        and stage.status in {"passed", "rejected", "positive-inconclusive"}
        for stage in summary.stages
    )
    return TableRow(
        record,
        outcome,
        rejection_stage,
        summary.in_sample.summary,
        oos.summary,
        oos_reached,
    )


def _fmt_number(value: object, digits: int, suffix: str = "") -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return UNAVAILABLE
    number = float(value)
    if not math.isfinite(number):
        return UNAVAILABLE
    return f"{number:,.{digits}f}{suffix}"


def _fmt_trades(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, int):
        return UNAVAILABLE
    return str(value)


def _metric_cells(summary: object | None) -> list[str]:
    if summary is None:
        return [UNAVAILABLE] * 5
    return [
        _fmt_number(getattr(summary, "net_profit", None), 2),
        _fmt_number(getattr(summary, "profit_factor", None), 2),
        _fmt_trades(getattr(summary, "trade_count", None)),
        _fmt_number(getattr(summary, "max_drawdown_percent", None), 2, "%"),
        _fmt_number(getattr(summary, "win_rate_percent", None), 1, "%"),
    ]


def _oos_cells(summary: object | None) -> list[str]:
    if summary is None:
        return [UNAVAILABLE] * 3
    return [
        _fmt_number(getattr(summary, "net_profit", None), 2),
        _fmt_number(getattr(summary, "profit_factor", None), 2),
        _fmt_trades(getattr(summary, "trade_count", None)),
    ]


def _configure_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def _emit_diagnostics(diagnostics: list[Diagnostic], *, verbose: bool) -> None:
    if not diagnostics:
        return
    if verbose:
        for diagnostic in diagnostics:
            print(
                f"ea_runs_summary: [{diagnostic.category}] {diagnostic.message}",
                file=sys.stderr,
            )
        return
    for diagnostic in diagnostics:
        if diagnostic.always:
            print(f"ea_runs_summary: {diagnostic.message}", file=sys.stderr)
    counts = Counter(diagnostic.category for diagnostic in diagnostics)
    summary = ", ".join(
        f"{category}={counts[category]}" for category in sorted(counts)
    )
    print(
        f"ea_runs_summary: {len(diagnostics)} diagnostics: {summary}; "
        "use --verbose for details",
        file=sys.stderr,
    )


def _print_table(rows: list[TableRow], target_campaign_id: str) -> int:
    with_oos = any(row.oos_reached for row in rows)
    header = list(HEADER)
    if with_oos:
        header += ["Neto OOS", "PF OOS", "Trades OOS"]
    print("| " + " | ".join(header) + " |")
    print("|" + " --- |" * len(header))
    for row in rows:
        mark = "▶ " if row.record.campaign_id == target_campaign_id else ""
        cells = [
            f"{mark}{row.record.symbol}",
            row.record.timeframe,
            row.outcome,
            row.rejection_stage,
            *_metric_cells(row.in_sample),
        ]
        if with_oos:
            cells += _oos_cells(row.out_of_sample)
        print("| " + " | ".join(cells) + " |")
    print(FOOTNOTE)
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--campaign-id", required=True,
        help="RUN to mark and whose EA version to summarize",
    )
    parser.add_argument(
        "--sources",
        type=Path,
        help="Final-results source registry (default: config/final-results-sources.json)",
    )
    parser.add_argument(
        "--operational-db",
        type=Path,
        help="Operational database for the registry's api source",
    )
    parser.add_argument(
        "--now",
        help="Override the current UTC time (ISO-8601), for deterministic checks",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print every source and identity diagnostic instead of the summary",
    )
    args = parser.parse_args(argv)
    if args.now is not None:
        now_utc = _parse_utc(args.now)
        if now_utc is None:
            print(f"ea_runs_summary: invalid --now value '{args.now}'", file=sys.stderr)
            return 2
    else:
        now_utc = datetime.now(UTC)

    if args.sources is None:
        registry = DEFAULT_SOURCES
        repo_root = SCRIPT_REPO_ROOT
    else:
        registry = args.sources.resolve()
        repo_root = Path.cwd().resolve()
    if args.operational_db is not None:
        operational_db: Path | None = args.operational_db.resolve()
    elif args.sources is None and (repo_root / "research.db").is_file():
        operational_db = (repo_root / "research.db").resolve()
    else:
        operational_db = None

    diagnostics: list[Diagnostic] = []
    try:
        sources = load_family_registry_sources(
            registry, api_db_path=operational_db, repo_root=repo_root,
        )
    except (FinalResultsSourceError, OSError, ValueError) as exc:
        print(f"ea_runs_summary: {exc}", file=sys.stderr)
        return 2
    try:
        for entry in unverified_discovery_roots(registry, repo_root=repo_root):
            diagnostics.append(Diagnostic(
                "unverified discovery roots",
                f"discovery root '{entry.get('path', 'unknown')}' unavailable: "
                f"{entry.get('reason', 'unreadable')}",
            ))
    except (OSError, ValueError, TypeError, KeyError, FinalResultsSourceError) as exc:
        diagnostics.append(Diagnostic(
            "discovery root checks",
            f"could not verify discovery roots: {type(exc).__name__}: {exc}",
        ))
    try:
        for entry in unresolved_operational_sources(
            registry, api_db_path=operational_db,
        ):
            source_id = entry.get("source_id", entry.get("path", "operational"))
            diagnostics.append(Diagnostic(
                "unresolved operational sources",
                f"source '{source_id}' unavailable: {entry.get('reason', 'unresolved')}",
            ))
    except (OSError, ValueError, TypeError, KeyError, FinalResultsSourceError) as exc:
        diagnostics.append(Diagnostic(
            "operational source checks",
            f"could not resolve operational sources: {type(exc).__name__}: {exc}",
        ))

    records: list[CampaignRecord] = []
    for source in sources:
        try:
            conn = _open_readonly(source)
        except SourceUnavailable as exc:
            diagnostics.append(Diagnostic(
                "unreadable sources",
                f"source '{source.source_id}' ({source.path.name}) unreadable: {exc.cause}",
            ))
            continue
        try:
            records.extend(_read_campaign_records(
                conn, source,
                target_campaign_id=args.campaign_id,
                diagnostics=diagnostics,
            ))
        finally:
            conn.close()

    target = next(
        (record for record in records if record.campaign_id == args.campaign_id),
        None,
    )
    if target is None:
        _emit_diagnostics(diagnostics, verbose=args.verbose)
        print(f"ea_runs_summary: unknown campaign '{args.campaign_id}'", file=sys.stderr)
        return 1
    if target.identity is None:
        _emit_diagnostics(diagnostics, verbose=args.verbose)
        print(
            f"ea_runs_summary: campaign '{args.campaign_id}' EA identity not proven "
            f"({target.identity_problem})",
            file=sys.stderr,
        )
        return 1

    selected = [
        record for record in records
        if record.identity is not None and _identity_matches(target.identity, record.identity)
    ]
    selected.sort(key=lambda record: (record.created_at_utc or "", record.campaign_id))
    rows = [
        _project_record(record, now_utc=now_utc, diagnostics=diagnostics)
        for record in selected
    ]
    _emit_diagnostics(diagnostics, verbose=args.verbose)
    return _print_table(rows, args.campaign_id)


if __name__ == "__main__":
    raise SystemExit(main())
