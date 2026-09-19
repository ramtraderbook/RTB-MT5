"""Transport-only client for the public unattended-mission MCP protocol.

Author submissions hash the mint response and the canonical authoring evidence map.
Pipeline submissions hash the terminal operator-job progress and bind its native digest.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from mcp import types

JsonObject = dict[str, object]
EvidenceSink = Callable[[JsonObject], None]
SleepFn = Callable[[float], Awaitable[None]]
_BIND_FIELDS = frozenset({"min_trades", "staging_root"})
_DRIVE_FIELDS = frozenset({"terminal_id", "oos_spend_confirmed", "workspace_root"})
_AUTHORIZATION_FIELDS = frozenset(
    {
        "mission_digest",
        "expires_at_utc",
        "allow_final_oos",
        "prior_family_policy",
        "screening_policy",
        "divergence_policy",
        "retry_budget",
        "execution_budget",
    }
)
_EXECUTION_BUDGET_FIELDS = frozenset(
    {
        "model1_dispatches",
        "model4_revalidation_dispatches",
        "final_oos_dispatches",
        "drive_admissions",
        "global_transient_retries",
        "wall_clock_seconds",
    }
)
_EXECUTION_BUDGET_COUNT_FIELDS = _EXECUTION_BUDGET_FIELDS - {"wall_clock_seconds"}
_TERMINAL_JOB_STATES = frozenset({"succeeded", "failed", "refused", "lost"})
_ACTIVE_JOB_STATES = frozenset({"queued", "running"})
_MISSION_TERMINAL_STATES = frozenset(
    {"REJECTED", "INSUFFICIENT_EVIDENCE", "NEEDS_DECISION", "APPROVED"}
)


class ToolSession(Protocol):
    async def call_tool(self, name: str, arguments: JsonObject) -> types.CallToolResult: ...


@dataclass(frozen=True)
class MissionRunConfig:
    """Complete public input for one bounded unattended mission run."""

    bundle: JsonObject
    authorization: JsonObject
    design: JsonObject
    source: str
    design_id: str
    candidate_id: str
    bind_arguments: JsonObject
    profile: str
    drive_arguments: JsonObject
    idempotency_prefix: str
    max_polls: int
    source_relpath: str
    poll_interval_seconds: float = 0.0
    expected_workspace_dir: str | None = None


class MissionClientError(RuntimeError):
    """A protocol failure retaining its stage, original cause, and evidence events."""

    def __init__(
        self, stage: str, tool: str, original_error: object, events: list[JsonObject]
    ) -> None:
        super().__init__(f"{stage}/{tool}: {original_error}")
        self.stage = stage
        self.tool = tool
        self.original_error = original_error
        self.original_payload = original_error if isinstance(original_error, dict) else None
        self.events = tuple(events)


class UnattendedMissionClient:
    """Drive exactly one mission through MCP; it never reads SQLite or RTB internals."""

    def __init__(
        self,
        session: ToolSession,
        *,
        sleep_fn: SleepFn = asyncio.sleep,
        evidence_sink: EvidenceSink | None = None,
    ) -> None:
        self._session = session
        self._sleep = sleep_fn
        self._sink = evidence_sink or (lambda _event: None)
        self._events: list[JsonObject] = []
        self._response_texts: dict[str, list[str]] = {}

    async def run(self, config: MissionRunConfig) -> JsonObject:
        self._validate_config(config)
        campaign_id, maximum = self._campaign(config.bundle)

        preview = await self._call(
            "preview", "preview_unattended_mission", {"bundle": config.bundle}
        )
        self._expect(preview, "state", "PREVIEWED", "preview", "preview_unattended_mission")
        digest = self._string(preview, "digest", "preview", "preview_unattended_mission")
        authorization = dict(config.authorization)
        supplied = authorization.get("mission_digest")
        if supplied is not None and supplied != digest:
            self._fail("authorize", "authorize_unattended_mission", "preview digest mismatch")
        authorization["mission_digest"] = digest
        admitted = await self._call(
            "authorize",
            "authorize_unattended_mission",
            {"bundle": config.bundle, "authorization": authorization},
        )
        mission = self._object(admitted, "mission", "authorize", "authorize_unattended_mission")
        mission_id = self._string(
            mission, "mission_id", "authorize", "authorize_unattended_mission"
        )
        self._expect(mission, "digest", digest, "authorize", "authorize_unattended_mission")
        self._expect(mission, "state", "AUTHORIZED", "authorize", "authorize_unattended_mission")
        self._expect(
            mission, "readiness", "ready_to_author", "authorize", "authorize_unattended_mission"
        )
        self._expect(
            admitted, "campaign_id", campaign_id, "authorize", "authorize_unattended_mission"
        )
        request_id = self._string(
            admitted, "request_id", "authorize", "authorize_unattended_mission"
        )
        row_id = self._positive_int(
            admitted, "campaign_row_id", "authorize", "authorize_unattended_mission"
        )

        bind = await self._call(
            "bind",
            "bind_campaign",
            {**config.bind_arguments, "campaign_id": campaign_id},
        )
        self._expect(bind, "campaign_id", campaign_id, "bind", "bind_campaign")
        attempts = await self._call(
            "prior_attempts", "check_prior_attempts", {"design": config.design}
        )
        family = self._object(attempts, "family_memory", "prior_attempts", "check_prior_attempts")
        measured = self._nonnegative_int(
            family, "measured_count", "prior_attempts", "check_prior_attempts"
        )
        if measured and authorization.get("prior_family_policy") != "allow":
            self._fail("prior_attempts", "check_prior_attempts", "prior family requires allow")
        complexity = self._complexity(attempts, maximum)

        author_pending = await self._pending(
            "pull_author", mission_id, digest, "AUTHOR_VERIFIED", "ready_to_author"
        )
        advanced = await self._call(
            "advance",
            "advance_research_request",
            {
                "campaign_id": row_id,
                "request_id": request_id,
                "design": config.design,
                "idempotency_key": f"{config.idempotency_prefix}:advance",
            },
        )
        request = self._object(advanced, "request", "advance", "advance_research_request")
        self._expect(request, "request_id", request_id, "advance", "advance_research_request")
        self._expect(request, "campaign_id", row_id, "advance", "advance_research_request")
        registered = await self._call(
            "register",
            "register_strategy_design",
            {
                "campaign_id": row_id,
                "request_id": request_id,
                "design_id": config.design_id,
                "design": config.design,
            },
        )
        self._expect(
            registered, "design_id", config.design_id, "register", "register_strategy_design"
        )
        self._expect(registered, "request_id", request_id, "register", "register_strategy_design")
        self._expect(registered, "status", "DRAFTED", "register", "register_strategy_design")
        if config.expected_workspace_dir is not None:
            actual = self._string(
                registered, "workspace_dir", "register", "register_strategy_design"
            )
            if _portable_path(actual) != _portable_path(config.expected_workspace_dir):
                self._fail("register", "register_strategy_design", "workspace directory mismatch")

        written = await self._call(
            "write",
            "write_project_file",
            {
                "design_id": config.design_id,
                "relpath": config.source_relpath,
                "content": config.source,
            },
        )
        self._expect(written, "relpath", config.source_relpath, "write", "write_project_file")
        self._expect(
            written,
            "bytes_written",
            len(config.source.encode("utf-8")),
            "write",
            "write_project_file",
        )
        compiled = await self._call("compile", "compile_project", {"design_id": config.design_id})
        self._string(compiled, "ex5_path", "compile", "compile_project")
        static = await self._call("static", "run_static_checks", {"design_id": config.design_id})
        self._expect(static, "passed", True, "static", "run_static_checks")
        smoke = await self._call(
            "smoke",
            "run_smoke",
            {
                "design_id": config.design_id,
                "mission_id": mission_id,
                "idempotency_key": f"{config.idempotency_prefix}:smoke",
            },
        )
        self._expect(smoke, "passed", True, "smoke", "run_smoke")
        semantic = await self._call(
            "semantic",
            "run_semantic",
            {
                "design_id": config.design_id,
                "mission_id": mission_id,
                "idempotency_key": f"{config.idempotency_prefix}:semantic",
            },
        )
        self._expect(semantic, "outcome", "VERIFIED", "semantic", "run_semantic")
        minted = await self._call(
            "mint",
            "freeze_and_mint",
            {
                "campaign_id": campaign_id,
                "design_id": config.design_id,
                "candidate_id": config.candidate_id,
                "mission_id": mission_id,
                "idempotency_key": f"{config.idempotency_prefix}:mint",
            },
        )
        self._expect(minted, "design_id", config.design_id, "mint", "freeze_and_mint")
        self._expect(minted, "candidate_id", config.candidate_id, "mint", "freeze_and_mint")
        self._expect(minted, "candidate_state", "GENERATED", "mint", "freeze_and_mint")

        mint_result_text = self._result_text("mint", "freeze_and_mint")
        author_evidence_document = _author_evidence_document(
            ("write", self._result_text("write", "write_project_file")),
            ("compile", self._result_text("compile", "compile_project")),
            ("static", self._result_text("static", "run_static_checks")),
            ("smoke", self._result_text("smoke", "run_smoke")),
            ("semantic", self._result_text("semantic", "run_semantic")),
            ("mint", mint_result_text),
        )
        author_submission = await self._submit(
            "submit_author",
            author_pending,
            _text_sha256(mint_result_text),
            _text_sha256(author_evidence_document),
            "authoring",
        )
        self._submission_identity(
            author_submission, mission_id, digest, "authoring_verified", "submit_author"
        )

        pipeline_pending = await self._pending(
            "pull_pipeline",
            mission_id,
            digest,
            "PIPELINE_ADMITTED",
            "authoring_verified",
        )
        drive = await self._call(
            "drive",
            "drive_candidate",
            {
                **config.drive_arguments,
                "candidate_id": config.candidate_id,
                "profile": config.profile,
                "mission_id": mission_id,
                "idempotency_key": f"{config.idempotency_prefix}:drive",
            },
        )
        job_id = self._string(drive, "job_id", "drive", "drive_candidate")
        self._expect(drive, "candidate_id", config.candidate_id, "drive", "drive_candidate")
        drive_state = self._string(drive, "state", "drive", "drive_candidate")
        if drive_state not in _ACTIVE_JOB_STATES | _TERMINAL_JOB_STATES:
            self._fail("drive", "drive_candidate", "invalid drive state")
        job_progress = await self._poll_job(job_id, campaign_id, config.candidate_id, config)
        mission_progress = await self._call(
            "mission_progress", "get_unattended_mission_progress", {"mission_id": mission_id}
        )
        self._expect(
            mission_progress,
            "mission_id",
            mission_id,
            "mission_progress",
            "get_unattended_mission_progress",
        )
        self._expect(
            mission_progress,
            "digest",
            digest,
            "mission_progress",
            "get_unattended_mission_progress",
        )
        native_digest = self._sha256_field(
            mission_progress,
            "native_pipeline_evidence_sha256",
            "mission_progress",
            "get_unattended_mission_progress",
        )
        final_job_progress_text = self._result_text(
            "job_progress", "get_operator_job_progress"
        )
        pipeline_submission = await self._submit(
            "submit_pipeline",
            pipeline_pending,
            _text_sha256(final_job_progress_text),
            native_digest,
            "native_pipeline_evidence",
        )
        self._submission_identity(
            pipeline_submission,
            mission_id,
            digest,
            "ready_for_pipeline_admission",
            "submit_pipeline",
        )
        state = self._string(
            pipeline_submission, "state", "submit_pipeline", "submit_unattended_mission_result"
        )
        if state not in _MISSION_TERMINAL_STATES:
            self._fail(
                "submit_pipeline", "submit_unattended_mission_result", "mission is not terminal"
            )
        return {
            "mission_id": mission_id,
            "mission_digest": digest,
            "campaign_id": campaign_id,
            "campaign_row_id": row_id,
            "request_id": request_id,
            "design_id": config.design_id,
            "candidate_id": config.candidate_id,
            "job_id": job_id,
            "job_state": job_progress["state"],
            "mission_state": state,
            "pre_mint_structural_complexity": complexity,
            "prior_attempts": attempts,
            "preview": preview,
            "authorization": admitted,
            "author_hash_inputs": {
                "result_text": mint_result_text,
                "evidence_document": author_evidence_document,
            },
            "pipeline_hash_inputs": {
                "result_text": final_job_progress_text,
                "evidence_sha256": native_digest,
            },
            "author_submission": author_submission,
            "mission_progress": mission_progress,
            "pipeline_submission": pipeline_submission,
        }

    async def _pending(
        self, stage: str, mission_id: str, digest: str, action: str, readiness: str
    ) -> JsonObject:
        payload = await self._call(
            stage, "pull_unattended_mission_action", {"mission_id": mission_id}
        )
        pending = self._object(payload, "pending", stage, "pull_unattended_mission_action")
        self._expect(pending, "mission_id", mission_id, stage, "pull_unattended_mission_action")
        self._expect(pending, "mission_digest", digest, stage, "pull_unattended_mission_action")
        self._expect(pending, "action", action, stage, "pull_unattended_mission_action")
        self._expect(pending, "readiness", readiness, stage, "pull_unattended_mission_action")
        self._string(pending, "effect_id", stage, "pull_unattended_mission_action")
        self._sha256_field(pending, "intent_sha256", stage, "pull_unattended_mission_action")
        return pending

    async def _submit(
        self,
        stage: str,
        pending: JsonObject,
        result_sha256: str,
        evidence_sha256: str,
        evidence_kind: str,
    ) -> JsonObject:
        return await self._call(
            stage,
            "submit_unattended_mission_result",
            {
                **pending,
                "result_sha256": result_sha256,
                "result_kind": "accepted",
                "evidence_sha256": evidence_sha256,
                "evidence_kind": evidence_kind,
            },
        )

    async def _poll_job(
        self, job_id: str, campaign_id: str, candidate_id: str, config: MissionRunConfig
    ) -> JsonObject:
        for index in range(config.max_polls):
            progress = await self._call(
                "job_progress", "get_operator_job_progress", {"job_id": job_id}
            )
            self._expect(progress, "job_id", job_id, "job_progress", "get_operator_job_progress")
            self._expect(
                progress,
                "campaign_public_id",
                campaign_id,
                "job_progress",
                "get_operator_job_progress",
            )
            self._expect(
                progress,
                "candidate_public_id",
                candidate_id,
                "job_progress",
                "get_operator_job_progress",
            )
            state = self._string(progress, "state", "job_progress", "get_operator_job_progress")
            if state in _TERMINAL_JOB_STATES:
                return progress
            if state not in _ACTIVE_JOB_STATES:
                self._fail("job_progress", "get_operator_job_progress", "unknown job state")
            if index + 1 < config.max_polls:
                await self._sleep(config.poll_interval_seconds)
        self._fail("job_progress", "get_operator_job_progress", "poll limit exhausted")

    async def _call(self, stage: str, tool: str, arguments: JsonObject) -> JsonObject:
        self._emit({"event": "request", "stage": stage, "tool": tool, "arguments": arguments})
        try:
            result = await self._session.call_tool(tool, arguments)
        except Exception as exc:
            self._fail(stage, tool, exc)
        if not isinstance(result, types.CallToolResult) or result.isError:
            self._fail(stage, tool, result)
        if len(result.content) != 1 or not isinstance(result.content[0], types.TextContent):
            self._fail(stage, tool, result)
        result_text = result.content[0].text
        self._response_texts.setdefault(stage, []).append(result_text)
        try:
            payload = json.loads(result_text)
        except (TypeError, json.JSONDecodeError) as exc:
            self._fail(stage, tool, exc)
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            self._fail(stage, tool, payload)
        self._emit({"event": "response", "stage": stage, "tool": tool, "payload": payload})
        return payload

    def _campaign(self, bundle: Mapping[str, object]) -> tuple[str, float]:
        campaign = bundle.get("campaign")
        if not isinstance(campaign, dict):
            self._fail("config", "run", "bundle campaign must be an object")
        campaign_id = campaign.get("campaign_id")
        limits = campaign.get("limits")
        maximum = limits.get("max_strategy_complexity_score") if isinstance(limits, dict) else None
        if not isinstance(campaign_id, str) or not campaign_id or not _finite(maximum):
            self._fail("config", "run", "invalid campaign identity or complexity maximum")
        return campaign_id, float(maximum)

    def _validate_config(self, config: MissionRunConfig) -> None:
        bundle = config.bundle
        if not isinstance(bundle, dict):
            self._fail("config", "run", "bundle must be an object")
        campaign = bundle.get("campaign")
        strategy_design = bundle.get("strategy_design")
        if not isinstance(campaign, dict) or not isinstance(strategy_design, dict):
            self._fail("config", "run", "bundle requires campaign and strategy_design objects")
        if not isinstance(config.design, dict) or config.design != strategy_design:
            self._fail("config", "run", "design must exactly match bundle strategy_design")
        self._config_string(config.design_id, "design_id")
        self._config_string(config.candidate_id, "candidate_id")
        self._config_string(config.source, "source")
        self._config_string(config.profile, "profile")
        self._config_string(config.idempotency_prefix, "idempotency_prefix")
        source_relpath = self._config_string(config.source_relpath, "source_relpath")
        if (
            source_relpath in {".", ".."}
            or "/" in source_relpath
            or "\\" in source_relpath
            or ":" in source_relpath
        ):
            self._fail("config", "run", "source_relpath must be a bare filename")

        self._validate_authorization(config.authorization)

        self._validate_bind_arguments(config.bind_arguments)
        self._validate_drive_arguments(config.drive_arguments)
        if config.expected_workspace_dir is not None:
            self._config_string(config.expected_workspace_dir, "expected_workspace_dir")
        if (
            not isinstance(config.max_polls, int)
            or isinstance(config.max_polls, bool)
            or config.max_polls < 1
        ):
            self._fail("config", "run", "max_polls must be positive")
        if not _finite(config.poll_interval_seconds) or config.poll_interval_seconds < 0:
            self._fail("config", "run", "poll interval must be finite and non-negative")

    def _validate_authorization(self, authorization: object) -> None:
        if not isinstance(authorization, dict) or set(authorization) - _AUTHORIZATION_FIELDS:
            self._fail("config", "run", "authorization has unsupported fields")
        self._config_string(authorization.get("expires_at_utc"), "authorization.expires_at_utc")
        if "allow_final_oos" in authorization and not isinstance(
            authorization["allow_final_oos"], bool
        ):
            self._fail("config", "run", "authorization.allow_final_oos must be boolean")
        self._validate_optional_policy(authorization, "prior_family_policy", {"stop", "allow"})
        self._validate_optional_policy(authorization, "screening_policy", {"pause", "continue"})
        self._validate_optional_policy(
            authorization, "divergence_policy", {"needs_decision", "reject"}
        )
        self._validate_optional_nonnegative_int(authorization, "retry_budget")
        digest = authorization.get("mission_digest")
        if digest is not None and (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
        ):
            self._fail("config", "run", "authorization.mission_digest must be lowercase SHA-256")
        self._validate_execution_budget(authorization.get("execution_budget"))

    def _validate_optional_policy(
        self, authorization: JsonObject, field: str, allowed: set[str]
    ) -> None:
        value = authorization.get(field)
        if field in authorization and value not in allowed:
            self._fail("config", "run", f"authorization.{field} has an invalid value")

    def _validate_optional_nonnegative_int(self, payload: JsonObject, field: str) -> None:
        if field not in payload:
            return
        value = payload[field]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            self._fail("config", "run", f"authorization.{field} must be a non-negative integer")

    def _validate_execution_budget(self, budget: object) -> None:
        if budget is None:
            return
        if not isinstance(budget, dict) or set(budget) - _EXECUTION_BUDGET_FIELDS:
            self._fail("config", "run", "authorization.execution_budget has unsupported fields")
        for field in _EXECUTION_BUDGET_COUNT_FIELDS:
            self._validate_optional_nonnegative_int(budget, field)
        wall_clock_seconds = budget.get("wall_clock_seconds")
        if not _finite(wall_clock_seconds) or wall_clock_seconds <= 0:
            self._fail(
                "config",
                "run",
                "authorization.execution_budget.wall_clock_seconds must be finite and positive",
            )

    def _validate_bind_arguments(self, arguments: object) -> None:
        if not isinstance(arguments, dict) or set(arguments) != _BIND_FIELDS:
            self._fail(
                "config", "run", "bind_arguments must contain exactly min_trades and staging_root"
            )
        min_trades = arguments.get("min_trades")
        if not isinstance(min_trades, int) or isinstance(min_trades, bool) or min_trades < 1:
            self._fail("config", "run", "bind_arguments.min_trades must be a positive integer")
        self._config_string(arguments.get("staging_root"), "bind_arguments.staging_root")

    def _validate_drive_arguments(self, arguments: object) -> None:
        required = {"terminal_id", "oos_spend_confirmed"}
        if (
            not isinstance(arguments, dict)
            or not required <= set(arguments)
            or set(arguments) - _DRIVE_FIELDS
        ):
            self._fail("config", "run", "drive_arguments has unsupported or missing fields")
        self._config_string(arguments.get("terminal_id"), "drive_arguments.terminal_id")
        if not isinstance(arguments.get("oos_spend_confirmed"), bool):
            self._fail("config", "run", "drive_arguments.oos_spend_confirmed must be boolean")
        if "workspace_root" in arguments:
            self._config_string(arguments.get("workspace_root"), "drive_arguments.workspace_root")

    def _config_string(self, value: object, name: str) -> str:
        if not isinstance(value, str) or not value:
            self._fail("config", "run", f"{name} must be a non-empty string")
        return value

    def _complexity(self, payload: JsonObject, maximum: float) -> JsonObject:
        preview = self._object(
            payload, "pre_mint_structural_complexity", "complexity", "check_prior_attempts"
        )
        self._expect(preview, "status", "available", "complexity", "check_prior_attempts")
        calculated, observed = preview.get("calculated"), preview.get("maximum")
        if not _finite(calculated) or not _finite(observed) or float(observed) != maximum:
            self._fail("complexity", "check_prior_attempts", "invalid complexity values")
        relation = (
            "below" if calculated < maximum else "equal" if calculated == maximum else "above"
        )
        self._expect(preview, "relation", relation, "complexity", "check_prior_attempts")
        if calculated > maximum:
            self._fail("complexity", "check_prior_attempts", "complexity exceeds maximum")
        return preview

    def _submission_identity(
        self, payload: JsonObject, mission_id: str, digest: str, readiness: str, stage: str
    ) -> None:
        self._expect(payload, "mission_id", mission_id, stage, "submit_unattended_mission_result")
        self._expect(payload, "digest", digest, stage, "submit_unattended_mission_result")
        self._expect(payload, "readiness", readiness, stage, "submit_unattended_mission_result")

    def _object(
        self, payload: Mapping[str, object], field: str, stage: str, tool: str
    ) -> JsonObject:
        value = payload.get(field)
        if not isinstance(value, dict):
            self._fail(stage, tool, f"{field} must be an object")
        return value

    def _string(self, payload: Mapping[str, object], field: str, stage: str, tool: str) -> str:
        value = payload.get(field)
        if not isinstance(value, str) or not value:
            self._fail(stage, tool, f"{field} must be a non-empty string")
        return value

    def _positive_int(
        self, payload: Mapping[str, object], field: str, stage: str, tool: str
    ) -> int:
        value = payload.get(field)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            self._fail(stage, tool, f"{field} must be a positive integer")
        return value

    def _nonnegative_int(
        self, payload: Mapping[str, object], field: str, stage: str, tool: str
    ) -> int:
        if payload.get(field) == 0:
            return 0
        return self._positive_int(payload, field, stage, tool)

    def _sha256_field(
        self, payload: Mapping[str, object], field: str, stage: str, tool: str
    ) -> str:
        value = self._string(payload, field, stage, tool)
        if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            self._fail(stage, tool, f"{field} must be lowercase SHA-256")
        return value

    def _expect(
        self, payload: Mapping[str, object], field: str, expected: object, stage: str, tool: str
    ) -> None:
        if payload.get(field) != expected:
            self._fail(
                stage, tool, {"field": field, "expected": expected, "observed": payload.get(field)}
            )

    def _result_text(self, stage: str, tool: str) -> str:
        values = self._response_texts.get(stage)
        if not values:
            self._fail(stage, tool, "missing provider response text")
        return values[-1]

    def _emit(self, event: JsonObject) -> None:
        self._events.append(event)
        self._sink(event)

    def _fail(self, stage: str, tool: str, error: object) -> None:
        self._emit({"event": "error", "stage": stage, "tool": tool, "error": repr(error)})
        raise MissionClientError(stage, tool, error, self._events)


def _finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _portable_path(value: str) -> str:
    return value.replace("\\", "/").rstrip("/").lower()


def _author_evidence_document(*responses: tuple[str, str]) -> str:
    """Return the canonical author-evidence document of exact MCP response text."""
    return json.dumps(
        [
            {"stage": stage, "response_text": result_text}
            for stage, result_text in responses
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()
