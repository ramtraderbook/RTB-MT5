"""Immutable, publish-once-at-a-time authority for a research MCP session."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TypeVar

from rtb.campaign.usage import make_usage_fn
from rtb.flow.adapters import make_real_compile_fn, make_real_diagnostic_fn, make_real_smoke_fn
from rtb.flow.authoring import AuthoringWorkspace
from rtb.flow.deps import CompileProjectFn, DiagnosticBacktestFn, SmokeBacktestFn
from rtb.flow.generation import DEFAULT_WORKSPACE_ROOT
from rtb.flow.verification import VerificationDeps, VerificationWorkspace
from rtb.mcp.authoring import AuthoringContext
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.requests import ResearchRequestContext
from rtb.mcp.strategy_library import StrategyLibraryContext
from rtb.mcp.verification import VerificationContext
from rtb.research_binding import binding_for_campaign
from rtb.storage.campaigns import Campaign, ExecutionProfileRepository
from rtb.storage.strategy_library import StrategyLibraryArtifactStore
from rtb.strategy_library import StrategyLibraryPublicationService
from rtb.strategy_library.authored_revisions import prepare_authored_revision
from rtb.strategy_library.authority import DurableVersionAuthority
from rtb.strategy_library.origins import register_origin_workspace
from rtb.strategy_library.post_mint_validation import (
    PostMintValidationContext,
    PostMintValidationService,
)
from rtb.tester.guard import ApprovedTarget

DEFAULT_STRATEGY_LIBRARY_ROOT = DEFAULT_WORKSPACE_ROOT.parent / "strategy-library"
"""Where the library's content-addressed source blobs live by default.

