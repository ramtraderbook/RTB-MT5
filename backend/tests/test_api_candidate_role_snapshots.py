"""U4b.2 — the API dossier and the narrative answer from the SAME extensions.

What this module proves, and what it deliberately does not:

- The public ``GET /candidates/{id}/dossier`` carries an OPTIONAL, TYPED
  ``role_snapshots`` field whose three role entries are produced by the SAME
  selectors and the SAME :func:`snapshot_projection` call the narrative
  (``GET /final-results-report/{id}``) uses, so the two surfaces cannot disagree
  about a value, a basis, a group, a summary or a version.
- The three roles are scoped by the NUMERIC candidate row and by the run identity,
  stage and authenticated attempt that THIS reader resolved. A foreign candidate's
  extension is never substituted for this candidate's, on a run SHARED by two
  candidates or otherwise; a foreign run or a foreign attempt is never served; and an
  association with no matching retained extension is reported as an explicit absence
  with its own reason.
- ``available``, ``0`` and ``null`` are three different facts. A measured ``0``
  stays ``0``; an unavailable measurement keeps ``value is None`` with its own
  ``status`` and ``reason``; a role with no readable extension reports its reason.
- The whole read is SELECT-only: it never inserts, migrates, rebuilds, launches or
  authenticates anything, and it survives a real close/reopen.

The evidence artifact this module writes to ``RTB_U4B_REOPEN_PROOF`` is populated
exclusively from the ACTUAL after-reopen HTTP responses and the actual persisted
projection — never from a hand-built DTO. The frontend ``RoleSnapshot`` test reads
that same artifact, so the two surfaces are pinned to one observation rather than
to two independently invented fixtures.

The database is a disposable temporary one. The only corruption performed is on
that temporary database, through the same test-owned trigger drop the accepted
read-path tests use, because the production write-once trigger is exactly what
makes it impossible in production.
"""

from __future__ import annotations

import json
import os
import sqlite3
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.api.models import (
    RoleSnapshotFactProjection,
    RoleSnapshotMetricProjection,
    RoleSnapshotProjection,
    RoleSnapshotRoleEntryProjection,
    RoleSnapshotsProjection,
    RoleSnapshotSummaryTimestampProjection,
    RoleSnapshotSummaryValueProjection,
)
from rtb.backtest_snapshot_contract import (
    SUMMARY_NUMERIC_FIELDS,
    SUMMARY_TIMESTAMP_FIELDS,
    RunContext,
    RunRole,
    SnapshotIdentity,
)
from rtb.native_report import parse_report_bytes
from rtb.reporting.models import RunIdentity
from rtb.storage import db
from rtb.storage.backtest_snapshot_service import build_snapshot_write
from rtb.storage.backtest_snapshots import (
    SnapshotAssociation,
    record_snapshot,
    snapshot_projection,
)
from rtb.storage.campaigns import CandidateBacktestRepository
from rtb.storage.evaluation_read_model import get_final_evaluation
from rtb.storage.final_results_report import role_snapshots
from rtb.storage.repositories import StrategyRepository
from tests.test_api_final_results import _campaign, _candidate, _final_backtest, _seed_catalog
from tests.test_api_final_results_report import _seed_authenticated_detail
from tests.test_backtest_snapshot import deal, raw_report

NOW = datetime(2026, 9, 30, 12, 0, tzinfo=UTC)
RECORDED = "2026-09-30T12:00:00Z"
# The three role sentinels: distinct enough that a substitution is unmistakable.
INITIAL_SENTINEL = 111.0
SELECTED_SENTINEL = 222.0
FINAL_SENTINEL = 333.0
# The authenticated attempt ids the shared seeding helper commits.
SELECTED_ATTEMPT = "1" * 64
FINAL_ATTEMPT = "2" * 64
# The reservation's frozen design hash, which `strategy_designs` must carry for the
# selected binding to verify.
DESIGN_CODE_SHA256 = "d" * 64
# The run the accepted helper stores for the shared selected/final backtest row.
SHARED_RUN_IDENTITY = "e" * 64
# A SECOND candidate's own retained value on the SAME canonical run: one value pair is
# what makes a substitution between the two candidates unmistakable. It is declared
# here as fixture data rather than derived from the original candidate's report.
SIBLING_SENTINEL = 3888.5
# A REAL canonical run that is not the one the candidate's authenticated final binding
# names: the catalogue fixture's rejected strategy run, which makes it the wrong run
# for the final-OOS role and the right run for a foreign candidate's own association.
WRONG_RUN_IDENTITY = "final-strategy-rejected-1"

PRISTINE_DB = "u4b-role-snapshots"


def _client(path: Path, tmp_path: Path) -> TestClient:
    return TestClient(
        create_app(ApiSettings(db_path=path, registry_path=tmp_path / "terminals.yaml")),
        base_url="http://127.0.0.1",
    )


def _synthetic_report(net_profit: float, *, without_relative_drawdown: bool) -> bytes:
    """A valid native report whose summary names `net_profit`.

    `Balance Drawdown Relative` is REMOVED for the initial role so the retained
    extension really does carry a measurement it could not establish: that gives the
    null-vs-zero distinction a persisted source instead of an invented one.
    """
    return raw_report(
        (deal(2, "in"), deal(3, "out")),
        required={"Total Net Profit:": repr(net_profit)},
        extra={"Balance Drawdown Relative:": None} if without_relative_drawdown else None,
    )


def _record_extension(
    conn: sqlite3.Connection,
    *,
    candidate_public_id: str,
    candidate_db_id: int,
    stage: str,
    role: RunRole,
    raw: bytes,
    run_identity: str,
    attempt_identity: str | None = None,
) -> None:
    """Append ONE role's extension through the real persisting service."""
    write = build_snapshot_write(
        raw,
        parse_report_bytes(raw),
        identity=SnapshotIdentity(
            candidate_id=candidate_public_id,
            run_identity=run_identity,
            stage=stage,
            role=role,
            attempt_identity=attempt_identity,
        ),
        run_identity=RunIdentity(
            symbol="EURUSD",
            period="H1",
            candidate_id=candidate_public_id,
            stage=stage,
            window_from="2024-01-01",
            window_to="2024-03-01",
        ),
        created_at=NOW,
        evidence_locator="fixture:retained-native-report",
    )
    record_snapshot(
        conn,
        backtest_id=int(
            conn.execute(
                "SELECT id FROM backtests WHERE run_hash=?", (run_identity,)
            ).fetchone()[0]
        ),
        candidate_db_id=candidate_db_id,
        recorded_at_utc=RECORDED,
        write=write,
        expected_stage=stage,
    )


def _candidate_row(
    conn: sqlite3.Connection, candidate_public_id: str
) -> tuple[int, int, str | None]:
    row = conn.execute(
        "SELECT id, campaign_id, lineage_strategy_id FROM candidates WHERE candidate_id=?",
        (candidate_public_id,),
    ).fetchone()
    assert row is not None
    return int(row[0]), int(row[1]), row[2]


def _bind_selected_attempt(
    conn: sqlite3.Connection,
    *,
    candidate_public_id: str,
    candidate_db_id: int,
) -> None:
    """Make the narrative's selected Model4 run VERIFIABLY bound.

    This reproduces, as test-owned SQL on a disposable database, the three persisted
    facts the driver's own writer commits and the narrative re-checks:

    1. `strategy_designs.code_sha256` is the frozen design hash the receipt
       reservation names, so the authenticated context carries a code identity the
       candidate actually owns;
    2. `candidate_backtests.inputs_json` names the exact attempt, parameters, digests
       and windows the authenticated receipt resolved;
    3. the attempt's `outcome_json` carries the metric values the run's own persisted
       metrics must equal.

    Forging a verifier verdict is NOT what this does: it writes the inputs a real
    writer writes and lets the reader's own authentication decide.
    """
    shared = conn.execute(
        "SELECT backtest_id, metrics_json FROM oos_results WHERE candidate_id=?",
        (candidate_db_id,),
    ).fetchone()
    assert shared is not None
    backtest_id = int(shared[0])
    metrics = conn.execute(
        "SELECT total_net_profit,total_trades FROM backtests WHERE id=?", (backtest_id,)
    ).fetchone()
    receipt = json.loads(
        conn.execute(
            "SELECT receipt_json FROM professional_stage_attempts "
            "WHERE candidate_id=? AND stage='winner-revalidation'",
            (candidate_db_id,),
        ).fetchone()[0]
    )
    reservation = json.loads(
        conn.execute(
            "SELECT identity_json FROM professional_stage_attempts "
            "WHERE candidate_id=? AND stage='winner-revalidation'",
            (candidate_db_id,),
        ).fetchone()[0]
    )
    # The mint's own ORDER, reproduced: a design row is CREATED `DRAFTED` (the schema
    # refuses any other insert status), and the candidate binding -- `candidate_id`,
    # `code_sha256`, finalize stamp, terminal status -- is written by the sanctioned
    # finalize UPDATE, which the schema refuses unless the candidate is GENERATED at
    # that instant. This disposable fixture was built by the accepted helper all the
    # way to its recorded OOS result, so the pre-OOS state is no longer reachable
    # through the guard -- hence the same test-owned trigger drop the accepted
    # read-path tests already use -- and the state is RESTORED immediately, so every
    # fact the readers check is the one the accepted fixture built.
    design_id = f"{candidate_public_id}-design"
    conn.execute(
        "INSERT INTO strategy_designs (design_id,campaign_id,design_json,status,"
        "created_at_utc) VALUES (?,?,?,'DRAFTED',?)",
        (
            design_id,
            _candidate_row(conn, candidate_public_id)[1],
            "{}",
            "2024-01-01T00:00:00Z",
        ),
    )
    conn.execute("DROP TRIGGER candidates_no_regression_after_own_oos")
    original_state = conn.execute(
        "SELECT state FROM candidates WHERE id=?", (candidate_db_id,)
    ).fetchone()[0]
    conn.execute("UPDATE candidates SET state='GENERATED' WHERE id=?", (candidate_db_id,))
    try:
        conn.execute(
            "UPDATE strategy_designs SET candidate_id=?, code_sha256=?, status='GENERATED', "
            "finalized_at_utc=? WHERE design_id=?",
            (
                candidate_db_id,
                DESIGN_CODE_SHA256,
                "2024-01-01T00:00:00Z",
                design_id,
            ),
        )
    finally:
        conn.execute(
            "UPDATE candidates SET state=? WHERE id=?", (original_state, candidate_db_id)
        )
    inputs = {
        "attempt_id": SELECTED_ATTEMPT,
        "parameters_json": reservation["requested_parameters_json"],
        "receipt_sha256": conn.execute(
            "SELECT receipt_sha256 FROM professional_stage_attempts "
            "WHERE candidate_id=? AND stage='winner-revalidation'",
            (candidate_db_id,),
        ).fetchone()[0],
        "report_sha256": receipt["report_sha256"],
        "requested_window_from_utc": reservation["requested_window_from_utc"],
        "requested_window_to_utc": reservation["requested_window_to_utc"],
        "observed_window_from_utc": receipt["post_run_evidence"]["actual_window_from_utc"],
        "observed_window_to_utc": receipt["post_run_evidence"]["actual_window_to_utc"],
    }
    conn.execute(
        "UPDATE candidate_backtests SET inputs_json=?, evaluation_from_utc=?, "
        "evaluation_to_utc=? WHERE candidate_id=? AND stage='winner-revalidation'",
        (
            json.dumps(inputs, sort_keys=True),
            reservation["requested_window_from_utc"],
            reservation["requested_window_to_utc"],
            candidate_db_id,
        ),
    )
    conn.execute(
        "UPDATE professional_stage_attempts SET outcome_json=? "
        "WHERE candidate_id=? AND stage='winner-revalidation'",
        (
            json.dumps({"net_profit": metrics[0], "total_trades": metrics[1]}),
            candidate_db_id,
        ),
    )


