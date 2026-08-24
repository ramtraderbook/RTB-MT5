"""Durable intent and process binding for exact staged executions."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rtb.process_inventory import ProcessInfo, process_fingerprint, same_executable
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.operator_jobs import OperatorJob, OperatorJobRepository

from .supervisor import JOB_ID_ENV, JOB_OWNER_ENV


class StagedExecutionRefusal(RuntimeError):
    """The exact staged execution was not safely admissible."""


def validate_wall_clock(value: object) -> float:
    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(value) or value <= 0
    ):
        raise StagedExecutionRefusal("wall-clock seconds must be finite and positive")
    return float(value)


def worker_arguments(args: argparse.Namespace, *, workspace_root: Path) -> tuple[str, ...]:
    root = workspace_root if args.workspace_root is None else Path(args.workspace_root)
    values = (
        ("candidate-id", args.candidate_id), ("dispatch-id", args.dispatch_id),
        ("db", str(Path(args.db).resolve())),
        ("registry", str(Path(args.registry).resolve())),
        ("terminal-id", args.terminal_id),
        ("config", str(Path(args.config).resolve())), ("symbol", args.symbol),
        ("period", args.period),
        ("tick-pin-terminal-dir", str(Path(args.tick_pin_terminal_dir).resolve())),
        ("workspace-root", str(root.resolve())),
        ("strategy-version", str(args.strategy_version)),
        ("wall-clock-seconds", str(args.wall_clock_seconds)),
    )
    arguments = [sys.executable, "-m", "rtb.orchestrator.staged_execution"]
    for flag, value in values:
        arguments.extend((f"--{flag}", value))
    arguments.extend(("--authorize-execution", "--json", "--owned-worker"))
    return tuple(arguments)


def _intent(arguments: tuple[str, ...]) -> str:
    return hashlib.sha256(json.dumps(
        {"action": "staged_execution", "arguments": arguments},
        sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()


def enqueue_staged_execution(
    conn: sqlite3.Connection,
    args: argparse.Namespace,
    *,
    database: Path,
    workspace_root: Path,
    launch: Callable[[Path, str, tuple[str, ...]], None],
) -> OperatorJob:
    if not args.idempotency_key:
        raise StagedExecutionRefusal("idempotency-key is required for durable execution")
    arguments = worker_arguments(args, workspace_root=workspace_root)
    repository = OperatorJobRepository(conn)
    intent = _intent(arguments)
    existing = repository.by_idempotency_key(args.idempotency_key)
    if existing is not None:
        if existing.intent_sha256 != intent:
            raise StagedExecutionRefusal("idempotency key is bound to another intent")
        return existing
    candidate = CandidateRepository(conn).get(args.candidate_id)
    campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    deadline = (datetime.now(UTC) + timedelta(
        seconds=validate_wall_clock(args.wall_clock_seconds)
    )).isoformat().replace("+00:00", "Z")
    job = repository.create(
        kind="staged_execution", candidate_public_id=candidate.candidate_id,
        campaign_public_id=campaign.campaign_id, terminal_id=args.terminal_id,
        arguments=arguments, action="staged_execution",
        request_public_id=args.dispatch_id, intent_sha256=intent,
        idempotency_key=args.idempotency_key, deadline_at_utc=deadline,
    )
    launch(database, job.id, arguments)
    return job


def require_supervised_binding(
    conn: sqlite3.Connection,
    args: argparse.Namespace,
    *,
    arguments: tuple[str, ...],
) -> str:
    job_id = os.environ.get(JOB_ID_ENV)
    owner = os.environ.get(JOB_OWNER_ENV)
    if not job_id or not owner:
        raise StagedExecutionRefusal("supervised operator-job binding is missing")
    try:
        job = OperatorJobRepository(conn).get(job_id)
    except KeyError as error:
        raise StagedExecutionRefusal("supervised operator-job binding is foreign") from error
    expected_fingerprint = process_fingerprint(ProcessInfo(
        os.getpid(), os.path.realpath(sys.executable),
        subprocess.list2cmdline(job.arguments), job.process_started_at_utc or "",
    ))
    if (
        job.kind != "staged_execution" or job.state != "running"
        or job.owner_name != owner or job.pid != os.getpid()
        or job.executable_path is None
        or not same_executable(job.executable_path, sys.executable)
        or job.command_fingerprint != expected_fingerprint
        or job.arguments != arguments
    ):
        raise StagedExecutionRefusal("supervised operator-job binding is foreign")
    return job.id
