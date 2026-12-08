"""Durable storage for admission-only unattended missions."""
# ruff: noqa: E501
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from rtb.storage.db import transaction
from rtb.storage.schema import mission_write_authority


def _oat_envelope_sha256(envelope_json: str) -> str:
    """Content-address seam; readback independently verifies the actual bytes."""
    return hashlib.sha256(envelope_json.encode("utf-8")).hexdigest()


def _oat_canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False)


def _oat_subject_parts(subject: str) -> tuple[str, str, str, str] | None:
    """Recognize only native sensitivity subjects; never regenerate a plan.

    The inner digest starts at config=, excluding candidate/stage and the
    optional attempt suffix. JSON decoding locates the envelope end without
    splitting on marker-like strings inside JSON or the configuration repr.
    """
    header = re.match(r"candidate=[^;]+;stage=sensitivity;config=", subject)
    if header is None or ";oat_plan=" not in subject:
        return None
    inner_start = header.end() - len("config=")
    decoder = json.JSONDecoder()
    for marker in re.finditer(";oat_plan=", subject):
        envelope_start = marker.end()
        if not re.search(r";point=[0-9]+;params=", subject[inner_start:marker.start()]):
            continue
        try:
            document, consumed = decoder.raw_decode(subject[envelope_start:])
        except ValueError:
            continue
        envelope_end = envelope_start + consumed
        suffix = subject[envelope_end:]
        tail = re.fullmatch(r";sha256=([0-9a-f]{64})(?:;driver-attempt=[1-9][0-9]*)?", suffix)
        if tail is None:
            continue
        envelope = subject[envelope_start:envelope_end]
        try:
            if (not isinstance(document, dict)
                    or type(document.get("schema_version")) is not int
                    or document["schema_version"] != 1
                    or document.get("mode") != "percentage-oat-v1"
                    or document.get("status") != "planned"
                    or not isinstance(document.get("points"), list)
                    or not isinstance(document.get("declared_config"), dict)
                    or _oat_canonical(document) != envelope):
                raise ValueError("mission OAT envelope contract is invalid")
            material = dict(document)
            plan_digest = material.pop("plan_digest", None)
            expected = hashlib.sha256(_oat_canonical(material).encode("utf-8")).hexdigest()
            config_digest = hashlib.sha256(
                _oat_canonical(document["declared_config"]).encode("utf-8")
            ).hexdigest()
            if plan_digest != expected or document.get("config_digest") != config_digest:
                raise ValueError("mission OAT plan digest is invalid")
            inner_digest = hashlib.sha256(subject[inner_start:envelope_end].encode("utf-8")).hexdigest()
            if tail[1] != inner_digest:
                raise ValueError("mission OAT inner subject digest is invalid")
        except (TypeError, OverflowError) as error:
            raise ValueError("mission OAT envelope is not canonical finite JSON") from error
        return (subject[:envelope_start], envelope, suffix,
                hashlib.sha256(subject.encode("utf-8")).hexdigest())
    raise ValueError("recognized mission OAT subject is malformed")


def _oat_read_subject(conn: sqlite3.Connection, reservation_id: str, row: tuple) -> str:
    mission_id, kind, stored, _intent, layout = row
    if layout == 0:
        return stored  # Opaque legacy text never triggers a fragment lookup.
    if layout != 1 or kind != "MODEL1":
        raise ValueError("mission OAT reservation layout is invalid")
    fragment = conn.execute(
        "SELECT mission_id,prefix,suffix,subject_layout_version,envelope_sha256,subject_sha256 "
        "FROM mission_oat_subject_fragments WHERE reservation_id=?", (reservation_id,),
    ).fetchone()
    if fragment is None or fragment[0] != mission_id or fragment[3] != layout:
        raise ValueError("mission OAT subject fragment is missing or foreign")
    envelope = conn.execute(
        "SELECT envelope_json FROM mission_oat_subject_envelopes WHERE envelope_sha256=?",
        (fragment[4],),
    ).fetchone()
    if envelope is None or hashlib.sha256(envelope[0].encode("utf-8")).hexdigest() != fragment[4]:
        raise ValueError("mission OAT subject envelope is missing or corrupt")
    subject = fragment[1] + envelope[0] + fragment[2]
    if (hashlib.sha256(subject.encode("utf-8")).hexdigest() != fragment[5]
            or stored != "oat-ref-v1:" + fragment[5]
            or _oat_subject_parts(subject) != (fragment[1], envelope[0], fragment[2], fragment[5])):
        raise ValueError("mission OAT subject reconstruction is invalid")
    return subject


class MissionRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def _record(self, row):
        from rtb.mission import MissionRecord, MissionState

        transition = self._conn.execute(
            "SELECT to_state,readiness,measured_outcome,effect_id FROM unattended_mission_transitions "
            "WHERE mission_id=? ORDER BY ordinal DESC LIMIT 1", (row[0],)
        ).fetchone()
        state, readiness, outcome = (
            (transition[0], transition[1], transition[2]) if transition else (row[2], row[3], row[4])
        )
        pending = self._conn.execute(
            "SELECT effect_id FROM unattended_mission_effects WHERE mission_id=? "
            "AND kind IN ('AUTHOR_VERIFIED','PIPELINE_ADMITTED') "
            "AND state IN ('DISPATCHED','UNCERTAIN') ORDER BY rowid DESC LIMIT 1", (row[0],)
        ).fetchone()
        return MissionRecord(
            row[0], MissionState(state), row[1], readiness, outcome,
            pending[0] if pending else None, row[5], row[6],
        )

    def _get(self, where: str, value: str):
        row = self._conn.execute(
            "SELECT mission_id,digest,state,readiness,measured_outcome,authorization_json,expires_at_utc "
            f"FROM unattended_missions WHERE {where}=?", (value,)
        ).fetchone()
        return None if row is None else self._record(row)

    def authorize(self, digest: str, authorization_json: str, expires_at_utc: str):
        with mission_write_authority(self._conn), transaction(self._conn):
            existing = self.get_by_digest(digest)
            if existing is None:
                mission_id = f"mission-{uuid4().hex}"
                self._conn.execute(
                    "INSERT INTO unattended_missions("
                    "mission_id,digest,state,readiness,authorization_json,expires_at_utc"
                    ") VALUES(?,?,?,?,?,?)",
                    (mission_id, digest, "AUTHORIZED", "ready_to_author", authorization_json, expires_at_utc),
                )
                return self.get(mission_id)
            if existing.authorization_json != authorization_json:
                raise ValueError("operation digest was already authorized with different authority")
            return existing

    def bind_authorization(self, mission_id: str, campaign_id: int, request_id: int) -> None:
        """Append the exact campaign/request created with this mission authority."""
        with mission_write_authority(self._conn), transaction(self._conn):
            self._conn.execute(
                "INSERT INTO unattended_mission_campaign_bindings(mission_id,campaign_id,request_id) "
                "VALUES(?,?,?)", (mission_id, campaign_id, request_id),
            )

    def bind_native_drive(
        self, mission_id: str, *, candidate_id: int, campaign_id: int, operator_job_id: str,
    ) -> None:
        """Append one mission-bound native driver without reserving an OOS look."""
        with mission_write_authority(self._conn), transaction(self._conn):
            record = self.get(mission_id)
            expires = datetime.fromisoformat(record.expires_at_utc.replace("Z", "+00:00"))
            pipeline = self._conn.execute(
                "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? "
                "AND kind='PIPELINE_ADMITTED' AND state='DISPATCHED'",
                (mission_id,),
            ).fetchone()
            binding = self._conn.execute(
                "SELECT 1 FROM unattended_mission_campaign_bindings b "
                "JOIN candidates c ON c.campaign_id=b.campaign_id "
                "JOIN operator_jobs j ON j.id=? AND j.kind='drive' "
                "AND j.campaign_public_id=(SELECT campaign_id FROM campaigns WHERE id=b.campaign_id) "
                "AND j.candidate_public_id=c.candidate_id "
                "WHERE b.mission_id=? AND c.id=?",
                (operator_job_id, mission_id, candidate_id),
            ).fetchone()
            if (record.state.value != "ACTIVE" or record.readiness != "authoring_verified"
                    or expires <= datetime.now(UTC) or pipeline is None or binding is None):
                raise ValueError("mission-bound drive is missing or invalid")
            existing = self._conn.execute(
                "SELECT candidate_id,operator_job_id FROM unattended_mission_drive_bindings WHERE mission_id=?",
                (mission_id,),
            ).fetchone()
            if existing is not None:
                if existing == (candidate_id, operator_job_id):
                    return
                raise ValueError("mission-bound drive is already reserved")
            self._conn.execute(
                "INSERT INTO unattended_mission_drive_bindings("
                "mission_id,candidate_id,operator_job_id,final_oos_effect_id) VALUES(?,?,?,NULL)",
                (mission_id, candidate_id, operator_job_id),
            )

    def bind_native_continuation_drive(
        self, mission_id: str, *, candidate_id: int, campaign_id: int, operator_job_id: str,
    ) -> None:
        """Append a new job only after the exact persisted screening continuation."""
        with mission_write_authority(self._conn), transaction(self._conn):
            decision = self._conn.execute(
                "SELECT recorded_at_utc FROM screening_decisions WHERE candidate_id=? "
                "AND campaign_id=? AND decision='continue'", (candidate_id, campaign_id)
            ).fetchone()
            predecessor = self._conn.execute(
                "SELECT operator_job_id FROM unattended_mission_drive_bindings WHERE mission_id=? "
                "AND candidate_id=?", (mission_id, candidate_id)
            ).fetchone()
            if decision is None or predecessor is None:
                raise ValueError("mission-bound screening continuation is missing or invalid")
            existing = self._conn.execute(
                "SELECT continuation_operator_job_id FROM unattended_mission_drive_continuations "
                "WHERE mission_id=? AND candidate_id=? AND screening_decision_recorded_at_utc=?",
                (mission_id, candidate_id, decision[0]),
            ).fetchone()
            if existing is not None:
                if existing[0] == operator_job_id:
                    return
                raise ValueError("mission-bound screening continuation is already reserved")
            self._conn.execute(
                "INSERT INTO unattended_mission_drive_continuations("
                "mission_id,campaign_id,candidate_id,predecessor_operator_job_id,"
                "continuation_operator_job_id,screening_decision_recorded_at_utc) VALUES(?,?,?,?,?,?)",
                (mission_id, campaign_id, candidate_id, predecessor[0], operator_job_id, decision[0]),
            )

    def grant_post_screening_final_oos(
        self, mission_id: str, *, campaign_id: int, candidate_id: int,
        grant_id: str, actor: str, now: datetime,
    ) -> str:
        """Append one human-attributed final-OOS authority after screening continue."""
        if not grant_id or not actor.strip():
            raise ValueError("post-screening final-OOS grant identity and actor are required")
        now = now.astimezone(UTC)
        granted_at_utc = now.isoformat(timespec="microseconds").replace("+00:00", "Z")
        with mission_write_authority(self._conn), transaction(self._conn):
            replay = self._conn.execute(
                "SELECT mission_id,campaign_id,candidate_id,actor FROM "
                "unattended_mission_post_screening_final_oos_grants WHERE grant_id=?",
                (grant_id,),
            ).fetchone()
            requested = (mission_id, campaign_id, candidate_id, actor)
            if replay is not None:
                if replay == requested:
                    return "replayed"
                raise ValueError("post-screening final-OOS grant identity is already bound to different authority")
            record = self.get(mission_id)
            expires = datetime.fromisoformat(record.expires_at_utc.replace("Z", "+00:00"))
            decision = self._conn.execute(
                "SELECT recorded_at_utc FROM screening_decisions WHERE candidate_id=? "
                "AND campaign_id=? AND decision='continue'", (candidate_id, campaign_id)
            ).fetchone()
            try:
                predecessor_operator_job_id = self.screening_pause_predecessor(
                    mission_id, candidate_id=candidate_id, campaign_id=campaign_id
                )
            except ValueError as error:
                raise ValueError("post-screening final-OOS grant is missing or invalid") from error
            if (
                record.state.value != "ACTIVE" or record.readiness != "ready_for_pipeline_admission"
                or expires <= now or decision is None
            ):
                raise ValueError("post-screening final-OOS grant is missing or invalid")
            conflict = self._conn.execute(
                "SELECT grant_id FROM unattended_mission_post_screening_final_oos_grants "
                "WHERE mission_id=? AND candidate_id=?", (mission_id, candidate_id)
            ).fetchone()
            if conflict is not None:
                raise ValueError("post-screening final-OOS grant is already bound to this mission candidate")
            self._conn.execute(
                "INSERT INTO unattended_mission_post_screening_final_oos_grants("
                "mission_id,campaign_id,candidate_id,predecessor_operator_job_id,grant_id,actor,"
                "screening_decision_recorded_at_utc,granted_at_utc) VALUES(?,?,?,?,?,?,?,?)",
                (mission_id, campaign_id, candidate_id, predecessor_operator_job_id, grant_id,
                 actor, decision[0], granted_at_utc),
            )
        return "granted"

    def has_final_oos_authority(
        self, mission_id: str, *, campaign_id: int, candidate_id: int,
    ) -> bool:
        """Return frozen initial authority or its exact append-only screening grant."""
        try:
            authorization = json.loads(self.get(mission_id).authorization_json)
        except (json.JSONDecodeError, KeyError):
            return False
        return bool(authorization.get("allow_final_oos")) or self._conn.execute(
            "SELECT 1 FROM unattended_mission_post_screening_final_oos_grants "
            "WHERE mission_id=? AND campaign_id=? AND candidate_id=?",
            (mission_id, campaign_id, candidate_id),
        ).fetchone() is not None

    def has_final_oos_authority_for_effect(self, mission_id: str, effect_id: str | None) -> bool:
        """Resolve an already-bound native final-OOS effect to its exact authority."""
        if effect_id is None:
            return False
        try:
            if json.loads(self.get(mission_id).authorization_json).get("allow_final_oos"):
                return True
        except (json.JSONDecodeError, KeyError):
            return False
        row = self._conn.execute(
            "SELECT campaign_id,candidate_id FROM unattended_mission_drive_continuations "
            "WHERE mission_id=? AND final_oos_effect_id=?",
            (mission_id, effect_id),
        ).fetchone()
        return row is not None and self.has_final_oos_authority(
            mission_id, campaign_id=row[0], candidate_id=row[1]
        )

    def reserve_final_oos_continuation_drive(
        self, mission_id: str, *, candidate_id: int, campaign_id: int,
        operator_job_id: str, effect_id: str, intent_sha256: str, now: datetime,
    ) -> None:
        """Bind one continuation job to the unique explicit final-OOS intent."""
        with mission_write_authority(self._conn), transaction(self._conn):
            record = self.get(mission_id)
            expires = datetime.fromisoformat(record.expires_at_utc.replace("Z", "+00:00"))
            if (
                record.state.value != "ACTIVE" or record.readiness != "ready_for_pipeline_admission"
                or expires <= now
                or not self.has_final_oos_authority(
                    mission_id, campaign_id=campaign_id, candidate_id=candidate_id
                )
            ):
                raise ValueError("mission-bound final-OOS intent is missing or invalid")
            decision = self._conn.execute(
                "SELECT recorded_at_utc FROM screening_decisions WHERE candidate_id=? "
                "AND campaign_id=? AND decision='continue'", (candidate_id, campaign_id)
            ).fetchone()
            predecessor = self._conn.execute(
                "SELECT operator_job_id FROM unattended_mission_drive_bindings WHERE mission_id=? "
                "AND candidate_id=?", (mission_id, candidate_id)
            ).fetchone()
            if decision is None or predecessor is None or self._conn.execute(
                "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? AND kind='FINAL_OOS'",
                (mission_id,),
            ).fetchone() is not None:
                raise ValueError("mission-bound final-OOS intent is already reserved")
            self._conn.execute(
                "INSERT INTO unattended_mission_effects(mission_id,effect_id,kind,intent_sha256,state) "
                "VALUES(?,?,?,?, 'DISPATCHED')",
                (mission_id, effect_id, "FINAL_OOS", intent_sha256),
            )
            self._conn.execute(
                "INSERT INTO unattended_mission_drive_continuations("
                "mission_id,campaign_id,candidate_id,predecessor_operator_job_id,"
                "continuation_operator_job_id,final_oos_effect_id,screening_decision_recorded_at_utc) "
                "VALUES(?,?,?,?,?,?,?)",
                (mission_id, campaign_id, candidate_id, predecessor[0], operator_job_id, effect_id, decision[0]),
            )

    def reserve_final_oos_drive(
        self, mission_id: str, *, candidate_id: int, campaign_id: int,
        operator_job_id: str, effect_id: str, intent_sha256: str, now: datetime,
    ) -> None:
        """Atomically bind one native drive and its pre-launch FINAL_OOS intent."""
        with mission_write_authority(self._conn), transaction(self._conn):
            try:
                record = self.get(mission_id)
            except KeyError as error:
                raise ValueError("mission-bound final-OOS intent is missing or invalid") from error
            expires = datetime.fromisoformat(record.expires_at_utc.replace("Z", "+00:00"))
            if (
                record.state.value != "ACTIVE"
                or record.readiness != "authoring_verified"
                or expires <= now
                or self._conn.execute(
                    "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? "
                    "AND kind='PIPELINE_ADMITTED' AND state='DISPATCHED'", (mission_id,)
                ).fetchone() is None
            ):
                raise ValueError("mission-bound final-OOS intent is missing or invalid")
            try:
                authorization = json.loads(record.authorization_json)
            except json.JSONDecodeError as error:
                raise ValueError("mission-bound final-OOS intent is missing or invalid") from error
            if not authorization.get("allow_final_oos"):
                raise ValueError("mission-bound final-OOS intent is missing or invalid")
            binding = self._conn.execute(
                "SELECT 1 FROM unattended_mission_campaign_bindings b "
                "JOIN candidates c ON c.campaign_id=b.campaign_id "
                "JOIN operator_jobs j ON j.id=? AND j.kind='drive' "
                "AND j.campaign_public_id=(SELECT campaign_id FROM campaigns WHERE id=b.campaign_id) "
                "AND j.candidate_public_id=c.candidate_id "
                "WHERE b.mission_id=? AND b.campaign_id=? AND c.id=?",
                (operator_job_id, mission_id, campaign_id, candidate_id),
            ).fetchone()
            if binding is None:
                raise ValueError("mission-bound final-OOS intent is missing or invalid")
            existing = self._conn.execute(
                "SELECT candidate_id,operator_job_id,final_oos_effect_id FROM unattended_mission_drive_bindings WHERE mission_id=?",
                (mission_id,),
            ).fetchone()
            if existing is not None:
                if existing == (candidate_id, operator_job_id, effect_id):
                    return
                raise ValueError("mission-bound final-OOS intent is already reserved")
            self._conn.execute(
                "INSERT INTO unattended_mission_effects(mission_id,effect_id,kind,intent_sha256,state) "
                "VALUES(?,?,?,?, 'DISPATCHED')",
                (mission_id, effect_id, "FINAL_OOS", intent_sha256),
            )
            self._conn.execute(
                "INSERT INTO unattended_mission_drive_bindings("
                "mission_id,candidate_id,operator_job_id,final_oos_effect_id) VALUES(?,?,?,?)",
                (mission_id, candidate_id, operator_job_id, effect_id),
            )

    def reserve_execution_budget(
        self,
        mission_id: str,
        *,
        reservation_id: str,
        kind: str,
        logical_subject: str,
        intent_sha256: str,
        now: datetime,
        minimum_remaining_seconds: float | None = None,
    ) -> str:
        """Append exactly one pre-dispatch reservation under the frozen authority.

        The ``BEGIN IMMEDIATE`` transaction serializes every global count and the
        first tester-dispatch clock.  A reservation deliberately has no release:
        a caller that crashes after this method returns has spent the unit.

        Optional prospective tester duration must fit remaining expiry and wall
        time. It grants no execution permission or end-to-end completion promise.
        Exact replay remains a stored fact, never permission to dispatch again.
        """
        from rtb.mission import MissionExecutionBudgetKind, MissionExecutionBudgetLimits

        if minimum_remaining_seconds is not None:
            try:
                valid_duration = (
                    type(minimum_remaining_seconds) in (int, float)
                    and math.isfinite(minimum_remaining_seconds)
                    and minimum_remaining_seconds > 0
                )
            except OverflowError:
                valid_duration = False
            if not valid_duration:
                raise ValueError("minimum_remaining_seconds must be a finite positive int or float")
        try:
            budget_kind = MissionExecutionBudgetKind(kind)
        except ValueError as error:
            raise ValueError("execution budget reservation kind is unsupported") from error
        if not reservation_id or not logical_subject:
            raise ValueError("reservation identity and logical subject are required")
        if len(intent_sha256) != 64 or any(char not in "0123456789abcdef" for char in intent_sha256):
            raise ValueError("reservation intent digest must be lowercase SHA-256")
        now = now.astimezone(UTC)
        reserved_at_utc = now.isoformat(timespec="microseconds").replace("+00:00", "Z")
        true_wfo = budget_kind is MissionExecutionBudgetKind.TRUE_WALK_FORWARD_MODEL4
        table = ("unattended_mission_true_wfo_budget_reservations" if true_wfo
                 else "unattended_mission_budget_reservations")
        with mission_write_authority(self._conn), transaction(self._conn):
            has_wfo_table = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='unattended_mission_true_wfo_budget_reservations'"
            ).fetchone() is not None
            if true_wfo and not has_wfo_table:
                raise ValueError("true walk-forward budget ledger is unavailable")
            # Old schemas/test doubles remain inline; >=093 must have the column.
            has_layout = not true_wfo and self._conn.execute("PRAGMA user_version").fetchone()[0] >= 93
            replay = self._conn.execute(
                "SELECT mission_id,kind,logical_subject,intent_sha256"
                + (",subject_layout_version " if has_layout else " ")
                + f"FROM {table} WHERE reservation_id=?",
                (reservation_id,),
            ).fetchone()
            if replay is not None:
                submitted = (_oat_read_subject(self._conn, reservation_id, replay)
                             if has_layout else replay[2])
                exact = (replay[0], replay[1], submitted, replay[3])
                if exact == (mission_id, budget_kind.value, logical_subject, intent_sha256):
                    return "replayed"
                raise ValueError("reservation identity is already bound to different reservation")
            other_table = ("unattended_mission_budget_reservations" if true_wfo
                           else "unattended_mission_true_wfo_budget_reservations")
            if (true_wfo or has_wfo_table) and self._conn.execute(
                f"SELECT 1 FROM {other_table} WHERE reservation_id=?", (reservation_id,),
            ).fetchone() is not None:
                raise ValueError("reservation identity is already bound to different reservation")
            try:
                record = self.get(mission_id)
            except KeyError as error:
                raise ValueError("mission execution authority is missing") from error
            # New capacity is authority for an actively executing mission only.
            # The exact replay above intentionally precedes this check: a previously
            # committed reservation remains an idempotent fact after a terminal
            # transition, but no new unit may be admitted outside ACTIVE.
            if record.state.value != "ACTIVE":
                raise ValueError("mission execution authority is not active")
            expires = datetime.fromisoformat(record.expires_at_utc.replace("Z", "+00:00"))
            if expires <= now:
                raise ValueError("mission execution authority has expired")
            try:
                authorization = json.loads(record.authorization_json)
                raw_limits = authorization.get("execution_budget")
                limits = (
                    MissionExecutionBudgetLimits.model_validate(raw_limits)
                    if raw_limits is not None else None
                )
            except (AttributeError, TypeError, ValueError, json.JSONDecodeError) as error:
                raise ValueError("mission execution authority is malformed") from error
            if (minimum_remaining_seconds is not None
                    and minimum_remaining_seconds > (expires - now).total_seconds()):
                raise ValueError("requested tester duration exceeds remaining mission expiry")
            if true_wfo and (limits is None or limits.true_walk_forward_model4_dispatches is None):
                raise ValueError("true walk-forward Model4 budget is not declared")
            if limits is None:
                return "legacy_unbounded"
            first_tester_sql = (
                "SELECT min(reserved_at_utc) FROM ("
                "SELECT reserved_at_utc FROM unattended_mission_budget_reservations "
                "WHERE mission_id=? AND kind IN ('MODEL1','MODEL4_REVALIDATION','FINAL_OOS') "
            )
            if has_wfo_table:
                first_tester_sql += (
                    "UNION ALL SELECT reserved_at_utc "
                    "FROM unattended_mission_true_wfo_budget_reservations WHERE mission_id=?"
                )
            first_tester = self._conn.execute(
                first_tester_sql + ")", (mission_id, mission_id) if has_wfo_table else (mission_id,),
            ).fetchone()
            remaining_wall = limits.wall_clock_seconds
            if first_tester is not None and first_tester[0] is not None:
                started = datetime.fromisoformat(first_tester[0].replace("Z", "+00:00"))
                remaining_wall -= (now - started).total_seconds()
                if now >= started + timedelta(seconds=limits.wall_clock_seconds):
                    raise ValueError("mission execution wall-clock budget has expired")
            if (minimum_remaining_seconds is not None
                    and minimum_remaining_seconds > remaining_wall):
                raise ValueError("requested tester duration exceeds remaining mission wall-clock budget")
            limit_field = {
                MissionExecutionBudgetKind.MODEL1: "model1_dispatches",
                MissionExecutionBudgetKind.MODEL4_REVALIDATION: "model4_revalidation_dispatches",
                MissionExecutionBudgetKind.TRUE_WALK_FORWARD_MODEL4: "true_walk_forward_model4_dispatches",
                MissionExecutionBudgetKind.FINAL_OOS: "final_oos_dispatches",
                MissionExecutionBudgetKind.DRIVE_ADMISSION: "drive_admissions",
                MissionExecutionBudgetKind.TRANSIENT_RETRY: "global_transient_retries",
            }[budget_kind]
            consumed = int(self._conn.execute(
                f"SELECT count(*) FROM {table} WHERE mission_id=? AND kind=?",
                (mission_id, budget_kind.value),
            ).fetchone()[0])
            if consumed >= getattr(limits, limit_field):
                raise ValueError("mission execution budget is exhausted")
            parts = (_oat_subject_parts(logical_subject)
                     if has_layout and budget_kind.value == "MODEL1" else None)
            envelope_sha = None
            if parts is not None:
                prefix, envelope, suffix, subject_sha = parts
                envelope_sha = _oat_envelope_sha256(envelope)
                existing = self._conn.execute(
                    "SELECT envelope_json FROM mission_oat_subject_envelopes WHERE envelope_sha256=?",
                    (envelope_sha,),
                ).fetchone()
                if existing is not None:
                    if (existing[0] != envelope
                            or hashlib.sha256(existing[0].encode("utf-8")).hexdigest() != envelope_sha):
                        raise ValueError("mission OAT envelope digest collision or corrupt content")
                else:
                    self._conn.execute(
                        "INSERT INTO mission_oat_subject_envelopes(envelope_sha256,envelope_json) VALUES(?,?)",
                        (envelope_sha, envelope),
                    )
            stored = logical_subject if parts is None else "oat-ref-v1:" + parts[3]
            columns = "mission_id,reservation_id,kind,logical_subject,intent_sha256,reserved_at_utc"
            values = (mission_id, reservation_id, budget_kind.value, stored, intent_sha256, reserved_at_utc)
            if has_layout:
                columns += ",subject_layout_version"
                values += (int(parts is not None),)
            self._conn.execute(
                f"INSERT INTO {table}({columns}) "
                f"VALUES({','.join('?' for _ in values)})", values,
            )
            if parts is not None:
                self._conn.execute(
                    "INSERT INTO mission_oat_subject_fragments("
                    "reservation_id,mission_id,prefix,suffix,subject_layout_version,envelope_sha256,subject_sha256"
                    ") VALUES(?,?,?,?,1,?,?)",
                    (reservation_id, mission_id, prefix, suffix, envelope_sha, subject_sha),
                )
        return "reserved"

    def screening_pause_predecessor(
        self, mission_id: str, *, candidate_id: int, campaign_id: int,
    ) -> str:
        """Return only the exact native screening-pause predecessor identity."""
        latest = self._conn.execute(
            "SELECT j.id,j.state,j.exit_code,j.stdout,c.candidate_id,campaign.campaign_id "
            "FROM unattended_mission_drive_bindings d "
            "JOIN candidates c ON c.id=d.candidate_id JOIN campaigns campaign ON campaign.id=c.campaign_id "
            "JOIN operator_jobs j ON j.id=d.operator_job_id WHERE d.mission_id=? AND c.id=? AND c.campaign_id=?",
            (mission_id, candidate_id, campaign_id),
        ).fetchone()
        from rtb.operator_jobs.native_outcome import classify_native_operator_decision_required
        if latest is None or classify_native_operator_decision_required(
            state=latest[1], exit_code=latest[2], stdout=latest[3],
            candidate_id=latest[4], campaign_id=latest[5],
        ) is None:
            raise ValueError("mission screening decision is not bound to a native pause")
        return latest[0]

    def require_screening_pause(
        self, mission_id: str, *, candidate_id: int, campaign_id: int,
    ) -> None:
        """Refuse any mission-bound decision not tied to its exact native pause."""
        if self.get(mission_id).state.value != "NEEDS_DECISION":
            raise ValueError("mission screening decision is not bound to a native pause")
        self.screening_pause_predecessor(
            mission_id, candidate_id=candidate_id, campaign_id=campaign_id
        )

    def resume_screening_continuation(self, mission_id: str, *, candidate_id: int, campaign_id: int) -> None:
        """Reactivate only the exact persisted native screening pause."""
        with mission_write_authority(self._conn), transaction(self._conn):
            self.require_screening_pause(
                mission_id, candidate_id=candidate_id, campaign_id=campaign_id
            )
            decision = self._conn.execute(
                "SELECT 1 FROM screening_decisions WHERE candidate_id=? AND campaign_id=? AND decision='continue'",
                (candidate_id, campaign_id),
            ).fetchone()
            if decision is None:
                raise ValueError("mission screening continuation is not bound to a native pause")
            record = self.get(mission_id)
            self.transition(
                mission_id, __import__("rtb.mission", fromlist=["MissionState"]).MissionState.ACTIVE,
                record.readiness, None, None, expected_state="NEEDS_DECISION",
                expected_readiness=record.readiness, expected_pending_action=record.pending_action,
            )

    def reject_screening_continuation(
        self, mission_id: str, *, candidate_id: int, campaign_id: int,
    ) -> None:
        """Terminally reject only the exact native screening pause."""
        with mission_write_authority(self._conn), transaction(self._conn):
            self.require_screening_pause(
                mission_id, candidate_id=candidate_id, campaign_id=campaign_id
            )
            record = self.get(mission_id)
            self.transition(
                mission_id, __import__("rtb.mission", fromlist=["MissionState"]).MissionState.REJECTED,
                record.readiness, "native_screening_rejected", None,
                expected_state="NEEDS_DECISION", expected_readiness=record.readiness,
                expected_pending_action=record.pending_action,
            )

    def get_by_digest(self, digest: str):
        return self._get("digest", digest)

    def get(self, mission_id: str):
        result = self._get("mission_id", mission_id)
        if result is None:
            raise KeyError(mission_id)
        return result

    def _is_exhausted_recovery_replay(
        self, current, state, readiness: str, measured_outcome: str | None,
        effect_id: str | None, expected_pending_action: str | None,
    ) -> bool:
        """Recognize only the committed transition made after recovery budget exhaustion."""
        if (
            state.value != "NEEDS_DECISION"
            or current.state.value != "NEEDS_DECISION"
            or measured_outcome is not None
            or effect_id is None
            or expected_pending_action is None
        ):
            return False
        latest = self._conn.execute(
            "SELECT from_state,to_state,readiness,measured_outcome,effect_id "
            "FROM unattended_mission_transitions WHERE mission_id=? "
            "ORDER BY ordinal DESC LIMIT 1",
            (current.mission_id,),
        ).fetchone()
        if latest != ("ACTIVE", state.value, readiness, measured_outcome, effect_id):
            return False
        pending = self._conn.execute(
            "SELECT kind FROM unattended_mission_effects WHERE mission_id=? AND effect_id=?",
            (current.mission_id, expected_pending_action),
        ).fetchone()
        if pending != ("recovery",):
            return False
        if self._conn.execute(
            "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? AND effect_id=?",
            (current.mission_id, effect_id),
        ).fetchone() is not None:
            return False
        try:
            retry_budget = int(json.loads(current.authorization_json)["retry_budget"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return False
        consumed = int(self._conn.execute(
            "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=? AND kind='recovery'",
            (current.mission_id,),
        ).fetchone()[0])
        return consumed >= retry_budget

    def transition(
        self, mission_id: str, state, readiness: str, measured_outcome: str | None,
        effect_id: str | None, *, expected_state: str, expected_readiness: str,
        expected_pending_action: str | None,
    ):
        with mission_write_authority(self._conn), transaction(self._conn):
            current = self.get(mission_id)
            if (current.state.value, current.readiness, current.pending_action) != (
                expected_state, expected_readiness, expected_pending_action
            ):
                latest_effect = self._conn.execute(
                    "SELECT effect_id FROM unattended_mission_transitions WHERE mission_id=? "
                    "ORDER BY ordinal DESC LIMIT 1",
                    (mission_id,),
                ).fetchone()
                if (
                    (current.state.value, current.readiness, current.measured_outcome) == (
                        state.value, readiness, measured_outcome
                    )
                    and (
                        current.pending_action == effect_id
                        or (current.pending_action is None and latest_effect == (effect_id,))
                    )
                ) or self._is_exhausted_recovery_replay(
                    current, state, readiness, measured_outcome, effect_id, expected_pending_action
                ):
                    return current
                raise ValueError("stale mission transition conflict")
            ordinal = int(self._conn.execute(
                "SELECT count(*) FROM unattended_mission_transitions WHERE mission_id=?", (mission_id,)
            ).fetchone()[0]) + 1
            self._conn.execute(
                "INSERT INTO unattended_mission_transitions("
                "mission_id,ordinal,from_state,to_state,readiness,measured_outcome,effect_id,recorded_at_utc"
                ") VALUES(?,?,?,?,?,?,?,?)",
                (mission_id, ordinal, current.state.value, state.value, readiness, measured_outcome,
                 effect_id, datetime.now(UTC).isoformat()),
            )
        return self.get(mission_id)

    def dispatch_effect(self, mission_id: str, kind: str, effect_id: str, intent_sha256: str) -> str:
        with mission_write_authority(self._conn), transaction(self._conn):
            row = self._conn.execute(
                "SELECT kind,intent_sha256,state FROM unattended_mission_effects WHERE effect_id=?", (effect_id,)
            ).fetchone()
            if row is not None:
                if row[0] != kind or row[1] != intent_sha256:
                    raise ValueError("effect identity is already bound to different intent")
                if row[2] == "UNCERTAIN":
                    raise ValueError("effect is uncertain; reconciliation decision is required")
                return str(row[2])
            if kind.upper() == "FINAL_OOS" and self._conn.execute(
                "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? AND lower(kind)='final_oos'", (mission_id,)
            ).fetchone() is not None:
                raise ValueError("final OOS was already consumed")
            self._conn.execute(
                "INSERT INTO unattended_mission_effects(mission_id,effect_id,kind,intent_sha256,state) "
                "VALUES(?,?,?,?, 'DISPATCHED')", (mission_id, effect_id, kind, intent_sha256),
            )
        return "DISPATCHED"

    def consume_recovery(self, mission_id: str, effect_id: str, intent_sha256: str, retry_budget: int) -> bool:
        with mission_write_authority(self._conn), transaction(self._conn):
            existing = self._conn.execute(
                "SELECT kind,intent_sha256 FROM unattended_mission_effects WHERE effect_id=?", (effect_id,)
            ).fetchone()
            if existing is not None:
                if existing != ("recovery", intent_sha256):
                    raise ValueError("recovery identity is already bound to different intent")
                return True
            consumed = int(self._conn.execute(
                "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=? AND kind='recovery'", (mission_id,)
            ).fetchone()[0])
            if consumed >= retry_budget:
                return False
            self._conn.execute(
                "INSERT INTO unattended_mission_effects(mission_id,effect_id,kind,intent_sha256,state) "
                "VALUES(?,?,?,?, 'DISPATCHED')", (mission_id, effect_id, "recovery", intent_sha256),
            )
        return True

    def mark_effect_uncertain(self, mission_id: str, effect_id: str) -> None:
        with mission_write_authority(self._conn), transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE unattended_mission_effects SET state='UNCERTAIN' "
                "WHERE mission_id=? AND effect_id=? AND state IN ('PENDING','DISPATCHED')", (mission_id, effect_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("effect is not dispatchable for uncertainty recording")

    def acknowledge_effect(self, mission_id: str, effect_id: str, result_sha256: str, *, result_kind: str = "accepted") -> None:
        with mission_write_authority(self._conn), transaction(self._conn):
            row = self._conn.execute(
                "SELECT state,result_sha256,result_kind FROM unattended_mission_effects WHERE mission_id=? AND effect_id=?",
                (mission_id, effect_id),
            ).fetchone()
            if row is not None and row[0] == "ACKNOWLEDGED":
                if row[1] == result_sha256 and row[2] == result_kind:
                    return
                raise ValueError("effect acknowledgement is already bound to different evidence")
            cursor = self._conn.execute(
                "UPDATE unattended_mission_effects SET state='ACKNOWLEDGED',result_sha256=?,result_kind=? "
                "WHERE mission_id=? AND effect_id=? AND state='DISPATCHED'",
                (result_sha256, result_kind, mission_id, effect_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("effect acknowledgement is not valid for its durable state")

    def open_effect(self, mission_id: str):
        """Return open coordinator effects, never FINAL_OOS native intent."""
        return self._conn.execute(
            "SELECT effect_id,kind,intent_sha256,state FROM unattended_mission_effects "
            "WHERE mission_id=? AND kind IN ('AUTHOR_VERIFIED','PIPELINE_ADMITTED') "
            "AND state IN ('DISPATCHED','UNCERTAIN') ORDER BY rowid LIMIT 1", (mission_id,)
        ).fetchone()

    def has_native_drive_binding(self, mission_id: str) -> bool:
        """Whether exact native-drive observation authority remains dispatched.

        A pre-OOS drive has no final-OOS effect, but its immutable binding still
        identifies the one native job whose running or terminal facts may be
        observed while PIPELINE_ADMITTED remains explicitly unacknowledged.
        """
        return self._conn.execute(
            "SELECT 1 FROM unattended_mission_drive_bindings d "
            "JOIN unattended_mission_campaign_bindings b "
            "ON b.mission_id=d.mission_id "
            "JOIN candidates c ON c.id=d.candidate_id AND c.campaign_id=b.campaign_id "
            "JOIN campaigns campaign ON campaign.id=b.campaign_id "
            "JOIN operator_jobs job ON job.id=d.operator_job_id AND job.kind='drive' "
            "AND job.candidate_public_id=c.candidate_id "
            "AND job.campaign_public_id=campaign.campaign_id "
            "LEFT JOIN unattended_mission_effects effect "
            "ON effect.mission_id=d.mission_id AND effect.effect_id=d.final_oos_effect_id "
            "WHERE d.mission_id=? AND (d.final_oos_effect_id IS NULL "
            "OR (effect.kind='FINAL_OOS' AND effect.state='DISPATCHED'))",
            (mission_id,),
        ).fetchone() is not None

    def action_attempts(self, mission_id: str, action: str) -> int:
        return int(self._conn.execute(
            "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=? AND kind=?", (mission_id, action)
        ).fetchone()[0])

    def require_acknowledged_effect(self, mission_id: str, effect_id: str | None, action: str) -> None:
        if not effect_id:
            raise ValueError("action requires acknowledged bound evidence")
        row = self._conn.execute(
            "SELECT kind,state,result_kind FROM unattended_mission_effects WHERE mission_id=? AND effect_id=?",
            (mission_id, effect_id),
        ).fetchone()
        if row != (action, "ACKNOWLEDGED", "accepted"):
            raise ValueError("action requires acknowledged bound evidence")

    def consume_oos(self, mission_id: str, effect_id: str | None):
        self.require_acknowledged_effect(mission_id, effect_id, "FINAL_OOS")
        return self.get(mission_id)