def _seed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str, int]:
    """One candidate holding all three retained extensions, on a temporary database.

    Deliberately built on the accepted U3 professional fixture (read-only reuse):
    the authenticated receipt, its HMAC authority and the final-OOS binding chain are
    the ones the accepted narrative tests already trust, and this module adds only
    what the retained-extension read model needs on top of them.
    """
    database = tmp_path / f"{PRISTINE_DB}.db"
    # ONE seed. The accepted U3 detail fixture seeds the catalogue ITSELF, so seeding
    # it twice violates that catalogue's own unique identities -- and the assertions
    # below would then describe a database this module never built.
    _seed_authenticated_detail(database, monkeypatch)
    conn = db.connect(database)
    try:
        conn.execute("DROP TRIGGER backtest_snapshots_no_update")
        candidate_public_id = "cand_approved"
        candidate_db_id, _, strategy_id = _candidate_row(conn, candidate_public_id)
        assert strategy_id is not None
        _bind_selected_attempt(
            conn,
            candidate_public_id=candidate_public_id,
            candidate_db_id=candidate_db_id,
        )
        # The INITIAL full-window run gets its own canonical backtest row and its own
        # stage binding, exactly as the driver's own writer records it.
        StrategyRepository(conn).register(
            strategy_id=strategy_id,
            version=2,
            magic_number=700_002,
            symbol="EURUSD",
            timeframe="H1",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        initial_backtest_id = _final_backtest(
            conn,
            strategy_id=strategy_id,
            strategy_version=2,
            symbol="EURUSD",
            timeframe="H1",
            total_net_profit=INITIAL_SENTINEL,
            max_drawdown=5.0,
            max_drawdown_percent=2.5,
            profit_factor=1.5,
            total_trades=1,
        )
        initial_run_identity = f"final-{strategy_id}-2"
        assert (
            conn.execute(
                "SELECT run_hash FROM backtests WHERE id=?", (initial_backtest_id,)
            ).fetchone()[0]
            == initial_run_identity
        )
        CandidateBacktestRepository(conn).record(
            candidate_id=candidate_db_id,
            stage="in-sample",
            backtest_id=initial_backtest_id,
            recorded_at_utc=RECORDED,
        )
        _record_extension(
            conn,
            candidate_public_id=candidate_public_id,
            candidate_db_id=candidate_db_id,
            stage="in-sample",
            role=RunRole.INITIAL_IS,
            raw=_synthetic_report(INITIAL_SENTINEL, without_relative_drawdown=True),
            run_identity=initial_run_identity,
        )
        # The selected and final roles share ONE canonical run, which is a legitimate
        # shape (the run identity covers only binding, metrics and deals) and is why
        # the role, stage and attempt are part of the association.
        _record_extension(
            conn,
            candidate_public_id=candidate_public_id,
            candidate_db_id=candidate_db_id,
            stage="winner-revalidation",
            role=RunRole.SELECTED_IS,
            raw=_synthetic_report(SELECTED_SENTINEL, without_relative_drawdown=False),
            run_identity=SHARED_RUN_IDENTITY,
            attempt_identity=SELECTED_ATTEMPT,
        )
        _record_extension(
            conn,
            candidate_public_id=candidate_public_id,
            candidate_db_id=candidate_db_id,
            stage="out-of-sample",
            role=RunRole.FINAL_OOS,
            raw=_synthetic_report(FINAL_SENTINEL, without_relative_drawdown=False),
            run_identity=SHARED_RUN_IDENTITY,
            attempt_identity=FINAL_ATTEMPT,
        )
        conn.commit()
    finally:
        conn.close()
    return database, candidate_public_id, candidate_db_id


def _persisted_identities(database: Path, candidate_db_id: int) -> list[dict]:
    """The retained rows, read on a FRESH connection (a real reopen)."""
    conn = db.connect(database)
    try:
        rows = conn.execute(
            "SELECT role,stage,attempt_identity,run_identity,candidate_id,id,report_sha256,"
            "backtest_id FROM backtest_snapshots WHERE candidate_id=(SELECT candidate_id "
            "FROM candidates WHERE id=?) ORDER BY role",
            (candidate_db_id,),
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "role": str(row[0]),
            "stage": str(row[1]),
            # `''` is the DOCUMENTED no-attempt sentinel the contract stores rather than
            # NULL (an empty attempt identity is forbidden, so the sentinel is
            # unambiguous), and the storage module's own row decoder maps it back with
            # `attempt or None`. The read model reports `None` for that same row, so the
            # raw column is normalized identically here; a REAL attempt id is compared
            # unchanged below.
            "attempt_identity": row[2] or None,
            "run_identity": str(row[3]),
            "candidate_id": str(row[4]),
            # TWO DIFFERENT IDS, named for what they address. `snapshot_record_id` is the
            # retained EXTENSION's own record (`backtest_snapshots.id`); `backtest_id` is
            # the canonical backtest row that extension is attached to, which is also the
            # row the candidate's production stage association names. Labelling the
            # record's own rowid `backtest_id` conflated the two.
            "snapshot_record_id": int(row[5]),
            "report_sha256": str(row[6]),
            "backtest_id": int(row[7]),
        }
        for row in rows
    ]


# The role->narrative-key mapping of the existing final-results projection, declared
# once so the capture section and every consumer name the same three roles.
ROLE_NARRATIVE_KEYS = {
    "initial_is": "exploratory_is",
    "selected_is": "selected_model4_is",
    "final_oos": "final_oos",
}
# The lifecycle counts whose denominators must stay distinct, plus the native count
# they are never derived from.
_LIFECYCLE_IDENTIFIERS = (
    "native_total_deals",
    "completed_trade_count",
    "incomplete_trade_count",
    "paired_slice_count",
)


def _metric_named(snapshot: dict, identifier: str) -> dict:
    """The ONE metric `identifier` a retained extension's groups carry."""
    for metric in _metrics(snapshot):
        if metric["identifier"] == identifier:
            return metric
    raise AssertionError(f"the retained extension carries no {identifier!r} metric")


def _lifecycle_of(snapshot: dict) -> dict[str, dict]:
    """The four AC21 counts of one published extension, with their declarations."""
    return {
        identifier: _metric_named(snapshot, identifier)
        for identifier in _LIFECYCLE_IDENTIFIERS
    }


def _lifecycle_case_section(work: Path, case: str) -> dict:
    """One AC21 population case, read back through the SAME reopened API surface.

    What each role actually retained -- and which shape its report really was -- is
    recorded rather than assumed, so a role the existing gates never promoted is
    reported as an honest absence instead of being claimed as the case.
    """
    from tests.test_backtest_snapshot_selected_final import drive_lifecycle_case_capture

    case_capture = drive_lifecycle_case_capture(work, case)
    client = _client(case_capture.database, case_capture.database.parent)
    dossier = client.get(f"/candidates/{case_capture.candidate_id}/dossier")
    narrative = client.get(f"/final-results-report/{case_capture.candidate_id}")
    assert dossier.status_code == 200, dossier.text
    assert narrative.status_code == 200, narrative.text
    published = dossier.json()["role_snapshots"]
    narrative_json = narrative.json()
    roles: dict[str, dict] = {}
    for role, key in ROLE_NARRATIVE_KEYS.items():
        entry = _role_entry(published, role)
        shape = case_capture.shapes[role]
        available = entry["availability"] == "available"
        projection = case_capture.projections.get(role)
        if available:
            assert projection is not None, (case, role)
            assert RoleSnapshotProjection.model_validate(entry["snapshot"]).model_dump(
                mode="json"
            ) == RoleSnapshotProjection.model_validate(projection).model_dump(mode="json"), (
                case, role,
            )
            # The narrative endpoint's own output is the SAME observation, not a second
            # calculator: its snapshot must equal the dossier's typed payload exactly.
            assert RoleSnapshotProjection.model_validate(
                narrative_json[key]["snapshot"]
            ).model_dump(mode="json") == entry["snapshot"], (case, role)
            counts = _lifecycle_of(entry["snapshot"])
        else:
            # No extension row at all, or one the read model itself refuses: either way the
            # storage projection must NOT report an available measurement for this role.
            assert projection is None or projection["available"] is False, (case, role)
            counts = {}
        roles[role] = {
            "role": role,
            "shape": shape,
            "retained": available,
            "availability": entry["availability"],
            "unavailable_reason": entry["unavailable_reason"],
            "run_identity": entry["run_identity"],
            "report_sha256": (
                entry["snapshot"]["evidence"]["report_sha256"] if available else None
            ),
            # The extension travels ONLY for a role whose report really carried the case
            # shape: a baseline role is already covered by the base capture, and
            # exporting a second copy under the case's name would invite exactly the
            # substitution this fixture exists to prevent.
            "entry": entry if shape != "baseline" else None,
            # The NARRATIVE ENDPOINT's own phase output for this role -- what the final
            # report renders. It is the endpoint's output, not a wrapper reassembled from
            # the dossier entry, and it is what the narrative surface is pinned to.
            "narrative_block": narrative_json[key] if shape != "baseline" else None,
            # The case's own artifact, exactly as the real writer wrote it for this run.
            "page": case_capture.pages.get(role) if shape != "baseline" else None,
            "counts": counts,
        }
    return {
        "case": case,
        "candidate_id": case_capture.candidate_id,
        "outcome_kind": (
            case_capture.outcome_kind.value
            if case_capture.outcome_kind is not None else None
        ),
        "outcome_state": case_capture.outcome_state,
        "outcome_error": case_capture.outcome_error,
        "roles": roles,
    }


