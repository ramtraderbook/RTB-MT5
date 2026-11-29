"""Append-only authority for instrumented generation attempts."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from rtb.storage.db import transaction


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _digest(value: str, label: str) -> str:
    if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
        raise ValueError(f"{label} must be lowercase SHA-256 hex")
    return value


@dataclass(frozen=True, slots=True)
class GenerationAttempt:
    attempt_id: str
    design_id: str
    candidate_key: str
    ordinal: int
    generation_input_sha256: str
    state: str
    recorded_at_utc: str
    terminal_at_utc: str | None


@dataclass(frozen=True, slots=True)
class GenerationSeed:
    attempt_id: str
    source_text: str
    source_sha256: str
    plan_json: str
    plan_sha256: str
    seed_sha256: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class SuccessfulGeneration:
    candidate_key: str
    attempt_id: str
    recorded_at_utc: str
    attempt: GenerationAttempt | None = None
    seed: GenerationSeed | None = None


def _seed_authority_sha256(attempt: GenerationAttempt, source_sha: str, plan_sha: str) -> str:
    return _sha(json.dumps({
        "attempt_id": attempt.attempt_id,
        "generation_input_sha256": attempt.generation_input_sha256,
        "plan_sha256": plan_sha,
        "source_sha256": source_sha,
    }, sort_keys=True, separators=(",", ":")).encode())


class GenerationAttemptRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def allocate(
        self,
        *,
        design_id: str,
        candidate_key: str,
        generation_input_sha256: str,
        recorded_at_utc: str,
    ) -> GenerationAttempt:
        digest = _digest(generation_input_sha256, "generation input")
        ordinal = self._conn.execute(
            "SELECT coalesce(max(ordinal),0)+1 FROM generation_attempts WHERE design_id=?",
            (design_id,),
        ).fetchone()[0]
        attempt_id = _sha(
            json.dumps(
                {
                    "candidate_key": candidate_key,
                    "design_id": design_id,
                    "generation_input_sha256": digest,
                    "ordinal": ordinal,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        )
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO generation_attempts VALUES (?,?,?,?,?, 'ALLOCATED',?,NULL)",
                (attempt_id, design_id, candidate_key, ordinal, digest, recorded_at_utc),
            )
        return self.get(attempt_id)

    def append_seed(
        self, *, attempt_id: str, source_text: str, plan_json: str, recorded_at_utc: str
    ) -> GenerationSeed:
        attempt = self._require(attempt_id)
        canonical_plan = json.dumps(
            json.loads(plan_json), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        if canonical_plan != plan_json or not source_text:
            raise ValueError("generation seed source and canonical plan are required")
        source_sha, plan_sha = _sha(source_text.encode()), _sha(plan_json.encode())
        seed_sha = _seed_authority_sha256(attempt, source_sha, plan_sha)
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO generation_seeds VALUES (?,?,?,?,?,?,?)",
                (
                    attempt_id,
                    source_text,
                    source_sha,
                    plan_json,
                    plan_sha,
                    seed_sha,
                    recorded_at_utc,
                ),
            )
            self._conn.execute(
                "UPDATE generation_attempts SET state='SEEDED' WHERE attempt_id=?",
                (attempt_id,),
            )
        return self.seed(attempt_id)

    def append_code_authority(
        self, *, attempt_id: str, seed_sha256: str, ex5_sha256: str, recorded_at_utc: str
    ) -> None:
        seed = self.seed(attempt_id)
        if seed.seed_sha256 != _digest(seed_sha256, "seed"):
            raise ValueError("code authority references a foreign seed")
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO generation_code_authorities VALUES (?,?,?,?)",
                (attempt_id, seed_sha256, _digest(ex5_sha256, "EX5"), recorded_at_utc),
            )

    def finish_success(
        self, *, attempt_id: str, ex5_path: str | Path, recorded_at_utc: str
    ) -> GenerationAttempt:
        attempt = self._require(attempt_id)
        if attempt.state == "SUCCEEDED":
            self._require_exact_code(attempt_id, ex5_path)
            return attempt
        if attempt.state != "SEEDED":
            raise ValueError("generation attempt lacks a seed or is terminal")
        self._require_exact_code(attempt_id, ex5_path)
        with transaction(self._conn):
            self._conn.execute(
                "UPDATE generation_attempts SET state='SUCCEEDED',terminal_at_utc=? "
                "WHERE attempt_id=? AND state='SEEDED'",
                (recorded_at_utc, attempt_id),
            )
        return self._require(attempt_id)

    def finish_non_success(
        self, *, attempt_id: str, state: str, recorded_at_utc: str
    ) -> GenerationAttempt:
        if state not in {"FAILED", "ABORTED"}:
            raise ValueError("non-success state must be FAILED or ABORTED")
        with transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE generation_attempts SET state=?,terminal_at_utc=? "
                "WHERE attempt_id=? AND state IN ('ALLOCATED','SEEDED')",
                (state, recorded_at_utc, attempt_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("generation attempt is already terminal or absent")
        return self._require(attempt_id)

    def select_success(
        self, *, candidate_key: str, attempt_id: str, recorded_at_utc: str
    ) -> SuccessfulGeneration:
        attempt = self._require(attempt_id)
        if attempt.candidate_key != candidate_key or attempt.state != "SUCCEEDED":
            raise ValueError("only the candidate's SUCCEEDED attempt can be selected")
        self.seed(attempt_id)
        if (
            self._conn.execute(
                "SELECT count(*) FROM generation_code_authorities WHERE attempt_id=?",
                (attempt_id,),
            ).fetchone()[0]
            != 1
        ):
            raise ValueError("SUCCEEDED attempt requires exactly one code authority")
        existing = self._conn.execute(
            "SELECT attempt_id FROM successful_generations WHERE candidate_key=?",
            (candidate_key,),
        ).fetchone()
        if existing is not None:
            if existing[0] != attempt_id:
                raise ValueError("candidate already selected a different generation")
            return self.selected(candidate_key)
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO successful_generations VALUES (?,?,?)",
                (candidate_key, attempt_id, recorded_at_utc),
            )
        return self.selected(candidate_key)

    def selected(self, candidate_key: str) -> SuccessfulGeneration:
        row = self._conn.execute(
            "SELECT candidate_key,attempt_id,recorded_at_utc FROM successful_generations "
            "WHERE candidate_key=?",
            (candidate_key,),
        ).fetchone()
        if row is None:
            raise ValueError("candidate has no selected successful generation")
        attempt = self._require(row[1])
        if attempt.candidate_key != candidate_key or attempt.state != "SUCCEEDED":
            raise ValueError("selected generation authority is invalid")
        return SuccessfulGeneration(*row, attempt=attempt, seed=self.seed(row[1]))

    def latest(self, design_id: str) -> GenerationAttempt | None:
        row = self._conn.execute(
            "SELECT attempt_id,design_id,candidate_key,ordinal,generation_input_sha256,state,"
            "recorded_at_utc,terminal_at_utc FROM generation_attempts WHERE design_id=? "
            "ORDER BY ordinal DESC LIMIT 1",
            (design_id,),
        ).fetchone()
        return GenerationAttempt(*row) if row else None

    def code_sha256(self, attempt_id: str) -> str | None:
        row = self._conn.execute(
            "SELECT ex5_sha256 FROM generation_code_authorities WHERE attempt_id=?",
            (attempt_id,),
        ).fetchone()
        return row[0] if row else None

    def get(self, attempt_id: str) -> GenerationAttempt | None:
        row = self._conn.execute(
            "SELECT attempt_id,design_id,candidate_key,ordinal,generation_input_sha256,state,"
            "recorded_at_utc,terminal_at_utc FROM generation_attempts WHERE attempt_id=?",
            (attempt_id,),
        ).fetchone()
        return GenerationAttempt(*row) if row else None

    def seed(self, attempt_id: str) -> GenerationSeed:
        row = self._conn.execute(
            "SELECT attempt_id,source_text,source_sha256,plan_json,plan_sha256,seed_sha256,"
            "recorded_at_utc FROM generation_seeds WHERE attempt_id=?",
            (attempt_id,),
        ).fetchone()
        if row is None:
            raise ValueError("generation attempt lacks a seed")
        seed = GenerationSeed(*row)
        if _sha(seed.source_text.encode()) != seed.source_sha256 or (
            _sha(seed.plan_json.encode()) != seed.plan_sha256
        ):
            raise ValueError("generation seed bytes drifted")
        expected = _seed_authority_sha256(
            self._require(attempt_id), seed.source_sha256, seed.plan_sha256,
        )
        if seed.seed_sha256 != expected:
            raise ValueError("generation seed authority does not bind the retained plan and source")
        return seed

    def code_sha256_for_seed(self, attempt_id: str) -> str:
        """Return the code authority only when it binds the retained seed."""
        rows = self._conn.execute(
            "SELECT seed_sha256,ex5_sha256 FROM generation_code_authorities WHERE attempt_id=?",
            (attempt_id,),
        ).fetchall()
        seed = self.seed(attempt_id)
        if len(rows) != 1 or rows[0][0] != seed.seed_sha256:
            raise ValueError("generation code authority is missing or foreign")
        return rows[0][1]

    def _require_exact_code(self, attempt_id: str, ex5_path: str | Path) -> None:
        expected = self.code_sha256_for_seed(attempt_id)
        if _sha(Path(ex5_path).read_bytes()) != expected:
            raise ValueError("generation EX5 authority drifted")

    def _require(self, attempt_id: str) -> GenerationAttempt:
        value = self.get(attempt_id)
        if value is None:
            raise ValueError("generation attempt is absent")
        return value
