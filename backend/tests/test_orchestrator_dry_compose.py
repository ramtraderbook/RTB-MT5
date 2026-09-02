from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

import pytest
from backend.tests.test_orchestrator_launcher import (
    _argv,
    _patch_registry,
    _registry,
    _seeded_generated_candidate,
    _terminal_config,
    _write_config_file,
)
from backend.tests.test_professional_evidence import _receipt
from backend.tests.test_staged_optimization_resume import (
    _abandonment_proof,
    _db,
    _run,
)

import rtb.orchestrator.__main__ as orchestrator_main
import rtb.process_inventory as process_inventory
from rtb.registry.models import Mode
from rtb.storage import db
from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_dry_compose_requires_explicit_json(tmp_path: Path) -> None:
    argv = _argv(
        candidate_id="c", db_path=tmp_path / "db",
        config_path=tmp_path / "config", extra=["--dry-compose"],
    )
    with pytest.raises(SystemExit) as error:
        orchestrator_main._parse_args(argv)
    assert error.value.code == 2


def test_dry_compose_aggregates_and_never_reaches_mutating_seams(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = tmp_path / "rtb.db"
    campaign, candidate, workspace = _seeded_generated_candidate(
        database, tmp_path, candidate_id="dry-candidate"
    )
    config = _write_config_file(tmp_path)
    _patch_registry(
        monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01"))
    )
    monkeypatch.setattr(process_inventory, "list_terminal_processes", lambda: ())
    for name in ("_connect_db", "_stage_artifacts", "_resolve_identity", "drive_candidate"):
        monkeypatch.setattr(
            orchestrator_main, name,
            lambda *args, _name=name, **kwargs: (_ for _ in ()).throw(
                AssertionError(f"mutating seam reached: {_name}")
            ),
        )
    before_db = _sha(database)
    before_files = sorted(
        (path.relative_to(workspace).as_posix(), _sha(path))
        for path in Path(workspace).rglob("*") if path.is_file()
    )

    document, exit_code = orchestrator_main._drive(
        _argv(
            candidate_id=candidate.candidate_id, db_path=database,
            config_path=config, workspace_root=Path(workspace),
            extra=["--dry-compose", "--json"],
        )
    )

    checks = {item["check"]: item["result"] for item in document["checks"]}
    assert exit_code == 5 and document["would_dispatch"] is False
    assert checks["generated_artifacts"] == "PASS"
    assert checks["pipeline_config"] == "PASS"
    assert checks["strategy_identity_existing"] == "BLOCKED"
    assert checks["causal_authority"] == "BLOCKED"
    assert checks["staged_recovered_replacement"] == "BLOCKED"
    assert checks["zero_mutation"] == "PASS"
    assert _sha(database) == before_db
    assert sorted(
        (path.relative_to(workspace).as_posix(), _sha(path))
        for path in Path(workspace).rglob("*") if path.is_file()
    ) == before_files
    conn = db.connect(database)
    assert conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM candidate_causal_authorities").fetchone()[0] == 0
    assert campaign.id == candidate.campaign_id


def test_dry_compose_accepts_authenticated_recovered_latest_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    source = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(source, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repository = StagedOptimizationRepository(source)
    original = repository.list_dispatches(1)[0]
    replacement = repository.abandon_and_replace(
        original.dispatch_id, _abandonment_proof(original.dispatch_id), "later"
    )
    database = tmp_path / "recovered.db"
    target = db.connect(database)
    source.backup(target)
    target.close()
    source.close()
    _patch_registry(
        monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01"))
    )
    monkeypatch.setattr(process_inventory, "list_terminal_processes", lambda: ())

    document, _exit = orchestrator_main._drive(
        _argv(
            candidate_id="cand-1", db_path=database,
            config_path=_write_config_file(tmp_path),
            extra=["--dry-compose", "--json"],
        )
    )
    result = next(
        item for item in document["checks"]
        if item["check"] == "staged_recovered_replacement"
    )
    assert result["result"] == "PASS"
    assert replacement.dispatch_id in result["reason"]
    readonly = db.connect(database)
    persisted = StagedOptimizationRepository(readonly)
    assert persisted.replacement_for(original.dispatch_id) == replacement.dispatch_id
    assert len(persisted.list_dispatches(1)) == 2
    assert readonly.execute("SELECT COUNT(*) FROM staged_attempt_claims").fetchone()[0] == 1


def test_dry_compose_ignores_completed_recovery_and_selects_later_pending_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    source = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(source, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    repository = StagedOptimizationRepository(source)
    screening = repository.list_dispatches(1)[0]
    repository.abandon_and_replace(
        screening.dispatch_id, _abandonment_proof(screening.dispatch_id), "later",
    )
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(source, [], crash=("DECISIVE_MODEL4", 0))
    decisive = next(
        row for row in repository.list_dispatches(1)
        if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0
    )
    reservation = dataclasses.replace(
        _receipt().reservation_identity, candidate_id="cand-1", campaign_id="c-1",
        requested_parameters_json='{"p":0}',
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-02-01T00:00:00Z",
    )
    attempts = ProfessionalAttemptRepository(source)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1,
        identity=reservation, dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="e" * 64, claimed_at_utc="2026-08-14T00:00:01Z",
    )
    pending = repository.abandon_and_replace(
        decisive.dispatch_id, _abandonment_proof(decisive.dispatch_id), "later",
    )
    database = tmp_path / "recovered.db"
    target = db.connect(database)
    source.backup(target)
    target.close()
    source.close()
    _patch_registry(
        monkeypatch, _registry(_terminal_config(Mode.RESEARCH, "research_01"))
    )
    monkeypatch.setattr(process_inventory, "list_terminal_processes", lambda: ())

    document, _exit = orchestrator_main._drive(
        _argv(
            candidate_id="cand-1", db_path=database,
            config_path=_write_config_file(tmp_path),
            extra=["--dry-compose", "--json"],
        )
    )

    result = next(
        item for item in document["checks"]
        if item["check"] == "staged_recovered_replacement"
    )
    assert result["result"] == "PASS"
    assert pending.dispatch_id in result["reason"]
    assert "preserved 2 authenticated" in result["reason"]


def test_dry_compose_check_order_is_stable() -> None:
    source = Path("backend/src/rtb/orchestrator/__main__.py").read_text(encoding="utf-8")
    assert source.index('check("campaign_config"') < source.index(
        'check("staged_recovered_replacement"'
    )
    assert "would_dispatch\": False" in source