def capture_section(work: Path) -> dict:
    """The SAME genuine captured chain, read through the real reopened API surface.

    The capture comes from the real three-role funnel drive (`fake external MT5 ONLY`)
    onto a temporary FILE database, which is then CLOSED and reopened before the real
    FastAPI application answers. All three endpoints use the same real HTTP client
    and the real authenticated receipt chain, and they must agree on the WHOLE
    retained observation -- which is what makes this ONE observation rather than two
    independently invented fixtures.

    Nothing here is hand-built: `role_snapshots` is the dossier's own published
    payload, `narrative_blocks` are the narrative's own blocks, and
    `storage_projections` is the shared storage read model the API is built from.
    """
    from tests.test_backtest_snapshot_selected_final import (
        _LIFECYCLE_CASES,
        drive_real_three_role_capture,
    )

    capture = drive_real_three_role_capture(Path(work) / "captured-chain")
    persisted = _persisted_identities(capture.database, capture.candidate_db_id)
    client = _client(capture.database, capture.database.parent)
    dossier = client.get(f"/candidates/{capture.candidate_id}/dossier")
    narrative = client.get(f"/final-results-report/{capture.candidate_id}")
    candidate = client.get(f"/candidates/{capture.candidate_id}")
    assert dossier.status_code == 200, dossier.text
    assert narrative.status_code == 200, narrative.text
    assert candidate.status_code == 200, candidate.text
    dossier_json = dossier.json()
    candidate_json = candidate.json()
    assert candidate_json["candidate_id"] == capture.candidate_id
    assert isinstance(candidate_json["id"], int) and not isinstance(candidate_json["id"], bool)
    assert candidate_json["id"] == capture.candidate_db_id
    published = dossier_json["role_snapshots"]
    assert published is not None and published["available"] is True
    narrative_json = narrative.json()
    blocks = {role: narrative_json[key] for role, key in ROLE_NARRATIVE_KEYS.items()}
    snapshots = {role: block["snapshot"] for role, block in blocks.items()}
    agreements = []
    for role, snapshot in snapshots.items():
        entry = _role_entry(published, role)
        assert entry["availability"] == "available", role
        # The whole retained observation, compared through the SAME typed model the
        # dossier's own payload passed through: a generated artifact that merely
        # looked like the published one would make every consumer below pass against
        # evidence nobody checked.
        assert (
            RoleSnapshotProjection.model_validate(snapshot).model_dump(mode="json")
            == entry["snapshot"]
        ), role
        agreements.append(
            {
                "role": role,
                "run_identity": entry["run_identity"],
                "attempt_identity": entry["attempt_identity"],
                "scoped_attempt_identity": entry["scoped_attempt_identity"],
                "stage": entry["stage"],
                "authentication": entry["authentication"],
                "groups": sorted(group["key"] for group in snapshot["groups"]),
                "summary_fields": sorted(
                    item["field"] for item in snapshot["summary"]["values"]
                ),
                "context_keys": sorted(snapshot["context"]),
                "metric_count": len(_metrics(snapshot)),
                "notes": snapshot["notes"],
            }
        )
    zero = _first_zero(snapshots)
    nullable = _first_null(snapshots)
    assert zero is not None, "the captured chain must retain at least one measured zero"
    assert nullable is not None, "the captured chain must retain one unavailable metric"
    return {
        "source": "real_three_role_driver_capture",
        "database": capture.database.name,
        "database_path": str(capture.database),
        "candidate_id": capture.candidate_id,
        "candidate_db_id": capture.candidate_db_id,
        "dossier_status": dossier.status_code,
        "narrative_status": narrative.status_code,
        "candidate_status": candidate.status_code,
        # Complete, unmodified bodies from this SAME bound reopened client.
        "dossier": dossier_json,
        "narrative": narrative_json,
        "candidate_response": candidate_json,
        "persisted_identities": persisted,
        "storage_projections": capture.projections,
        # The REAL writer's own artifacts: the per-role page this program wrote for
        # that run, its declared identity, and the report the page is about.
        "pages": capture.pages,
        "role_snapshots": published,
        "narrative_blocks": blocks,
        "narrative_snapshots": snapshots,
        "agreements": agreements,
        "zero_metric": zero,
        "null_metric": nullable,
        "lifecycle": {
            role: _lifecycle_of(snapshot) for role, snapshot in snapshots.items()
        },
        # AC21's other populations, each read back through the same reopened API surface.
        "lifecycle_cases": {
            case: _lifecycle_case_section(Path(work), case) for case in _LIFECYCLE_CASES
        },
    }


def _validate_captured_chain(capture: dict) -> None:
    """Refuse incomplete evidence at publication, even if reporting errors were caught."""
    from tests.test_backtest_snapshot_selected_final import _read_captured_page

    roles = set(ROLE_NARRATIVE_KEYS)
    assert capture["dossier_status"] == capture["narrative_status"] == 200
    assert capture["candidate_status"] == 200
    candidate = capture["candidate_response"]
    assert isinstance(candidate, dict)
    assert candidate["candidate_id"] == capture["candidate_id"]
    assert isinstance(candidate["id"], int) and not isinstance(candidate["id"], bool)
    assert candidate["id"] == capture["candidate_db_id"]
    assert isinstance(capture["dossier"], dict) and isinstance(capture["narrative"], dict)
    published = capture["dossier"]["role_snapshots"]
    assert published == capture["role_snapshots"]
    assert published["available"] is True
    assert [entry["role"] for entry in published["roles"]] == list(ROLE_NARRATIVE_KEYS)
    for name in ("pages", "storage_projections", "narrative_blocks", "narrative_snapshots"):
        assert set(capture[name]) == roles, f"{name} must contain all three roles"
    persisted = capture["persisted_identities"]
    assert len(persisted) == len(roles) and {row["role"] for row in persisted} == roles

    for role, narrative_key in ROLE_NARRATIVE_KEYS.items():
        entry = _role_entry(published, role)
        row = next(item for item in persisted if item["role"] == role)
        block = capture["narrative"][narrative_key]
        assert block == capture["narrative_blocks"][role], role
        assert block["snapshot"] == capture["narrative_snapshots"][role], role
        assert entry["availability"] == "available", role
        assert entry["scoped_candidate_id"] == row["candidate_id"] == candidate["candidate_id"]
        assert entry["scoped_candidate_db_id"] == candidate["id"], role
        for name in ("stage", "run_identity", "attempt_identity"):
            assert entry[name] == row[name] == entry["snapshot"]["identity"][name], (role, name)
        assert entry["snapshot"]["identity"]["role"] == role
        assert entry["snapshot"]["identity"]["candidate_id"] == candidate["candidate_id"]
        for snapshot in (block["snapshot"], capture["storage_projections"][role]):
            assert snapshot["available"] is True, role
            assert RoleSnapshotProjection.model_validate(snapshot).model_dump(
                mode="json"
            ) == entry["snapshot"], role
        assert entry["snapshot"]["evidence"]["report_sha256"] == row["report_sha256"], role

        page = capture["pages"][role]
        # Independently reopen the literal artifact immediately before publication.
        # Compare bytes, not read_text(), which would normalize CRLF line endings.
        observed = _read_captured_page(page["page_path"])
        for name, value in observed.items():
            assert page[name] == value, (role, name)
        assert isinstance(page["html_bytes"], int) and not isinstance(page["html_bytes"], bool)
        assert page["html_bytes"] > 0, role
        payload = observed["page_data"]
        assert payload["role_snapshot"]["available"] is True, role
        assert payload["role_snapshot"]["entry"] == page["entry"] == entry, role
        assert page["stage"] == page["identity"]["stage"] == row["stage"], role
        assert page["identity"]["candidate_id"] == candidate["candidate_id"], role
        assert {"symbol", "period", "candidate_id", "stage", "window_from"} <= set(
            payload["identity"]
        ), role
        for name, value in payload["identity"].items():
            assert page["identity"][name] == value, (role, name)
        assert payload["generated_at"] == page["generated_at"], role
        assert page["generated_at"] == datetime.fromisoformat(page["clock_iso"]).isoformat(
            sep=" ", timespec="seconds"
        ), role
        assert page["report_payload"]["metrics"]["total_trades"] == _metric_named(
            entry["snapshot"], "native_total_trades"
        )["value"], role


def _publish_reopen_proof(proof_path: Path, proof: dict) -> None:
    """Validate the entire captured chain BEFORE creating the exclusive proof file."""
    _validate_captured_chain(proof["capture"])
    encoded = json.dumps(proof, indent=2, sort_keys=True)
    with proof_path.open("x", encoding="utf-8") as handle:
        handle.write(encoded)


