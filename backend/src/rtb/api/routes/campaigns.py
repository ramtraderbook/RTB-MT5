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

import json
import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from rtb.api.deps import get_conn, get_settings
from rtb.api.errors import not_found_from_key_error
from rtb.api.models import (
    CampaignComparisonResponse,
    CampaignCreateRequest,
    CampaignResponse,
    CandidateDetailResponse,
    CandidateDossierResponse,
    CandidateResponse,
    ComparisonRow,
    DesignDossierResponse,
    MetricProjection,
    MonteCarloResultResponse,
    MonteCarloVisualizationResponse,
    OOSResultResponse,
    OptimizationResultResponse,
    SensitivityResultResponse,
    ThresholdProjection,
    WalkForwardResultResponse,
)
from rtb.api.projections import (
    candidate_dossier,
    design_dossier,
    monte_carlo_visualization,
)
from rtb.campaign_schema import campaign_creation_schema
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    Candidate,
    CandidateBacktestRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    MonteCarloVisualizationArtifactRepository,
    OOSResultRepository,
    OptimizationResultRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.storage.evidence import (
    OptimizationTrialRepository,
    ProfessionalApprovalEvidenceRepository,
)
from rtb.storage.repositories import BacktestRepository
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
    settings: object = Depends(get_settings),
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
        campaign = CampaignRepository(conn).create(
            campaign_id=request.campaign_id,
            spec_json=json.dumps(_spec_with_instrument(request), sort_keys=True),
            limits=request.limits,
            train_start_utc=request.train_start_utc,
            train_end_utc=request.train_end_utc,
            validation_start_utc=request.validation_start_utc,
            validation_end_utc=request.validation_end_utc,
            oos_start_utc=request.oos_start_utc,
            oos_end_utc=request.oos_end_utc,
            created_at_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            robustness_config=request.robustness_config.to_canonical_json(),
            execution_profile=request.execution_profile.to_storage_input(),
        )
    except sqlite3.IntegrityError as exc:
        # Server-side only -- the client-facing 409 detail stays the
        # generic literal below, but the real constraint text is what an
        # operator needs to tell a genuine duplicate `campaign_id` apart
        # from any other `sqlite3.IntegrityError` (e.g. a write-once
        # trigger abort) this call could otherwise also raise.
        logger.warning(
            "POST /campaigns campaign_id=%r -> 409 IntegrityError: %s",
            request.campaign_id,
            exc,
        )
        raise HTTPException(status_code=409, detail=_CAMPAIGN_ALREADY_EXISTS_DETAIL) from exc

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
    activated = _activate_or_log(settings, campaign)
    return CampaignResponse.from_campaign(campaign, activated=activated)


def _spec_with_instrument(request: CampaignCreateRequest) -> dict[str, object]:
    """The declared spec, with `symbol`/`timeframe` folded in when the
    request named them separately.

    MERGED RATHER THAN STORED APART, because `spec` is where every
    campaign already on this machine carries them and a second home would
    make two places to look. The explicit field WINS over a colliding key
    in the free-form spec: it is the one the form presents and the one a
    reader would assume authoritative.
    """
    spec = dict(request.spec)
    for field, value in (("symbol", request.symbol), ("timeframe", request.timeframe)):
        if not value:
            continue
        declared = spec.get(field)
        if declared is not None and declared != value:
            # REFUSED, NOT RESOLVED. `spec_json` is write-once and there
            # is no rename path anywhere in `rtb.storage`, so silently
            # keeping one of two contradicting declarations records a
            # disagreement permanently. `python -m rtb.reporting
            # robustness` sets the precedent this follows: it refuses
            # rather than renders when two records of the same fact
            # disagree. Nothing legitimate is lost -- an honest request
            # has the two agreeing or names the field once.
            raise HTTPException(
                status_code=422,
                detail=(
                    f"{field} is declared twice and the two disagree: "
                    f"{field}={value!r} and spec[{field!r}]={declared!r}. "
                    "spec_json is write-once, so name it once."
                ),
            )
        spec[field] = value
    return spec


def _activate_or_log(settings: object, campaign: Campaign) -> bool:
    """Make `campaign` the active research binding. Never raises.

    The campaign row is already committed when this runs, so every
    failure here costs a convenience and nothing else -- refusing the
    creation because a config file could not be written would be the
    tail wagging the dog. Logged rather than swallowed silently, and
    reported in the response so the operator is never told a campaign is
    active when it is not.

    `ActiveBindingError` IS IN THE TUPLE, and a first version omitted it
    while claiming "never raises". `write_binding` round-trips what it
    wrote through the reader, which raises exactly that -- so an
    already-committed campaign could have come back as an unhandled 500,
    telling the client the creation failed for a campaign that exists and
    turning the retry into a 409.
    """
    from rtb.research_binding import (
        ActiveBindingError,
        CampaignBindingError,
        binding_for_campaign,
        write_binding,
    )

    try:
        values = binding_for_campaign(
            campaign_id=campaign.campaign_id,
            spec_json=campaign.spec_json,
            train_start_utc=campaign.train_start_utc,
            train_end_utc=campaign.train_end_utc,
            oos_start_utc=campaign.oos_start_utc,
            staging_root=str(settings.staging_root),  # type: ignore[attr-defined]
        )
        write_binding(Path(str(settings.research_binding_path)), values)  # type: ignore[attr-defined]
    except (ActiveBindingError, CampaignBindingError, OSError, ValueError) as error:
        logger.warning(
            "POST /campaigns campaign_id=%r created, but the research binding was not updated: %s",
            campaign.campaign_id,
            error,
        )
        return False
    return True


@router.get("/campaigns", response_model=list[CampaignResponse])
def list_campaigns(conn: sqlite3.Connection = Depends(get_conn)) -> list[CampaignResponse]:
    campaigns = CampaignRepository(conn).list_campaigns()
    return [CampaignResponse.from_campaign(campaign) for campaign in campaigns]


@router.get("/campaigns/{campaign_id}", response_model=CampaignResponse)
def get_campaign(
    campaign_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> CampaignResponse:
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc
    return CampaignResponse.from_campaign(campaign)


@router.get("/campaigns/{campaign_id}/candidates", response_model=list[CandidateResponse])
def list_campaign_candidates(
    campaign_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> list[CandidateResponse]:
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as exc:
        raise not_found_from_key_error(exc) from exc
    candidates = CandidateRepository(conn).list_candidates_for_campaign(campaign.id)
    return [CandidateResponse.from_candidate(candidate) for candidate in candidates]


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

    base = CandidateResponse.from_candidate(candidate)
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


def _candidate_dossier(
    conn: sqlite3.Connection, candidate: Candidate, campaign: Campaign
) -> CandidateDossierResponse:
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
    in_sample_id = CandidateBacktestRepository(conn).get(candidate.id, "in-sample")
    return candidate_dossier(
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
        professional=ProfessionalApprovalEvidenceRepository(conn).get(candidate.id),
        trials=OptimizationTrialRepository(conn).list_for_candidate(candidate.id),
        has_execution_profile=(
            conn.execute(
                "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?",
                (campaign.id,),
            ).fetchone() is not None
        ),
    )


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
