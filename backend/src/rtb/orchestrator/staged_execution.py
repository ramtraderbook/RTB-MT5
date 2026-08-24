"""Maintainer-authorized execution of one existing pre-OOS staged dispatch."""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from rtb.operator_jobs.mutex import ApiDatabaseMutex
from rtb.orchestrator import __main__ as composition
from rtb.orchestrator.producers import (
    OwnedMt5ProfessionalBoundary,
    _reservation,
    build_optimization_producer,
)
from rtb.orchestrator.staged_optimization import resolve_staged_attempt
from rtb.orchestrator.staged_recovery import _oos_counts, _require_zero_target_oos
from rtb.owned_process import OwnedProcessLauncher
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
from rtb.tester.m1_capacity import validate_m1_capacity
from rtb.tester.provider_diagnostics import sanitized_provider_text


class StagedExecutionRefusal(RuntimeError):
    """The exact staged execution was not safely admissible."""


_OWNED_WORKER_FLAG = "--owned-worker"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rtb.orchestrator.staged_execution")
    for flag in ("candidate-id", "dispatch-id", "db", "registry", "terminal-id",
                 "config", "symbol", "period", "tick-pin-terminal-dir"):
        parser.add_argument(f"--{flag}", required=True)
    parser.add_argument("--workspace-root", default=None)
    parser.add_argument("--strategy-version", type=int, default=1)
    parser.add_argument("--wall-clock-seconds", type=float, required=True)
    parser.add_argument(_OWNED_WORKER_FLAG, action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--authorize-execution", action="store_true", required=True)
    parser.add_argument("--json", action="store_true", required=True)
    return parser


def _validate_wall_clock(value: object) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise StagedExecutionRefusal("wall-clock seconds must be finite and positive")
    return float(value)


def _worker_arguments(args: argparse.Namespace) -> tuple[str, ...]:
    values = (
        ("candidate-id", args.candidate_id), ("dispatch-id", args.dispatch_id),
        ("db", str(Path(args.db).resolve())),
        ("registry", str(Path(args.registry).resolve())),
        ("terminal-id", args.terminal_id),
        ("config", str(Path(args.config).resolve())), ("symbol", args.symbol),
        ("period", args.period),
        ("tick-pin-terminal-dir", str(Path(args.tick_pin_terminal_dir).resolve())),
        ("strategy-version", str(args.strategy_version)),
        ("wall-clock-seconds", str(args.wall_clock_seconds)),
    )
    arguments = [sys.executable, "-m", "rtb.orchestrator.staged_execution"]
    for flag, value in values:
        arguments.extend((f"--{flag}", value))
    if args.workspace_root is not None:
        arguments.extend(("--workspace-root", str(Path(args.workspace_root).resolve())))
    arguments.extend(("--authorize-execution", "--json", _OWNED_WORKER_FLAG))
    return tuple(arguments)


def _timeout_context(args: argparse.Namespace) -> tuple[str, str, str]:
    stage = "unknown"
    window = "unknown"
    try:
        database = Path(args.db).resolve().as_posix()
        conn = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT d.stage, c.train_start_utc, c.oos_start_utc "
                "FROM staged_attempt_dispatches d JOIN candidates x ON x.id=d.candidate_id "
                "JOIN campaigns c ON c.id=x.campaign_id WHERE d.dispatch_id=?",
                (args.dispatch_id,),
            ).fetchone()
        finally:
            conn.close()
        if row is not None:
            stage = sanitized_provider_text(row[0], limit=64)
            window = f"{row[1]}..{row[2]}"
    except sqlite3.Error:
        pass
    return stage, sanitized_provider_text(args.symbol, limit=64), window


def _run_owned(args: argparse.Namespace) -> int:
    budget = _validate_wall_clock(args.wall_clock_seconds)
    arguments = _worker_arguments(args)
    owner = f"Global\\rtb-staged-execution-{uuid.uuid4().hex}"
    owned = OwnedProcessLauncher().start(owner, arguments, environment=dict(os.environ))
    finished = threading.Event()
    expired = threading.Event()

    def expire() -> None:
        if not finished.wait(budget):
            expired.set()
            owned.request_termination()

    watchdog = threading.Thread(target=expire, name="staged-execution-deadline")
    started = time.monotonic()
    try:
        owned.resume()
        watchdog.start()
        exit_code, stdout, stderr = owned.communicate_tree(tree_timeout=30.0)
    finally:
        finished.set()
        if watchdog.ident is not None:
            watchdog.join()
        owned.close()
    if expired.is_set():
        stage, symbol, window = _timeout_context(args)
        evidence = sanitized_provider_text(stderr or "unavailable", limit=240)
        print(json.dumps({
            "status": "refused", "reason": "owned_execution_timeout",
            "stage": stage, "symbol": symbol, "window": window,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "budget_seconds": budget, "provider_evidence": evidence,
        }, sort_keys=True))
        return 5
    if stdout:
        print(stdout.rstrip())
    if stderr:
        print(stderr.rstrip(), file=sys.stderr)
    return int(exit_code)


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


def execute_exact_dispatch(
    conn: sqlite3.Connection, *, args: argparse.Namespace, approved, campaign,
    candidate, artifacts, configs, boundary,
) -> dict[str, object]:
    if current_version(conn) != latest_version() or candidate.state != "BACKTESTED":
        raise StagedExecutionRefusal("schema or candidate state is not eligible")
    verify_migration_attestation(conn)
    jobs = OperatorJobRepository(conn)
    if jobs.active_drive(
        terminal_id=args.terminal_id, campaign_public_id=campaign.campaign_id,
        candidate_public_id=candidate.candidate_id,
    ) is not None:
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
    _report_guard(conn, campaign, candidate, artifacts, dispatch)
    result = build_optimization_producer(
        boundary, dispatch_id=dispatch.dispatch_id,
    )(
        conn=conn, approved=approved, campaign=campaign, candidate=candidate,
        artifacts=artifacts, parameters=json.loads(candidate.params_json),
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


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        _validate_wall_clock(args.wall_clock_seconds)
    except StagedExecutionRefusal as error:
        print(json.dumps({"status": "refused", "error": str(error)}, sort_keys=True))
        return 5
    if not args.owned_worker:
        try:
            return _run_owned(args)
        except Exception as error:
            detail = sanitized_provider_text(error, limit=240)
            print(json.dumps({"status": "refused", "error": detail}, sort_keys=True))
            return 5
    database = Path(args.db).resolve()
    workspace = composition.DEFAULT_WORKSPACE_ROOT if args.workspace_root is None else Path(
        args.workspace_root
    )
    try:
        with ApiDatabaseMutex(database):
            dry, code = composition._dry_compose(
                _drive_args(args), workspace_root=workspace,
                expected_dispatch_id=args.dispatch_id,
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
                configs = composition._load_configs(args.config)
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
                            terminal_data_dir=Path(args.tick_pin_terminal_dir)
                        ),
                    )
            finally:
                conn.close()
    except Exception as error:
        print(json.dumps({"status": "refused", "error": str(error)}, sort_keys=True))
        return 5
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