def test_capture_publication_refuses_missing_malformed_or_inconsistent_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Corrupt a genuine capture; every refusal must leave NO proof file behind."""
    capture = capture_section(tmp_path)
    _validate_captured_chain(capture)
    malformed = tmp_path / "malformed.html"
    malformed.write_bytes(
        b'<!doctype html><html><body><script id="report-data" '
        b'type="application/json">{broken}</script></body></html>'
    )
    invalid_utf8 = tmp_path / "invalid-utf8.html"
    invalid_utf8.write_bytes(b"\xff")
    missing_data = tmp_path / "missing-data.html"
    missing_data.write_bytes(b"<!doctype html><html><body></body></html>")
    missing = object()
    cases = (
        ("missing-html", ("pages", "initial_is", "html_utf8"), missing),
        ("null-html", ("pages", "initial_is", "html_utf8"), None),
        ("empty-html", ("pages", "initial_is", "html_utf8"), ""),
        ("missing-file", ("pages", "initial_is", "page_path"), str(tmp_path / "absent.html")),
        ("nonfile", ("pages", "initial_is", "page_path"), str(tmp_path)),
        ("malformed-html", ("pages", "initial_is", "page_path"), str(malformed)),
        ("invalid-utf8", ("pages", "initial_is", "page_path"), str(invalid_utf8)),
        ("missing-report-data", ("pages", "initial_is", "page_path"), str(missing_data)),
        ("missing-role", ("pages", "selected_is"), missing),
        ("wrong-hash", ("pages", "initial_is", "html_sha256"), "0" * 64),
        ("wrong-size", ("pages", "initial_is", "html_bytes"), 0),
        ("wrong-basename", ("pages", "initial_is", "page_name"), "foreign.html"),
        ("wrong-payload", ("pages", "initial_is", "page_data"), {}),
        ("wrong-entry", ("pages", "initial_is", "entry"), {}),
        ("wrong-identity", ("pages", "initial_is", "identity", "candidate_id"), "foreign"),
        ("wrong-persisted-role", ("persisted_identities",), []),
        ("missing-dossier", ("dossier",), missing),
        ("wrong-dossier-subtree", ("dossier", "role_snapshots"), {}),
        ("missing-narrative-role", ("narrative", "final_oos"), missing),
        ("wrong-narrative-subtree", ("narrative", "exploratory_is"), {}),
        ("missing-candidate", ("candidate_response",), missing),
        ("wrong-public-id", ("candidate_response", "candidate_id"), "foreign"),
        ("wrong-numeric-id", ("candidate_response", "id"), -1),
        ("string-numeric-id", ("candidate_response", "id"), str(capture["candidate_db_id"])),
        ("non-200-candidate", ("candidate_status",), 404),
    )
    for label, path, value in cases:
        broken = deepcopy(capture)
        parent = broken
        for key in path[:-1]:
            parent = parent[key]
        if value is missing:
            del parent[path[-1]]
        else:
            parent[path[-1]] = value
        proof = tmp_path / f"refused-{label}.json"
        with pytest.raises((AssertionError, KeyError, ValueError)):
            _publish_reopen_proof(proof, {"capture": broken})
        assert not proof.exists(), label

    original_read = Path.read_bytes
    unreadable = Path(capture["pages"]["initial_is"]["page_path"])

    def refused_read(path: Path) -> bytes:
        if path == unreadable:
            raise PermissionError("controlled unreadable publication")
        return original_read(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", refused_read)
        proof = tmp_path / "refused-unreadable.json"
        with pytest.raises(PermissionError, match="controlled unreadable publication"):
            _publish_reopen_proof(proof, {"capture": capture})
        assert not proof.exists()

    # The unchanged real evidence still publishes completely, exclusively and losslessly.
    proof = tmp_path / "valid-capture.json"
    _publish_reopen_proof(proof, {"capture": capture})
    before = proof.read_bytes()
    assert json.loads(before) == json.loads(json.dumps({"capture": capture}))
    with pytest.raises(FileExistsError):
        _publish_reopen_proof(proof, {"capture": capture})
    assert proof.read_bytes() == before


def _role_entry(payload: dict, role: str) -> dict:
    for entry in payload["roles"]:
        if entry["role"] == role:
            return entry
    raise AssertionError(f"role {role} is missing from the dossier read model")


def _metrics(snapshot: dict) -> list[dict]:
    return [
        metric
        for group in snapshot.get("groups") or []
        for metric in group.get("metrics") or []
    ]


def _first_zero(snapshots: dict[str, dict]) -> dict | None:
    for role, snapshot in snapshots.items():
        if not snapshot.get("available"):
            continue
        for metric in _metrics(snapshot):
            value = metric.get("value")
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)) and value == 0:
                return {"role": role, **metric}
    return None


def _first_null(snapshots: dict[str, dict]) -> dict | None:
    for role, snapshot in snapshots.items():
        if not snapshot.get("available"):
            continue
        for metric in _metrics(snapshot):
            if metric.get("value") is None:
                return {"role": role, **metric}
    return None


def test_the_dossier_and_the_narrative_answer_from_the_same_retained_extensions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The MAIN proof: three roles, one observation, through a real reopen.

    Both endpoints are read through the real HTTP surface, on the real schema, with
    the real authenticated receipt chain — after the seeding connection is closed and
    the identities are re-read on a fresh connection. The dossier and the narrative
    must agree on the run identity, the attempt identity, the metric values, the
    basis, the unit, the group key and the summary section, for all three roles.
    """
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    persisted = _persisted_identities(database, candidate_db_id)
    assert [row["role"] for row in persisted] == ["final_oos", "initial_is", "selected_is"]
    assert len({row["run_identity"] for row in persisted}) == 2
    assert all(row["candidate_id"] == candidate_public_id for row in persisted)

    client = _client(database, tmp_path)
    dossier_response = client.get(f"/candidates/{candidate_public_id}/dossier")
    narrative_response = client.get(f"/final-results-report/{candidate_public_id}")
    assert dossier_response.status_code == 200, dossier_response.text
    assert narrative_response.status_code == 200, narrative_response.text
    dossier = dossier_response.json()
    narrative = narrative_response.json()

    published = dossier["role_snapshots"]
    assert published is not None, "the dossier must carry the additive role_snapshots field"
    assert [entry["role"] for entry in published["roles"]] == [
        "initial_is", "selected_is", "final_oos",
    ]
    # `roles` is an ordered list, never a mapping a consumer has to sort by key.
    assert isinstance(published["roles"], list)
    assert published["available"] is True

    narrative_snapshots = {
        "initial_is": narrative["exploratory_is"]["snapshot"],
        "selected_is": narrative["selected_model4_is"]["snapshot"],
        "final_oos": narrative["final_oos"]["snapshot"],
    }
    agreements: list[dict] = []
    for role, by_role in (
        ("initial_is", persisted[1]),
        ("selected_is", persisted[2]),
        ("final_oos", persisted[0]),
    ):
        entry = _role_entry(published, role)
        snapshot = entry["snapshot"]
        assert entry["availability"] == "available", entry["unavailable_reason"]
        # EXACT source identity, and the same one the narrative reports.
        assert entry["run_identity"] == by_role["run_identity"]
        assert entry["run_identity"] == narrative_snapshots[role]["identity"]["run_identity"]
        assert entry["attempt_identity"] == by_role["attempt_identity"]
        assert entry["attempt_identity"] == snapshot["identity"]["attempt_identity"]
        assert snapshot["identity"]["role"] == role
        assert snapshot["identity"]["stage"] == by_role["stage"]
        assert entry["scoped_candidate_id"] == candidate_public_id
        assert entry["scoped_candidate_db_id"] == candidate_db_id
        # The declared scope and the payload's own claim are the SAME tuple here.
        assert snapshot["identity"]["candidate_id"] == candidate_public_id
        # The two surfaces SERIALIZE differently and must not be compared as raw
        # dicts: the dossier's snapshot has passed through the typed API model, which
        # materializes the ONE optional field a retained payload may omit
        # (`unavailable_detail`) as an explicit `None`, while the narrative returns the
        # storage projection verbatim. Typing the narrative's observation with the SAME
        # model is what makes them comparable -- every other key and every value is then
        # compared exactly, so a real disagreement still fails here.
        assert RoleSnapshotProjection.model_validate(
            narrative_snapshots[role]
        ).model_dump(mode="json") == snapshot, role
        # Basis, group and summary are copied, never recomputed by a surface.
        groups = {group["key"]: group for group in snapshot["groups"]}
        assert {"economy", "risk", "trades", "closing", "paired", "costs", "significance",
                "integrity", "evidence"} <= set(groups)
        assert all(metric["basis"] for metric in _metrics(snapshot))
        assert all(metric["unit"] for metric in _metrics(snapshot))
        assert all(metric["status"] for metric in _metrics(snapshot))
        assert snapshot["summary"]["available"] is True
        # The contract's 19-field summary is split by what each field IS, so the count
        # is derived from that fieldset rather than written as a literal total which
        # only matches the NUMERIC section: the numeric fields are not all 19 of them.
        assert sorted(item["field"] for item in snapshot["summary"]["values"]) == sorted(
            SUMMARY_NUMERIC_FIELDS
        )
        assert sorted(
            item["field"] for item in snapshot["summary"]["timestamps"]
        ) == sorted(SUMMARY_TIMESTAMP_FIELDS)
        # The retained context mixes two kinds of fact: the ones the RETAINED REPORT
        # itself establishes (period, window, observed endpoints) and the ones only a
        # DECLARING authority can supply (`RunContext`). This fixture declares no
        # execution context -- the shape `build_snapshot_write(context=None)` produces --
        # so every declared fact must come back as an explicit absence WITH its reason,
        # and the execution model may never be inferred from the role's label nor copied
        # from the authenticated attempt the reader resolved beside it.
        context_facts = snapshot["context"]
        assert context_facts
        declared_fact_names = set(RunContext.model_fields) & set(context_facts)
        assert "model" in declared_fact_names
        for name in declared_fact_names:
            fact = context_facts[name]
            assert fact["value"] is None, name
            assert fact["status"] != "available", name
            assert fact["reason"], name
        # The report-derived facts are NOT empty, so the section is a real observation
        # rather than an absent one that happens to satisfy the loop above.
        assert any(
            fact["status"] == "available"
            for name, fact in context_facts.items()
            if name not in declared_fact_names
        )
        agreements.append(
            {
                "role": role,
                "run_identity": entry["run_identity"],
                "attempt_identity": entry["attempt_identity"],
                "scoped_attempt_identity": entry["scoped_attempt_identity"],
                "stage": entry["stage"],
                "authentication": entry["authentication"],
                "groups": sorted(groups),
                "summary_fields": sorted(item["field"] for item in snapshot["summary"]["values"]),
                "context_keys": sorted(snapshot["context"]),
                "metric_count": len(_metrics(snapshot)),
                "notes": snapshot["notes"],
            }
        )
    assert dossier["role_snapshots"]["label"]
    assert dossier["role_snapshots"]["note"]
    assert dossier["role_snapshots"]["columns"]["basis"] == "Base"
    assert dossier["role_snapshots"]["identity_labels"]["run_identity"]
    assert dossier["role_snapshots"]["context_labels"]["model"]
    # The selected role is the one whose attempt the authenticated chain resolved, and
    # each role reports ITS OWN authenticated attempt -- never the sibling's.
    assert _role_entry(published, "selected_is")["scoped_attempt_identity"] == SELECTED_ATTEMPT
    assert _role_entry(published, "final_oos")["scoped_attempt_identity"] == FINAL_ATTEMPT
    assert _role_entry(published, "initial_is")["scoped_attempt_identity"] is None

    # The initial role's run is the one it was bound to, and it is NOT either sibling.
    assert _role_entry(published, "initial_is")["run_identity"] == persisted[1]["run_identity"]
    assert _role_entry(published, "selected_is")["run_identity"] == SHARED_RUN_IDENTITY
    assert _role_entry(published, "final_oos")["run_identity"] == SHARED_RUN_IDENTITY

    # `available`, `0` and `null` are three different facts, taken from the ACTUAL
    # after-reopen payloads rather than from a hand-written expectation.
    zero = _first_zero(narrative_snapshots)
    nullable = _first_null(narrative_snapshots)
    assert zero is not None, "the fixture must retain at least one measured zero"
    assert nullable is not None, "the fixture must retain at least one unavailable metric"
    assert zero["value"] == 0
    assert zero["status"]
    assert nullable["value"] is None
    assert nullable["status"] != "available"
    assert nullable["reason"]

    # A SELECT-only read: the same projections answer again, byte for byte, with no
    # row, schema version or file created by the reading.
    conn = db.connect(database)
    try:
        version_before = conn.execute("PRAGMA user_version").fetchone()[0]
        rows_before = conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone()[0]
        again = role_snapshots(
            conn, candidate_db_id=candidate_db_id, candidate_public_id=candidate_public_id
        )
        # `published` is the TYPED payload the route serialized while `again` is this
        # call's raw projection, so the idempotence comparison goes through the same
        # declared model: the second read must reproduce the published payload exactly,
        # including the one optional the typed model materializes.
        assert RoleSnapshotsProjection.model_validate(again).model_dump(mode="json") == (
            published
        )
        assert conn.execute("PRAGMA user_version").fetchone()[0] == version_before
        assert conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone()[0] == rows_before
    finally:
        conn.close()

    proof_path = os.environ.get("RTB_U4B_REOPEN_PROOF")
    if not proof_path:
        # The refusal is confined to the DURABLE PUBLISH at the end of this label: every
        # assertion above already ran, and nothing below can run without a destination.
        # A bare `pytest` run is therefore green here, while the ODD runner still supplies
        # the path and gets its artifact. The frontend labels fall back to the committed
        # core (`backend/tests/fixtures/reopen_proof/`) when this variable is unset.
        pytest.skip(
            "RTB_U4B_REOPEN_PROOF is unset, so this run has nowhere to publish the "
            "after-reopen proof; supply the path the ODD runner uses and the full capture "
            "(all three sections) is written for the frontend labels. The sanctioned "
            "command runs this stage and the frontend surfaces against it: "
            "./.venv/Scripts/python.exe scripts/reopen_proof_run.py"
        )
    # The absence shape the frontend test renders beside the available one, taken from
    # a REAL dossier read on a legacy candidate rather than hand-built.
    legacy_database = tmp_path / "legacy-proof.db"
    _seed_catalog(legacy_database)
    absent_case = _client(legacy_database, tmp_path).get(
        "/candidates/candidate-rejected/dossier"
    ).json()["role_snapshots"]
    assert absent_case["available"] is False
    # The GENUINE captured chain is built BEFORE the artifact is opened, so a capture
    # that cannot be produced leaves no partial proof behind for the consumers to read.
    # It also runs with this test's synthetic seeding patches UNDONE: that seed signs
    # its own binding with a fixed test authority, and the capture has to drive and read
    # the real path with the real one.
    monkeypatch.undo()
    capture = capture_section(tmp_path)
    _publish_reopen_proof(
        Path(proof_path),
        {
            "candidate_id": candidate_public_id,
            "candidate_db_id": candidate_db_id,
            "dossier_status": dossier_response.status_code,
            "narrative_status": narrative_response.status_code,
            "persisted_identities": persisted,
            "role_snapshots": published,
            "narrative_snapshots": narrative_snapshots,
            "agreements": agreements,
            "zero_metric": zero,
            "null_metric": nullable,
            "absent_case": {
                "candidate_id": "candidate-rejected",
                "role_snapshots": absent_case,
            },
            "capture": capture,
        },
    )


