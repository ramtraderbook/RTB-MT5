"""Immutable, pre-source authored-revision group bindings.

This is storage only: a caller must resolve and verify the parent before binding it.
No version, source, evidence, or qualification is transferred by this record.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import asdict, dataclass, fields
from datetime import datetime


class AuthoredRevisionError(ValueError):
    """Invalid, conflicting, or corrupt authored-revision binding."""


@dataclass(frozen=True, slots=True)
class AuthoredRevisionBinding:
    design_id: str
    campaign_id: int
    parent_version_id: str
    expected_manifest_sha256: str
    parent_provenance_sha256: str
    library_strategy_id: str
    group_name: str
    group_description: str
    group_created_at_utc: str


def _validate(binding: AuthoredRevisionBinding) -> None:
    if not isinstance(binding, AuthoredRevisionBinding):
        raise AuthoredRevisionError("expected an authored revision binding")
    for name in ("design_id", "parent_version_id", "library_strategy_id", "group_name",
                 "group_description"):
        value = getattr(binding, name)
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise AuthoredRevisionError(f"invalid {name}")
    if type(binding.campaign_id) is not int or binding.campaign_id <= 0:
        raise AuthoredRevisionError("invalid campaign_id")
    for name in ("expected_manifest_sha256", "parent_provenance_sha256"):
        value = getattr(binding, name)
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise AuthoredRevisionError(f"invalid {name}")
    stamp = binding.group_created_at_utc
    try:
        if not isinstance(stamp, str) or not stamp.endswith("Z") or "T" not in stamp:
            raise ValueError
        datetime.fromisoformat(stamp[:-1] + "+00:00")
    except ValueError as exc:
        raise AuthoredRevisionError("invalid group_created_at_utc") from exc


def authored_revision_sha256(binding: AuthoredRevisionBinding) -> str:
    """Digest the validated complete immutable binding as canonical UTF-8 JSON."""
    _validate(binding)
    encoded = json.dumps(
        asdict(binding), sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


_COLUMNS = tuple(field.name for field in fields(AuthoredRevisionBinding))


class AuthoredRevisionRepository:
    """Read and insert bindings without committing a caller-owned transaction."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, design_id: str) -> AuthoredRevisionBinding | None:
        present = self._conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='authored_revision_bindings'"
        ).fetchone()
        if present is None:
            return None
        try:
            row = self._conn.execute(
                f"SELECT {', '.join(_COLUMNS)} FROM authored_revision_bindings WHERE design_id=?",
                (design_id,),
            ).fetchone()
            if row is None:
                return None
            binding = AuthoredRevisionBinding(*row)
            _validate(binding)
            subject = self._conn.execute(
                "SELECT 1 FROM strategy_designs WHERE design_id=? AND campaign_id=?",
                (binding.design_id, binding.campaign_id),
            ).fetchone()
            if subject is None:
                raise AuthoredRevisionError("authored revision design/campaign mismatch")
            return binding
        except sqlite3.DatabaseError as exc:
            raise AuthoredRevisionError("unreadable authored revision binding") from exc

    def bind(self, binding: AuthoredRevisionBinding) -> AuthoredRevisionBinding:
        _validate(binding)
        current = self.get(binding.design_id)
        if current is not None:
            if current != binding:
                raise AuthoredRevisionError(
                    "authored revision binding conflicts with existing binding"
                )
            return current
        try:
            self._conn.execute(
                f"INSERT INTO authored_revision_bindings ({', '.join(_COLUMNS)}) "
                f"VALUES ({', '.join('?' for _ in _COLUMNS)})",
                tuple(getattr(binding, name) for name in _COLUMNS),
            )
        except sqlite3.IntegrityError as exc:
            # A concurrent identical insert may have committed after our read.
            current = self.get(binding.design_id)
            if current == binding:
                return current
            raise AuthoredRevisionError("cannot bind authored revision") from exc
        except sqlite3.DatabaseError as exc:
            raise AuthoredRevisionError("cannot bind authored revision") from exc
        return binding
