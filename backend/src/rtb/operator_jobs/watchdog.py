"""Phase-aware persisted progress decisions; MT5 has no trustworthy intermediate source."""

from __future__ import annotations

import dataclasses
import json
import math
import os
from datetime import UTC, datetime
from pathlib import Path

from rtb.process_inventory import process_tree_info
from rtb.storage.operator_jobs import (
    OperatorJob,
    OperatorJobProgress,
    OperatorJobProgressRepository,
)
from rtb.storage.operator_watchdog import OperatorWatchdogPolicy, OperatorWatchdogRepository

MT5_STALL_ENV = "RTB_OPERATOR_MT5_STALL_SECONDS"
TICK_STALL_ENV = "RTB_OPERATOR_TICK_STALL_SECONDS"
SAMPLE_ENV = "RTB_OPERATOR_WATCHDOG_SAMPLE_SECONDS"


def ensure_environment_policy(
    repository: OperatorWatchdogRepository, job_id: str,
) -> OperatorWatchdogPolicy | None:
    """Compatibility fallback for old direct paths which lack admission policy."""
    persisted = repository.policy(job_id)
    if persisted is not None:
        return persisted
    raw = tuple(os.environ.get(name) for name in (MT5_STALL_ENV, TICK_STALL_ENV, SAMPLE_ENV))
    if raw == (None, None, None):
        return None
    if any(value is None for value in raw):
        raise RuntimeError("operator watchdog environment policy is incomplete")
    try:
        values = tuple(float(value) for value in raw)  # type: ignore[arg-type]
    except ValueError as error:
        raise RuntimeError("operator watchdog environment policy is invalid") from error
    if any(not math.isfinite(value) or value <= 0 for value in values):
        raise RuntimeError("operator watchdog environment policy is invalid")
    return repository.ensure_policy(
        job_id, mt5_stall_seconds=values[0], tick_stall_seconds=values[1],
        sample_seconds=values[2], source="legacy_environment",
    )


def is_stalled(
    progress: OperatorJobProgress | None, policy: OperatorWatchdogPolicy | None, *, now: datetime,
) -> bool:
    if progress is None or policy is None:
        return False
    if progress.total_units is not None and progress.completed_units == progress.total_units:
        return False
    timeout = {"MT5_EXECUTION": policy.mt5_stall_seconds,
               "INDEPENDENT_TICK_EVIDENCE": policy.tick_stall_seconds}.get(progress.phase)
    if timeout is None:
        return False
    try:
        recorded = datetime.fromisoformat(progress.recorded_at_utc.replace("Z", "+00:00"))
    except ValueError:
        return False
    return recorded.tzinfo == UTC and (now - recorded).total_seconds() >= timeout


def _terminal_root(job: OperatorJob) -> Path | None:
    try:
        index = job.arguments.index("--tick-pin-terminal-dir")
        return Path(job.arguments[index + 1])
    except (ValueError, IndexError):
        return None


def _log_tails(job: OperatorJob, *, limit: int = 32_768) -> tuple[dict[str, str], ...]:
    root = _terminal_root(job)
    if root is None:
        return ()
    tails: list[dict[str, str]] = []
    for index, directory in enumerate((root / "logs", root / "Tester" / "logs", root / "Tester")):
        pattern = "Agent-*/logs/*.log" if index == 2 else "*.log"
        matches = tuple(directory.glob(pattern))
        if matches:
            path = max(matches, key=lambda item: item.stat().st_mtime_ns)
            raw = path.read_bytes()[-limit:]
            encoding = "utf-16-le" if b"\x00" in raw[:256] else "utf-8"
            tails.append({
                "path": path.relative_to(root).as_posix(),
                "tail": raw.decode(encoding, errors="replace"),
            })
    return tuple(tails)


def _progress_advanced(before: OperatorJobProgress, latest: OperatorJobProgress | None) -> bool:
    if latest is None:
        return False
    if latest.activity_id != before.activity_id or latest.phase != before.phase:
        return True
    return latest.completed_units > before.completed_units


def capture_stall_decision(
    *, job: OperatorJob, owned, progress: OperatorJobProgress, policy: OperatorWatchdogPolicy,
    progress_repository: OperatorJobProgressRepository,
    watchdog_repository: OperatorWatchdogRepository, wait,
) -> bool:
    """Persist a decision based only on authenticated, advancing segmented progress."""
    first = owned.accounting()
    if wait(policy.sample_seconds):
        return False
    second = owned.accounting()
    latest = progress_repository.latest(job.id)
    tree = process_tree_info(job.pid) if job.pid is not None else ()
    resumed = _progress_advanced(progress, latest)
    evidence = {
        "phase": progress.phase,
        "activity_id": progress.activity_id,
        "completed_units": progress.completed_units,
        "total_units": progress.total_units,
        "progress_sequence": progress.sequence,
        "policy_source": policy.source,
        "capability": policy.capability,
        "applicable_deadline_at_utc": policy.deadline_at_utc,
        "cpu_samples": [dataclasses.asdict(first), dataclasses.asdict(second)],
        "process_tree": [
            {"pid": item.pid, "parent_pid": item.parent_pid,
             "executable": Path(item.executable_path).name, "started_at_utc": item.started_at_utc}
            for item in tree
        ],
        "log_tails": _log_tails(job),
    }
    decision = "DISARMED_PROGRESS_RESUMED" if resumed else "TERMINATE_REQUESTED"
    event = watchdog_repository.append_event(
        job.id, decision=decision, progress_sequence=progress.sequence, evidence=evidence,
    )
    decoded = json.loads(event.evidence_json)
    if decoded != json.loads(json.dumps(evidence, sort_keys=True, allow_nan=False)):
        raise RuntimeError("watchdog evidence readback differs before termination")
    return not resumed


__all__ = [
    "MT5_STALL_ENV", "SAMPLE_ENV", "TICK_STALL_ENV", "capture_stall_decision",
    "ensure_environment_policy", "is_stalled",
]