def test_the_genuine_captured_chain_answers_from_both_surfaces_after_reopen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ONE genuine captured chain, reopened, read by BOTH real surfaces.

    The capture is the real three-role funnel drive (fake external MT5 ONLY) whose
    temporary database is closed and reopened before the real application answers.
    The dossier and the narrative must then agree on every role's identity, stage,
    attempt, content digest, semantic values, bases, availability, provenance,
    versions, full declared context and summary -- and the storage read model they are
    both built from must carry the same observation.
    """
    from tests.test_backtest_snapshot_selected_final import _read_captured_page

    # Record complete REAL responses, without replacing any route, header or body.
    observed = {}
    original_client = _client

    def recording_client(database: Path, root: Path) -> TestClient:
        client = original_client(database, root)
        original_get = client.get

        def recording_get(url: str):
            response = original_get(url)
            observed[(str(database), url)] = response.json()
            return response

        monkeypatch.setattr(client, "get", recording_get)
        return client

    monkeypatch.setattr(f"{__name__}._client", recording_client)
    capture = capture_section(tmp_path)
    _validate_captured_chain(capture)
    candidate_id = capture["candidate_id"]
    for name, url in (
        ("dossier", f"/candidates/{candidate_id}/dossier"),
        ("narrative", f"/final-results-report/{candidate_id}"),
        ("candidate_response", f"/candidates/{candidate_id}"),
    ):
        assert capture[name] == observed[(capture["database_path"], url)], name
    assert capture["candidate_status"] == 200
    assert capture["candidate_response"]["candidate_id"] == candidate_id
    assert capture["candidate_response"]["id"] == capture["candidate_db_id"]
    assert capture["dossier"]["role_snapshots"] == capture["role_snapshots"]
    for role, key in ROLE_NARRATIVE_KEYS.items():
        assert capture["narrative"][key] == capture["narrative_blocks"][role]
        assert capture["narrative"][key]["snapshot"] == capture["narrative_snapshots"][role]
    published = capture["role_snapshots"]
    snapshots = capture["narrative_snapshots"]
    storage = capture["storage_projections"]
    persisted = capture["persisted_identities"]
    assert capture["source"] == "real_three_role_driver_capture"
    assert capture["dossier_status"] == capture["narrative_status"] == 200
    assert [entry["role"] for entry in published["roles"]] == [
        "initial_is", "selected_is", "final_oos",
    ]
    assert [row["role"] for row in persisted] == ["final_oos", "initial_is", "selected_is"]
    assert {row["candidate_id"] for row in persisted} == {capture["candidate_id"]}
    # TWO IDS, TWO ENTITIES: `snapshot_record_id` addresses the retained extension's own
    # record, `backtest_id` addresses the canonical backtest row -- the row the candidate's
    # PRODUCTION stage association names, and whose run hash is the exported run identity.
    # Neither id is renamed and neither is substituted for the other.
    connection = db.connect(capture["database_path"])
    try:
        for row in persisted:
            record = connection.execute(
                "SELECT backtest_id FROM backtest_snapshots WHERE id=?",
                (row["snapshot_record_id"],),
            ).fetchone()
            assert record is not None and record[0] == row["backtest_id"], row["role"]
            association = connection.execute(
                "SELECT backtest_id FROM candidate_backtests WHERE candidate_id="
                "(SELECT id FROM candidates WHERE candidate_id=?) AND stage=?",
                (capture["candidate_id"], row["stage"]),
            ).fetchone()
            assert association is not None, (row["role"], row["stage"])
            assert association[0] == row["backtest_id"], row["role"]
            run_hash = connection.execute(
                "SELECT run_hash FROM backtests WHERE id=?", (row["backtest_id"],)
            ).fetchone()
            assert run_hash is not None and run_hash[0] == row["run_identity"], row["role"]
    finally:
        connection.close()
    assert len({row["backtest_id"] for row in persisted}) == 3
    assert len({row["snapshot_record_id"] for row in persisted}) == 3
    assert len({row["run_identity"] for row in persisted}) == 3
    assert len({row["report_sha256"] for row in persisted}) == 3

    for role in ROLE_NARRATIVE_KEYS:
        entry = _role_entry(published, role)
        snapshot = snapshots[role]
        by_role = next(row for row in persisted if row["role"] == role)
        assert entry["availability"] == "available", entry["unavailable_reason"]
        assert entry["run_identity"] == by_role["run_identity"]
        assert entry["attempt_identity"] == by_role["attempt_identity"]
        assert entry["stage"] == by_role["stage"]
        assert entry["snapshot"]["identity"]["role"] == role
        assert entry["scoped_candidate_id"] == capture["candidate_id"]
        assert entry["scoped_candidate_db_id"] == capture["candidate_db_id"]
        # The storage read model, the typed dossier payload and the narrative are ONE
        # observation: same identity, same three versions, same content digests.
        typed = RoleSnapshotProjection.model_validate(entry["snapshot"]).model_dump(mode="json")
        assert RoleSnapshotProjection.model_validate(storage[role]).model_dump(
            mode="json"
        ) == typed
        assert RoleSnapshotProjection.model_validate(snapshot).model_dump(mode="json") == typed
        assert entry["snapshot"]["evidence"]["report_sha256"] == by_role["report_sha256"]
        for name in ("report_sha256", "snapshot_content_sha256", "rich_content_sha256"):
            assert entry["snapshot"]["evidence"][name] == snapshot["evidence"][name]
            assert storage[role]["evidence"][name] == snapshot["evidence"][name]
        assert entry["snapshot"]["identity"]["schema_version"] == 1
        assert entry["snapshot"]["identity"]["calculation_version"] == (
            "backtest-snapshot-v1"
        )
        assert entry["snapshot"]["identity"]["rich_calculation_version"] == (
            "backtest-rich-v1"
        )
        # The FULL declared context is present for every role, it is the storage read
        # model's own, and the one fact a role label could fake is evidenced for the
        # two decisive runs while staying an explicit absence for the initial one.
        assert set(RunContext.model_fields) <= set(snapshot["context"])
        assert snapshot["context"] == storage[role]["context"]
        if role == "initial_is":
            assert snapshot["context"]["model"]["status"] != "available"
            assert snapshot["context"]["model"]["value"] is None
            assert snapshot["context"]["model"]["reason"]
        else:
            assert snapshot["context"]["model"]["status"] == "available"
            assert snapshot["context"]["model"]["value"] == 4
            assert snapshot["context"]["authentication"]["value"] == (
                "authenticated_professional_receipt"
            )
            assert entry["authentication"]["status"] == "authenticated"
        for name, fact in snapshot["context"].items():
            if fact["status"] == "available":
                assert fact["value"] is not None and fact["source_ref"], (role, name)
            else:
                assert fact["value"] is None and fact["reason"], (role, name)
        # The summary, its bases and its availabilities are copied, never recomputed
        # by a surface, and the two sections stay the contract's own fieldsets.
        assert snapshot["summary"]["available"] is True
        assert sorted(item["field"] for item in snapshot["summary"]["values"]) == sorted(
            SUMMARY_NUMERIC_FIELDS
        )
        assert sorted(
            item["field"] for item in snapshot["summary"]["timestamps"]
        ) == sorted(SUMMARY_TIMESTAMP_FIELDS)
        assert snapshot["summary"] == storage[role]["summary"]
        assert _metrics(snapshot)
        for metric in _metrics(snapshot):
            assert metric["basis"] and metric["unit"] and metric["status"]
            assert (metric["value"] is None) == (metric["status"] != "available")

    # Three distinct measurements: distinct runs, digests, stages and sentinels.
    assert len({snapshots[role]["identity"]["run_identity"] for role in snapshots}) == 3
    assert len({snapshots[role]["evidence"]["report_sha256"] for role in snapshots}) == 3
    assert len({snapshots[role]["identity"]["stage"] for role in snapshots}) == 3
    assert len({
        _metric_named(snapshots[role], "native_total_trades")["value"] for role in snapshots
    }) == 3
    assert snapshots["initial_is"]["identity"]["attempt_identity"] is None
    assert (
        snapshots["selected_is"]["identity"]["attempt_identity"]
        != snapshots["final_oos"]["identity"]["attempt_identity"]
    )

    # The zero/null pair comes from the ACTUAL after-reopen payloads: a measured zero
    # is not an absence, and an unavailable value is not a zero.
    zero, nullable = capture["zero_metric"], capture["null_metric"]
    assert zero["value"] == 0 and zero["status"]
    assert nullable["value"] is None
    assert nullable["status"] != "available" and nullable["reason"]

    # AC21 in the captured chain: native deal rows, completed operations and paired
    # slices are three counts with three distinct declared denominators.
    assert sorted(capture["lifecycle"]) == sorted(ROLE_NARRATIVE_KEYS)
    for role, metrics in capture["lifecycle"].items():
        for identifier, metric in metrics.items():
            assert metric["status"] == "available", (role, identifier, metric["reason"])
        assert metrics["native_total_deals"]["value"] == (
            2 * metrics["completed_trade_count"]["value"]
        )
        assert metrics["incomplete_trade_count"]["value"] == 0
        assert metrics["paired_slice_count"]["value"] == (
            metrics["completed_trade_count"]["value"]
        )
        assert len({metric["count_basis"] for metric in metrics.values()}) == len(metrics)

    # The REAL writer's artifacts, read back beside the API: the page's own extension is
    # the entry the reopened dossier serves, under that run's own identity, and the page's
    # measured trade count is the metric the retained extension publishes.
    assert set(capture["pages"]) == set(ROLE_NARRATIVE_KEYS)
    for role, page in capture["pages"].items():
        entry = _role_entry(published, role)
        for name, value in _read_captured_page(page["page_path"]).items():
            assert page[name] == value, (role, name)
        assert page["page_data"]["role_snapshot"]["entry"] == entry, role
        assert page["identity"]["stage"] == entry["stage"], role
        assert page["report_payload"]["metrics"]["total_trades"] == (
            _metric_named(snapshots[role], "native_total_trades")["value"]
        ), role

    # The AC21 population cases, each read back through the same reopened API surface.
    cases = capture["lifecycle_cases"]
    assert sorted(cases) == [
        "ambiguous", "open_at_end", "partial_exit", "zero_completed",
    ]
    for name, scenario in cases.items():
        assert scenario["case"] == name
        assert not scenario["outcome_error"], (name, scenario["outcome_error"])
        for role, case_role in scenario["roles"].items():
            if case_role["shape"] == "baseline":
                # A role whose report did NOT carry the case is never presented as it.
                assert case_role["entry"] is None, (name, role)
                continue
            assert case_role["retained"] is True, (name, role, case_role["unavailable_reason"])
            entry = case_role["entry"]
            assert entry["role"] == role and entry["availability"] == "available", (name, role)
            counts = case_role["counts"]
            assert sorted(counts) == sorted(_LIFECYCLE_IDENTIFIERS)
            assert counts["native_total_deals"]["status"] == "available", (name, role)
            if name == "ambiguous":
                for identifier in _LIFECYCLE_IDENTIFIERS[1:]:
                    assert counts[identifier]["status"] != "available", (role, identifier)
                    assert counts[identifier]["value"] is None, (role, identifier)
                    assert counts[identifier]["reason"], (role, identifier)
            elif name == "zero_completed":
                for identifier, metric in counts.items():
                    assert metric["status"] == "available", (role, identifier)
                    assert metric["value"] == 0, (role, identifier)
            elif name == "partial_exit":
                for identifier, metric in counts.items():
                    assert metric["status"] == "available", (role, identifier)
                assert counts["paired_slice_count"]["value"] == (
                    2 * counts["completed_trade_count"]["value"]
                )
                assert counts["native_total_deals"]["value"] == (
                    3 * counts["completed_trade_count"]["value"]
                )
            else:
                for identifier, metric in counts.items():
                    assert metric["status"] == "available", (role, identifier)
                assert counts["incomplete_trade_count"]["value"] == 1
                assert counts["paired_slice_count"]["value"] == (
                    counts["completed_trade_count"]["value"]
                )
            assert len({metric["count_basis"] for metric in counts.values()}) == 4


def test_the_raw_read_model_states_every_contract_key_on_every_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shared raw projection publishes the WHOLE contract, on every path.

    `unavailable_detail` is the one field an API payload may legitimately omit, and the raw
    dictionary used to omit it too -- for an AVAILABLE extension as well as for a refusal
    that carried no further explanation. The typed contract (which defaults the field to
    null) then described a different key set than the bytes the reader produced, and a
    consumer could not tell "this refusal has no detail" from "the detail was not
    published". The three REAL states below are the shapes that appears in, all read from
    the shared reader against a disposable database: available, a refusal with no detail,
    and a refusal that does carry one. No field is dropped or normalized anywhere here.
    """
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    expected = set(RoleSnapshotProjection.model_fields)
    conn = db.connect(database)
    try:
        block = role_snapshots(
            conn, candidate_db_id=candidate_db_id, candidate_public_id=candidate_public_id
        )
        # (1) AVAILABLE: the key is present and explicitly null, never dropped, and the raw
        # values survive the typed contract unchanged (no normalization of any field).
        for role in ("initial_is", "selected_is", "final_oos"):
            snapshot = _role_entry(block, role)["snapshot"]
            assert snapshot["available"] is True, role
            assert set(snapshot) == expected, role
            assert snapshot["unavailable_detail"] is None, role
            typed = RoleSnapshotProjection.model_validate(snapshot).model_dump(mode="json")
            assert typed["identity"] == snapshot["identity"], role
            assert typed["evidence"] == snapshot["evidence"], role
            assert typed["unavailable_detail"] is None, role
        # The catalogue fixture's REJECTED run is a real run row that retains no extension:
        # both refusal shapes below come from the same reader, not from a hand-made dict.
        run_backtest_id = int(
            conn.execute(
                "SELECT id FROM backtests WHERE run_hash=?", (WRONG_RUN_IDENTITY,)
            ).fetchone()[0]
        )
        # (2) a refusal with NO further explanation.
        without_detail = snapshot_projection(
            conn, run_backtest_id,
            association=SnapshotAssociation(
                role=RunRole.INITIAL_IS, stage="in-sample",
                candidate_id="candidate-rejected", run_identity=WRONG_RUN_IDENTITY,
            ),
        )
        assert without_detail["available"] is False
        assert without_detail["unavailable_reason"] == (
            "no_retained_extension_for_the_declared_association"
        )
        assert set(without_detail) == expected
        assert without_detail["unavailable_detail"] is None
        # (3) a refusal that DOES carry one.
        with_detail = snapshot_projection(conn, run_backtest_id)
        assert with_detail["available"] is False
        assert with_detail["unavailable_reason"] == "no_retained_extension_for_this_run"
        assert set(with_detail) == expected
        assert with_detail["unavailable_detail"] == (
            "legacy_run_without_the_additive_extension"
        )
    finally:
        conn.close()


