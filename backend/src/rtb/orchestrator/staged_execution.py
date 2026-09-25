"""Maintainer-authorized execution of one existing pre-OOS staged dispatch."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from contextlib import ExitStack, nullcontext
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from rtb.campaign.staged_optimization_gate import _restore_reused_magic_for_reconstruction
from rtb.m1_capacity import validate_m1_capacity
from rtb.operator_jobs.mutex import ApiDatabaseMutex
from rtb.operator_jobs.progress import OperatorJobProgressRecorder
from rtb.operator_jobs.staged import (
    StagedExecutionRefusal,
    enqueue_staged_execution,
    require_campaign_execution_fidelity,
    require_profile_sha256,
    require_supervised_binding,
    validate_wall_clock,
    worker_arguments,
)
from rtb.operator_jobs.supervisor import launch_job
from rtb.orchestrator import __main__ as composition
from rtb.orchestrator.bootstrap import resolve_pipeline_jobs_root
from rtb.orchestrator.producers import (
    OwnedMt5ProfessionalBoundary,
    _reservation,
    build_optimization_producer,
)
from rtb.orchestrator.reuse_dispatch_guard import ReuseGuardedBoundary
from rtb.orchestrator.staged_optimization import resolve_staged_attempt
from rtb.orchestrator.staged_recovery import _oos_counts, _require_zero_target_oos
from rtb.pipeline_config import load_profile_document
from rtb.process_inventory import list_terminal_processes, same_executable
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.evidence import (
    StagedAttemptAdmissionKind,
    StagedOptimizationRepository,
    _attempt_material,
)
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.storage.schema import current_version, latest_version
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.strategy_library.materialization import (
    StrategyMagicBindingRefusedError,
    StrategyReuseMagicAuthority,
)
from rtb.tester.provider_diagnostics import sanitized_provider_text

_OWNED_WORKER_FLAG = "--owned-worker"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rtb.orchestrator.staged_execution")
    for flag in ("candidate-id", "dispatch-id", "db", "registry", "terminal-id",
                 "config", "symbol", "period", "tick-pin-terminal-dir"):
        parser.add_argument(f"--{flag}", required=True)
    parser.add_argument("--profile-sha256", required=True, help=argparse.SUPPRESS)
    parser.add_argument("--workspace-root", default=None)
    parser.add_argument("--strategy-version", type=int, default=1)
    parser.add_argument("--wall-clock-seconds", type=float, required=True)
    parser.add_argument("--idempotency-key", default=None)
    parser.add_argument(_OWNED_WORKER_FLAG, action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--authorize-execution", action="store_true", required=True)
    parser.add_argument("--json", action="store_true", required=True)
    return parser


def _validate_wall_clock(value: object) -> float:
    return validate_wall_clock(value)


def _worker_arguments(args: argparse.Namespace) -> tuple[str, ...]:
    return worker_arguments(args, workspace_root=composition.DEFAULT_WORKSPACE_ROOT)


def _require_supervised_binding(conn: sqlite3.Connection, args: argparse.Namespace) -> str:
    return require_supervised_binding(conn, args, arguments=_worker_arguments(args))


def _enqueue(
    conn: sqlite3.Connection, args: argparse.Namespace, *, database: Path,
) -> object:
    admitted = require_profile_sha256(args.profile_sha256)
    loaded = load_profile_document(Path(args.config))
    if admitted != loaded.sha256:
        raise StagedExecutionRefusal("pipeline profile changed before durable admission")
    return enqueue_staged_execution(
        conn, args, database=database,
        workspace_root=composition.DEFAULT_WORKSPACE_ROOT,
        execution_fidelity=loaded.profile.execution_fidelity, launch=launch_job,
    )


def _drive_args(args: argparse.Namespace) -> argparse.Namespace:
    return argparse.Namespace(
        **vars(args), dry_compose=True, no_report=True, report_base_url="",
        magic_number=None, max_attempts=3, tracking_root=None,
    )


def _report_guard(conn, campaign, candidate, artifacts, dispatch) -> None:
    identity = json.loads(dispatch.identity_json)
    ordinal = identity.get("professional_ordinal")
    parameters = identity.get("parameters")
    if (
        not isinstance(ordinal, int)
        or isinstance(ordinal, bool)
        or not isinstance(parameters, dict)
    ):
        raise StagedExecutionRefusal("dispatch professional identity is malformed")
    reservation = _reservation(
        conn, campaign, candidate, artifacts, parameters,
        stage="optimization", ordinal=ordinal,
        from_date=date.fromisoformat(campaign.train_start_utc[:10]),
        to_date=date.fromisoformat(campaign.oos_start_utc[:10]) - timedelta(days=1),
    )
    attempt_id, _ = _attempt_material(
        candidate_id=candidate.id, stage="optimization", ordinal=ordinal,
        identity=reservation,
    )
    work_dir = Path(artifacts.jobs_cwd or "backend/var/tester_jobs") / "professional" / attempt_id
    if work_dir.exists() and any(
        path.is_file() and path.suffix.lower() in {".htm", ".html", ".xml"}
        for path in work_dir.rglob("*")
    ):
        raise StagedExecutionRefusal("bound professional attempt already has a report")


def _reuse_dispatch_guard(
    conn: sqlite3.Connection,
    *,
    candidate,
    artifacts,
    workspace_root: Path | None,
) -> tuple[str, Path] | None:
    """Authenticate reuse provenance and return the immutable design/binary subject."""
    record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
    if record is None:
        return None
    authority = StrategyReuseMagicAuthority(conn)
    try:
        binding = authority.dispatch_binding(
            design_id=record.design_id, campaign_row_id=candidate.campaign_id,
        )
    except StrategyMagicBindingRefusedError as exc:
        raise StagedExecutionRefusal(str(exc)) from exc
    if binding is None:
        return None
    ex5_path = getattr(artifacts, "ex5_path", None)
    if ex5_path is None:
        raise StagedExecutionRefusal("linked reuse has no staged EX5 path to authenticate")
    from rtb.strategy_library.service import (
        ProvenanceMismatchError,
        ProvenanceUnavailableError,
        verify_reuse_dispatch_provenance,
    )

    try:
        authority.require_candidate_link(
            design_id=record.design_id, candidate_id=candidate.candidate_id,
            campaign_row_id=candidate.campaign_id,
        )
        verify_reuse_dispatch_provenance(
            conn,
            workspace_root=workspace_root,
            design_id=record.design_id,
            candidate_id=candidate.candidate_id,
            staged_ex5_path=ex5_path,
        )
    except (StrategyMagicBindingRefusedError, ProvenanceMismatchError,
            ProvenanceUnavailableError) as exc:
        raise StagedExecutionRefusal(str(exc)) from exc
    return record.design_id, Path(ex5_path)


def execute_exact_dispatch(
    conn: sqlite3.Connection, *, args: argparse.Namespace, approved, campaign,
    candidate, artifacts, configs, boundary,
) -> dict[str, object]:
    if current_version(conn) != latest_version() or candidate.state != "BACKTESTED":
        raise StagedExecutionRefusal("schema or candidate state is not eligible")
    if getattr(args, "loaded_profile", None) is None:
        raise StagedExecutionRefusal("loaded pipeline profile is missing")
    if args.loaded_profile.sha256 != require_profile_sha256(
        getattr(args, "profile_sha256", None)
    ):
        raise StagedExecutionRefusal("pipeline profile changed after durable admission")
    require_campaign_execution_fidelity(
        conn, campaign_id=campaign.id, effective=args.loaded_profile.profile.execution_fidelity,
    )
    verify_migration_attestation(conn)
    jobs = OperatorJobRepository(conn)
    active = jobs.active_drive(
        terminal_id=args.terminal_id, campaign_public_id=campaign.campaign_id,
        candidate_public_id=candidate.candidate_id,
    )
    if active is not None and active.id != getattr(args, "supervised_job_id", None):
        raise StagedExecutionRefusal("an active drive conflicts with exact execution")
    repository = StagedOptimizationRepository(conn)
    dispatch = repository.get_dispatch(args.dispatch_id)
    if dispatch is None or dispatch.candidate_id != candidate.id:
        raise StagedExecutionRefusal("dispatch does not match the candidate")
    selection = resolve_staged_attempt(
        repository, candidate_id=candidate.id, stage=dispatch.stage,
        ordinal=dispatch.point_ordinal,
    )
    if (
        selection.dispatch != dispatch or selection.outcome is not None
        or selection.claimed_uncommitted
        or selection.admission != StagedAttemptAdmissionKind.CURRENT_LIVE
    ):
        raise StagedExecutionRefusal("dispatch is not the latest eligible unclaimed attempt")
    before = _oos_counts(conn, campaign.id, candidate.id)
    _require_zero_target_oos(before)
    if artifacts is not None:
        artifacts = replace(artifacts, jobs_cwd=resolve_pipeline_jobs_root(args.config))
    workspace_root = getattr(args, "workspace_root", None)
    if workspace_root is None:
        workspace_root = composition.DEFAULT_WORKSPACE_ROOT
    reuse_subject = _reuse_dispatch_guard(
        conn, candidate=candidate, artifacts=artifacts,
        workspace_root=Path(workspace_root),
    )
    if reuse_subject is not None:
        design_id, expected_ex5_path = reuse_subject

        def verify_reuse_at_dispatch(call_kwargs):
            current_artifacts = call_kwargs.get("artifacts")
            current_path = getattr(current_artifacts, "ex5_path", None)
            if current_path is None or Path(current_path) != expected_ex5_path:
                raise StagedExecutionRefusal(
                    "linked reuse dispatch substituted or omitted its authenticated staged EX5"
                )
            current_record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
            if current_record is None or current_record.design_id != design_id:
                raise StagedExecutionRefusal(
                    "linked reuse candidate-to-design identity changed before native dispatch"
                )
            checked = _reuse_dispatch_guard(
                conn, candidate=candidate, artifacts=current_artifacts,
                workspace_root=Path(workspace_root),
            )
            if checked != reuse_subject:
                raise StagedExecutionRefusal(
                    "linked reuse dispatch provenance changed before native dispatch"
                )

        boundary = ReuseGuardedBoundary(boundary, verify_reuse_at_dispatch)
    _report_guard(conn, campaign, candidate, artifacts, dispatch)
    result = build_optimization_producer(
        boundary, dispatch_id=dispatch.dispatch_id,
    )(
        conn=conn, approved=approved, campaign=campaign, candidate=candidate,
        artifacts=artifacts,
        parameters=_restore_reused_magic_for_reconstruction(
            conn, candidate, json.loads(candidate.params_json)
        ),
        config=configs.optimization,
        now_fn=lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
    )
    after = _oos_counts(conn, campaign.id, candidate.id)
    _require_zero_target_oos(after)
    if after != before:
        raise RuntimeError("OOS structural evidence changed during pre-OOS execution")
    return {
        "status": "executed", "candidate_id": candidate.candidate_id,
        "campaign_id": campaign.campaign_id, "dispatch_id": dispatch.dispatch_id,
        "attempt_ordinal": dispatch.attempt_ordinal,
        "professional_ordinal": json.loads(dispatch.identity_json)["professional_ordinal"],
        "outcome": result, "oos_before": before, "oos_after": after,
    }


def _load_admitted_profile(args: argparse.Namespace):
    """Read the worker profile once and bind the parsed document to its admission SHA."""
    loaded = load_profile_document(Path(args.config))
    if loaded.sha256 != require_profile_sha256(args.profile_sha256):
        raise StagedExecutionRefusal("pipeline profile changed after durable admission")
    return loaded


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        _validate_wall_clock(args.wall_clock_seconds)
    except StagedExecutionRefusal as error:
        print(json.dumps({"status": "refused", "error": str(error)}, sort_keys=True))
        return 5
    database = Path(args.db).resolve()
    workspace = composition.DEFAULT_WORKSPACE_ROOT if args.workspace_root is None else Path(
        args.workspace_root
    )
    if not args.owned_worker:
        try:
            with ApiDatabaseMutex(database):
                conn = sqlite3.connect(database, isolation_level=None)
                try:
                    if current_version(conn) != latest_version():
                        raise StagedExecutionRefusal("database schema is not current")
                    job = _enqueue(conn, args, database=database)
                    repository = OperatorJobRepository(conn)
                    while job.state in {"queued", "running"}:
                        time.sleep(0.1)
                        job = repository.get(job.id)
                finally:
                    conn.close()
        except Exception as error:
            detail = sanitized_provider_text(error, limit=240)
            print(json.dumps({"status": "refused", "error": detail}, sort_keys=True))
            return 5
        print(json.dumps({
            "job_id": job.id, "kind": job.kind, "state": job.state,
            "exit_code": job.exit_code, "error": job.error,
            "deadline_at_utc": job.deadline_at_utc,
            "heartbeat_at_utc": job.heartbeat_at_utc,
        }, sort_keys=True))
        return 0 if job.state == "succeeded" else 5
    try:
        binding = sqlite3.connect(database, isolation_level=None)
        try:
            args.supervised_job_id = _require_supervised_binding(binding, args)
            args.loaded_profile = _load_admitted_profile(args)
            if args.loaded_profile.sha256 != args.profile_sha256:
                raise StagedExecutionRefusal("pipeline profile changed after durable admission")
        finally:
            binding.close()
        with nullcontext():
            dry, code = composition._dry_compose(
                _drive_args(args), workspace_root=workspace,
                expected_dispatch_id=args.dispatch_id, loaded_profile=args.loaded_profile,
            )
            if code or dry.get("result") != "PASS":
                raise StagedExecutionRefusal(json.dumps(dry, sort_keys=True))
            conn = sqlite3.connect(database, isolation_level=None)
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                registry = composition._load_registry(args.registry)
                approved = composition._approve(registry, args.terminal_id)
                if any(
                    same_executable(item.executable_path, approved.path)
                    for item in list_terminal_processes()
                ):
                    raise StagedExecutionRefusal("selected terminal is already running")
                candidate = CandidateRepository(conn).get(args.candidate_id)
                campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
                configs = args.loaded_profile.profile.to_pipeline_configs()
                validate_m1_capacity(
                    profile_bound=True, candidate_state=candidate.state,
                    terminal_path=approved.path, train_start_utc=campaign.train_start_utc,
                    oos_start_utc=campaign.oos_start_utc,
                )
                design = composition._resolve_design(conn, candidate)
                artifacts = composition._compose_artifacts(
                    args, design, candidate, workspace_root=workspace,
                )
                with ExitStack() as stack:
                    staged = composition._stage_artifacts(stack, approved, artifacts)
                    result = execute_exact_dispatch(
                        conn, args=args, approved=approved, campaign=campaign,
                        candidate=candidate, artifacts=staged, configs=configs,
                        boundary=OwnedMt5ProfessionalBoundary(
                            terminal_data_dir=Path(args.tick_pin_terminal_dir),
                            progress=OperatorJobProgressRecorder.from_environment(conn),
                        ),
                    )
            finally:
                conn.close()
    except Exception as error:
        print(json.dumps({
            "status": "refused",
            "error": sanitized_provider_text(error, limit=1000),
        }, sort_keys=True))
        return 5
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
