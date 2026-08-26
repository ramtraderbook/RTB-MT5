"""Maintainer-only offline recovery for one claimed staged dispatch."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from rtb.operator_jobs.mutex import ApiDatabaseMutex, database_identity
from rtb.operator_jobs.recovery import reboot_proves_tree_dead, system_boot_time_utc
from rtb.operator_jobs.staged import _intent as staged_execution_intent
from rtb.orchestrator.bootstrap import load_pipeline_config_file, resolve_pipeline_jobs_root
from rtb.process_inventory import (
    ProcessInfo,
    canonical_command_line,
    list_processes,
    process_fingerprint,
    same_executable,
)
from rtb.registry import load_registry
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.evidence import StagedOptimizationRepository
from rtb.storage.operator_jobs import OperatorJob, OperatorJobRepository
from rtb.storage.schema import current_version, latest_version
from rtb.tester.guard import approve


class StagedRecoveryRefusal(RuntimeError):
    """The exact offline recovery proof was not established."""


def _argument(arguments: tuple[str, ...], flag: str) -> str:
    positions = [index for index, value in enumerate(arguments) if value == flag]
    if len(positions) != 1 or positions[0] + 1 >= len(arguments):
        raise StagedRecoveryRefusal(f"failed job does not bind exactly one {flag}")
    return arguments[positions[0] + 1]


def _job_terminal_dir(job: OperatorJob) -> Path:
    return Path(_argument(job.arguments, "--tick-pin-terminal-dir")).resolve()


def _process_blocker(
    processes: tuple[ProcessInfo, ...], *, terminal_dir: Path,
    candidate_id: str, database: Path, root_pid: int | None,
) -> str | None:
    if root_pid is not None and any(process.pid == root_pid for process in processes):
        return "the failed job root PID is still live or has been reused"
    terminal = terminal_dir / "terminal64.exe"
    for process in processes:
        if same_executable(process.executable_path, terminal):
            return "the failed job's owned terminal remains live"
        command = process.command_line.replace('"', "")
        if (
            any(module in command for module in (
                "-m rtb.orchestrator ", "-m rtb.orchestrator.staged_execution ",
            ))
            and (
                candidate_id in command
                or str(database.resolve()).casefold() in command.casefold()
            )
        ):
            return "a matching orchestrator process remains live"
    return None


def _oos_counts(conn: sqlite3.Connection, campaign_id: int, candidate_id: int) -> dict[str, int]:
    return {
        "global_results": int(conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]),
        "target_results": int(conn.execute(
            "SELECT COUNT(*) FROM oos_results WHERE campaign_id=? OR candidate_id=?",
            (campaign_id, candidate_id),
        ).fetchone()[0]),
        "target_dispatch_owners": int(conn.execute(
            "SELECT COUNT(*) FROM oos_dispatch_owners WHERE campaign_id=? OR candidate_id=?",
            (campaign_id, candidate_id),
        ).fetchone()[0]),
        "target_final_owners": int(conn.execute(
            "SELECT COUNT(*) FROM final_oos_owners WHERE campaign_id=? OR candidate_id=?",
            (campaign_id, candidate_id),
        ).fetchone()[0]),
        "target_final_bindings": int(conn.execute(
            "SELECT COUNT(*) FROM final_oos_bindings WHERE campaign_id=? OR candidate_id=?",
            (campaign_id, candidate_id),
        ).fetchone()[0]),
    }


def _require_zero_target_oos(counts: dict[str, int]) -> None:
    if any(value for name, value in counts.items() if name != "global_results"):
        raise StagedRecoveryRefusal("target candidate or campaign already owns OOS evidence")


def _validate_failed_job(
    job: OperatorJob, *, candidate_id: str, campaign_id: str, dispatch_id: str,
    database: Path,
) -> None:
    if (
        job.kind != "staged_execution" or job.action != "staged_execution"
        or job.state != "failed" or job.request_public_id != dispatch_id
    ):
        raise StagedRecoveryRefusal("recovery requires the exact failed staged execution job")
    if (
        job.candidate_public_id != candidate_id
        or job.campaign_public_id != campaign_id
        or _argument(job.arguments, "--candidate-id") != candidate_id
        or _argument(job.arguments, "--dispatch-id") != dispatch_id
        or _argument(job.arguments, "--terminal-id") != job.terminal_id
        or database_identity(Path(_argument(job.arguments, "--db")))
        != database_identity(database)
    ):
        raise StagedRecoveryRefusal(
            "failed job does not match candidate/campaign/terminal/database"
        )
    if job.result_path:
        raise StagedRecoveryRefusal("failed job declares a report or result path")
    if (
        job.pid is None or not job.process_started_at_utc or not job.executable_path
        or not job.command_fingerprint or job.owner_kind != "windows-job"
        or not job.owner_name or not same_executable(job.executable_path, job.arguments[0])
    ):
        raise StagedRecoveryRefusal("failed staged execution has incomplete process authority")
    expected = ProcessInfo(
        job.pid, job.executable_path, canonical_command_line(job.arguments),
        job.process_started_at_utc,
    )
    if (
        process_fingerprint(expected) != job.command_fingerprint
        or job.intent_sha256 != staged_execution_intent(job.arguments)
    ):
        raise StagedRecoveryRefusal("failed staged execution identity is inconsistent")


def _jobs_root(config_path: Path) -> Path:
    try:
        return resolve_pipeline_jobs_root(config_path)
    except Exception as error:
        raise StagedRecoveryRefusal("execution pipeline config is missing or malformed") from error


def _report_blocker(
    attempt_id: str | None, terminal_dir: Path, jobs_root: Path, *, legacy: bool,
) -> str | None:
    if attempt_id is None:
        return None
    work_dir = jobs_root / "professional" / attempt_id
    if not work_dir.exists():
        return None
    if legacy:
        return "legacy professional work directory makes no-report proof ambiguous"
    if any(
        path.is_file() and path.suffix.lower() in {".htm", ".html", ".xml"}
        for path in work_dir.rglob("*")
    ):
        return "linked professional attempt has a report"
    tester_config = work_dir / "tester.ini"
    if not tester_config.is_file():
        return "professional tester config is absent or ambiguous"
    try:
        report_names = [
            line.split("=", 1)[1]
            for line in tester_config.read_text(encoding="utf-16-le").splitlines()
            if line.startswith("Report=")
        ]
    except (OSError, UnicodeError):
        return "professional tester config is unreadable"
    if (
        len(report_names) != 1
        or not report_names[0]
        or Path(report_names[0]).name != report_names[0]
    ):
        return "professional tester report identity is ambiguous"
    if (terminal_dir / f"{report_names[0]}.htm").exists():
        return "linked professional attempt has a terminal report"
    return None


def _legacy_failure_authority(
    conn: sqlite3.Connection, *, dispatch_id: str, staged_claimed_at: str,
    professional_claimed_at: str | None, booted_at_utc: str,
) -> dict[str, str]:
    migration = conn.execute(
        "SELECT applied_at_utc,source FROM schema_migrations WHERE version=48"
    ).fetchone()
    observed = tuple(
        value for value in (staged_claimed_at, professional_claimed_at) if value is not None
    )
    if (
        migration is None or migration[1] != "executed"
        or not reboot_proves_tree_dead(migration[0], *observed)
    ):
        raise StagedRecoveryRefusal("legacy claims do not predate executed migration 48")
    if conn.execute(
        "SELECT 1 FROM operator_jobs WHERE kind='staged_execution' AND request_public_id=?",
        (dispatch_id,),
    ).fetchone() is not None:
        raise StagedRecoveryRefusal("legacy dispatch already has durable execution authority")
    if not reboot_proves_tree_dead(booted_at_utc, *observed):
        raise StagedRecoveryRefusal("legacy recovery requires a verified post-claim reboot")
    result = {
        "kind": "pre_schema_48_offline", "migration_applied_at_utc": migration[0],
        "reboot_at_utc": booted_at_utc, "staged_claimed_at_utc": staged_claimed_at,
    }
    if professional_claimed_at is not None:
        result["professional_claimed_at_utc"] = professional_claimed_at
    return result


def recover_staged_dispatch(
    conn: sqlite3.Connection,
    *,
    database: Path,
    candidate_public_id: str,
    dispatch_id: str,
    failed_job_id: str | None,
    inventory: Callable[[], tuple[ProcessInfo, ...]],
    now_fn: Callable[[], str],
    terminal_dir: Path | None = None,
    terminal_id: str | None = None,
    config_path: Path | None = None,
    boot_time_fn: Callable[[], str] = system_boot_time_utc,
) -> dict[str, object]:
    if current_version(conn) != latest_version():
        raise StagedRecoveryRefusal(
            f"database schema is {current_version(conn)}, expected {latest_version()}"
        )
    verify_migration_attestation(conn)
    candidate = CandidateRepository(conn).get(candidate_public_id)
    campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    repository = StagedOptimizationRepository(conn)
    original = repository.get_dispatch(dispatch_id)
    if original is None or original.candidate_id != candidate.id:
        raise StagedRecoveryRefusal("dispatch does not match the public candidate")
    identity = json.loads(original.identity_json)
    professional = None
    professional_stage = identity.get("professional_stage")
    professional_ordinal = identity.get("professional_ordinal")
    if (professional_stage is None) != (professional_ordinal is None):
        raise StagedRecoveryRefusal("dispatch professional binding is malformed")
    if professional_stage is not None:
        professional = conn.execute(
            "SELECT attempt_id,state,outcome_json,receipt_json,verdict,committed_at_utc,"
            "execution_claim_token,execution_claimed_at_utc FROM professional_stage_attempts "
            "WHERE candidate_id=? AND stage=? AND ordinal=?",
            (candidate.id, professional_stage, professional_ordinal),
        ).fetchone()
        if (
            professional is None or professional[1] != "DISPATCHED"
            or professional[6] is None or any(value is not None for value in professional[2:6])
        ):
            raise StagedRecoveryRefusal(
                "linked professional attempt is absent, unclaimed, or has evidence"
            )
    existing = repository.replacement_for(dispatch_id)
    if existing is not None:
        row = conn.execute("SELECT payload_json FROM staged_attempt_recoveries WHERE dispatch_id=?",
                           (dispatch_id,)).fetchone()
        proof = json.loads(row[0])["proof"]
        failure_authority = proof.get("failure_authority")
        persisted_job = failure_authority.get("job_id") if failure_authority else None
        if failed_job_id is not None and failed_job_id != persisted_job:
            raise StagedRecoveryRefusal("failed job disagrees with persisted recovery authority")
        counts = _oos_counts(conn, campaign.id, candidate.id)
        _require_zero_target_oos(counts)
        replacement = repository.get_dispatch(existing)
        assert replacement is not None
        return {
            "status": "recovered", "candidate_id": candidate.candidate_id,
            "campaign_id": campaign.campaign_id, "failed_job_id": persisted_job,
            "original_dispatch_id": original.dispatch_id,
            "original_attempt_ordinal": original.attempt_ordinal,
            "replacement_dispatch_id": replacement.dispatch_id,
            "replacement_attempt_ordinal": replacement.attempt_ordinal,
            "original_professional_attempt_id": professional[0] if professional else None,
            "replacement_professional_ordinal": json.loads(
                replacement.identity_json
            ).get("professional_ordinal"),
            "oos_before": counts, "oos_after": counts,
        }
    if existing is None:
        latest = max(
            (item for item in repository.list_dispatches(candidate.id)
             if item.stage == original.stage and item.point_ordinal == original.point_ordinal),
            key=lambda item: item.attempt_ordinal,
        )
        if latest.dispatch_id != dispatch_id or not repository.claimed_uncommitted(dispatch_id):
            raise StagedRecoveryRefusal("dispatch is not the latest claimed-uncommitted attempt")
        if repository.sealed_outcome(dispatch_id) is not None:
            raise StagedRecoveryRefusal("dispatch already has sealed outcome evidence")
        if conn.execute(
            "SELECT 1 FROM staged_attempt_recoveries WHERE dispatch_id=?", (dispatch_id,)
        ).fetchone() is not None:
            raise StagedRecoveryRefusal("dispatch already has recovery evidence")

    staged_claim = conn.execute(
        "SELECT claimed_at_utc FROM staged_attempt_claims WHERE dispatch_id=?", (dispatch_id,)
    ).fetchone()
    if staged_claim is None:
        raise StagedRecoveryRefusal("dispatch has no durable claim")
    job = None
    if failed_job_id is not None:
        try:
            job = OperatorJobRepository(conn).get(failed_job_id)
        except KeyError as error:
            raise StagedRecoveryRefusal("failed durable job is absent") from error
        _validate_failed_job(
            job, candidate_id=candidate.candidate_id, campaign_id=campaign.campaign_id,
            dispatch_id=dispatch_id, database=database,
        )
        terminal_dir = _job_terminal_dir(job)
        terminal_id = job.terminal_id
        config_path = Path(_argument(job.arguments, "--config"))
        failure_authority: dict[str, str] = {
            "kind": "staged_execution_job", "job_id": job.id,
            "intent_sha256": job.intent_sha256 or "", "request_public_id": dispatch_id,
        }
        root_pid = job.pid
    else:
        if (
            terminal_dir is None or terminal_id is None or not terminal_dir.is_dir()
            or config_path is None
        ):
            raise StagedRecoveryRefusal("legacy recovery requires one approved terminal")
        failure_authority = _legacy_failure_authority(
            conn, dispatch_id=dispatch_id, staged_claimed_at=staged_claim[0],
            professional_claimed_at=professional[7] if professional else None,
            booted_at_utc=boot_time_fn(),
        )
        root_pid = None
    jobs_root = _jobs_root(config_path)
    from rtb.orchestrator.__main__ import _verify_campaign_config
    _verify_campaign_config(conn, campaign, load_pipeline_config_file(config_path))
    blocker = _report_blocker(
        professional[0] if professional else None,
        terminal_dir,
        jobs_root,
        legacy=job is None,
    )
    if blocker:
        raise StagedRecoveryRefusal(blocker)
    active = OperatorJobRepository(conn).active_drive(
        terminal_id=terminal_id or "", campaign_public_id=campaign.campaign_id,
        candidate_public_id=candidate.candidate_id,
    )
    if active is not None:
        raise StagedRecoveryRefusal("an active drive owns the candidate, campaign, or terminal")

    before = _oos_counts(conn, campaign.id, candidate.id)
    _require_zero_target_oos(before)
    blocker = _process_blocker(
        inventory(), terminal_dir=terminal_dir, candidate_id=candidate.candidate_id,
        database=database, root_pid=root_pid,
    )
    if blocker:
        raise StagedRecoveryRefusal(blocker)
    proof = json.dumps(
        {"dispatch_id": dispatch_id, "failure_authority": failure_authority,
         "no_report": True, "process_tree_dead": True},
        sort_keys=True, separators=(",", ":"),
    )
    replacement = repository.abandon_and_replace(dispatch_id, proof, now_fn())
    after = _oos_counts(conn, campaign.id, candidate.id)
    _require_zero_target_oos(after)
    if after["global_results"] != before["global_results"]:
        raise RuntimeError("global OOS result count changed during staged recovery")
    return {
        "status": "recovered", "candidate_id": candidate.candidate_id,
        "campaign_id": campaign.campaign_id,
        "failed_job_id": job.id if job else None,
        "original_dispatch_id": original.dispatch_id,
        "original_attempt_ordinal": original.attempt_ordinal,
        "replacement_dispatch_id": replacement.dispatch_id,
        "replacement_attempt_ordinal": replacement.attempt_ordinal,
        "original_professional_attempt_id": professional[0] if professional else None,
        "replacement_professional_ordinal": json.loads(
            replacement.identity_json
        ).get("professional_ordinal"),
        "oos_before": before, "oos_after": after,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m rtb.orchestrator.staged_recovery")
    parser.add_argument("--db", required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--dispatch-id", required=True)
    parser.add_argument("--failed-job-id")
    parser.add_argument("--registry")
    parser.add_argument("--terminal-id")
    parser.add_argument("--config")
    parser.add_argument("--authorize-abandon", action="store_true", required=True)
    parser.add_argument("--json", action="store_true", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    database = Path(args.db).resolve()
    try:
        if not database.is_file() or database.is_symlink():
            raise StagedRecoveryRefusal("database must be one existing regular non-symlink file")
        terminal_dir = None
        if args.failed_job_id is None:
            if not args.registry or not args.terminal_id or not args.config:
                raise StagedRecoveryRefusal(
                    "legacy recovery requires --registry, --terminal-id, and --config"
                )
            terminal_dir = Path(
                approve(load_registry(args.registry), args.terminal_id).path
            ).resolve().parent
        with ApiDatabaseMutex(database):
            conn = sqlite3.connect(
                f"{database.as_uri()}?mode=rw", uri=True, isolation_level=None,
            )
            try:
                conn.execute("PRAGMA busy_timeout=5000")
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute("PRAGMA recursive_triggers=ON")
                result = recover_staged_dispatch(
                    conn, database=database, candidate_public_id=args.candidate_id,
                    dispatch_id=args.dispatch_id, failed_job_id=args.failed_job_id,
                    inventory=list_processes, terminal_dir=terminal_dir,
                    terminal_id=args.terminal_id,
                    config_path=Path(args.config) if args.config else None,
                    now_fn=lambda: datetime.now(UTC).isoformat().replace("+00:00", "Z"),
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