def test_a_foreign_candidate_sharing_the_run_is_never_substituted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two candidates may legitimately share ONE canonical run.

    The run identity covers only the binding, the metrics and the deals -- which is
    why the retained extension's own identity is CANDIDATE-scoped -- so the
    association has to carry the candidate as well. Here a second candidate on its OWN
    campaign is bound to the SAME canonical run: one `backtests` row, one run identity,
    one strategy binding, and one retained extension PER CANDIDATE. The ONLY thing that
    may separate the two dossiers is the candidate, and neither may report the other's
    extension.
    """
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    conn = db.connect(database)
    try:
        # No write-once guard is dropped here: this test only INSERTS, and the
        # sibling's extension is an ordinary INSERT, so every guard the fixture left
        # standing still applies to it.
        # The sibling lives on its OWN campaign: the fixture's campaign has already
        # spent its one out-of-sample look and the schema refuses a new candidate in a
        # closed campaign, which is the rule the accepted catalogue fixture obeys too.
        # Both rows come from those same accepted helpers, so the candidate is a real
        # `IDEA` row that reaches a terminal state by the sanctioned update.
        sibling_campaign = _campaign(conn, "sibling")
        _, _, shared_strategy_id = _candidate_row(conn, candidate_public_id)
        assert shared_strategy_id is not None
        sibling = _candidate(
            conn,
            sibling_campaign.id,
            "approved_sibling",
            # The SAME registered lineage strategy the canonical run was produced
            # under: this is ONE run reached from two candidates, never two identities
            # pretending to share one.
            lineage_strategy_id=shared_strategy_id,
        )
        conn.execute(
            "UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (sibling.id,)
        )
        # The SAME canonical run, REUSED rather than re-ingested: the fixture's own
        # initial in-sample association, its `backtests` row and its immutable
        # `run_hash` are what the sibling is bound to. No second row is written for one
        # identity, and the original candidate's persisted fixture is not touched.
        shared = conn.execute(
            "SELECT backtest_id FROM candidate_backtests WHERE candidate_id=? "
            "AND stage='in-sample'",
            (candidate_db_id,),
        ).fetchone()
        assert shared is not None
        shared_backtest_id = int(shared[0])
        shared_run_identity = str(
            conn.execute(
                "SELECT run_hash FROM backtests WHERE id=?", (shared_backtest_id,)
            ).fetchone()[0]
        )
        # The role's run is reachable for THIS candidate only through its own declared
        # stage binding: the reader resolves the run per candidate, so the sibling's
        # association with the shared run is what makes its extension answer -- and the
        # other candidate's extension on that same run is never substituted for it.
        CandidateBacktestRepository(conn).record(
            candidate_id=sibling.id,
            stage="in-sample",
            backtest_id=shared_backtest_id,
            recorded_at_utc=RECORDED,
        )
        # The sibling's OWN retained extension on that SAME run. The candidate scope is
        # the only thing that differs, and the value is a fixture-declared sentinel
        # rather than a re-ingestion of the original's report, so a substitution in
        # either direction is unmistakable.
        _record_extension(
            conn,
            candidate_public_id=sibling.candidate_id,
            candidate_db_id=sibling.id,
            stage="in-sample",
            role=RunRole.INITIAL_IS,
            raw=_synthetic_report(SIBLING_SENTINEL, without_relative_drawdown=False),
            run_identity=shared_run_identity,
        )
        conn.commit()
    finally:
        conn.close()

    client = _client(database, tmp_path)
    own = client.get(f"/candidates/{candidate_public_id}/dossier").json()["role_snapshots"]
    foreign = client.get(
        f"/candidates/{sibling.candidate_id}/dossier"
    ).json()["role_snapshots"]
    own_initial_entry = _role_entry(own, "initial_is")
    foreign_initial_entry = _role_entry(foreign, "initial_is")
    own_initial = own_initial_entry["snapshot"]
    foreign_initial = foreign_initial_entry["snapshot"]
    # The SAME canonical run, read back for BOTH candidates: one row, one identity.
    assert own_initial_entry["availability"] == "available", own_initial_entry[
        "unavailable_reason"
    ]
    assert foreign_initial_entry["availability"] == "available", foreign_initial_entry[
        "unavailable_reason"
    ]
    assert own_initial_entry["run_identity"] == shared_run_identity
    assert foreign_initial_entry["run_identity"] == shared_run_identity
    assert own_initial_entry["backtest_id"] == shared_backtest_id
    assert foreign_initial_entry["backtest_id"] == shared_backtest_id
    assert own_initial["identity"]["run_identity"] == shared_run_identity
    assert foreign_initial["identity"]["run_identity"] == shared_run_identity
    # ...and each candidate answers with its OWN scope and its OWN retained value.
    assert own_initial_entry["scoped_candidate_id"] == candidate_public_id
    assert own_initial_entry["scoped_candidate_db_id"] == candidate_db_id
    assert foreign_initial_entry["scoped_candidate_id"] == sibling.candidate_id
    assert foreign_initial_entry["scoped_candidate_db_id"] == sibling.id
    assert own_initial["identity"]["candidate_id"] == candidate_public_id
    assert foreign_initial["identity"]["candidate_id"] == sibling.candidate_id
    assert own_initial["evidence"]["snapshot_content_sha256"] != (
        foreign_initial["evidence"]["snapshot_content_sha256"]
    )
    assert _metric_value(own_initial, "net_profit") == pytest.approx(INITIAL_SENTINEL)
    assert _metric_value(foreign_initial, "net_profit") == pytest.approx(SIBLING_SENTINEL)
    # The foreign extension is NEVER substituted, in either direction.
    assert _metric_value(own_initial, "net_profit") != pytest.approx(SIBLING_SENTINEL)
    assert _metric_value(foreign_initial, "net_profit") != pytest.approx(INITIAL_SENTINEL)
    # Only the in-sample run is shared. The sibling has no authenticated attempt chain,
    # so the original's selected and final roles are not reachable from it -- and those
    # roles stay available for the candidate that does own them.
    assert _role_entry(own, "selected_is")["availability"] == "available"
    assert _role_entry(own, "final_oos")["availability"] == "available"
    assert _role_entry(foreign, "selected_is")["availability"] == "unavailable"
    assert _role_entry(foreign, "final_oos")["availability"] == "unavailable"


def test_a_foreign_run_or_attempt_is_reported_as_an_explicit_absence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The association is exact: a wrong run or a wrong attempt is NOT an answer.

    Two halves, because an `available` reading and an absence are different proofs.

    COEXISTENCE first: an extension on the WRONG run and the valid one on the declared
    run are both present, and the reader serves the declared one -- so `available` here
    is a FILTERED answer, not an absence this fixture never had to disprove.

    ABSENCE second, and it is the case a filtered read cannot demonstrate on its own:
    a candidate legitimately bound to a real canonical run it holds NO extension for
    reports the explicit absence its own read contract defines -- no identity, no
    evidence, no context, no groups and no summary values -- and none of the data from
    the extension that happens to sit on that very run for a DIFFERENT candidate.

    The only tamper is the wrong-run extension, which is an ordinary INSERT: every
    write-once guard the fixture left standing still applies to it.
    """
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    conn = db.connect(database)
    try:
        # A final-OOS extension on the WRONG run: the catalogue fixture's rejected run,
        # not the one the authenticated final binding chain names. Its identity is a
        # different row from the declared run's own extension, which stays untouched.
        _record_extension(
            conn,
            candidate_public_id=candidate_public_id,
            candidate_db_id=candidate_db_id,
            stage="out-of-sample",
            role=RunRole.FINAL_OOS,
            raw=_synthetic_report(FINAL_SENTINEL, without_relative_drawdown=False),
            run_identity=WRONG_RUN_IDENTITY,
            attempt_identity=FINAL_ATTEMPT,
        )
        # The persisted digests of both final-OOS rows: which one was served is a fact
        # about the READ, and it is compared against what the fixture actually stored.
        valid_sha = conn.execute(
            "SELECT snapshot_content_sha256 FROM backtest_snapshots WHERE role='final_oos' "
            "AND run_identity=? AND candidate_id=?",
            (SHARED_RUN_IDENTITY, candidate_public_id),
        ).fetchone()[0]
        wrong_sha = conn.execute(
            "SELECT snapshot_content_sha256 FROM backtest_snapshots WHERE role='final_oos' "
            "AND run_identity=? AND candidate_id=?",
            (WRONG_RUN_IDENTITY, candidate_public_id),
        ).fetchone()[0]
        assert valid_sha != wrong_sha
        # A second candidate BOUND to that other canonical run and holding no extension
        # for it. Its lineage is the rejected run's own registered strategy, so the
        # binding itself is legitimate -- what is missing is only the retained evidence.
        bound_campaign = _campaign(conn, "foreign-run")
        bound = _candidate(
            conn,
            bound_campaign.id,
            "foreign_run_bound",
            lineage_strategy_id="strategy-rejected",
        )
        conn.execute(
            "UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (bound.id,)
        )
        CandidateBacktestRepository(conn).record(
            candidate_id=bound.id,
            stage="in-sample",
            backtest_id=int(
                conn.execute(
                    "SELECT id FROM backtests WHERE run_hash=?",
                    (WRONG_RUN_IDENTITY,),
                ).fetchone()[0]
            ),
            recorded_at_utc=RECORDED,
        )
        conn.commit()
    finally:
        conn.close()

    client = _client(database, tmp_path)
    published = client.get(
        f"/candidates/{candidate_public_id}/dossier"
    ).json()["role_snapshots"]
    final = _role_entry(published, "final_oos")
    # COEXISTENCE: the wrong-run row exists BESIDE the valid one and is not served.
    assert final["availability"] == "available", final["unavailable_reason"]
    assert final["run_identity"] == SHARED_RUN_IDENTITY
    assert final["run_identity"] != WRONG_RUN_IDENTITY
    assert final["scoped_attempt_identity"] == FINAL_ATTEMPT
    assert final["snapshot"]["identity"]["run_identity"] == SHARED_RUN_IDENTITY
    assert final["snapshot"]["evidence"]["snapshot_content_sha256"] == valid_sha
    assert _metric_value(final["snapshot"], "net_profit") == pytest.approx(FINAL_SENTINEL)

    # ABSENCE: a declared association with no matching extension, on a real run.
    bound_published = client.get(
        f"/candidates/{bound.candidate_id}/dossier"
    ).json()["role_snapshots"]
    bound_initial = _role_entry(bound_published, "initial_is")
    assert bound_initial["availability"] == "unavailable"
    assert bound_initial["unavailable_reason"] == (
        "no_retained_extension_for_the_declared_association"
    )
    # The run this reader resolved IS still reported -- it is a scope fact, not a
    # measurement -- while no matched identity is read out of the absence.
    assert bound_initial["backtest_id"] is not None
    assert bound_initial["run_identity"] is None
    assert bound_initial["attempt_identity"] is None
    bound_snapshot = bound_initial["snapshot"]
    assert bound_snapshot["available"] is False
    assert bound_snapshot["identity"] is None
    assert bound_snapshot["evidence"] is None
    assert bound_snapshot["context"] is None
    assert bound_snapshot["groups"] == []
    assert bound_snapshot["panels"] == []
    assert bound_snapshot["summary"]["available"] is False
    assert bound_snapshot["summary"]["values"] == []
    assert bound_snapshot["summary"]["timestamps"] == []
    # No data from the extension that sits on that very run for the OTHER candidate,
    # and no other role invents one for this candidate either.
    assert wrong_sha not in json.dumps(bound_published)
    assert WRONG_RUN_IDENTITY not in json.dumps(bound_published)
    assert _role_entry(bound_published, "selected_is")["availability"] == "unavailable"
    assert _role_entry(bound_published, "final_oos")["availability"] == "unavailable"