APPLICATION state, under `backend/var/`, exactly like the generation root it
sits beside -- never a caller's argument (the library tool accepts no path at
all) and never a user-configured location. `ResearchSessionInfrastructure`
carries it so a composition root can choose another application-owned root;
the default is resolved here, once, rather than in the handler that writes.
"""


@dataclass(frozen=True, slots=True)
class ResearchSessionInfrastructure:
    """Process-lifetime dependencies that are deliberately never rebound."""

    conn: sqlite3.Connection
    approved: ApprovedTarget
    binding_path: Path
    workspace_root: Path
    kernel_root: Path
    report_base_url: str
    reports_enabled: bool
    now_fn: Callable[[], str]
    library_artifact_root: Path = DEFAULT_STRATEGY_LIBRARY_ROOT
    compile_factory: Callable[..., CompileProjectFn] = make_real_compile_fn
    smoke_factory: Callable[..., SmokeBacktestFn] = make_real_smoke_fn
    diagnostic_factory: Callable[..., DiagnosticBacktestFn] = make_real_diagnostic_fn


@dataclass(frozen=True, slots=True)
class ResearchBindingValues:
    """Validated values derived exclusively from one campaign binding."""

    campaign_id: str
    symbol: str
    period: str
    from_date: str
    to_date: str
    min_trades: int
    staging_root: str

    def as_file_values(self) -> dict[str, object]:
        return {
            "campaign_id": self.campaign_id,
            "symbol": self.symbol,
            "period": self.period,
            "from_date": self.from_date,
            "to_date": self.to_date,
            "min_trades": self.min_trades,
            "staging_root": self.staging_root,
        }


@dataclass(frozen=True, slots=True)
class LiveResearchSession:
    """All campaign-coupled authority that must change as one bundle."""

    binding: BoundCampaign
    values: ResearchBindingValues
    authoring_context: AuthoringContext
    request_context: ResearchRequestContext
    verification_context: VerificationContext
    compile_fn: CompileProjectFn
    smoke_fn: SmokeBacktestFn
    diagnostic_fn: DiagnosticBacktestFn
    verification_deps: VerificationDeps
    report_sink: object | None
    run_identity: object | None
    strategy_library_context: StrategyLibraryContext | None = None
    """This campaign's library publication authority. `None` only for a bundle
    assembled by a composition that supplied none; `rtb.mcp.server` then refuses
    the library tool with `StrategyLibraryContextMissingError` instead of
    writing through an absent context. `build_live_research_session()`
    always fills it, so every rebind re-points it at the new campaign.

    The same bundle's `verification_context` carries a `smoke_evidence_sink`
    built from the SAME service (work unit T3.1), so a rebind re-points the
    smoke-evidence seam too: a `run_smoke` dispatched after a `bind_campaign`
    records its observation against the campaign the design actually belongs to.
    """


T = TypeVar("T")


class LiveResearchSessionRef[T]:
    """The only mutable live-session location; publication is one assignment."""

    def __init__(self, initial: T) -> None:
        self._current = initial

    def current(self) -> T:
        return self._current

    def publish(self, candidate: T) -> None:
        self._current = candidate


def persist_then_publish[T](
    reference: LiveResearchSessionRef[T], path: Path, candidate: T
) -> None:
    """Persist a complete binding before the sole non-failing publication."""
    values = candidate.values if isinstance(candidate, LiveResearchSession) else candidate
    if not isinstance(values, ResearchBindingValues):
        raise TypeError("candidate must carry ResearchBindingValues")
    from rtb.research_binding import write_binding

    write_binding(path, values.as_file_values())
    reference.publish(candidate)


def build_live_research_session(
    infrastructure: ResearchSessionInfrastructure,
    campaign: Campaign,
    *,
    min_trades: int,
    staging_root: str,
    startup_values: ResearchBindingValues | None = None,
) -> LiveResearchSession:
    """Construct a complete validated bundle before anything can publish it."""
    if startup_values is None:
        file_values = binding_for_campaign(
            campaign_id=campaign.campaign_id,
            spec_json=campaign.spec_json,
            train_start_utc=campaign.train_start_utc,
            train_end_utc=campaign.train_end_utc,
            oos_start_utc=campaign.oos_start_utc,
            staging_root=staging_root,
            min_trades=min_trades,
        )
        values = ResearchBindingValues(
            campaign_id=str(file_values["campaign_id"]),
            symbol=str(file_values["symbol"]),
            period=str(file_values["period"]),
            from_date=str(file_values["from_date"]),
            to_date=str(file_values["to_date"]),
            min_trades=int(file_values["min_trades"]),
            staging_root=str(file_values["staging_root"]),
        )
    else:
        values = startup_values
    if date.fromisoformat(values.to_date) < date.fromisoformat(values.from_date):
        raise ValueError("campaign binding leaves an empty evidence window")

    report_sink: object | None = None
    run_identity: object | None = None
    if infrastructure.reports_enabled:
        from rtb.reporting import ReportWriter, RunIdentity
        from rtb.reporting.assets import load_page_assets

        load_page_assets("backtest")
        report_sink = ReportWriter(public_base_url=infrastructure.report_base_url)
        run_identity = RunIdentity(
            symbol=values.symbol,
            period=values.period,
            campaign_id=values.campaign_id,
            window_from=values.from_date,
            window_to=values.to_date,
        )

    # Binding creates a new session bundle, so resolve its profile at this
    # boundary rather than retaining the startup campaign's deposit.
    # Prove optional custody absence before the legacy deposit resolver can
    # swallow a database fault. Uncertain projection is never nonpending authority.
    authority = _authoring_pending_authority_for_campaign(infrastructure.conn, campaign)
    deposit = _authoring_deposit_for_campaign(infrastructure.conn, campaign)
    authoring_deposit = {"deposit": deposit} if deposit is not None else {}
    if authority is not None:
        authoring_deposit["pending_registry_authority"] = authority
    compile_fn = infrastructure.compile_factory(infrastructure.approved, values.staging_root)
    smoke_fn = infrastructure.smoke_factory(
        infrastructure.approved,
        symbol=values.symbol,
        period=values.period,
        from_date=date.fromisoformat(values.from_date),
        to_date=date.fromisoformat(values.to_date),
        min_trades=values.min_trades,
        report_sink=report_sink,
        report_identity=run_identity,
        **authoring_deposit,
    )
    diagnostic_fn = infrastructure.diagnostic_factory(
        infrastructure.approved,
        symbol=values.symbol,
        period=values.period,
        from_date=date.fromisoformat(values.from_date),
        to_date=date.fromisoformat(values.to_date),
        report_sink=report_sink,
        report_identity=run_identity,
        **authoring_deposit,
    )
    binding = BoundCampaign(row_id=campaign.id, public_id=campaign.campaign_id)
    deps = VerificationDeps(
        compile_fn=compile_fn, smoke_fn=smoke_fn, diagnostic_backtest_fn=diagnostic_fn
    )
    # ONE service per session bundle, built from the APPLICATION's artifact root
    # and this bundle's campaign. The post-mint sink is failure-isolated inside
    # `freeze_and_mint`, so a publication fault can never turn a committed mint
    # into a reported failure, and the same service backs the explicit
    # `register_strategy_version` retry that completes the registration without
    # minting anything again.
    #
    # The SAME service backs the native smoke seam (work unit T3.1), on the same
    # terms: `run_smoke` persists what it OBSERVED, and a fault there never turns
    # a completed smoke run into a failed tool call. The clock is closed over at
    # THIS boundary rather than carried into `rtb.flow`, which owns no wall clock
    # by contract -- and closing it over here is what makes the recorded moment
    # the moment the run finished.
    #
    # The SAME service retains every publication and native smoke phase in the
    # program-owned durable version authority on the same library root (T4b1b),
    # signed through the configured evidence-authority policy (`authority=None`).
    durable_authority = DurableVersionAuthority(infrastructure.library_artifact_root)
    library = StrategyLibraryPublicationService(
        conn=infrastructure.conn,
        artifacts=StrategyLibraryArtifactStore(infrastructure.library_artifact_root),
        workspace_root=infrastructure.workspace_root,
        kernel_root=infrastructure.kernel_root,
        durable_authority=durable_authority,
    )
    return LiveResearchSession(
        binding=binding,
        values=values,
        authoring_context=AuthoringContext(
            workspace=AuthoringWorkspace(
                conn=infrastructure.conn,
                workspace_root=infrastructure.workspace_root,
                kernel_root=infrastructure.kernel_root,
            ),
            now_fn=infrastructure.now_fn,
            campaign=binding,
            prepare_authored_revision=lambda design_id, campaign_id, declaration: (
                prepare_authored_revision(
                    infrastructure.conn, design_id=design_id, campaign_id=campaign_id,
                    declaration=declaration, artifact_root=infrastructure.library_artifact_root,
                    kernel_root=infrastructure.kernel_root, durable_authority=durable_authority,
                )
            ),
            after_source_write=lambda: register_origin_workspace(
                conn=infrastructure.conn,
                artifact_root=infrastructure.library_artifact_root,
                workspace_root=infrastructure.workspace_root,
            ),
        ),
        request_context=ResearchRequestContext(
            conn=infrastructure.conn, now_fn=infrastructure.now_fn, campaign=binding
        ),
        verification_context=VerificationContext(
            workspace=VerificationWorkspace(
                conn=infrastructure.conn,
                workspace_root=infrastructure.workspace_root,
                kernel_root=infrastructure.kernel_root,
            ),
            deps=deps,
            now_fn=infrastructure.now_fn,
            usage_fn=make_usage_fn(infrastructure.conn),
            campaign=binding,
            post_mint_validation_service=PostMintValidationService(
                publication=library,
                context=lambda: PostMintValidationContext(
                    campaign_id=values.campaign_id, symbol=values.symbol, period=values.period,
                    from_date=values.from_date, to_date=values.to_date,
                    smoke_minimum=values.min_trades,
                ),
                now_utc=lambda: datetime.fromisoformat(
                    infrastructure.now_fn().replace("Z", "+00:00")
                ),
            ),
            publication_sink=library.mint_publication_sink(),
            smoke_evidence_sink=lambda request: library.record_native_smoke_evidence(
                request, now_utc=infrastructure.now_fn()
            ),
        ),
        strategy_library_context=StrategyLibraryContext(
            conn=infrastructure.conn,
            service=library,
            now_fn=infrastructure.now_fn,
            campaign=binding,
        ),
        compile_fn=compile_fn,
        smoke_fn=smoke_fn,
        diagnostic_fn=diagnostic_fn,
        verification_deps=deps,
        report_sink=report_sink,
        run_identity=run_identity,
    )


def _authoring_pending_authority_for_campaign(conn: sqlite3.Connection, campaign: Campaign):
    """Rebind resolves captured custody before publishing the new session bundle."""
    from rtb.tester.pending_registry import PendingRegistryAuthority

    profiles = ExecutionProfileRepository(conn)
    projection = profiles.project_for_campaign(campaign.id)
    if projection.profile_id is None:
        return None
    profile = profiles.runtime_projection(projection.profile_id).runtime_profile
    return PendingRegistryAuthority.from_profile(profile)


def _authoring_deposit_for_campaign(conn: sqlite3.Connection, campaign: Campaign) -> float | None:
    """Resolve the selected stored profile capital for this bound campaign."""
    profiles = ExecutionProfileRepository(conn)
    try:
        projection = profiles.project_for_campaign(campaign.id)
    except sqlite3.OperationalError:
        # Unit-only bare SQLite seams model a legacy campaign with no profile.
        return None
    if projection.profile_id is None:
        return None
    return profiles.runtime_projection(projection.profile_id).runtime_profile.deposit
