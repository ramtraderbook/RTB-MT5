"""Bounded, structural diagnostics for operator-job owner observations."""

from __future__ import annotations

import json
import os
import re
import tempfile
import traceback
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_VERSION = 1
MAX_EVENTS_PER_JOB = 16
MAX_FRAMES_PER_EVENT = 16
MAX_JOB_FILES = 64
_EVENT_KINDS = frozenset({"owner_exception", "owner_absent_on_reconcile"})
_JOB_ID = re.compile(r"[0-9a-f]{32}\Z")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*\Z")


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _identifier(value: object) -> str:
    text = str(value)
    return text if _IDENTIFIER.fullmatch(text) else "unknown"


def _directory(db_path: Path) -> Path:
    return Path(f"{Path(db_path)}.operator-job-diagnostics")


def _write(directory: Path, job_id: str, event: dict[str, object]) -> None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / f"{job_id}.json"
    events: list[object] = []
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(document, dict) and isinstance(document.get("events"), list):
            events = document["events"]
    except (OSError, ValueError):
        pass
    events = [item for item in events if isinstance(item, dict)][-(MAX_EVENTS_PER_JOB - 1):]
    events.append(event)
    payload = json.dumps(
        {"schema_version": SCHEMA_VERSION, "events": events},
        sort_keys=True, separators=(",", ":"),
    )
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=directory, prefix=".new-", delete=False
    ) as stream:
        stream.write(payload)
        temporary = Path(stream.name)
    try:
        os.replace(temporary, target)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    files = sorted(directory.glob("*.json"), key=lambda item: item.stat().st_mtime_ns, reverse=True)
    for stale in files[MAX_JOB_FILES:]:
        stale.unlink()


def record_event(db_path: Path, job_id: str, kind: str) -> None:
    """Best-effort event capture; diagnostics can never alter job lifecycle."""
    if not _JOB_ID.fullmatch(job_id) or kind not in _EVENT_KINDS:
        return
    try:
        _write(_directory(db_path), job_id, {"kind": kind, "timestamp_utc": _timestamp()})
    except Exception:  # noqa: BLE001 - diagnostics are strictly best effort
        return


def record_exception(db_path: Path, job_id: str, kind: str, error: BaseException) -> None:
    """Capture exception structure and traceback locations, never exception text."""
    if not _JOB_ID.fullmatch(job_id) or kind != "owner_exception":
        return
    try:
        event: dict[str, object] = {
            "kind": kind,
            "timestamp_utc": _timestamp(),
            "exception": {
                "module": _identifier(type(error).__module__),
                "type": _identifier(type(error).__qualname__),
            },
            "frames": [
                {
                    "filename": Path(frame.filename).name,
                    "function": _identifier(frame.name),
                    "line": frame.lineno,
                }
                for frame in traceback.extract_tb(error.__traceback__)[-MAX_FRAMES_PER_EVENT:]
            ],
        }
        _write(_directory(db_path), job_id, event)
    except Exception:  # noqa: BLE001 - diagnostics are strictly best effort
        return