def test_an_extension_written_for_another_attempt_is_not_served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A retained extension naming a DIFFERENT attempt is a reasoned absence.

    The run is right, the role is right, the stage is right and the bytes are real;
    only the attempt differs from the one the authenticated receipt chain resolved.
    """
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    conn = db.connect(database)
    try:
        # `_seed` already dropped the write-once guard; this test's corruption is a
        # DELETE, so what it additionally needs is the append-only guard -- dropped
        # bare, which proves the production guard was there to remove.
        conn.execute("DROP TRIGGER IF EXISTS backtest_snapshots_no_update")
        conn.execute("DROP TRIGGER backtest_snapshots_no_delete")
        conn.execute(
            "DELETE FROM backtest_snapshots WHERE role='final_oos' AND candidate_id=("
            "SELECT candidate_id FROM candidates WHERE id=?)",
            (candidate_db_id,),
        )
        _record_extension(
            conn,
            candidate_public_id=candidate_public_id,
            candidate_db_id=candidate_db_id,
            stage="out-of-sample",
            role=RunRole.FINAL_OOS,
            raw=_synthetic_report(FINAL_SENTINEL, without_relative_drawdown=False),
            run_identity=SHARED_RUN_IDENTITY,
            attempt_identity="9" * 64,
        )
        conn.commit()
    finally:
        conn.close()

    published = _client(database, tmp_path).get(
        f"/candidates/{candidate_public_id}/dossier"
    ).json()["role_snapshots"]
    final = _role_entry(published, "final_oos")
    assert final["availability"] == "unavailable"
    assert final["unavailable_reason"] == "no_retained_extension_for_the_declared_association"
    # The absence states the attempt the reader DID resolve, and does NOT claim a
    # matched extension: a matched identity can never be read out of an absence.
    assert final["scoped_attempt_identity"] == FINAL_ATTEMPT
    assert final["attempt_identity"] is None
    assert final["run_identity"] is None
    assert final["snapshot"]["available"] is False
    assert final["snapshot"]["groups"] == []
    assert final["snapshot"]["summary"]["available"] is False
    assert _role_entry(published, "initial_is")["availability"] == "available"


def test_an_unsupported_retained_version_is_refused_rather_than_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row written by a NEWER contract is unsupported, never silently interpreted."""
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    conn = db.connect(database)
    try:
        conn.execute("UPDATE backtest_snapshots SET schema_version=99 WHERE role='initial_is' "
                     "AND candidate_id=(SELECT candidate_id FROM candidates WHERE id=?)",
                     (candidate_db_id,))
        conn.commit()
    finally:
        conn.close()

    published = _client(database, tmp_path).get(
        f"/candidates/{candidate_public_id}/dossier"
    ).json()["role_snapshots"]
    initial = _role_entry(published, "initial_is")
    assert initial["availability"] == "unavailable"
    assert initial["unavailable_reason"] == (
        "retained_extension_version_is_unsupported_by_this_build"
    )
    assert initial["snapshot"]["available"] is False
    assert initial["snapshot"]["identity"] is None
    # The other two roles are untouched: one unreadable extension never removes
    # another role's evidence.
    assert _role_entry(published, "selected_is")["availability"] == "available"
    assert _role_entry(published, "final_oos")["availability"] == "available"


def test_a_legacy_candidate_reports_three_explicit_absences(
    tmp_path: Path,
) -> None:
    """No retained extension anywhere: three entries, three reasons, no zeros."""
    database = tmp_path / "legacy.db"
    _seed_catalog(database)
    published = _client(database, tmp_path).get(
        "/candidates/candidate-rejected/dossier"
    ).json()["role_snapshots"]
    assert published is not None
    assert published["available"] is False
    assert [entry["role"] for entry in published["roles"]] == [
        "initial_is", "selected_is", "final_oos",
    ]
    for entry in published["roles"]:
        assert entry["availability"] == "unavailable"
        assert entry["unavailable_reason"]
        assert entry["snapshot"]["available"] is False
        assert entry["snapshot"]["groups"] == []
        assert entry["snapshot"]["panels"] == []
        assert entry["snapshot"]["context"] is None
        assert entry["snapshot"]["evidence"] is None
        assert entry["snapshot"]["identity"] is None
        assert entry["snapshot"]["summary"] == {
            "available": False,
            "unavailable_reason": "this_extension_version_predates_the_summary_section",
            "values": [],
            "timestamps": [],
            "time_context": None,
        }


