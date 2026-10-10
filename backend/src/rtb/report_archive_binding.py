"""Local byte/identity binding for newly published backtest HTML, not a receipt."""

from __future__ import annotations

import hashlib
import json
import re
import stat
from pathlib import Path
from typing import Any

MAX_REPORT_BYTES = 32 * 1024 * 1024
MAX_BINDING_BYTES = 8 * 1024
_IDENTITY_KEYS = (
    "candidate_id", "campaign_id", "design_id", "code_sha256", "symbol",
    "period", "stage", "window_from", "window_to", "in_sample_from",
    "in_sample_to", "out_of_sample_from", "out_of_sample_to",
)
_FIELDS = {
    "version", "path", "size", "sha256", "identity", "role", "run_identity",
    "attempt_identity",
}
_SEGMENT = re.compile(r"[A-Za-z0-9._-]+\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")


class InvalidArchiveBinding(ValueError):
    """A present binding cannot safely classify this archive."""


def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise InvalidArchiveBinding("duplicate binding key")
        result[key] = value
    return result


def safe_archive_path(root: Path, path: Path) -> Path:
    """Inspect lexical path components before resolving them for confinement."""
    original = path.absolute()
    boundary = root.absolute()
    original.relative_to(boundary)
    current = original
    while current != boundary:
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        ):
            raise InvalidArchiveBinding("linked archive path")
        current = current.parent
    target = original.resolve()
    target.relative_to(root.resolve())
    return target


def _validate(binding: Any, report: Path, root: Path, raw: bytes) -> dict[str, Any]:
    if (not isinstance(binding, dict) or set(binding) != _FIELDS
        or type(binding["version"]) is not int or binding["version"] != 1):
        raise InvalidArchiveBinding("unsupported binding shape or version")
    rel = binding["path"]
    if not isinstance(rel, str) or len(rel) > 250 or len(rel.split("/")) != 2:
        raise InvalidArchiveBinding("invalid report path")
    if any(not _SEGMENT.fullmatch(part) or part in {".", ".."} for part in rel.split("/")):
        raise InvalidArchiveBinding("unsafe report path")
    if report.resolve() != (root.resolve() / Path(*rel.split("/"))).resolve():
        raise InvalidArchiveBinding("report path disagreement")
    if (type(binding["size"]) is not int or binding["size"] != len(raw)
        or not 0 < binding["size"] <= MAX_REPORT_BYTES):
        raise InvalidArchiveBinding("report size mismatch")
    if not isinstance(binding["sha256"], str) or not _DIGEST.fullmatch(binding["sha256"]):
        raise InvalidArchiveBinding("invalid report digest")
    if hashlib.sha256(raw).hexdigest() != binding["sha256"]:
        raise InvalidArchiveBinding("report digest mismatch")
    identity = binding["identity"]
    if not isinstance(identity, dict) or set(identity) != set(_IDENTITY_KEYS):
        raise InvalidArchiveBinding("invalid identity keys")
    for value in (
        *identity.values(), binding["role"], binding["run_identity"],
        binding["attempt_identity"],
    ):
        if value is not None and (not isinstance(value, str) or not value or len(value) > 256):
            raise InvalidArchiveBinding("invalid identity value")
    if identity["candidate_id"] is not None and rel.split("/", 1)[0] != identity["candidate_id"]:
        raise InvalidArchiveBinding("candidate directory disagrees with identity")
    return binding


def make_binding(
    root: Path, report: Path, raw: bytes, identity: dict[str, Any],
    entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bind actual bytes to producer declarations; optional entry is not authentication."""
    relative = report.relative_to(root).as_posix()
    binding = {
        "version": 1, "path": relative, "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "identity": {key: identity.get(key) for key in _IDENTITY_KEYS},
        "role": entry.get("role") if entry else None,
        "run_identity": entry.get("run_identity") if entry else None,
        "attempt_identity": entry.get("attempt_identity") if entry else None,
    }
    return _validate(binding, report, root, raw)


def encode_binding(binding: dict[str, Any]) -> str:
    text = json.dumps(
        binding, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    if len(text.encode("utf-8")) > MAX_BINDING_BYTES:
        raise InvalidArchiveBinding("binding exceeds size limit")
    return text


def read_binding(root: Path, report: Path, raw: bytes) -> dict[str, Any] | None:
    """Return absent only for a genuinely missing sidecar; invalid presence refuses."""
    safe_archive_path(root, report)
    sidecar = report.with_suffix(".identity.json")
    try:
        safe_archive_path(root, sidecar)
        with sidecar.open("rb") as handle:
            data = handle.read(MAX_BINDING_BYTES + 1)
    except FileNotFoundError:
        return None
    if len(data) > MAX_BINDING_BYTES:
        raise InvalidArchiveBinding("binding exceeds size limit")
    def reject_constant(_: str) -> None:
        raise InvalidArchiveBinding("nonfinite binding")

    try:
        value = json.loads(
            data.decode("utf-8"), object_pairs_hook=_pairs,
            parse_constant=reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidArchiveBinding("malformed binding") from exc
    return _validate(value, report, root, raw)
