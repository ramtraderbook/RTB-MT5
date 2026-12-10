"""Campaign/candidate endpoints (PR1 read surface, spec `web-api`,
requirement "Read Endpoints Are Projection-Oriented With One Reconciliation
Exception"; plus the campaign
CREATION endpoint added by change `campaign-config-bound-at-creation`).

Every READ handler in this module calls only SELECT-backed repository
methods (`get`, `list_*`) -- that requirement is unchanged and still
holds for each of them. `OOSResultRepository` is imported directly from
`rtb.storage.campaigns` (deliberately absent from that module's
`__all__`, but its read-only `.get()` remains explicitly sanctioned for
internal use -- see that module's own docstring) purely to surface a
candidate's OOS evidence; this module never calls its private
`_record()`.

`POST /campaigns` is the module's ONE writer, and its scope is
deliberately the narrowest thing that makes a campaign exist:
`CampaignRepository.create()`, nothing else. What it specifically does
NOT touch, because each is guarded elsewhere and must stay that way:

  * the OOS "one look" lock -- it writes no `oos_results` row, and cannot:
    the only sanctioned writer is `rtb.campaign.service.record_oos_result()`
    and this module does not import it. A brand-new campaign is created
    UNLOCKED, exactly as an out-of-band `INSERT` leaves it, and the lock's
    source of truth (existence of an `oos_results` row) is untouched.
  * candidate state -- no `candidates` row is created, so no state
    machine edge is traversed and `rtb.campaign.machine.transition()` is
    not involved.
  * MT5 -- no connection, no terminal, no registry lookup. Unlike
    `routes/audits.py` this handler never leaves SQLite, so it needs
    neither the process-global MT5 execution lock nor a terminal-mode
    check.

The campaign's write-once robustness config is bound here, in the SAME
transaction as the campaign row, and is REQUIRED by the request model --
see `rtb.api.models.CampaignCreateRequest` for why, and
`rtb.storage.campaigns.CampaignRobustnessConfigRepository` for what that
binding does and does not buy."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from rtb.api.deps import get_conn
from rtb.api.errors import not_found_from_key_error
from rtb.api.models import (
    CampaignComparisonResponse,
    CampaignCreateRequest,
    CampaignProfileCompatibilityRequest,
    CampaignResponse,
    CandidateDetailResponse,
    CandidateDossierResponse,
    CandidateResponse,
    ComparisonRow,
    DesignDossierResponse,
    ExecutionProfileCompatibilityResponse,
    MetricProjection,
    MonteCarloResultResponse,
    MonteCarloVisualizationResponse,
    OOSResultResponse,
    OptimizationResultResponse,
    PersistedEvidenceReference,
    ProfessionalAttemptProjection,
    ProfessionalEvidenceProjection,
    ProfessionalProfileProjection,
    RoleSnapshotsProjection,
    SensitivityResultResponse,
    StagedSearchCostProjection,
    StoredExecutionProfileResponse,
    ThresholdProjection,
    WalkForwardCheckpointProjection,
    WalkForwardResultResponse,
)
from rtb.api.projections import (
    candidate_dossier,
    design_dossier,
    divergence_incident,
    monte_carlo_visualization,
)
from rtb.campaign_creation import (
    CampaignCreationError,
    CampaignCreationRequest,
    create_profile_bound_campaign,
)
from rtb.campaign_schema import campaign_creation_schema
from rtb.campaign_scope import required_evaluation_windows_for_configs
from rtb.execution_receipt_snapshot import ExecutionReceiptSnapshot
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateBacktestRepository,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
    ExecutionProfileRepository,
    ExecutionProfileSelectionError,
    MonteCarloResultRepository,
    MonteCarloVisualizationArtifactRepository,
    OOSResultRepository,
    OptimizationResultRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
    validate_campaign_declaration,
)
from rtb.storage.divergence_decisions import DivergenceDecisionRepository
from rtb.storage.final_results_report import role_snapshots as candidate_role_snapshots
from rtb.storage.funnel import ExecutionFidelityRepository, FunnelCalibrationRepository
from rtb.storage.repositories import BacktestRepository
from rtb.storage.screening import ScreeningRepository
from rtb.storage.strategy_designs import StrategyDesignRepository

router = APIRouter()


@router.get("/campaigns/creation-schema")
def get_campaign_creation_schema() -> dict[str, object]:
    """Describe the write-once form without copying engine defaults into React."""
    return campaign_creation_schema()


# Same `rtb.api` logger `app.py`'s exception handlers write to (see
# `routes/audits.py`'s identical logger for the same reasoning) -- used
# below to log the real `sqlite3.IntegrityError` text this module's own
# 409 handler deliberately does not put in the response body.
logger = logging.getLogger("rtb.api")

# Deliberately says nothing about SQLite, the constraint that fired, or
# any path -- a 409 body stays as generic as the 5xx bodies do (spec
# `web-api`, requirement "5xx Responses Return Generic Error Detail"; the
# same discretion is applied here even though 409 is a 4xx, because the
# only thing a client needs in order to act is "this id is taken"). The
# full `sqlite3.IntegrityError` text is logged server-side directly at the
# `except` clause below -- bugfix, Judgment Day (change
# `campaign-config-bound-at-creation`): this comment previously claimed
# `rtb.api.app._logging_http_exception_handler` logged it, but that
# handler only ever logs `exc.detail` (the generic literal below), never
# `exc.__cause__` -- so a duplicate `campaign_id` and any other
# `sqlite3.IntegrityError`-raising constraint (e.g. a write-once trigger
# abort) were indistinguishable server-side. Logging the cause here,
# where it is actually caught, makes the claim true.
_CAMPAIGN_ALREADY_EXISTS_DETAIL = "campaign_id already exists"


@router.post("/campaigns", response_model=CampaignResponse, status_code=201)
def create_campaign(
    request: CampaignCreateRequest,
    conn: sqlite3.Connection = Depends(get_conn),
) -> CampaignResponse:
    """Create one campaign together with its declared, write-once
    canonical robustness config and tester execution profile -- all rows in
    one transaction, or none (`CampaignRepository.create()`).

    `created_at_utc` is server-minted (`datetime.now(UTC)`, the same
    source `routes/audits.py` uses for `run_audit(now_utc=...)`) and is
    deliberately NOT a request field: it is also the `recorded_at_utc` of
    the write-once config row, so accepting it from a client would let the
    caller backdate an immutable record.

    Error mapping, all of it fail-closed and all of it BEFORE or INSTEAD
    OF any persisted row:
      * a malformed body, an unknown key, or a robustness value an engine
        dataclass rejects -> 422 from pydantic (`rtb.api.models`), handler
        never runs;
      * missing/non-positive/non-finite limits -> `MissingLimitsError`,
        and a non-canonical or inconsistent window -> `InvalidCampaignWindowError`,
        both raised by `create()` BEFORE its INSERT and both mapped to 422
        by `rtb.api.app`;
      * a `campaign_id` already taken -> `sqlite3.IntegrityError` from the
        `campaigns.campaign_id UNIQUE` constraint, translated to 409 here.
        Caught at the call site rather than by a global handler because
        `sqlite3.IntegrityError` is raised for many unrelated constraints
        across this codebase -- a blanket handler would mislabel every one
        of them "campaign_id already exists", the same mistake
        `jd-fix-round-1` FIX-3 corrected for the blanket `KeyError` -> 404
        mapping. Only THIS call's IntegrityError is interpreted, and only
        after `create()` has already rejected every input-shaped fault
        above."""
    try:
        campaign = create_profile_bound_campaign(
            conn,
            CampaignCreationRequest(
                campaign_id=request.campaign_id,
                spec=request.spec,
                limits=request.limits,
                train_start_utc=request.train_start_utc,
                train_end_utc=request.train_end_utc,
                validation_start_utc=request.validation_start_utc,
                validation_end_utc=request.validation_end_utc,
                oos_start_utc=request.oos_start_utc,
                oos_end_utc=request.oos_end_utc,
                robustness_config=request.robustness_config,
                execution_profile_id=request.execution_profile_id,
                screening_opt_in=request.screening_opt_in,
                real_tick_admission_policy=request.real_tick_admission_policy,
                execution_fidelity=request.execution_fidelity,
                oos_promotion_policy=request.oos_promotion_policy,
                symbol=request.symbol,
                timeframe=request.timeframe,
            ),
        )
    except ExecutionProfileSelectionError as exc:
        raise HTTPException(
            status_code=422,
            detail="execution_profile_id must name a stored READY profile",
        ) from exc
    except CampaignCreationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except sqlite3.IntegrityError as exc:
        logger.warning(
            "POST /campaigns campaign_id=%r -> 409 IntegrityError: %s",
            request.campaign_id,
            exc,
        )
        raise HTTPException(status_code=409, detail=_CAMPAIGN_ALREADY_EXISTS_DETAIL) from exc

    # HISTORICAL NOTE: implicit activation described below was removed; `/bind` owns it now.
    # THE CAMPAIGN JUST CREATED BECOMES THE ONE BEING RESEARCHED.
    #
    # Not a convenience -- it removes the step the operator kept having
    # to remember. The research MCP server takes its campaign from
    # `config/active-research.json`, and until this ran, creating a
    # campaign and then researching it were two separate acts with a
    # command in between. Nobody creates a campaign they do not intend to
    # work on.
    #
    # AFTER the campaign is committed and never before: a binding naming
    # a campaign that failed to insert would point the next server start
    # at nothing. And it is a SIDE EFFECT that must not be able to fail
    # the creation -- the campaign is already persisted by the time this
    # runs, so an unwritable file costs the convenience and nothing else.
    # `activated` in the response says which happened, rather than
    # leaving the caller to assume.
    return CampaignResponse.from_campaign(campaign, activated=False,
        real_tick_admission_policy=request.real_tick_admission_policy)




@router.get("/execution-profiles", response_model=list[StoredExecutionProfileResponse])
def list_execution_profiles(
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[StoredExecutionProfileResponse]:
    return [
        StoredExecutionProfileResponse.from_projection(item)
        for item in ExecutionProfileRepository(conn).list_stored()
    ]


@router.post(
    "/execution-profiles/compatibility",
    response_model=list[ExecutionProfileCompatibilityResponse],
)
def execution_profile_compatibility(
    request: CampaignProfileCompatibilityRequest,
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[ExecutionProfileCompatibilityResponse]:
    validate_campaign_declaration(**request.model_dump(exclude={
        "symbol", "timeframe", "robustness_config",
    }))
    scope = Campaign(
        0, "draft", "{}", "{}", request.train_start_utc, request.train_end_utc,
        request.validation_start_utc, request.validation_end_utc,
        request.oos_start_utc, request.oos_end_utc, "ACTIVE", "",
    )
    windows = required_evaluation_windows_for_configs(
        scope,
        walk_forward=request.robustness_config.walk_forward.to_config(),
        true_walk_forward=request.robustness_config.true_walk_forward.to_config(),
    )
    profiles = ExecutionProfileRepository(conn)
    result = []
    for projection in profiles.list_stored():
        try:
            profiles.get_selectable(
                projection.record.id,
                symbol=request.symbol,
                period=request.timeframe,
                windows=windows,
            )
            blockers: tuple[str, ...] = ()
        except ExecutionProfileSelectionError as exc:
            blockers = (str(exc),)
        result.append(ExecutionProfileCompatibilityResponse(
            profile_id=projection.record.id, compatible=not blockers, blockers=blockers,
        ))
    return result


@router.get("/execution-profiles/{profile_id}", response_model=StoredExecutionProfileResponse)
def get_execution_profile(
    profile_id: int,
    conn: sqlite3.Connection = Depends(get_conn),
) -> StoredExecutionProfileResponse:
    profile = next(
        (
            item
            for item in ExecutionProfileRepository(conn).list_stored()
            if item.record.id == profile_id
        ),
        None,
    )
    if profile is None:
        raise HTTPException(status_code=404, detail="execution profile not found")
    return StoredExecutionProfileResponse.from_projection(profile)


def _campaign_oos_outcome(
    conn: sqlite3.Connection, campaign_row_id: int, *, with_advisory: bool
) -> tuple[dict[str, object] | None, dict[str, object] | None]:
    """The campaign's persisted final-OOS explanation, read only from its OOS row.

    Read-only viewers may serve a minimal database without the OOS table; the
    campaign then simply has no OOS explanation, never an error.
    """
    from rtb.oos_outcome_explanation import explain_oos_decision
    from rtb.storage.oos_sample_evidence import oos_sample_advisory_for_candidate

    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='oos_results'"
    ).fetchone() is None:
        return None, None
    row = OOSResultRepository(conn).get(campaign_row_id)
    if row is None:
        return None, None
    outcome = explain_oos_decision(row.metrics_json).to_dict()
    advisory = None
    if with_advisory:
        found = oos_sample_advisory_for_candidate(conn, row.candidate_id)
        advisory = found.to_dict() if found is not None else None
    return outcome, advisory


@router.get("/campaigns", response_model=list[CampaignResponse])
def list_campaigns(conn: sqlite3.Connection = Depends(get_conn)) -> list[CampaignResponse]:
    campaigns = CampaignRepository(conn).list_campaigns()
    pins = CampaignRobustnessConfigRepository(conn)
    return [CampaignResponse.from_campaign(campaign,
        real_tick_admission_policy=(pin.real_tick_admission_policy
        if (pin := pins.get(campaign.id)) else None),
        oos_outcome=_campaign_oos_outcome(conn, campaign.id, with_advisory=False)[0])
        for campaign in campaigns]


@router.get("/campaigns/{campaign_id}", response_model=CampaignResponse)
def get_campaign(
    campaign_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> CampaignResponse:
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc
    pin = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    outcome, advisory = _campaign_oos_outcome(conn, campaign.id, with_advisory=True)
    return CampaignResponse.from_campaign(campaign,
        real_tick_admission_policy=pin.real_tick_admission_policy if pin else None,
        oos_outcome=outcome, oos_sample_advisory=advisory)


def _candidate_outcome_fields(conn: sqlite3.Connection, candidate: Candidate) -> dict[str, object]:
    from rtb.oos_outcome_explanation import explain_oos_decision
    from rtb.storage.oos_sample_evidence import oos_sample_advisory_for_candidate

    row = OOSResultRepository(conn).get(candidate.campaign_id)
    outcome = (
        explain_oos_decision(row.metrics_json).to_dict()
        if row and row.candidate_id == candidate.id else None
    )
    advisory = oos_sample_advisory_for_candidate(conn, candidate.id)
    return {"oos_outcome": outcome, "oos_sample_advisory": advisory.to_dict() if advisory else None}


@router.get("/campaigns/{campaign_id}/candidates", response_model=list[CandidateResponse])
def list_campaign_candidates(
    campaign_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> list[CandidateResponse]:
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc
    candidates = CandidateRepository(conn).list_candidates_for_campaign(campaign.id)
    return [CandidateResponse.from_candidate(candidate).model_copy(
        update=_candidate_outcome_fields(conn, candidate)
    ) for candidate in candidates]


@router.get("/candidates/{candidate_id}", response_model=CandidateDetailResponse)
def get_candidate(
    candidate_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> CandidateDetailResponse:
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc

    # OOS evidence is one-row-PER-CAMPAIGN (write-once "one look" lock,
    # `oos_results.campaign_id` UNIQUE), not per-candidate -- unlike
    # walk-forward/sensitivity/Monte-Carlo below, which are each keyed
    # directly by `candidate.id`. So this looks the row up by
    # `candidate.campaign_id` first, then guards with
    # `oos.candidate_id == candidate.id`: a sibling candidate from the
    # SAME campaign that never itself reached the OOS gate must still
    # see `oos_result=None`, not another candidate's evidence.
    oos = OOSResultRepository(conn).get(candidate.campaign_id)
    oos_response = (
        OOSResultResponse.from_oos_result(oos)
        if oos is not None and oos.candidate_id == candidate.id
        else None
    )

    walk_forward = WalkForwardResultRepository(conn).get(candidate.id)
    sensitivity = SensitivityResultRepository(conn).get(candidate.id)
    monte_carlo = MonteCarloResultRepository(conn).get(candidate.id)

    # `phase-8-round2` R2-F1: optimization evidence is MULTI-PASS
    # (`optimization_results` is keyed `UNIQUE(candidate_id,
    # pass_number)`, not by `candidate_id` alone), so unlike the four
    # blocks above there is no single "the" row to fetch. This surfaces
    # `latest_passed()` -- the highest-`pass_number` row with `passed=1`,
    # which is EXACTLY the row `rtb.orchestrator.driver.
    # _resolve_effective_params()` reads to decide the params the rest of
    # the pipeline actually ran on. Showing anything else (an arbitrary
    # pass, or a failed one) would make the detail page disagree with the
    # evidence the campaign was really gated on. A candidate with only
    # FAILED passes therefore reads `null` here while
    # `optimization_passes` stays non-zero -- that pair is the honest
    # description of "it optimized, nothing passed", and the count field
    # keeps its existing meaning untouched.
    #
    # `list_for_candidate()` remains available for a future per-pass
    # history view; no new repository accessor was needed for this one.
    optimization = OptimizationResultRepository(conn).latest_passed(candidate.id)

    divergence_repository = DivergenceDecisionRepository(conn)
    divergences = [
        divergence_incident(incident, divergence_repository.decision_for(incident.id))
        for incident in divergence_repository.list_for_candidate(candidate.id)
    ]
    base = CandidateResponse.from_candidate(candidate).model_copy(
        update=_candidate_outcome_fields(conn, candidate)
    )
    return CandidateDetailResponse(
        **base.model_dump(),
        oos_result=oos_response,
        walk_forward_result=(
            WalkForwardResultResponse.from_record(walk_forward)
            if walk_forward is not None
            else None
        ),
        sensitivity_result=(
            SensitivityResultResponse.from_record(sensitivity) if sensitivity is not None else None
        ),
        monte_carlo_result=(
            MonteCarloResultResponse.from_record(monte_carlo) if monte_carlo is not None else None
        ),
        optimization_result=(
            OptimizationResultResponse.from_record(optimization)
            if optimization is not None
            else None
        ),
        tick_divergences=divergences,
    )


@router.get(
    "/candidates/{candidate_id}/monte-carlo-visualization",
    response_model=MonteCarloVisualizationResponse,
)
def get_candidate_monte_carlo_visualization(
    candidate_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> MonteCarloVisualizationResponse:
    """Project persisted visualization evidence without repair or recomputation."""
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc
    record = MonteCarloVisualizationArtifactRepository(conn).get(candidate.id)
    return monte_carlo_visualization(record)


def _require_passing_causal_reference(
    reference: PersistedEvidenceReference | None,
) -> PersistedEvidenceReference:
    """Gate schema-3 lineage digest access on authenticated causal PASS evidence."""
    if reference is None or reference.status != "PASS":
        raise ValueError("funnel causal evidence is absent or not passing")
    return reference


def _professional_evidence_projection(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    oos: object | None,
) -> ProfessionalEvidenceProjection:
    # Keep the read API import-safe: receipt snapshots validate the persisted
    # Model4 reservation binding without loading execution code.
    from rtb.causality.models import AuthenticatedCausalityEnvelope, CausalityPreconditionError
    from rtb.causality.storage import (
        AttemptCausalityEvidenceRepository,
        CausalityEvidenceRepository,
    )
    from rtb.storage.evidence import (
        FinalOosRepository,
        ProfessionalApprovalEvidenceRepository,
        ProfessionalAttemptRepository,
        ProfessionalAttemptSnapshotRepository,
        StagedOptimizationRepository,
    )
    from rtb.walkforward.config import ProfessionalWalkForwardConfig
    from rtb.walkforward.errors import FoldExecutionError, FoldWindowError
    from rtb.walkforward.professional import (
        TrueWalkForwardCheckpointRepository,
        TrueWalkForwardEvidenceRepository,
        require_authenticated_true_walk_forward_failure,
        require_authenticated_true_walk_forward_result,
    )

    # A persisted canonical policy denotes the funnel evidence chain. Do not
    # infer this from current profile contents: historical unpinned campaigns
    # retain their legacy projection requirements and are never reinterpreted.
    try:
        is_funnel = (
            ExecutionFidelityRepository(conn).require(campaign.id) == ExecutionFidelityPolicy()
        )
    except ValueError:
        is_funnel = False

    profiles = ExecutionProfileRepository(conn)
    bound = profiles.project_for_campaign(campaign.id)
    stored = next(
        (item for item in profiles.list_stored() if item.record.id == bound.profile_id),
        None,
    )
    profile = (
        ProfessionalProfileProjection(
            profile_id=stored.record.id,
            profile_sha256=stored.record.profile_sha256,
            model=stored.record.model,
            status=(
                "PASS"
                if stored.readiness == "READY" and bound.decisive_status == "PROFILE_ELIGIBLE"
                else "INCONCLUSIVE"
            ),
            fields=stored.fields,
        )
        if stored is not None
        else None
    )
    causal = CausalityEvidenceRepository(conn).get(candidate.id)
    causal_valid = False
    if causal is not None:
        try:
            envelope = AuthenticatedCausalityEnvelope.from_json(causal.evidence_json)
            CausalityEvidenceRepository(conn).require_pass(
                candidate_id=candidate.id,
                candidate_key=candidate.candidate_id,
                expected_identity=envelope.identity,
                expected_manifest=envelope.manifest,
            )
            causal_valid = True
        except (CausalityPreconditionError, TypeError, ValueError):
            causal_valid = False
    causal_reference = (
        PersistedEvidenceReference(
            record_id=causal.id,
            status=("PASS" if causal_valid else "INCONCLUSIVE"),
            sha256=causal.evidence_sha256,
            recorded_at_utc=causal.recorded_at_utc,
        )
        if causal is not None
        else None
    )
    true_wfo = TrueWalkForwardEvidenceRepository(conn).get(candidate.id)
    true_wfo_valid = False
    snapshot_attempts = ProfessionalAttemptSnapshotRepository(conn)
    if true_wfo is not None:
        try:
            if true_wfo.verdict == "PASS":
                require_authenticated_true_walk_forward_result(
                    conn,
                    campaign_id=campaign.id,
                    candidate_id=candidate.id,
                    attempt_repository=snapshot_attempts,
                )
            elif true_wfo.verdict == "FAIL":
                require_authenticated_true_walk_forward_failure(
                    conn,
                    campaign_id=campaign.id,
                    candidate_id=candidate.id,
                    config=ProfessionalWalkForwardConfig.from_persisted_json(true_wfo.config_json),
                    attempt_repository=snapshot_attempts,
                )
            else:
                raise FoldExecutionError("stored true walk-forward verdict is unsupported")
            true_wfo_valid = True
        except (FoldExecutionError, FoldWindowError, TypeError, ValueError):
            true_wfo_valid = False
    true_wfo_reference = (
        PersistedEvidenceReference(
            record_id=true_wfo.id,
            status=(true_wfo.verdict if true_wfo_valid else "INCONCLUSIVE"),
            sha256=true_wfo.result_sha256,
            recorded_at_utc=true_wfo.recorded_at_utc,
        )
        if true_wfo is not None
        else None
    )
    attempt_repository = ProfessionalAttemptRepository(conn)
    stages = tuple(
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT stage FROM professional_stage_attempts "
            "WHERE candidate_id=? ORDER BY stage",
            (candidate.id,),
        ).fetchall()
    )
    ledgers = tuple(
        attempt_repository.ledger(
            candidate_id=candidate.id, stage=stage, snapshot_only=True
        ) for stage in stages
    )
    attempts = tuple(attempt for ledger in ledgers for attempt in ledger.attempts)
    attempt_by_id = {attempt.attempt_id: attempt for attempt in attempts}
    funnel_evidence_valid = False
    if is_funnel:
        try:
            calibration = FunnelCalibrationRepository(conn)
            outcome = calibration.outcome(candidate.id)
            if outcome is None or outcome.verdict != "PASS":
                raise ValueError("funnel calibration is not passing")
            position = outcome.selected_shortlist_position
            selected = calibration.get_attempt(candidate.id, position)
            winner = (
                None if selected is None
                else attempt_by_id.get(selected.professional_attempt_id)
            )
            if (
                position not in (1, 2)
                or selected is None
                or selected.verdict != "PASS"
                or selected.parameters_json != outcome.selected_parameters_json
                or winner is None
                or winner.stage != "winner-revalidation"
                or winner.shortlist_position != position
                or not winner.evidence_valid
            ):
                raise ValueError("accepted decisive funnel attempt is invalid")
            if position == 2:
                first = calibration.get_attempt(candidate.id, 1)
                first_attempt = (
                    None if first is None
                    else attempt_by_id.get(first.professional_attempt_id)
                )
                if (
                    first is None or first.verdict != "FAIL" or first_attempt is None
                    or first_attempt.stage != "winner-revalidation"
                    or first_attempt.shortlist_position != 1
                    or not first_attempt.evidence_valid
                ):
                    raise ValueError("second funnel choice lacks an authenticated first failure")
            final = FinalOosRepository(conn).active_attempt(
                campaign_id=campaign.id, candidate_id=candidate.id
            )
            if (
                final.attempt_id not in attempt_by_id
                or final.verdict != "PASS"
                or not final.evidence_valid
            ):
                raise ValueError("final OOS attempt is invalid")

            decisive = ExecutionReceiptSnapshot.from_json(winner.receipt_json or "")
            final_receipt = ExecutionReceiptSnapshot.from_json(final.receipt_json or "")
            decisive_identity = json.loads(decisive.reservation_identity_json or "")
            final_identity = json.loads(final_receipt.reservation_identity_json or "")
            if (
                not isinstance(decisive_identity, dict)
                    or not isinstance(final_identity, dict)
                    or final_identity.get("campaign_id") != campaign.campaign_id
                or final_identity.get("requested_parameters_json") != selected.parameters_json
                or final_identity.get("code_sha256") != decisive_identity.get("code_sha256")
                or final_identity.get("requested_profile_sha256")
                != decisive_identity.get("requested_profile_sha256")
            ):
                raise ValueError("final OOS lineage differs from accepted decisive attempt")
            funnel_evidence_valid = True
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            funnel_evidence_valid = False
    attempt_causality: dict[str, PersistedEvidenceReference] = {}
    attempt_causality_repository = CausalityEvidenceRepository(conn)
    attempt_evidence_repository = AttemptCausalityEvidenceRepository(
        conn, attempt_causality_repository._authority
    )
    for record in attempt_evidence_repository.list_for_candidate(candidate.id):
        attempt = attempt_by_id.get(record.attempt_id)
        try:
            if attempt is None:
                raise ValueError("attempt causal evidence is not in the candidate ledger")
            attempt_evidence_repository.require_projectable(
                record=record,
                attempt=attempt,
                campaign_key=campaign.campaign_id,
                candidate_key=candidate.candidate_id,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
        attempt_causality[record.attempt_id] = PersistedEvidenceReference(
            record_id=record.id,
            status=record.verdict,
            sha256=record.evidence_sha256,
            recorded_at_utc=record.recorded_at_utc,
        )
    checkpoints = TrueWalkForwardCheckpointRepository(conn).list_for_candidate(candidate.id)
    summary = ProfessionalApprovalEvidenceRepository(conn).get(candidate.id)
    legacy_staged = {
        "integrity": "LEGACY",
        "selection_total": None,
        "categories": {},
        "validation_counts": {},
        "roots": {},
        "policy": None,
        "shortlist": None,
        "attempts": [],
    }
    try:
        staged_search = StagedOptimizationRepository(conn).lineage_snapshot_storage_safe(
            candidate.id
        )
    except (TypeError, ValueError, json.JSONDecodeError):
        staged_search = {
            **legacy_staged,
            "integrity": "INCONCLUSIVE",
        }
    if staged_search is None:
        staged_search = (
            legacy_staged
            if bound.profile_id is None
            else {**legacy_staged, "integrity": "INCONCLUSIVE"}
        )
    valid_summary = False
    if summary is not None:
        try:
            lineage = json.loads(summary.lineage_json)
            if not isinstance(lineage, dict):
                raise ValueError("professional summary lineage must be an object")
            canonical = json.dumps(lineage, sort_keys=True, separators=(",", ":"))
            named_attempts = {
                item["attempt_id"] for item in lineage.get("attempts", []) if isinstance(item, dict)
            }
            valid_summary = (
                isinstance(lineage, dict)
                and canonical == summary.lineage_json
                and hashlib.sha256(summary.lineage_json.encode()).hexdigest()
                == summary.lineage_sha256
                and lineage.get("candidate_id") == candidate.id
                and lineage.get("schema_version") == 2
                and staged_search.get("integrity") == "PASS"
                and lineage.get("staged_search") == staged_search
                and profile is not None
                and profile.status == "PASS"
                and lineage.get("profile_sha256") == profile.profile_sha256
                and causal_reference is not None
                and causal_reference.status == "PASS"
                and lineage.get("causal_evidence_sha256") == causal_reference.sha256
                and true_wfo_reference is not None
                and true_wfo_reference.status == "PASS"
                and lineage.get("true_walk_forward_result_sha256")
                == true_wfo_reference.sha256
                and all(attempt.evidence_valid for attempt in attempts)
                and named_attempts == {attempt.attempt_id for attempt in attempts}
            )
            # Funnel approvals have a persisted canonical policy and an
            # authoritative Model4 revalidation/final-OOS chain. Their
            # summary predates the legacy staged/true-WFO projection shape,
            # so validate that chain directly without weakening the legacy
            # branch above.
            if is_funnel and funnel_evidence_valid:
                # Schema 3 requires authenticated passing causal evidence. Check
                # the optional projection before dereferencing its digest: absent,
                # tampered, and inconclusive evidence is a dossier blocker, not a
                # projection crash or a passing lineage.
                causal_reference = _require_passing_causal_reference(causal_reference)
                # Schema 3 is a distinct, complete funnel dossier contract. Do
                # not accept a schema-2-shaped subset merely because the live
                # rows pass: every emitted binding must name this Model4 lineage.
                authority = CandidateCausalAuthorityRepository(conn).require(candidate.id)
                promotion = conn.execute(
                    "SELECT promotion_sha256 FROM staged_promotions WHERE candidate_id=?",
                    (candidate.id,),
                ).fetchone()
                selection = conn.execute(
                    "SELECT result_json,result_sha256 FROM staged_selection_results "
                    "WHERE candidate_id=?",
                    (candidate.id,),
                ).fetchone()
                if promotion is None or selection is None:
                    raise ValueError("funnel staged-selection authority is absent")
                selection_document = json.loads(selection[0])
                expected_staged_search = {
                    "integrity": "PASS",
                    "kind": "MODEL1_SELECTION",
                    "promotion_sha256": selection_document["promotion_sha256"],
                    "selection_root_sha256": selection_document["selection_root_sha256"],
                    "result_sha256": hashlib.sha256(selection[0].encode()).hexdigest(),
                }
                if (
                    selection_document["promotion_sha256"] != promotion[0]
                    or expected_staged_search["result_sha256"] != selection[1]
                ):
                    raise ValueError("funnel staged-selection authority drifted")
                selected_position = calibration.outcome(candidate.id).selected_shortlist_position
                assert selected_position in (1, 2)
                expected_attempt_ids = [
                    calibration.get_attempt(candidate.id, position).professional_attempt_id
                    for position in range(1, selected_position + 1)
                ]
                from rtb.storage.campaigns import CampaignTrueWalkForwardConfigRepository

                wfo_pin = CampaignTrueWalkForwardConfigRepository(conn).get(campaign.id)
                funnel_wfo = bool(wfo_pin and json.loads(wfo_pin.config_json).get("funnel_stage"))
                if funnel_wfo:
                    if (true_wfo_reference is None or true_wfo_reference.status != "PASS"
                            or true_wfo is None or true_wfo.config_json != wfo_pin.config_json
                            or lineage.get("true_walk_forward_result_sha256")
                            != true_wfo_reference.sha256
                            or lineage.get("true_walk_forward_pin_sha256")
                            != hashlib.sha256(wfo_pin.config_json.encode()).hexdigest()
                            or json.loads(summary.policy_json).get("true_walk_forward")
                            != json.loads(wfo_pin.config_json)):
                        raise ValueError("funnel true walk-forward lineage is incomplete")
                    expected_attempt_ids.extend(row[0] for row in conn.execute(
                        "SELECT attempt_id FROM professional_stage_attempts "
                        "WHERE candidate_id=? AND stage LIKE 'wfo-%' "
                        "ORDER BY stage,ordinal,attempt_id", (candidate.id,),
                    ))
                expected_attempt_ids.append(final.attempt_id)
                expected_attempts = []
                for attempt_id in expected_attempt_ids:
                    attempt = attempt_by_id.get(attempt_id)
                    if (
                        attempt is None
                        or attempt.outcome_json is None
                        or attempt.receipt_sha256 is None
                    ):
                        raise ValueError("funnel approval attempt is incomplete")
                    expected_attempts.append({
                        "attempt_id": attempt.attempt_id,
                        "identity_sha256": hashlib.sha256(
                            attempt.identity_json.encode()
                        ).hexdigest(),
                        "ordinal": attempt.ordinal,
                        "outcome_sha256": hashlib.sha256(attempt.outcome_json.encode()).hexdigest(),
                        "receipt_sha256": attempt.receipt_sha256,
                        "stage": attempt.stage,
                    })
                gate_rows = (
                    MonteCarloResultRepository(conn).get(candidate.id),
                    oos,
                    SensitivityResultRepository(conn).get(candidate.id),
                    WalkForwardResultRepository(conn).get(candidate.id),
                )
                if any(row is None for row in gate_rows):
                    raise ValueError("funnel gate evidence is incomplete")
                gate_row_ids = dict(zip(
                    ("monte_carlo", "oos", "sensitivity", "walk_forward"),
                    (row.id for row in gate_rows),
                    strict=True,
                ))
                expected_keys = {
                    "attempts", "campaign_id", "campaign_key", "candidate_id", "candidate_key",
                    "causal_authority_sha256", "causal_evidence_sha256", "code_sha256", "domain",
                    "legacy_gate_row_ids", "profile_sha256", "runtime_profile_sha256",
                    "schema_version", "staged_search", "funnel_calibration",
                }
                if funnel_wfo:
                    expected_keys.update({"true_walk_forward_result_sha256",
                                          "true_walk_forward_pin_sha256"})
                valid_summary = (
                    set(lineage) == expected_keys
                    and canonical == summary.lineage_json
                    and hashlib.sha256(summary.lineage_json.encode()).hexdigest()
                    == summary.lineage_sha256
                    and lineage["schema_version"] == 3
                    and lineage["domain"] == "rtb.professional-approval-lineage"
                    and lineage["campaign_id"] == campaign.id
                    and lineage["campaign_key"] == campaign.campaign_id
                    and lineage["candidate_id"] == candidate.id
                    and lineage["candidate_key"] == candidate.candidate_id
                    and lineage["code_sha256"] == authority.code_sha256
                    and lineage["profile_sha256"] == authority.campaign_profile_sha256
                    and lineage["runtime_profile_sha256"] == authority.runtime_profile_sha256
                    and decisive_identity["candidate_id"] == candidate.candidate_id
                    and decisive_identity["campaign_id"] == campaign.campaign_id
                    and decisive_identity["code_sha256"] == authority.code_sha256
                    and decisive_identity["requested_profile_sha256"]
                    == authority.runtime_profile_sha256
                    and final_identity["candidate_id"] == candidate.candidate_id
                    and final_identity["campaign_id"] == campaign.campaign_id
                    and final_identity["code_sha256"] == authority.code_sha256
                    and final_identity["requested_profile_sha256"]
                    == authority.runtime_profile_sha256
                    and lineage["causal_authority_sha256"] == authority.authority_sha256
                    and lineage["causal_evidence_sha256"] == causal_reference.sha256
                    and lineage["funnel_calibration"] == "PASS"
                    and lineage["legacy_gate_row_ids"] == gate_row_ids
                    and lineage["staged_search"] == expected_staged_search
                    and lineage["attempts"] == expected_attempts
                    and all(attempt.evidence_valid for attempt in attempts)
                )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            valid_summary = False
    integrity = (
        "PASS"
        if valid_summary
        else "LEGACY"
        if summary is None and bound.profile_id is None
        else "INCONCLUSIVE"
    )
    selection_total = staged_search.get("selection_total")
    ledger_total = sum(ledger.total_search_cost for ledger in ledgers)
    # A partial staged projection can truthfully have zero dispatches while
    # persisted professional ledger attempts already carry search cost.  Never
    # let that empty projection erase the durable ledger fallback.
    total_search_cost = (
        selection_total
        if isinstance(selection_total, int) and (selection_total > 0 or ledger_total == 0)
        else ledger_total
    )
    from rtb.oos_outcome_explanation import explain_oos_decision

    explanation = explain_oos_decision(oos.metrics_json) if oos else None
    if candidate.state == "CANDIDATE_POSITIVE_INCONCLUSIVE":
        # Only the new terminal outcome gets new guidance; every existing state
        # keeps its prior wording byte for byte.
        next_action = (explanation.reason_es if explanation else None) or "Positivo no concluyente"
    elif integrity == "PASS" and candidate.state == "APPROVED_FOR_DEMO":
        next_action = "Review approved package and reproducibility lineage."
    elif integrity == "PASS":
        next_action = f"Resume the standard driver from {candidate.state}."
    else:
        next_action = "Resolve professional evidence blockers, then resume the standard driver."
    oos_status = (
        "POSITIVE_INCONCLUSIVE" if explanation and explanation.positive_inconclusive
        else "PASS" if getattr(oos, "passed", False) else "FAIL" if oos else "NOT_SPENT"
    )
    return ProfessionalEvidenceProjection(
        integrity=integrity,
        next_action=next_action,
        oos_status=oos_status,
        profile=profile,
        causality=causal_reference,
        true_walk_forward=true_wfo_reference,
        total_search_cost=total_search_cost,
        staged_search=StagedSearchCostProjection.model_validate(staged_search),
        funnel_search_cost=(
            StagedOptimizationRepository(conn).funnel_search_cost(candidate.id)
            if is_funnel else None
        ),
        attempts=[
            ProfessionalAttemptProjection(
                attempt_id=item.attempt_id,
                stage=item.stage,
                ordinal=item.ordinal,
                state=item.state,
                verdict=item.verdict,
                receipt_sha256=item.receipt_sha256,
                evidence_valid=item.evidence_valid,
                dispatched_at_utc=item.dispatched_at_utc,
                committed_at_utc=item.committed_at_utc,
                causality=attempt_causality.get(item.attempt_id),
            )
            for item in attempts
        ],
        walk_forward_checkpoints=[
            WalkForwardCheckpointProjection(
                kind=item.kind,
                fold_index=item.fold_index,
                ordinal=item.ordinal,
                payload=item.payload,
                payload_sha256=item.payload_sha256,
            )
            for item in checkpoints
        ],
        summary_lineage_sha256=summary.lineage_sha256 if summary is not None else None,
    )


def _candidate_role_snapshots(
    conn: sqlite3.Connection, candidate: Candidate
) -> RoleSnapshotsProjection | None:
    """The three run roles of ONE candidate, scoped by THAT candidate's own record.

    The numeric row reference and the public slug are read TOGETHER off the candidate
    row this request was already resolved against -- never off the request path, and
    never one re-derived from the other -- so the retained-extension read model can
    never be asked about a pair the database does not itself assert. The reader
    validates that pair again from its own `candidates` row before matching an
    association, so a substituted or unchecked pair stops at an explicit absence
    instead of being served another candidate's extension.

    SELECT-only and additive, like every other read this route composes: it opens no
    artifact, dispatches nothing, and reports a missing extension as absent.
    """
    if not isinstance(candidate.id, int) or not candidate.candidate_id:
        return None
    return RoleSnapshotsProjection.model_validate(
        candidate_role_snapshots(
            conn,
            candidate_db_id=candidate.id,
            candidate_public_id=candidate.candidate_id,
        )
    )


def _monte_carlo_rule(pinned: object) -> list[ThresholdProjection] | None:
    """The Monte Carlo rule the campaign's own pin evidences (T8).

    `None` only for a genuine legacy pin (an object without `risk_policy`), which
    keeps the legacy DD/P90 description. A declared policy yields its own limits.
    No pin, or a policy whose limits cannot be read, yields `[]`: missing rule
    evidence never becomes a claimed enforced rule. Validation stays with
    admission and the gate; this only describes the stored declaration.
    """
    if not isinstance(pinned, dict):
        return []
    if "risk_policy" not in pinned:
        return None
    policy = pinned["risk_policy"]

    def number(key: str) -> float | None:
        value = policy.get(key) if isinstance(policy, dict) else None
        return float(value) if isinstance(value, int | float) and not isinstance(
            value, bool
        ) else None

    budget, percentile, minimum = (
        number("max_drawdown_pct"), number("drawdown_percentile"), number("min_profit_p10_pct")
    )
    if budget is None or percentile is None or minimum is None:
        return []
    capital = "% of initial capital"
    rules = [
        ThresholdProjection(
            label=f"Enforced: simulated dd_p{percentile:g} ≤ declared drawdown budget",
            value=budget, unit=capital,
        ),
        ThresholdProjection(
            label="Enforced: simulated P10 net profit ≥ declared minimum",
            value=minimum, unit=capital,
        ),
    ]
    if policy.get("ruin_enabled") is True:
        critical, frequency = number("ruin_critical_loss_pct"), number("ruin_max_frequency_pct")
        if critical is None or frequency is None:
            return []
        rules.append(ThresholdProjection(
            label=(
                f"Enforced: simulated ruin frequency (loss of {critical:g}% of initial "
                "capital) ≤ declared maximum"
            ),
            value=frequency, unit="% of simulations",
        ))
    return rules


def _candidate_dossier(
    conn: sqlite3.Connection, candidate: Candidate, campaign: Campaign
) -> CandidateDossierResponse:
    from rtb.storage.evidence import (
        OptimizationTrialRepository,
        ProfessionalApprovalEvidenceRepository,
    )

    # Kept beside the routes so every endpoint composes the identical,
    # SELECT-only evidence set.
    design_repo = StrategyDesignRepository(conn)
    oos = OOSResultRepository(conn).get(candidate.campaign_id)
    if oos is not None and oos.candidate_id != candidate.id:
        oos = None
    bound = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    thresholds: dict[str, list[ThresholdProjection]] = {}
    if bound is not None:
        configs = {
            "optimization": json.loads(bound.optimization_json),
            "walk_forward": json.loads(bound.walk_forward_json),
            "sensitivity": json.loads(bound.sensitivity_json),
            "monte_carlo": json.loads(bound.monte_carlo_json),
        }
        definitions = {
            "optimization": (("min_trades_per_point", "Minimum trades per point", "trades"),),
            "walk_forward": (
                ("min_profitable_fold_fraction", "Minimum profitable fold fraction", "fraction"),
                ("max_fold_profit_share", "Maximum fold profit share", "fraction"),
            ),
            "sensitivity": (
                ("min_robust_point_fraction", "Minimum robust point fraction", "fraction"),
            ),
        }
        for stage, fields in definitions.items():
            thresholds[stage] = [
                ThresholdProjection(label=label, value=configs[stage][key], unit=unit)
                for key, label, unit in fields
                if configs[stage].get(key) is not None
            ]
    monte_carlo_rule = _monte_carlo_rule(configs["monte_carlo"] if bound is not None else None)
    if monte_carlo_rule:
        thresholds["monte_carlo"] = monte_carlo_rule
    in_sample_id = CandidateBacktestRepository(conn).get(candidate.id, "in-sample")
    dossier = candidate_dossier(
        candidate=candidate,
        campaign_public_id=campaign.campaign_id,
        design=design_repo.get_by_candidate(candidate.id),
        transitions=TransitionLogRepository(conn).list_for_candidate(candidate.id),
        optimization=OptimizationResultRepository(conn).list_for_candidate(candidate.id),
        in_sample=(
            BacktestRepository(conn).get(in_sample_id) if in_sample_id is not None else None
        ),
        oos=oos,
        walk_forward=WalkForwardResultRepository(conn).get(candidate.id),
        sensitivity=SensitivityResultRepository(conn).get(candidate.id),
        monte_carlo=MonteCarloResultRepository(conn).get(candidate.id),
        thresholds_by_stage=thresholds,
        monte_carlo_legacy_rule=monte_carlo_rule is None,
        professional=ProfessionalApprovalEvidenceRepository(conn).get(candidate.id),
        professional_evidence=_professional_evidence_projection(
            conn, campaign=campaign, candidate=candidate, oos=oos
        ),
        trials=OptimizationTrialRepository(conn).list_for_candidate(candidate.id),
        has_execution_profile=(
            conn.execute(
                "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?",
                (campaign.id,),
            ).fetchone()
            is not None
        ),
        screening=ScreeningRepository(conn).get(candidate.id),
        screening_opt_in=campaign.screening_opt_in,
        role_snapshots=_candidate_role_snapshots(conn, candidate),
        funnel_calibration=(
            FunnelCalibrationRepository(conn).summary(ExecutionFidelityRepository(conn).require(campaign.id))
            if conn.execute(
                "SELECT 1 FROM campaign_execution_fidelity_policies WHERE campaign_id=?",
                (campaign.id,),
            ).fetchone() is not None
            else None
        ),
    )
    fields = _candidate_outcome_fields(conn, candidate)
    return dossier.model_copy(update={
        **fields, "candidate": dossier.candidate.model_copy(update=fields),
    })


def _comparison_metrics(dossier: CandidateDossierResponse) -> list[MetricProjection]:
    available = {metric.label: metric for stage in dossier.timeline for metric in stage.metrics}
    columns = (
        "Highest observed objective score",
        "Net profit",
        "Profit factor",
        "Maximum drawdown",
        "Trades",
        "Profitable folds",
        "Robust neighboring points",
        "Risk of ruin",
    )
    return [
        available.get(label)
        or MetricProjection(
            label=label,
            provenance="persisted_evidence",
            unavailable_reason="This candidate has no comparable persisted value.",
        )
        for label in columns
    ]


def _unavailable_comparison_metrics(reason: str) -> list[MetricProjection]:
    return [
        MetricProjection(
            label=label,
            provenance="strategy_designs",
            unavailable_reason=reason,
        )
        for label in (
            "Highest observed objective score",
            "Net profit",
            "Profit factor",
            "Maximum drawdown",
            "Trades",
            "Profitable folds",
            "Robust neighboring points",
            "Risk of ruin",
        )
    ]


@router.get("/candidates/{candidate_id}/dossier", response_model=CandidateDossierResponse)
def get_candidate_dossier(
    candidate_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> CandidateDossierResponse:
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
        campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc
    return _candidate_dossier(conn, candidate, campaign)


@router.get("/designs/{design_id}/dossier", response_model=DesignDossierResponse)
def get_design_dossier(
    design_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> DesignDossierResponse:
    design = StrategyDesignRepository(conn).get(design_id)
    if design is None:
        raise HTTPException(status_code=404, detail="Not found")
    campaign = CampaignRepository(conn).get_by_row_id(design.campaign_id)
    candidate_id = None
    if design.candidate_id is not None:
        candidate_id = next(
            (
                candidate.candidate_id
                for candidate in CandidateRepository(conn).list_candidates_for_campaign(campaign.id)
                if candidate.id == design.candidate_id
            ),
            None,
        )
    return design_dossier(
        design=design,
        campaign_public_id=campaign.campaign_id,
        candidate_public_id=candidate_id,
    )


@router.get("/campaigns/{campaign_id}/comparison", response_model=CampaignComparisonResponse)
def get_campaign_comparison(
    campaign_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> CampaignComparisonResponse:
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc
    candidates = CandidateRepository(conn).list_candidates_for_campaign(campaign.id)
    by_id = {candidate.id: candidate for candidate in candidates}
    rows: list[ComparisonRow] = []
    included: set[int] = set()
    for design in StrategyDesignRepository(conn).list_for_campaign(campaign.id):
        candidate = by_id.get(design.candidate_id) if design.candidate_id is not None else None
        if candidate is None:
            dossier = design_dossier(
                design=design,
                campaign_public_id=campaign.campaign_id,
                candidate_public_id=None,
            )
            rows.append(
                ComparisonRow(
                    design_id=design.design_id,
                    outcome=dossier.outcome,
                    reason=dossier.outcome_reason,
                    metrics=_unavailable_comparison_metrics(
                        "No candidate was minted for this design."
                    ),
                    report_slugs=[design.design_id],
                )
            )
            continue
        included.add(candidate.id)
        dossier = _candidate_dossier(conn, candidate, campaign)
        rows.append(
            ComparisonRow(
                design_id=design.design_id,
                candidate_id=candidate.candidate_id,
                outcome=dossier.outcome,
                reason=dossier.outcome_reason,
                metrics=_comparison_metrics(dossier),
                report_slugs=dossier.report_slugs,
            )
        )
    for candidate in candidates:
        if candidate.id in included:
            continue
        dossier = _candidate_dossier(conn, candidate, campaign)
        rows.append(
            ComparisonRow(
                candidate_id=candidate.candidate_id,
                outcome=dossier.outcome,
                reason=dossier.outcome_reason,
                metrics=_comparison_metrics(dossier),
                report_slugs=dossier.report_slugs,
            )
        )
    return CampaignComparisonResponse(campaign_id=campaign.campaign_id, rows=rows)