def test_a_numeric_row_and_a_public_slug_that_disagree_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The public wrapper validates the pair against the record it reads.

    `candidate_db_id` and `candidate_public_id` are two declarations of ONE scope,
    and the association is matched through the numeric row. Without an explicit
    check the reader would project that row's extensions and report them under
    whatever slug the caller passed -- one candidate's values served as another
    candidate's answer. Both directions of the mismatch, and a numeric row with no
    record at all, must be refused; the pair the database itself asserts must still
    answer normally.
    """
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    other_public_id = "candidate-rejected"
    conn = db.connect(database)
    try:
        other_db_id = _candidate_row(conn, other_public_id)[0]
        assert other_db_id != candidate_db_id
        refused = role_snapshots(
            conn, candidate_db_id=candidate_db_id, candidate_public_id=other_public_id
        )
        refused_reverse = role_snapshots(
            conn, candidate_db_id=other_db_id, candidate_public_id=candidate_public_id
        )
        refused_absent = role_snapshots(
            conn, candidate_db_id=10_000_000, candidate_public_id=candidate_public_id
        )
        accepted = role_snapshots(
            conn, candidate_db_id=candidate_db_id, candidate_public_id=candidate_public_id
        )
    finally:
        conn.close()

    assert accepted["available"] is True
    # The accepted pair really does serve values, so the refusals below are not a
    # reader that has simply stopped answering.
    assert _metric_value(
        _role_entry(accepted, "final_oos")["snapshot"], "net_profit"
    ) == pytest.approx(FINAL_SENTINEL)
    assert [entry["role"] for entry in refused["roles"]] == [
        "initial_is", "selected_is", "final_oos",
    ]
    for published, reason in (
        (refused, "candidate_public_id_does_not_match_the_numeric_candidate_row"),
        (refused_reverse, "candidate_public_id_does_not_match_the_numeric_candidate_row"),
        (refused_absent, "no_candidate_record_for_the_requested_numeric_row"),
    ):
        assert published["available"] is False
        for entry in published["roles"]:
            assert entry["availability"] == "unavailable"
            assert entry["unavailable_reason"] == reason
            # NO values from either candidate: no run, no identity, no metric.
            assert entry["run_identity"] is None
            assert entry["attempt_identity"] is None
            assert entry["backtest_id"] is None
            assert entry["snapshot"]["available"] is False
            assert entry["snapshot"]["identity"] is None
            assert entry["snapshot"]["evidence"] is None
            assert entry["snapshot"]["context"] is None
            assert entry["snapshot"]["groups"] == []
            assert entry["snapshot"]["summary"]["values"] == []


def test_a_committed_final_oos_binding_answers_before_the_final_evaluation_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A committed OOS run is evidence before the evaluation is complete.

    `get_final_evaluation` projects a candidate only once its state and its OOS row
    already read as approved or rejected. A candidate that has committed its
    authenticated final-OOS evidence but whose outcome is not terminal yet used to
    reach the role read model as a fabricated absence (`_run(conn, None)`). The SAME
    authenticated reader the narrative uses now answers first, and it answers with
    the same observation rather than with a second calculator.
    """
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    conn = db.connect(database)
    try:
        before = role_snapshots(
            conn, candidate_db_id=candidate_db_id, candidate_public_id=candidate_public_id
        )
        assert get_final_evaluation(conn, candidate_public_id) is not None
        conn.execute(
            "UPDATE candidates SET state='OUT_OF_SAMPLE_PASSED' WHERE id=?",
            (candidate_db_id,),
        )
        conn.commit()
        assert get_final_evaluation(conn, candidate_public_id) is None
        after = role_snapshots(
            conn, candidate_db_id=candidate_db_id, candidate_public_id=candidate_public_id
        )
    finally:
        conn.close()

    final = _role_entry(after, "final_oos")
    assert final["availability"] == "available", final["unavailable_reason"]
    assert final["run_identity"] == SHARED_RUN_IDENTITY
    assert final["scoped_attempt_identity"] == FINAL_ATTEMPT
    assert final["authentication"]["status"] == "authenticated"
    assert _metric_value(final["snapshot"], "net_profit") == pytest.approx(FINAL_SENTINEL)
    # Identical to the narrative's own observation of the same candidate: one run,
    # one authenticated attempt, one projection -- not two calculators.
    assert after == before


def test_an_absent_authority_is_a_recorded_run_and_not_an_absent_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unavailable authentication is not the same fact as a missing role.

    The committed binding exists and the recorded run is still reported; what is
    missing is the local authority that could verify the binding. The reader must
    keep saying exactly that -- `recorded_only`, with the role's own absence reason
    -- instead of calling the role authenticated or inventing a missing extension.
    The authority is loaded with `required=False`, so this creates no local state,
    and the test injects no credential, key or environment value.
    """
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    from rtb.storage import final_results_evidence

    monkeypatch.setattr(
        final_results_evidence,
        "load_professional_evidence_authority",
        lambda *, required: None,
    )
    conn = db.connect(database)
    try:
        published = role_snapshots(
            conn, candidate_db_id=candidate_db_id, candidate_public_id=candidate_public_id
        )
    finally:
        conn.close()

    final = _role_entry(published, "final_oos")
    assert final["authentication"]["available"] is False
    assert final["authentication"]["status"] == "recorded_only"
    assert final["authentication"]["status"] != "not_applicable"
    assert final["snapshot"]["available"] is False
    assert final["unavailable_reason"] == "no_authenticated_attempt_binding_for_this_role"
    assert final["unavailable_reason"] != (
        "no_retained_extension_for_the_declared_association"
    )
    # The RECORDED attempt identity is a fact about the committed binding and stays
    # readable without the local authority; what the missing authority removes is the
    # AUTHENTICATION of that attempt, never the record of which attempt it was. So the
    # scope must still name the recorded attempt -- the same id an authenticated read
    # resolves -- while no MATCHED-extension identity is invented beside it.
    assert final["scoped_attempt_identity"] == FINAL_ATTEMPT
    assert final["attempt_identity"] is None
    assert final["run_identity"] is None
    assert final["authentication"]["available"] is False
    assert final["snapshot"]["identity"] is None
    assert final["snapshot"]["groups"] == []
    # The RECORDED run is still reported: the run is evidence, its authentication is
    # what is unavailable. The other two roles are untouched.
    assert isinstance(final["backtest_id"], int)
    assert _role_entry(published, "initial_is")["availability"] == "available"
    assert _role_entry(published, "selected_is")["availability"] == "available"


def test_the_read_model_is_select_only_and_creates_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every write the projection could attempt is denied, and none is attempted."""
    from tests.test_backtest_snapshot_read import _WRITE_ACTIONS

    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    conn = db.connect(database)
    attempted: list[str] = []

    def authorizer(action: int, arg1: str | None, arg2: str | None,
                   _db: str | None, _source: str | None) -> int:
        if action in _WRITE_ACTIONS:
            attempted.append(f"{action}:{arg1}")
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    try:
        version_before = conn.execute("PRAGMA user_version").fetchone()[0]
        rows_before = conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone()[0]
        conn.set_authorizer(authorizer)
        try:
            projection = role_snapshots(
                conn, candidate_db_id=candidate_db_id, candidate_public_id=candidate_public_id
            )
        finally:
            conn.set_authorizer(None)
        assert projection["available"] is True
        assert conn.execute("PRAGMA user_version").fetchone()[0] == version_before
        assert conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone()[0] == rows_before
    finally:
        conn.close()
    assert attempted == []


def test_the_api_model_mirrors_every_key_the_projection_produces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The typed mirror is DERIVED against the producer, not written beside it.

    The API model is a mirror of `rtb.storage.backtest_snapshots.snapshot_projection`,
    and a mirror maintained by hand is the one that silently drops the newest key. So
    the comparison is made against real output: every key the projection emits must be
    a field of the model, at every level this API actually types.
    """
    database, candidate_public_id, candidate_db_id = _seed(tmp_path, monkeypatch)
    conn = db.connect(database)
    try:
        payload = role_snapshots(
            conn, candidate_db_id=candidate_db_id, candidate_public_id=candidate_public_id
        )
    finally:
        conn.close()

    assert set(payload) == set(RoleSnapshotsProjection.model_fields)
    # The mapping's MAPPED VALUE model is the typed fact model, DERIVED from the
    # annotation rather than assumed: the context loop below compares each entry's
    # fields against it.
    assert _typed_field("context") is RoleSnapshotFactProjection
    available = 0
    for entry in payload["roles"]:
        assert set(entry) == set(RoleSnapshotRoleEntryProjection.model_fields)
        assert set(entry["authentication"]) == {"available", "status", "limitation"}
        snapshot = entry["snapshot"]
        # `unavailable_detail` is the ONE field an absence may carry and an available
        # payload may omit; everything else is produced on every path.
        assert set(RoleSnapshotProjection.model_fields) - set(snapshot) <= {"unavailable_detail"}
        if not snapshot["available"]:
            continue
        available += 1
        assert set(snapshot["identity"]) == set(_typed_field("identity").model_fields)
        assert set(snapshot["evidence"]) == set(_typed_field("evidence").model_fields)
        # `context` is an OPEN mapping (`dict[str, Fact]`), not a fixed model: its
        # keys are the contract's own fact vocabulary. So the typed mirror owes two
        # separate proofs -- every entry's fields are the MAPPED value model's (here,
        # derived from the annotation rather than named by hand), and every ACTUAL key
        # survives the typed round-trip below, where the model's own output is compared
        # against the producer's.
        assert snapshot["context"], entry["role"]
        assert all(isinstance(key, str) and key for key in snapshot["context"])
        for fact in snapshot["context"].values():
            assert set(fact) == set(_typed_field("context").model_fields)
        assert set(snapshot["summary"]) == set(_typed_field("summary").model_fields)
        assert set(snapshot["summary"]["values"][0]) == set(
            RoleSnapshotSummaryValueProjection.model_fields
        )
        assert set(snapshot["summary"]["timestamps"][0]) == set(
            RoleSnapshotSummaryTimestampProjection.model_fields
        )
        for group in snapshot["groups"]:
            assert set(group) == {"key", "label", "metrics"}
            for metric in group["metrics"]:
                assert set(metric) == set(RoleSnapshotMetricProjection.model_fields), metric
    assert available == 3
    # And the typed model really does round-trip the projection the route publishes,
    # including every ACTUAL context key and every fact field, per role, compared
    # against the model's own output instead of a hand-kept key list.
    validated = RoleSnapshotsProjection.model_validate(payload)
    restored = validated.model_dump(mode="json")
    _assert_payload_survives(payload, restored)
    for entry, round_tripped in zip(payload["roles"], restored["roles"], strict=True):
        published_context = entry["snapshot"]["context"]
        restored_context = round_tripped["snapshot"]["context"]
        assert set(restored_context) == set(published_context)
        for key, fact in published_context.items():
            assert set(restored_context[key]) == set(fact)
            assert restored_context[key] == fact


def _assert_payload_survives(published: object, restored: object, path: str = "") -> None:
    """Every value the PRODUCER emitted must survive the typed mirror unchanged.

    Compared as a SUBSET relation rather than equality, because the typed model is
    allowed to ADD its own declared defaults -- `unavailable_detail` is the one field
    an available payload may omit -- while it may never drop a producer key or change a
    producer value. Missing keys and changed values are reported with their path so a
    failure names the field instead of the whole document.
    """
    if isinstance(published, dict):
        assert isinstance(restored, dict), path
        for key, value in published.items():
            assert key in restored, f"{path}.{key} was dropped by the typed mirror"
            _assert_payload_survives(value, restored[key], f"{path}.{key}")
    elif isinstance(published, list):
        assert isinstance(restored, list), path
        assert len(restored) == len(published), path
        for index, value in enumerate(published):
            _assert_payload_survives(value, restored[index], f"{path}[{index}]")
    else:
        assert restored == published, path


def _typed_field(field: str):
    """The ONE model an API field is typed as, DERIVED from the model itself.

    The shapes this contract actually uses -- a required model, `Model | None`,
    `dict[str, Model]` and `dict[str, Model] | None` -- all resolve to the MODEL, so
    the mirror check cannot fail on the Optional wrapper instead of on a real key
    mismatch, and never needs a hand-kept list of which field has which shape. For the
    MAPPING shapes it returns the MAPPED VALUE model: the mapping's keys are the
    contract's own vocabulary, so a caller compares them against the actual payload,
    never against a model's fields.
    """
    annotation = RoleSnapshotProjection.model_fields[field].annotation
    optional = [item for item in get_args(annotation) if item is not type(None)]
    assert len(optional) <= 1, field
    resolved = optional[0] if optional else annotation
    parameters = get_args(resolved)
    return parameters[1] if parameters else resolved


def _metric_value(snapshot: dict, field: str) -> float | None:
    for item in snapshot["summary"]["values"]:
        if item["field"] == field:
            return item["value"]
    raise AssertionError(f"{field} is missing from the retained summary")
