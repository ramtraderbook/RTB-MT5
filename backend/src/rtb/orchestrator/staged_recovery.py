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
from rtb.process_inventory import ProcessInfo, list_processes, same_executable
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.evidence import StagedOptimizationRepository
from rtb.storage.operator_jobs import OperatorJob, OperatorJobRepository
from rtb.storage.schema import current_version, latest_version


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
    processes: tuple[ProcessInfo, ...], job: OperatorJob, database: Path
) -> str | None:
    if job.pid is None:
        return "failed job has no owned root PID evidence"
    if any(process.pid == job.pid for process in processes):
        return "the failed job root PID is still live or has been reused"
    terminal = _job_terminal_dir(job) / "terminal64.exe"
    for process in processes:
        if same_executable(process.executable_path, terminal):
            return "the failed job's owned terminal remains live"
        command = process.command_line.replace('"', "")
        if (
            "-m rtb.orchestrator " in command
            and (
                job.candidate_public_id in command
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
    job: OperatorJob, *, candidate_id: str, campaign_id: str, database: Path
) -> None:
    if job.kind != "drive" or job.action not in {None, "drive"} or job.state != "failed":
        raise StagedRecoveryRefusal("durable job must be one terminal failed drive")
    if (
        job.candidate_public_id != candidate_id
        or job.campaign_public_id != campaign_id
        or job.terminal_id != "research_01"
        or _argument(job.arguments, "--candidate-id") != candidate_id
        or _argument(job.arguments, "--terminal-id") != job.terminal_id
        or database_identity(Path(_argument(job.arguments, "--db")))
        != database_identity(database)
    ):
        raise StagedRecoveryRefusal(
            "failed job does not match candidate/campaign/terminal/database"
        )
    if job.result_path:
        raise StagedRecoveryRefusal("failed job declares a report or result path")


def recover_staged_dispatch(
    conn: sqlite3.Connection,
    *,
    database: Path,
    candidate_public_id: str,
    dispatch_id: str,
    failed_job_id: str,
    inventory: Callable[[], tuple[ProcessInfo, ...]],
    now_fn: Callable[[], str],
) -> dict[str, object]:
    if current_version(conn) != latest_version():
        raise StagedRecoveryRefusal(
            f"database schema is {current_version(conn)}, expected {latest_version()}"
        )
    verify_migration_attestation(conn)
    candidate = CandidateRepository(conn).get(candidate_public_id)
    campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    try:
        job = OperatorJobRepository(conn).get(failed_job_id)
    except KeyError as error:
        raise StagedRecoveryRefusal("failed durable job is absent") from error
    _validate_failed_job(
        job, candidate_id=candidate.candidate_id, campaign_id=campaign.campaign_id,
        database=database,
    )
    blocker = _process_blocker(inventory(), job, database)
    if blocker:
        raise StagedRecoveryRefusal(blocker)
    active = OperatorJobRepository(conn).active_drive(
        terminal_id=job.terminal_id or "", campaign_public_id=campaign.campaign_id,
        candidate_public_id=candidate.candidate_id,
    )
    if active is not None:
        raise StagedRecoveryRefusal("an active drive owns the candidate, campaign, or terminal")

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
            "execution_claim_token FROM professional_stage_attempts "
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
        work_dir = Path("backend/var/tester_jobs/professional") / professional[0]
        if work_dir.exists() and any(
            path.is_file() and path.suffix.lower() in {".htm", ".html", ".xml"}
            for path in work_dir.rglob("*")
        ):
            raise StagedRecoveryRefusal("linked professional attempt has a report")
    existing = repository.replacement_for(dispatch_id)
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

    before = _oos_counts(conn, campaign.id, candidate.id)
    _require_zero_target_oos(before)
    blocker = _process_blocker(inventory(), job, database)
    if blocker:
        raise StagedRecoveryRefusal(blocker)
    proof = json.dumps(
        {"dispatch_id": dispatch_id, "no_report": True, "process_tree_dead": True},
        sort_keys=True, separators=(",", ":"),
    )
    replacement = repository.abandon_and_replace(dispatch_id, proof, now_fn())
    after = _oos_counts(conn, campaign.id, candidate.id)
    _require_zero_target_oos(after)
    if after["global_results"] != before["global_results"]:
        raise RuntimeError("global OOS result count changed during staged recovery")
    return {
        "status": "recovered", "candidate_id": candidate.candidate_id,
        "campaign_id": campaign.campaign_id, "failed_job_id": job.id,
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
    parser.add_argument("--failed-job-id", required=True)
    parser.add_argument("--authorize-abandon", action="store_true", required=True)
    parser.add_argument("--json", action="store_true", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    database = Path(args.db).resolve()
    try:
        if not database.is_file() or database.is_symlink():
            raise StagedRecoveryRefusal("database must be one existing regular non-symlink file")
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
                    inventory=list_processes,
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
