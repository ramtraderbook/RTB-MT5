"""Maintainer-only offline recovery for one claimed staged dispatch.

Each recovery is an explicit audited action. A persistent pre-boundary failure
is a genuine failure; recovery does not impose a durable replacement-chain bound.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from rtb.operator_jobs.mutex import ApiDatabaseMutex, database_identity
from rtb.operator_jobs.recovery import reboot_proves_tree_dead, system_boot_time_utc
from rtb.operator_jobs.staged import _intent as staged_execution_intent
from rtb.operator_jobs.staged import require_campaign_execution_fidelity, require_profile_sha256
from rtb.orchestrator.bootstrap import resolve_pipeline_jobs_root
from rtb.pipeline_config import LoadedPipelineProfile, load_profile_document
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
from rtb.storage.evidence import (
    StagedOptimizationRepository,
    has_oos_overlapping_professional_attempt,
    is_recoverable_attestation_failure,
)
from rtb.storage.operator_jobs import (
    OperatorJob,
    OperatorJobRepository,
    is_canonical_drive_recovery_lineage_member,
)
from rtb.storage.schema import current_version, latest_version
from rtb.tester.guard import approve


class StagedRecoveryRefusal(RuntimeError):
    """The exact offline recovery proof was not established."""


def _argument(arguments: tuple[str, ...], flag: str) -> str:
    positions = [index for index, value in enumerate(arguments) if value == flag]
    if len(positions) != 1 or positions[0] + 1 >= len(arguments):
        raise StagedRecoveryRefusal(f"failed job does not bind exactly one {flag}")
    return arguments[positions[0] + 1]


def _bound_profile_document(job: OperatorJob, config_path: Path) -> LoadedPipelineProfile:
    """Load profile bytes once, then bind both SHA and recovery composition to them."""
    try:
        admitted = require_profile_sha256(_argument(job.arguments, "--profile-sha256"))
    except Exception as error:
        raise StagedRecoveryRefusal(
            "historical pre-SHA jobs are evidence only and cannot be recovered"
        ) from error
    try:
        loaded = load_profile_document(config_path)
    except Exception as error:
        raise StagedRecoveryRefusal(
            "pipeline profile changed after failed job admission"
        ) from error
    if loaded.sha256 != admitted:
        raise StagedRecoveryRefusal("pipeline profile changed after failed job admission")
    return loaded


def _utc_timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("timestamp is not UTC")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    if parsed.tzinfo != UTC:
        raise ValueError("timestamp is not UTC")
    return parsed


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
    database: Path, staged_claimed_at: str,
    professional_claimed_at: str | None, conn: sqlite3.Connection,
) -> tuple[str, str | None]:
    staged_job = (
        job.kind == "staged_execution" and job.action == "staged_execution"
        and job.request_public_id == dispatch_id
    )
    drive_job = (
        job.kind == "drive" and job.action == "drive" and job.request_public_id is None
    ) or (
        job.kind == "drive" and job.action == "drive_recovery"
        and job.request_public_id is None
        and is_canonical_drive_recovery_lineage_member(conn, job.id)
    )
    lost_drive = job.state == "lost" and drive_job
    if (job.state != "failed" and not lost_drive) or not (staged_job or drive_job):
        raise StagedRecoveryRefusal("recovery requires the exact failed execution job")
    if (
        job.candidate_public_id != candidate_id
        or job.campaign_public_id != campaign_id
        or _argument(job.arguments, "--candidate-id") != candidate_id
        or (staged_job and _argument(job.arguments, "--dispatch-id") != dispatch_id)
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
        or job.intent_sha256 != (
            staged_execution_intent(job.arguments)
            if staged_job else hashlib.sha256(json.dumps(
                {"action": "drive", "arguments": job.arguments},
                sort_keys=True, separators=(",", ":"),
            ).encode("utf-8")).hexdigest()
        )
    ):
        raise StagedRecoveryRefusal("failed execution identity is inconsistent")
    if drive_job:
        if (
            job.process_started_at_utc is None or job.finished_at_utc is None
            or (not lost_drive and job.exit_code in (None, 0))
        ):
            raise StagedRecoveryRefusal("failed drive has incomplete terminal authority")
        try:
            started = _utc_timestamp(job.process_started_at_utc)
            finished = _utc_timestamp(job.finished_at_utc)
            claims = [
                _utc_timestamp(value)
                for value in (staged_claimed_at, professional_claimed_at)
                if value is not None
            ]
        except ValueError as error:
            raise StagedRecoveryRefusal("failed drive timestamps are not canonical") from error
        if not claims or not all(started <= claim <= finished for claim in claims):
            raise StagedRecoveryRefusal("failed drive does not contain the staged claims")
        if lost_drive:
            return "owner_lost_untrusted_report", None
        failure_payload: object = None
        try:
            failure_payload = json.loads(job.stdout.strip())
            failure = failure_payload.get("failure") if isinstance(failure_payload, dict) else None
        except (AttributeError, json.JSONDecodeError):
            failure = None
        failure_sha256 = None
        if (
            isinstance(failure_payload, dict)
            and failure_payload.get("kind") == "FAILED"
            and failure_payload.get("candidate_id") == candidate_id
            and failure_payload.get("campaign_id") == campaign_id
            and isinstance(failure, str)
            and is_recoverable_attestation_failure(failure)
        ):
            failure_sha256 = hashlib.sha256(failure.encode("utf-8")).hexdigest()
        return (
            "failed_drive_attestation_job" if failure_sha256 else "failed_drive_job",
            failure_sha256,
        )
    return "staged_execution_job", None


def _jobs_root(config_path: Path) -> Path:
    try:
        return resolve_pipeline_jobs_root(config_path)
    except Exception as error:
        raise StagedRecoveryRefusal("execution pipeline config is missing or malformed") from error


def _report_evidence(
    attempt_id: str | None, terminal_dir: Path, jobs_root: Path, *,
    allow_untrusted_report: bool,
) -> tuple[str | None, str | None]:
    if attempt_id is None:
        return None, None
    work_dir = jobs_root / "professional" / attempt_id
    if not work_dir.exists():
        return None, None
    tester_config = work_dir / "tester.ini"
    if not tester_config.is_file():
        return "professional tester config is absent or ambiguous", None
    try:
        report_names = [
            line.split("=", 1)[1]
            for line in tester_config.read_text(encoding="utf-16-le").splitlines()
            if line.startswith("Report=")
        ]
    except (OSError, UnicodeError):
        return "professional tester config is unreadable", None
    if (
        len(report_names) != 1
        or not report_names[0]
        or Path(report_names[0]).name != report_names[0]
    ):
        return "professional tester report identity is ambiguous", None
    terminal_report = terminal_dir / f"{report_names[0]}.htm"
    report_files = tuple(
        path for path in work_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in {".htm", ".html", ".xml", ".png"}
    )
    if terminal_report.is_file():
        report_files += (terminal_report,)
    if not report_files:
        return None, None
    if not allow_untrusted_report:
        if terminal_report.is_file() and len(report_files) == 1:
            return "linked professional attempt has a terminal report", None
        return "linked professional attempt has a report", None
    if any(path.is_symlink() for path in report_files):
        return "linked professional attempt has a symlinked report", None
    manifest = _report_manifest(report_files, work_dir)
    digest = hashlib.sha256(json.dumps(
        manifest, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    return None, digest


def _report_manifest(report_files: tuple[Path, ...], work_dir: Path) -> list[dict[str, str]]:
    return [
        {
            "name": (
                f"work/{path.relative_to(work_dir).as_posix()}"
                if path.is_relative_to(work_dir) else f"terminal/{path.name}"
            ),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for path in sorted(report_files, key=lambda item: str(item).casefold())
    ]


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
    """Recover only when no retained professional reservation can touch OOS.

    Causality and winner-revalidation may reserve an inclusive window ending on
    OOS start without creating an OOS owner; see
    ``test_causality_dispatch_can_reach_oos_without_an_oos_owner``.  A retained
    overlapping or unreadable reservation therefore refuses recovery even when
    all OOS-owner tables are empty.
    """
    if current_version(conn) != latest_version():
        raise StagedRecoveryRefusal(
            f"database schema is {current_version(conn)}, expected {latest_version()}"
        )
    verify_migration_attestation(conn)
    candidate = CandidateRepository(conn).get(candidate_public_id)
    campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    if has_oos_overlapping_professional_attempt(conn, campaign.id):
        raise StagedRecoveryRefusal("campaign has an OOS-overlapping professional attempt")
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
        if failure_authority and failure_authority.get("kind") == "owner_lost_untrusted_report":
            try:
                repository._require_lost_untrusted_report(dispatch_id, proof)
            except ValueError as error:
                raise StagedRecoveryRefusal("untrusted report or owner evidence changed") from error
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
    loaded_profile: LoadedPipelineProfile | None = None
    if failed_job_id is not None:
        try:
            job = OperatorJobRepository(conn).get(failed_job_id)
        except KeyError as error:
            raise StagedRecoveryRefusal("failed durable job is absent") from error
        authority_kind, failure_sha256 = _validate_failed_job(
            job, candidate_id=candidate.candidate_id, campaign_id=campaign.campaign_id,
            dispatch_id=dispatch_id, database=database,
            staged_claimed_at=staged_claim[0],
            professional_claimed_at=professional[7] if professional else None, conn=conn,
        )
        terminal_dir = _job_terminal_dir(job)
        terminal_id = job.terminal_id
        config_path = Path(_argument(job.arguments, "--config"))
        loaded_profile = _bound_profile_document(job, config_path)
        require_campaign_execution_fidelity(
            conn, campaign_id=campaign.id, effective=loaded_profile.profile.execution_fidelity,
        )
        failure_authority: dict[str, str] = {
            "kind": authority_kind, "job_id": job.id,
            "intent_sha256": job.intent_sha256 or "", "request_public_id": dispatch_id,
        }
        if failure_sha256 is not None:
            failure_authority["failure_sha256"] = failure_sha256
        if authority_kind == "owner_lost_untrusted_report":
            tree = conn.execute(
                "SELECT authority_id FROM operator_job_tree_end_authorities "
                "WHERE operator_job_id=?", (job.id,),
            ).fetchone()
            if tree is None:
                raise StagedRecoveryRefusal("lost job lacks durable tree-end authority")
            failure_authority["tree_authority_id"] = tree[0]
        root_pid = job.pid
    else:
        if (
            terminal_dir is None or terminal_id is None or not terminal_dir.is_dir()
            or config_path is None
        ):
            raise StagedRecoveryRefusal("legacy recovery requires one approved terminal")
        raise StagedRecoveryRefusal(
            "historical pre-SHA jobs are evidence only and cannot be recovered"
        )
        failure_authority = _legacy_failure_authority(
            conn, dispatch_id=dispatch_id, staged_claimed_at=staged_claim[0],
            professional_claimed_at=professional[7] if professional else None,
            booted_at_utc=boot_time_fn(),
        )
        root_pid = None
    jobs_root = _jobs_root(config_path)
    assert loaded_profile is not None
    from rtb.orchestrator.__main__ import _verify_campaign_config
    _verify_campaign_config(conn, campaign, loaded_profile.profile.to_pipeline_configs())
    binding = None
    if job is not None and failure_authority["kind"] == "failed_drive_attestation_job":
        try:
            binding = json.loads(job.stdout)["report_binding"]
        except (KeyError, TypeError, json.JSONDecodeError):
            pass
    blocker, untrusted_report_sha256 = _report_evidence(
        professional[0] if professional else None, terminal_dir, jobs_root,
        allow_untrusted_report=(
            isinstance(binding, dict) or failure_authority["kind"] == "owner_lost_untrusted_report"
        ),
    )
    if blocker:
        raise StagedRecoveryRefusal(blocker)
    if failure_authority["kind"] == "owner_lost_untrusted_report":
        if professional is None or untrusted_report_sha256 is None:
            raise StagedRecoveryRefusal("lost job requires an observed untrusted report")
    elif untrusted_report_sha256 is not None:
        try:
            from rtb.owned_process import OwnedProcessLauncher, SpawnOriginIdentity

            if professional is None or job is None or not isinstance(binding, dict):
                raise ValueError("missing bound attempt")
            report = jobs_root / "professional" / professional[0] / "report.htm"
            if (
                report.is_symlink() or not report.is_file()
                or Path(binding["report_path"]).resolve() != report.resolve()
                or hashlib.sha256(report.read_bytes()).hexdigest() != binding["report_sha256"]
            ):
                raise ValueError("report identity or hash differs")
            origin = SpawnOriginIdentity(**json.loads(binding["spawn_origin_json"]))
            ini = (report.parent / "tester.ini").read_text(encoding="utf-16-le")
            names = [line.split("=", 1)[1] for line in ini.splitlines()
                     if line.startswith("Report=")]
            if (
                Path(origin.terminal_data_dir).resolve() != terminal_dir.resolve()
                or not same_executable(origin.executable_path, terminal_dir / "terminal64.exe")
                or len(names) != 1
                or Path(origin.report_path).resolve()
                != (terminal_dir / f"{names[0]}.htm").resolve()
            ):
                raise ValueError("report origin is foreign")
            proof = {"failure_authority": failure_authority,
                     "untrusted_report_sha256": binding["report_sha256"]}
            repository._require_bound_attestation_report(dispatch_id, proof)
            if conn.execute(
                "SELECT 1 FROM operator_job_oos_bindings WHERE operator_job_id=?", (job.id,),
            ).fetchone():
                raise ValueError("job owns OOS")
            launcher = OwnedProcessLauncher()
            if launcher.owner_exists(job.owner_name) or launcher.owner_exists(origin.owner_name):
                raise ValueError("owned process tree remains active")
            untrusted_report_sha256 = binding["report_sha256"]
        except Exception as error:
            raise StagedRecoveryRefusal(
                "authenticated report or owner proof unavailable"
            ) from error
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
    proof_payload: dict[str, object] = {
        "dispatch_id": dispatch_id, "failure_authority": failure_authority,
        "process_tree_dead": True,
    }
    if untrusted_report_sha256 is None:
        proof_payload["no_report"] = True
    else:
        proof_payload["untrusted_report_sha256"] = untrusted_report_sha256
        if failure_authority["kind"] == "owner_lost_untrusted_report":
            work = jobs_root / "professional" / professional[0]
            names = [line.split("=", 1)[1] for line in
                     (work / "tester.ini").read_text(encoding="utf-16-le").splitlines()
                     if line.startswith("Report=")]
            report_paths = []
            if (work / "report.htm").is_file():
                report_paths.append("work/report.htm")
            if len(names) == 1 and (terminal_dir / f"{names[0]}.htm").is_file():
                report_paths.append(f"terminal/{names[0]}.htm")
            if not report_paths:
                raise StagedRecoveryRefusal("lost job has no identifiable tester report")
            proof_payload["report_identity"] = report_paths
            report_files = tuple(
                path for path in work.rglob("*")
                if path.is_file() and path.suffix.lower() in {".htm", ".html", ".xml", ".png"}
            )
            terminal_report = terminal_dir / f"{names[0]}.htm"
            if terminal_report.is_file():
                report_files += (terminal_report,)
            if any(path.is_symlink() for path in report_files):
                raise StagedRecoveryRefusal("untrusted report contains a symlink")
            proof_payload["untrusted_report_manifest"] = _report_manifest(report_files, work)
    if professional is not None and proof_payload.get("no_report") is True:
        try:
            if repository._linked_claim_has_owner(dispatch_id):
                repository._require_linked_no_report_tree(dispatch_id, proof_payload)
        except ValueError as error:
            raise StagedRecoveryRefusal(
                "linked recovery requires an owned claim and dead tree"
            ) from error
    proof = json.dumps(proof_payload, sort_keys=True, separators=(",", ":"))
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
