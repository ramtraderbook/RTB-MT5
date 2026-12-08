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
from enum import Enum
from typing import Protocol

from mcp import types

from rtb.flow.run_limits import (
    DEFAULT_DIAGNOSTIC_CAPTURE_LIMIT_BYTES,
    DEFAULT_TESTER_TIMEOUT_SECONDS,
    TesterRunLimits,
)
from rtb.strategy_library.authored_revisions import AuthoredRevisionDeclaration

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
        "prior_family_unverified_policy",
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
        "true_walk_forward_model4_dispatches",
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


class _Omitted(Enum):
    TOKEN = 0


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
    source_mode: str = "authored"
    library_declaration: JsonObject | None = None
    authored_revision: object = _Omitted.TOKEN
    resume_existing_registration: bool = False
    source_sha256: str | None = None
    smoke_diagnostics: bool = False
    tester_timeout_seconds: float = DEFAULT_TESTER_TIMEOUT_SECONDS
    diagnostic_capture_limit_bytes: int = DEFAULT_DIAGNOSTIC_CAPTURE_LIMIT_BYTES

    def verification_limits(self) -> TesterRunLimits:
        """Validate execution policy without inferring native permission."""
        return TesterRunLimits(self.tester_timeout_seconds, self.diagnostic_capture_limit_bytes)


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
        limits = config.verification_limits()
        verification_arguments: JsonObject = {}
        if limits.timeout_seconds != DEFAULT_TESTER_TIMEOUT_SECONDS:
            verification_arguments["tester_timeout_seconds"] = limits.timeout_seconds
        if limits.capture_limit_bytes != DEFAULT_DIAGNOSTIC_CAPTURE_LIMIT_BYTES:
            verification_arguments["diagnostic_capture_limit_bytes"] = limits.capture_limit_bytes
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
        # Replayed admission projects ACTIVE after the prior AUTHOR action was pulled.
        allowed_states = ("AUTHORIZED", "ACTIVE") if config.resume_existing_registration else (
            "AUTHORIZED",
        )
        if mission.get("state") not in allowed_states:
            self._fail("authorize", "authorize_unattended_mission", "unexpected mission state")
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
        measured_stop = authorization.get("prior_family_policy") != "allow"
        unverified_stop = authorization.get("prior_family_unverified_policy") != "allow"
        cross = attempts.get("cross_source")
        matches: list[object] = []
        unverified: list[object] = []
        total = 0
        invalid = False
        bad_unverified = False
        if "cross_source" in attempts:
            invalid = not isinstance(cross, dict) or type(cross.get("configured")) is not bool
            if not invalid:
                raw_total = cross.get("total_measured_count", 0)
                raw_matches = cross.get("matches", [])
                raw_unverified = cross.get("unverified_sources", [])
                total_valid = type(raw_total) is int and raw_total >= 0
                rows_valid = isinstance(raw_matches, list) and all(
                    isinstance(row, dict) and isinstance(row.get("path"), str)
                    and all(type(row.get(key)) is int and row[key] >= 0
                            for key in ("prior_count", "measured_count"))
                    for row in raw_matches
                )
                unverified_valid = isinstance(raw_unverified, list) and all(
                    isinstance(row, dict) and isinstance(row.get("path"), str)
                    and isinstance(row.get("reason"), str) for row in raw_unverified
                )
                bad_unverified = not unverified_valid
                if rows_valid:
                    matches = raw_matches
                if unverified_valid:
                    unverified = raw_unverified
                if total_valid:
                    total = raw_total
                invalid = not (total_valid and rows_valid and unverified_valid)
                if cross["configured"]:
                    checked = cross.get("sources_checked")
                    invalid |= not all(key in cross for key in (
                        "sources_checked", "total_measured_count", "matches", "unverified_sources"
                    ))
                    invalid |= type(checked) is not int or checked < 0
                    if rows_valid and type(checked) is int:
                        invalid |= checked < len(matches)
                    if rows_valid and total_valid:
                        invalid |= total != sum(row["measured_count"] for row in matches)
                else:
                    invalid |= any(key in cross for key in (
                        "sources_checked", "total_measured_count", "matches", "unverified_sources"
                    ))
        matching = [row for row in matches if row["measured_count"] > 0
                    or (measured and row["prior_count"] > 0)]
        known_total = total if isinstance(cross, dict) and cross.get("configured") is True else 0
        if (measured_stop and (measured or known_total or matching)
                and (not invalid and not unverified or invalid and bad_unverified)):
            reason = "prior family requires allow"
            if matching:
                reason += ": " + _bounded_sources(matching)
            self._fail("prior_attempts", "check_prior_attempts", reason)
        if unverified_stop and (invalid or unverified):
            reason = "prior_family_unverified: "
            reason += "invalid cross_source" if invalid else _bounded_sources(matching + unverified)
            if invalid and matching:
                reason += "; matches: " + _bounded_sources(matching)
            self._fail("prior_attempts", "check_prior_attempts", reason)
        if measured_stop and (measured or known_total or matching):
            reason = "prior family requires allow"
            if matching:
                reason += ": " + _bounded_sources(matching)
            self._fail("prior_attempts", "check_prior_attempts", reason)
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
        if config.resume_existing_registration:
            await self._prove_registration(config, row_id, request_id)
        else:
            registered = await self._call(
                "register",
                "register_strategy_design",
                {
                    "campaign_id": row_id,
                    "request_id": request_id,
                    "design_id": config.design_id,
                    "design": config.design,
                    **({"authored_revision": config.authored_revision}
                       if config.authored_revision is not _Omitted.TOKEN else {}),
                },
            )
            self._expect(
                registered, "design_id", config.design_id, "register", "register_strategy_design"
            )
            self._expect(
                registered, "request_id", request_id, "register", "register_strategy_design"
            )
            self._expect(registered, "status", "DRAFTED", "register", "register_strategy_design")
            if config.expected_workspace_dir is not None:
                actual = self._string(
                    registered, "workspace_dir", "register", "register_strategy_design"
                )
                if _portable_path(actual) != _portable_path(config.expected_workspace_dir):
                    self._fail(
                        "register", "register_strategy_design", "workspace directory mismatch"
                    )

        if config.source_mode == "library":
            declaration = config.library_declaration
            assert declaration is not None  # validated before the first MCP call
            materialized = await self._call(
                "materialize",
                "materialize_strategy_version",
                {
                    **declaration,
                    "design_id": config.design_id,
                    "campaign_id": campaign_id,
                },
            )
            self._verify_materialization(materialized, config, campaign_id)
            author_source_stage = "materialize"
            author_source_tool = "materialize_strategy_version"
        else:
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
            author_source_stage = "write"
            author_source_tool = "write_project_file"
        if config.resume_existing_registration:
            await self._prove_source(config, f"Experts/{config.source_relpath}")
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
                **({"smoke_diagnostics": True} if config.smoke_diagnostics else {}),
                **verification_arguments,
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
                **verification_arguments,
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
                **verification_arguments,
            },
        )
        self._expect(minted, "design_id", config.design_id, "mint", "freeze_and_mint")
        self._expect(minted, "candidate_id", config.candidate_id, "mint", "freeze_and_mint")
        self._expect(minted, "candidate_state", "GENERATED", "mint", "freeze_and_mint")
        if config.source_mode == "library":
            publication = minted.get("publication")
            declaration = config.library_declaration
            assert declaration is not None
            expected_link_id = (
                f"reuse-{config.design_id}-candidate-{config.candidate_id}"
            )
            if (
                not isinstance(publication, dict)
                or publication.get("status") != "linked"
                or publication.get("design_id") != config.design_id
                or publication.get("candidate_id") != config.candidate_id
                or publication.get("version_id") != declaration.get("version_id")
                or publication.get("manifest_sha256")
                != declaration.get("expected_manifest_sha256")
                or publication.get("evaluation_link_id") != expected_link_id
            ):
                self._fail(
                    "mint",
                    "freeze_and_mint",
                    "library reuse mint did not report its exact "
                    "candidate-bound linked publication",
                )

        mint_result_text = self._result_text("mint", "freeze_and_mint")
        author_evidence_document = _author_evidence_document(
            (
                author_source_stage,
                self._result_text(author_source_stage, author_source_tool),
            ),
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

    async def _prove_source(self, config: MissionRunConfig, relpath: str) -> None:
        tool = "read_project_file"
        proof = await self._call("resume", tool, {
            "design_id": config.design_id, "relpath": relpath, "include_sha256": True,
        })
        self._expect(proof, "relpath", relpath, "resume", tool)
        self._expect(proof, "source_sha256", config.source_sha256, "resume", tool)
        text = config.source.replace("\r\n", "\n").replace("\r", "\n")
        self._expect(proof, "content", text, "resume", tool)

    async def _prove_registration(
        self, config: MissionRunConfig, row_id: int, request_id: str
    ) -> None:
        # Public bound reads only; native DRAFTED write and fresh budget guards remain.
        from rtb.flow.models import StrategyDesign

        tool = "get_research_request"
        response = await self._call("resume", tool, {
            "campaign_id": row_id, "request_id": request_id,
        })
        request = self._object(response, "request", "resume", tool)
        self._positive_int(request, "campaign_id", "resume", tool)
        for field, expected in (("request_id", request_id), ("campaign_id", row_id),
                                ("design_id", config.design_id), ("stage", "READY_FOR_AUTHORING")):
            self._expect(request, field, expected, "resume", tool)
        try:
            design = StrategyDesign.model_validate(request.get("design")).model_dump(mode="json")
            frozen_design = StrategyDesign.model_validate(
                config.bundle["strategy_design"]
            ).model_dump(mode="json")
        except (TypeError, ValueError) as exc:
            self._fail("resume", tool, str(exc))
        if design != frozen_design:
            self._fail("resume", tool, "frozen design mismatch")
        tool = "list_project_files"
        listing = await self._call("resume", tool, {"design_id": config.design_id})
        files = listing.get("files")
        if not isinstance(files, list) or any(not isinstance(path, str) for path in files):
            self._fail("resume", tool, "invalid file inventory")
        canonical = f"Experts/{config.source_relpath}".casefold()
        sources = [path for path in files if path.casefold().endswith(".mq5")]
        if (any(path.casefold() == canonical or path.casefold().endswith(".ex5") for path in files)
                or len(sources) != 1 or not sources[0].startswith("Experts/")
                or "/" in sources[0][len("Experts/"):]):
            self._fail("resume", tool, "not a single wrong-name precompiler source")
        await self._prove_source(config, sources[0])

    def _validate_config(self, config: MissionRunConfig) -> None:
        try:
            config.verification_limits()
        except ValueError as exc:
            self._fail("config", "run", str(exc))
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
        if not isinstance(config.source_mode, str) or config.source_mode not in {
            "authored", "library"
        }:
            self._fail("config", "run", "source_mode must be authored or library")
        if config.authored_revision is not _Omitted.TOKEN:
            if config.source_mode != "authored":
                self._fail("config", "run", "authored_revision requires authored mode")
            try:
                AuthoredRevisionDeclaration.parse(config.authored_revision)
            except ValueError as exc:
                self._fail("config", "run", str(exc))
            if config.resume_existing_registration:
                self._fail("config", "run", "authored_revision cannot resume without binding proof")
        if config.source_mode == "authored":
            self._config_string(config.source, "source")
            if config.library_declaration is not None:
                self._fail("config", "run", "authored mode cannot include a library declaration")
        else:
            if config.source or config.source_relpath:
                self._fail(
                    "config", "run", "library mode cannot include source text or a source path"
                )
            self._validate_library_declaration(config.library_declaration, config)
        self._config_string(config.profile, "profile")
        self._config_string(config.idempotency_prefix, "idempotency_prefix")
        if config.source_mode == "authored":
            source_relpath = self._config_string(config.source_relpath, "source_relpath")
            if (
                source_relpath in {".", ".."}
                or "/" in source_relpath
                or "\\" in source_relpath
                or ":" in source_relpath
            ):
                self._fail("config", "run", "source_relpath must be a bare filename")
            strategy_id = self._config_string(config.design.get("strategy_id"), "strategy_id")
            if source_relpath != f"{strategy_id}.mq5":
                self._fail("config", "run", "source_relpath must equal <strategy_id>.mq5")

        if type(config.smoke_diagnostics) is not bool:
            self._fail("config", "run", "smoke_diagnostics must be a boolean")
        if type(config.resume_existing_registration) is not bool:
            self._fail("config", "run", "resume_existing_registration must be a boolean")
        if config.resume_existing_registration and config.source_mode != "authored":
            self._fail("config", "run", "registered continuation requires authored mode")
        digest = config.source_sha256
        if config.resume_existing_registration and digest is None:
            self._fail("config", "run", "registered continuation requires source_sha256")
        if digest is not None:
            if (not isinstance(digest, str) or len(digest) != 64
                    or any(char not in "0123456789abcdef" for char in digest)
                    or hashlib.sha256(config.source.encode("utf-8")).hexdigest() != digest):
                self._fail("config", "run", "source_sha256 must match exact source bytes")
        spec = campaign.get("spec", {})
        if isinstance(spec, dict) and "source_sha256" in spec:
            if spec["source_sha256"] != hashlib.sha256(config.source.encode("utf-8")).hexdigest():
                self._fail("config", "run", "campaign source_sha256 mismatch")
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

    def _validate_library_declaration(
        self, declaration: object, config: MissionRunConfig
    ) -> None:
        fields = {
            "version_id", "expected_manifest_sha256", "symbol", "timeframe", "direction",
            "profile_id", "requested_capital", "requested_inputs", "evaluation_windows",
        }
        if not isinstance(declaration, dict) or set(declaration) != fields:
            self._fail("config", "run", "library_declaration must be complete and exact")
        for field in ("version_id", "symbol", "timeframe", "direction"):
            self._config_string(declaration[field], f"library_declaration.{field}")
        digest = declaration["expected_manifest_sha256"]
        if not isinstance(digest, str) or len(digest) != 64 or any(
            char not in "0123456789abcdef" for char in digest
        ):
            self._fail("config", "run", "library manifest must be lowercase SHA-256")
        if not isinstance(declaration["profile_id"], int) or isinstance(
            declaration["profile_id"], bool
        ) or declaration["profile_id"] < 1:
            self._fail("config", "run", "library profile_id must be a positive integer")
        if (
            not _finite(declaration["requested_capital"])
            or declaration["requested_capital"] <= 0
        ):
            self._fail("config", "run", "library requested_capital must be finite and positive")
        if not isinstance(declaration["requested_inputs"], dict):
            self._fail("config", "run", "library requested_inputs must be an object")
        windows = declaration["evaluation_windows"]
        if not isinstance(windows, list) or not windows or any(
            not isinstance(pair, list) or len(pair) != 2 or
            not all(isinstance(value, str) and value for value in pair)
            for pair in windows
        ):
            self._fail("config", "run", "library evaluation_windows must be non-empty pairs")
        design = config.design
        market = design.get("market")
        if (
            not isinstance(market, dict)
            or declaration["symbol"] != market.get("symbol")
            or declaration["timeframe"] != market.get("timeframe")
        ):
            self._fail("config", "run", "library market must match the registered target design")
        campaign = config.bundle.get("campaign")
        request = config.bundle.get("strategy_request")
        if not isinstance(campaign, dict) or not isinstance(request, dict):
            self._fail("config", "run", "library mode requires campaign and strategy request")
        if declaration["profile_id"] != campaign.get("execution_profile_id"):
            self._fail("config", "run", "library profile_id must match the campaign profile")
        if declaration["requested_capital"] != request.get("reference_capital"):
            self._fail("config", "run", "library capital must match the strategy request")
        parameters = design.get("parameters")
        if not isinstance(parameters, list):
            self._fail("config", "run", "target design parameters must be an array")
        parameter_by_name = {
            item.get("name"): item for item in parameters if isinstance(item, dict)
        }
        inputs = declaration["requested_inputs"]
        if not set(inputs) <= set(parameter_by_name):
            self._fail("config", "run", "library inputs must exactly match target design inputs")
        for name, value in inputs.items():
            parameter = parameter_by_name[name]
            if not _finite(value):
                self._fail("config", "run", f"library input {name} must be finite numeric")
            minimum, maximum = parameter.get("minimum"), parameter.get("maximum")
            if (minimum is not None and value < minimum) or (
                maximum is not None and value > maximum
            ):
                self._fail("config", "run", f"library input {name} is outside design bounds")
        campaign_start = campaign.get("train_start_utc")
        campaign_end = campaign.get("oos_end_utc")
        if not isinstance(campaign_start, str) or not isinstance(campaign_end, str):
            self._fail("config", "run", "campaign must declare its evaluation horizon")
        for start, end in windows:
            if start < campaign_start or end > campaign_end or end <= start:
                self._fail("config", "run", "library evaluation window is outside campaign horizon")
        directions = design.get("declared_directions")
        normalized = declaration["direction"].upper()
        if not isinstance(directions, list) or normalized not in {
            item.upper() for item in directions if isinstance(item, str)
        }:
            self._fail("config", "run", "library direction must be declared by the target design")

    def _verify_materialization(
        self, payload: JsonObject, config: MissionRunConfig, campaign_id: str
    ) -> None:
        declaration = config.library_declaration
        assert declaration is not None
        expected = {
            "outcome": "materialized",
            "campaign_id": campaign_id,
            "design_id": config.design_id,
            "version_id": declaration["version_id"],
            "manifest_sha256": declaration["expected_manifest_sha256"],
            "relpath": f"{config.design['strategy_id']}.mq5",
            "target_strategy_id": config.design["strategy_id"],
        }
        for field, value in expected.items():
            self._expect(payload, field, value, "materialize", "materialize_strategy_version")
        for field in ("library_strategy_id", "evaluation_link_id", "source_sha256"):
            self._config_string(payload.get(field), f"materialize.{field}")
        if len(payload["source_sha256"]) != 64 or any(
            char not in "0123456789abcdef" for char in payload["source_sha256"]
        ):
            self._fail("materialize", "materialize_strategy_version", "invalid source digest")
        for field in ("target_strategy_version", "target_magic_number", "bytes_written"):
            value = payload.get(field)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                self._fail("materialize", "materialize_strategy_version", f"invalid {field}")

    def _validate_authorization(self, authorization: object) -> None:
        if not isinstance(authorization, dict) or set(authorization) - _AUTHORIZATION_FIELDS:
            self._fail("config", "run", "authorization has unsupported fields")
        self._config_string(authorization.get("expires_at_utc"), "authorization.expires_at_utc")
        if "allow_final_oos" in authorization and not isinstance(
            authorization["allow_final_oos"], bool
        ):
            self._fail("config", "run", "authorization.allow_final_oos must be boolean")
        self._validate_optional_policy(authorization, "prior_family_policy", {"stop", "allow"})
        if authorization.get("prior_family_unverified_policy") is not None:
            self._validate_optional_policy(
                authorization, "prior_family_unverified_policy", {"stop", "allow"}
            )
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


def _bounded_sources(sources: list[object]) -> str:
    suffix = f" and {len(sources) - 5} more" if len(sources) > 5 else ""
    return f"{sources[:5]}{suffix}"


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
