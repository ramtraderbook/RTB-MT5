"""Acceptance coverage for library publication (migration 087, feature
`reusable-strategy-library`, work unit T2).

What this file pins, in the order the task states it:

- publication resolves TRUSTED native identities and the EXACT ORIGINAL authored
  source from existing generation/design authority -- never from a caller's path
  or bytes -- and binds design/campaign/candidate ownership, the selected
  generation attempt and seed, the authored digest, the kernel dependency
  manifest and version, the current instrumented source and EX5, the fresh
  compile receipt and the minted code digest as ONE chain;
- a malformed or unrelated receipt, an absent provenance, an identity mismatch
  and an instrumented source offered as an original are all refused;
- technical evidence is recorded per check (compile/static/smoke/semantic) with
  explicit states, timestamps and context, and a mismatched observation is
  recorded as `stale` rather than as matching evidence;
- a minted candidate is retained and visible while remaining NOT fully
  technically qualified and non-eligible for compatibility execution whenever a
  native check has not reported `passed`. A `SMOKE_TEST_PASSED` lifecycle row is
  NOT such a report: it carries no source or binary digest, and the PUBLIC state
  machine reaches that state with no smoke run behind it, so the row is recorded
  as historical context (`unavailable`) rather than as a PASS. The smoke PASS
  itself comes from migration 089's subject-bound native receipt -- the run's own
  observation of the source, the binary and the compile receipt. A profile-bound
  mint instruments the workspace source, so a PRE-mint receipt reads `stale` and
  only a smoke run over the instrumented artifact qualifies the version;
- missing user-confirmed metadata produces a DURABLE `registration_pending`
  item, never guessed metadata, and supplied evidence is reported as deferred
  instead of silently dropped;
- publication is idempotent: a retry replays the same immutable version, and a
  retry after a failed projection never re-mints or reruns research.

Everything runs on temporary databases and temporary workspaces -- no
production database, no campaign drive, no MT5, no OOS and no remote operation.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import rtb.flow.verification as verification_module
import rtb.strategy_library.service as publication_service_module
from rtb.campaign.limits import CampaignUsage, CampaignUsageInputs
from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design, write_project_file
from rtb.flow.deps import SmokeReport
from rtb.flow.fingerprint import strategy_fingerprint
from rtb.flow.generation import DEFAULT_KERNEL_ROOT, scaffold_project
from rtb.flow.models import (
    AcceptanceExample,
    Direction,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.flow.verification import (
    MintPublicationRequest,
    MintSemanticObservation,
    SmokeEvidenceObservation,
    VerificationDeps,
    VerificationWorkspace,
    freeze_and_mint,
    verify_smoke,
)
from rtb.storage import db
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CandidateRepository,
    TransitionLogRepository,
)
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.rowid_audit import audit_non_positive_rowids
from rtb.storage.schema import (
    _canonical_schema_sha256,
    apply_migrations,
    current_version,
    latest_version,
)
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import (
    LIBRARY_CHECK_KINDS,
    LibraryDependency,
    LibraryDependencyManifest,
    LibrarySupportedInput,
    StrategyLibraryArtifactStore,
    StrategyLibraryConflictError,
    StrategyLibraryContractError,
    StrategyLibraryPublicationRepository,
    StrategyLibraryRepository,
    build_version_manifest,
    sha256_hex,
)
from rtb.strategy_library import (
    CheckDetail,
    ProvenanceMismatchError,
    ProvenanceUnavailableError,
    PublicationContractError,
    PublicationMetadata,
    PublicationResult,
    SemanticObservation,
    StrategyLibraryPublicationService,
    TechnicalEvidenceObservation,
)
from rtb.strategy_library.preview import (
    StrategyLibraryPreviewService,
    StrategyReuseRequest,
)
from rtb.strategy_library.service import verify_reuse_dispatch_provenance
from rtb.tester.attestation import instrument_mql_lifecycle
from tests.conftest import read_kernel_version

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_KERNEL_VERSION = read_kernel_version()

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "mql5"
_GOOD_SOURCE = (_FIXTURES_DIR / "good.mq5").read_text(encoding="utf-8")

_NOW = "2026-09-24T00:00:00Z"
_LATER = "2026-09-24T06:00:00Z"

_METADATA = PublicationMetadata(
    name="Turtle Donchian H1 Long",
    strategy_description="Long-only Donchian breakout family, evaluated per market.",
    version_description="First retained version: long-only H1 breakout with USD 50 cash risk.",
    supported_inputs=(
        LibrarySupportedInput(
            name="FastPeriod", kind="integer", required=True, minimum=2, maximum=50
        ),
    ),
)


# --- fixtures and helpers -------------------------------------------------


def _campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_lib_pub") -> Campaign:
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


_FIXTURE_DECLARED_DIRECTIONS: tuple[Direction, ...] = (Direction.LONG,)
"""The direction(s) the fixture design below ACTUALLY STATES (T4b).

Named from this fixture's own text and from nothing else: `_METADATA` calls the
strategy "Turtle Donchian H1 Long" and describes it as a "Long-only Donchian
breakout family" whose first version is a "long-only H1 breakout"; its single
acceptance example reads `expect="opens long"` with
`expected_long_signal=True`; `_verifying_diagnostic_log()` reports
`signal=long` on every bar; and `good.mq5` -- which the fixture is registered
and compiled against -- buys and closes on its own kernel-managed rules.

It is the DEFAULT for `_design()` and `_published()` so that the fixture keeps
saying what it has always said now that registration REQUIRES a declaration
(T4a), rather than silently acquiring one. It is deliberately NOT a universal
default: `declared_directions=None` stays expressible and still means the
historical UNDECLARED shape, which is a fact only a test that asks for it can
observe -- `_admit_or_draft_design()` below produces those rows through the
sanctioned repository write, exactly as the pre-T4a code did.
"""


def _design(
    *,
    strategy_id: str = "lib-pub-01",
    declared_directions: tuple[Direction, ...] | None = _FIXTURE_DECLARED_DIRECTIONS,
) -> StrategyDesign:
    """The publication fixture design, declaring the direction it states.

    `declared_directions` defaults to `_FIXTURE_DECLARED_DIRECTIONS` -- what this
    fixture's own name, description and example already say. Passing `None`
    EXPLICITLY still builds the legacy/unknown shape, and that is what the
    historical tests do: `test_an_undeclared_chain_keeps_the_exact_historical_
    provenance_document` and `test_the_declaration_is_never_inferred_from_the_
    acceptance_examples` both need an undeclared design whose example asserts
    LONG anyway, so the absence has to be an input rather than the default.

    `strategy_fingerprint()` ignores declared directions, so the default below
    does not move any prior-attempt identity this fixture is read back through.
    """
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        declared_directions=declared_directions,
        behavior="Moving-average crossover fixture used only by library publication tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(
            ParameterDefinition(
                name="FastPeriod",
                type=ParameterType.INT,
                default=10,
                minimum=2,
                maximum=50,
                step=1,
                optimizable=True,
            ),
        ),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-structured",
                given="fast MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
            ),
        ),
    )


def _verifying_diagnostic_log() -> str:
    """Two matching bars, clearing the mint gate's evidence floor."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        )
    )


def _usage_fn(
    campaign: Campaign, design: StrategyDesign, inputs: CampaignUsageInputs
) -> CampaignUsage:
    del campaign, design
    return CampaignUsage(
        candidate_count=1,
        generation=inputs.generation,
        optimization_passes=0,
        elapsed_runtime_seconds=1.0,
        parameter_count=1,
        complexity_score=inputs.complexity_score,
    )


def _default_compile_fn(mq5_path: Path) -> Path:
    ex5_path = mq5_path.with_suffix(".ex5")
    ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
    return ex5_path


def _default_smoke_fn(ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
    del ex5_path, inputs
    return SmokeReport(passed=True, trades=5)


def _default_diagnostic_fn(ex5_path: Path, inputs: dict[str, int | float | bool]) -> str:
    del ex5_path, inputs
    return _verifying_diagnostic_log()


def _native_semantic_request(
    *,
    design_id: str = "design-lib-pub-01",
    campaign_id: str = "camp_lib_pub",
    candidate_id: str = "cand-lib-pub-01",
    now_utc: str = _NOW,
    outcome: str = "VERIFIED",
    records_observed: int = 2,
    cleared_evidence_floor: bool = True,
    example_verdicts: tuple[tuple[str, str], ...] = (),
) -> MintPublicationRequest:
    """One request as the NATIVE mint boundary builds it.

    Deliberately not a caller-visible shape: `freeze_and_mint()` constructs this
    value from the evaluation IT ran, and the sink is the only consumer. Tests
    invoke the sink with it because that boundary is what a test needs to
    control -- there is no longer any argument on the service or on an MCP tool
    through which an observation can arrive.
    """
    return MintPublicationRequest(
        design_id=design_id,
        campaign_id=campaign_id,
        candidate_id=candidate_id,
        now_utc=now_utc,
        semantic=MintSemanticObservation(
            outcome=outcome,
            records_observed=records_observed,
            cleared_evidence_floor=cleared_evidence_floor,
            example_verdicts=example_verdicts,
        ),
    )


def _deps() -> VerificationDeps:
    return VerificationDeps(
        compile_fn=_default_compile_fn,
        smoke_fn=_default_smoke_fn,
        diagnostic_backtest_fn=_default_diagnostic_fn,
    )


def _workspace_root(tmp_path: Path) -> Path:
    return tmp_path / "generation"


def _artifacts(tmp_path: Path) -> StrategyLibraryArtifactStore:
    return StrategyLibraryArtifactStore(tmp_path / "library-artifacts")


def _service(conn: sqlite3.Connection, tmp_path: Path) -> StrategyLibraryPublicationService:
    return StrategyLibraryPublicationService(
        conn=conn,
        artifacts=_artifacts(tmp_path),
        workspace_root=_workspace_root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT,
    )


def _ex5_path(tmp_path: Path, design_id: str, strategy_id: str) -> Path:
    return _workspace_root(tmp_path) / design_id / "Experts" / f"{strategy_id}.ex5"


def _write_receipt(tmp_path: Path, design_id: str, strategy_id: str) -> None:
    """Write the compiled artifact AND the fresh receipt for the CURRENT source."""
    from rtb.campaign.manifest import hash_ea_source

    ex5_path = _ex5_path(tmp_path, design_id, strategy_id)
    ex5_path.parent.mkdir(parents=True, exist_ok=True)
    ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
    mq5_path = ex5_path.with_suffix(".mq5")
    verification_module._write_compile_receipt(
        ex5_path.parent.parent,
        design_id,
        strategy_id,
        hash_ea_source(mq5_path),
        verification_module._hash_ex5(ex5_path),
    )


def _admit_or_draft_design(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design: StrategyDesign,
    design_id: str,
    campaign_id: int,
) -> None:
    """Create the fixture design row the way its OWN declaration allows (T4b).

    A design that DECLARES its directions is created through the real admission
    route, `register_strategy_design()`.

    A design that declares NOTHING is the pre-T4a HISTORICAL shape, and that is
    exactly the shape T4a made a refusal at admission -- so it cannot be
    produced by that route any more, and the tests that need it must still be
    able to build the row real databases already hold (R2-B read-back safety).
    It is produced the way the pre-T4a code produced it: the real, idempotent
    `scaffold_project()` kernel copy first, then the sanctioned
    `StrategyDesignRepository.draft()` write -- the very same write
    `register_strategy_design()` performs, reached directly because the LEGACY
    shape it persists is now precisely what the ADMISSION path must refuse.

    This is neither raw SQL nor a second production path: the design is
    serialized exactly as constructed, so an undeclared design persists
    `"declared_directions": null` and every reader sees the absence it actually
    has. No fallback direction is inferred for it here or anywhere else, and no
    non-test caller ever reaches this helper.
    """
    workspace = AuthoringWorkspace(
        conn=conn,
        workspace_root=_workspace_root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT,
    )
    if design.declared_directions is not None:
        register_strategy_design(
            workspace,
            design=design,
            design_id=design_id,
            campaign_id=campaign_id,
            created_at_utc="2020-02-01T00:00:00Z",
        )
        return
    scaffold_project(
        design,
        candidate_id=design_id,
        workspace_root=_workspace_root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT,
    )
    StrategyDesignRepository(conn).draft(
        campaign_id=campaign_id,
        design_id=design_id,
        design_json=design.model_dump_json(),
        created_at_utc="2020-02-01T00:00:00Z",
        fingerprint=strategy_fingerprint(design),
    )


def _register(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design: StrategyDesign,
    design_id: str,
    campaign: Campaign,
    source: str = _GOOD_SOURCE,
) -> None:
    _admit_or_draft_design(
        conn, tmp_path, design=design, design_id=design_id, campaign_id=campaign.id
    )
    write_project_file(
        AuthoringWorkspace(
            conn=conn,
            workspace_root=_workspace_root(tmp_path),
            kernel_root=DEFAULT_KERNEL_ROOT,
        ),
        design_id=design_id,
        relpath=f"{design.strategy_id}.mq5",
        content=source,
    )


def _native_mint(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design: StrategyDesign,
    design_id: str,
    candidate_id: str,
    campaign: Campaign,
    publication_sink=None,
    source: str = _GOOD_SOURCE,
) -> dict[str, object]:
    """Register, author, compile-receipt and mint through the real drivers."""
    _register(
        conn, tmp_path, design=design, design_id=design_id, campaign=campaign, source=source
    )
    _write_receipt(tmp_path, design_id, design.strategy_id)
    return freeze_and_mint(
        VerificationWorkspace(
            conn=conn,
            workspace_root=_workspace_root(tmp_path),
            kernel_root=DEFAULT_KERNEL_ROOT,
        ),
        _deps(),
        design_id=design_id,
        campaign_id=campaign.campaign_id,
        candidate_id=candidate_id,
        generation=1,
        complexity_score=1.0,
        now_utc="2020-02-02T00:00:00Z",
        usage_fn=_usage_fn,
        publication_sink=publication_sink,
    )


def _published(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design_id: str = "design-lib-pub-01",
    candidate_id: str = "cand-lib-pub-01",
    strategy_id: str = "lib-pub-01",
    metadata: PublicationMetadata | None = _METADATA,
    declared_directions: tuple[Direction, ...] | None = _FIXTURE_DECLARED_DIRECTIONS,
    design: StrategyDesign | None = None,
    semantic_example_verdicts: tuple[tuple[str, str], ...] = (),
) -> tuple[StrategyLibraryPublicationService, PublicationResult]:
    """A native authorship registered the way production registers one.

    The mint runs for real (no sink), and then the PROJECTION runs through the
    sink the composition root wires into `freeze_and_mint()` -- which is the
    only producer of a semantic attestation anywhere in this codebase.

    `declared_directions` defaults to what the fixture design says about itself
    (T4b) and `semantic_example_verdicts` defaults to none observed, so a
    caller that names neither gets the fixture's own stated intent and no
    native verdict. Passing `declared_directions=None` EXPLICITLY is how a test
    asks for the historical undeclared chain, and those rows are drafted rather
    than registered (`_admit_or_draft_design()`). The verdicts still arrive ONLY
    through the mint boundary's own request value: a test may choose what the
    native run observed, and no caller-facing surface gains that ability.
    """
    design = (
        _design(strategy_id=strategy_id, declared_directions=declared_directions)
        if design is None
        else design
    )
    campaign = _campaign(conn)
    _native_mint(
        conn,
        tmp_path,
        design=design,
        design_id=design_id,
        candidate_id=candidate_id,
        campaign=campaign,
    )
    service = _service(conn, tmp_path)
    payload = service.mint_publication_sink(metadata=metadata)(
        _native_semantic_request(
            design_id=design_id,
            campaign_id=campaign.campaign_id,
            candidate_id=candidate_id,
            now_utc=_NOW,
            example_verdicts=semantic_example_verdicts,
        )
    )
    return service, PublicationResult.from_payload(payload)


def _link_native_target_for_dispatch(
    conn: sqlite3.Connection, tmp_path: Path
) -> tuple[PublicationResult, Path]:
    """Create a native compiled target and bind it to its retained version."""
    service, result = _published(conn, tmp_path)
    assert result.version_id is not None
    record = StrategyDesignRepository(conn).get(result.design_id)
    candidate = CandidateRepository(conn).get(result.candidate_id)
    assert record is not None and candidate is not None
    source_path = _workspace_root(tmp_path) / result.design_id / "Experts" / "lib-pub-01.mq5"
    ex5_path = _ex5_path(tmp_path, result.design_id, "lib-pub-01")
    generation = GenerationAttemptRepository(conn)
    attempt = generation.allocate(
        design_id=result.design_id,
        candidate_key=result.candidate_id,
        generation_input_sha256="1" * 64,
        recorded_at_utc=_NOW,
    )
    authored_sha = hashlib.sha256(_GOOD_SOURCE.encode("utf-8")).hexdigest()
    plan = json.dumps(
        {
            "authored_source": _GOOD_SOURCE,
            "authored_source_sha256": authored_sha,
            "dependencies": [],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    generation.append_seed(
        attempt_id=attempt.attempt_id,
        source_text=source_path.read_text(encoding="utf-8"),
        plan_json=plan,
        recorded_at_utc=_NOW,
    )
    seed = generation.seed(attempt.attempt_id)
    generation.append_code_authority(
        attempt_id=attempt.attempt_id,
        seed_sha256=seed.seed_sha256,
        ex5_sha256=hashlib.sha256(ex5_path.read_bytes()).hexdigest(),
        recorded_at_utc=_NOW,
    )
    generation.finish_success(
        attempt_id=attempt.attempt_id, ex5_path=ex5_path, recorded_at_utc=_NOW
    )
    generation.select_success(
        candidate_key=result.candidate_id,
        attempt_id=attempt.attempt_id,
        recorded_at_utc=_NOW,
    )
    StrategyLibraryRepository(conn, artifacts=_artifacts(tmp_path)).register_evaluation_link(
        evaluation_link_id=f"reuse-{result.design_id}",
        version_id=result.version_id,
        effective_inputs={},
        created_at_utc=_NOW,
        campaign_id=record.campaign_id,
        design_id=result.design_id,
        candidate_id=candidate.id,
        symbol="EURUSD",
        timeframe="M15",
    )
    conn.commit()
    staged = tmp_path / "isolated-terminal" / "MQL5" / "Experts" / "target.ex5"
    staged.parent.mkdir(parents=True)
    staged.write_bytes(_ex5_path(tmp_path, result.design_id, "lib-pub-01").read_bytes())
    return result, staged


class TestReuseDispatchAuthenticatesTheStagedNativeBinary:
    def test_a_native_target_dispatch_accepts_its_exact_staged_ex5(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        result, staged = _link_native_target_for_dispatch(conn, tmp_path)

        link = StrategyLibraryPublicationRepository(conn).get_evaluation_link(
            f"reuse-{result.design_id}"
        )
        assert link is not None
        assert link.design_id == result.design_id
        assert link.effective_inputs_sha256 == sha256_hex(link.effective_inputs_json.encode())

        verify_reuse_dispatch_provenance(
            conn,
            workspace_root=_workspace_root(tmp_path),
            design_id=result.design_id,
            candidate_id=result.candidate_id,
            staged_ex5_path=staged,
        )

    def test_dispatch_refuses_a_link_with_an_invalid_stored_digest(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        result, staged = _link_native_target_for_dispatch(conn, tmp_path)
        link_id = f"reuse-{result.design_id}"
        conn.execute("DROP TRIGGER strategy_library_evaluation_links_no_update")
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(
            "UPDATE strategy_library_evaluation_links SET effective_inputs_sha256 = ? "
            "WHERE evaluation_link_id = ?",
            ("0" * 64, link_id),
        )
        conn.commit()

        with pytest.raises(ProvenanceMismatchError, match="stored digest validation"):
            verify_reuse_dispatch_provenance(
                conn,
                workspace_root=_workspace_root(tmp_path),
                design_id=result.design_id,
                candidate_id=result.candidate_id,
                staged_ex5_path=staged,
            )

    def test_resume_rechecks_provenance_before_the_tester_seam(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        from rtb.orchestrator.driver import _with_target_owned_magic

        result, staged = _link_native_target_for_dispatch(conn, tmp_path)
        tester_calls: list[Path] = []

        def verify(path: Path) -> None:
            verify_reuse_dispatch_provenance(
                conn,
                workspace_root=_workspace_root(tmp_path),
                design_id=result.design_id,
                candidate_id=result.candidate_id,
                staged_ex5_path=path,
            )

        dispatch = _with_target_owned_magic(
            lambda approved, path, **kwargs: tester_calls.append(path) or path,
            9_100_001,
            verify,
        )
        dispatch(None, staged)
        (staged.parent / "other.ex5").write_bytes(b"unrelated")
        # A resumed dispatch names the actual staged subject again; the optional
        # report label is absent and cannot substitute for this check.
        staged.write_bytes(b"tampered after first dispatch")
        with pytest.raises((ProvenanceMismatchError, ProvenanceUnavailableError)):
            dispatch(None, staged, report_label="authenticated-on-first-run")

        assert tester_calls == [staged]

    @pytest.mark.parametrize("tamper", ("source", "staged_binary", "receipt"))
    def test_tampered_native_subject_is_refused_before_dispatch(
        self, conn: sqlite3.Connection, tmp_path: Path, tamper: str
    ) -> None:
        result, staged = _link_native_target_for_dispatch(conn, tmp_path)
        design_root = _workspace_root(tmp_path) / result.design_id
        if tamper == "source":
            (design_root / "Experts" / "lib-pub-01.mq5").write_bytes(b"tampered source")
        elif tamper == "staged_binary":
            staged.write_bytes(b"tampered staged binary")
        else:
            receipt = design_root / ".rtb-verification" / "compile-receipt.json"
            document = json.loads(receipt.read_text(encoding="utf-8"))
            document["ex5_sha256"] = "0" * 64
            receipt.write_text(json.dumps(document), encoding="utf-8")

        from rtb.orchestrator.driver import _with_target_owned_magic

        tester_calls: list[Path] = []

        def verify(path: Path) -> None:
            verify_reuse_dispatch_provenance(
                conn,
                workspace_root=_workspace_root(tmp_path),
                design_id=result.design_id,
                candidate_id=result.candidate_id,
                staged_ex5_path=path,
            )

        dispatch = _with_target_owned_magic(
            lambda approved, path, **kwargs: tester_calls.append(path) or path,
            9_100_001,
            verify,
        )
        with pytest.raises((ProvenanceMismatchError, ProvenanceUnavailableError)):
            dispatch(None, staged)
        assert tester_calls == []


def _published_without_semantic(
    conn: sqlite3.Connection, tmp_path: Path
) -> tuple[StrategyLibraryPublicationService, PublicationResult]:
    """A published version whose semantic check was never attested.

    This is the direct-registration path: the projection never ran at the mint
    boundary, so no native attestation exists for the chain. The honest reading
    is `missing`, never a PASS inferred from the mint that resolved the
    candidate -- and no caller can supply the missing verdict here or anywhere
    else.
    """
    design = _design()
    campaign = _campaign(conn)
    _native_mint(
        conn,
        tmp_path,
        design=design,
        design_id="design-lib-pub-01",
        candidate_id="cand-lib-pub-01",
        campaign=campaign,
    )
    service = _service(conn, tmp_path)
    result = service.register_native_authorship(
        design_id="design-lib-pub-01",
        campaign_id=campaign.campaign_id,
        candidate_id="cand-lib-pub-01",
        now_utc=_NOW,
        metadata=_METADATA,
    )
    return service, result


def _drive_native_smoke(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    candidate_id: str,
    campaign_id: str = "camp_lib_pub",
    strategy_id: str = "lib-pub-01",
    design_id: str = "design-lib-pub-01",
    trades: int = 5,
) -> None:
    """Drive the REAL native lifecycle writers to COMPILED and SMOKE_TEST_PASSED.

    Nothing here is a shortcut into the library: `record_compile_result()` and
    `record_smoke_result()` are the pipeline's own boundary writers, the second
    one deriving its verdict from a real `BacktestReport` and appending the
    append-only transition row. That qualifies NOTHING, deliberately:
    `record_smoke_result()` is one of several writers of that state, and the row
    it appends carries no digest binding it to a built binary. This helper
    therefore drives the BEST case the native path can produce, which the
    service must still report as historical context rather than as a PASS.
    """
    from rtb.campaign.pipeline import record_compile_result, record_smoke_result
    from rtb.tester.report import BacktestMetrics, BacktestReport

    campaign_row = CampaignRepository(conn).get(campaign_id)
    candidate = CandidateRepository(conn).get(candidate_id)
    ex5_path = _ex5_path(tmp_path, design_id, strategy_id)
    compiled = record_compile_result(
        conn,
        campaign=campaign_row,
        candidate=candidate,
        usage=_usage(),
        now_utc="2020-02-03T00:00:00Z",
        ex5_path=ex5_path,
    )
    record_smoke_result(
        conn,
        campaign=campaign_row,
        candidate=compiled,
        usage=_usage(),
        report=BacktestReport(
            metrics=BacktestMetrics(
                total_net_profit=1.0,
                gross_profit=1.0,
                gross_loss=0.0,
                profit_factor=1.0,
                expected_payoff=1.0,
                total_trades=trades,
                max_drawdown=0.0,
                max_drawdown_percent=0.0,
            ),
            deals=(),
        ),
        min_smoke_trades=1,
        now_utc="2020-02-04T00:00:00Z",
    )


def _usage() -> CampaignUsage:
    """A usage snapshot inside every limit the fixtures declare."""
    return CampaignUsage(
        candidate_count=1,
        generation=1,
        optimization_passes=0,
        elapsed_runtime_seconds=1.0,
        parameter_count=1,
        complexity_score=1.0,
    )


def _install_generation_authority(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design: StrategyDesign,
    design_id: str,
    candidate_id: str,
    source: str = _GOOD_SOURCE,
) -> tuple[str, str]:
    """Record a real generation attempt whose seed holds the AUTHORED source.

    Mirrors exactly what `_ensure_mcp_generation_authority()` writes for a
    profile-bound campaign: allocate, seed with the INSTRUMENTED text and the
    authored original in `plan_json`, write the instrumented bytes into the
    workspace, then record the code authority for the compiled artifact. The
    authored/instrumented split is the fact under test, so it is installed at
    the same boundary production installs it.

    `source` is the AUTHORED text that gets instrumented, and it defaults to the
    fixture the other callers use. A caller proving full qualification passes a
    source carrying the canonical `RTB_DEPENDENCY` declarations the
    generation-authority path requires -- supplying that text HERE rather than
    only to `_register()` would let the two disagree, and the seed's `plan_json`
    is what the static re-run analyses.

    Returns `(authored_source, instrumented_source)`.
    """
    from rtb.campaign.manifest import hash_ea_source

    authored = source
    mq5_path = _workspace_root(tmp_path) / design_id / "Experts" / f"{design.strategy_id}.mq5"
    instrumented = instrument_mql_lifecycle(
        authored,
        generation_input_sha256="a" * 64,
        inputs={"FastPeriod": "int"},
    )
    mq5_path.write_text(instrumented, encoding="utf-8", newline="")
    _write_receipt(tmp_path, design_id, design.strategy_id)
    ex5_sha256 = verification_module._hash_ex5(
        _ex5_path(tmp_path, design_id, design.strategy_id)
    )
    repository = GenerationAttemptRepository(conn)
    attempt = repository.allocate(
        design_id=design_id,
        candidate_key=candidate_id,
        generation_input_sha256="a" * 64,
        recorded_at_utc="2020-02-02T00:00:00Z",
    )
    seed = repository.append_seed(
        attempt_id=attempt.attempt_id,
        source_text=instrumented,
        plan_json=json.dumps(
            {
                "authored_source": authored,
                "authored_source_sha256": sha256_hex(authored.encode("utf-8")),
                "dependencies": [],
                "generation_input_sha256": "a" * 64,
            },
            sort_keys=True,
            separators=(",", ":"),
        ),
        recorded_at_utc="2020-02-02T00:00:00Z",
    )
    repository.append_code_authority(
        attempt_id=attempt.attempt_id,
        seed_sha256=seed.seed_sha256,
        ex5_sha256=ex5_sha256,
        recorded_at_utc="2020-02-02T00:00:00Z",
    )
    repository.finish_success(
        attempt_id=attempt.attempt_id,
        ex5_path=_ex5_path(tmp_path, design_id, design.strategy_id),
        recorded_at_utc="2020-02-02T00:00:00Z",
    )
    repository.select_success(
        candidate_key=candidate_id,
        attempt_id=attempt.attempt_id,
        recorded_at_utc="2020-02-02T00:00:00Z",
    )
    assert hash_ea_source(mq5_path) != sha256_hex(authored.encode("utf-8"))
    return authored, instrumented


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


# --- migration 087 --------------------------------------------------------


class TestMigration087Schema:
    def test_087_adds_two_append_only_publication_tables(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            apply_migrations(conn, target_version=86)
            assert current_version(conn) == 86
            apply_migrations(conn)

            assert current_version(conn) == latest_version()
            assert verify_migration_attestation(conn).verdict == "verified"
            assert audit_non_positive_rowids(conn).verdict == "clean"
            assert {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name IN ("
                    "'strategy_library_registration_pending','strategy_library_technical_evidence')"
                )
            } == {
                "strategy_library_registration_pending",
                "strategy_library_technical_evidence",
            }
            assert conn.execute(
                "SELECT source FROM schema_migrations WHERE version=87"
            ).fetchone() == ("executed",)
        finally:
            conn.close()

    def test_a_previous_version_database_upgrades_to_the_clean_bootstrap_schema(
        self, tmp_path: Path
    ) -> None:
        previous_path = tmp_path / "previous.db"
        fresh_path = tmp_path / "fresh.db"
        previous = sqlite3.connect(previous_path)
        try:
            apply_migrations(previous, target_version=86)
        finally:
            previous.close()

        upgraded = db.connect(previous_path)
        fresh = db.connect(fresh_path)
        try:
            assert _canonical_schema_sha256(upgraded) == _canonical_schema_sha256(fresh)
            assert current_version(upgraded) == latest_version()
            for connection in (upgraded, fresh):
                assert verify_migration_attestation(connection).verdict == "verified"
                assert audit_non_positive_rowids(connection).verdict == "clean"
        finally:
            upgraded.close()
            fresh.close()

    def test_088_adds_the_append_only_native_semantic_attestation(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            apply_migrations(conn, target_version=87)
            assert current_version(conn) == 87
            apply_migrations(conn)

            assert current_version(conn) == latest_version()
            assert verify_migration_attestation(conn).verdict == "verified"
            assert audit_non_positive_rowids(conn).verdict == "clean"
            assert conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='strategy_library_native_semantic_attestations'"
            ).fetchone() == ("strategy_library_native_semantic_attestations",)
            assert conn.execute(
                "SELECT source FROM schema_migrations WHERE version=88"
            ).fetchone() == ("executed",)
        finally:
            conn.close()

    def test_the_attestation_row_is_write_once_and_bound_to_its_document(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _service_instance, result = _published(conn, tmp_path, metadata=None)
        row = conn.execute(
            "SELECT provenance_sha256, attestation_json, observed_at_utc "
            "FROM strategy_library_native_semantic_attestations"
        ).fetchone()
        assert row is not None
        assert row[0] == result.provenance_sha256
        assert row[2] == _NOW

        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute("UPDATE strategy_library_native_semantic_attestations SET id=id")
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute("DELETE FROM strategy_library_native_semantic_attestations")
        conn.rollback()

        columns = (
            "provenance_sha256, design_id, campaign_id, candidate_id, attestation_json, "
            "attestation_sha256, observed_at_utc, recorded_at_utc"
        )
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute(
                f"INSERT OR REPLACE INTO strategy_library_native_semantic_attestations "
                f"({columns}) VALUES (?, 'design-lib-pub-01', 'camp_lib_pub', "
                "'cand-lib-pub-01', '{}', ?, '2026-01-01T00:00:00Z', "
                "'2026-01-01T00:00:00Z')",
                (row[0], sha256_hex(b"{}")),
            )
        conn.rollback()
        # The observed-at COLUMN is bound to the document it describes, and the
        # provenance digest here is a REAL 64-lowercase-hex value on purpose:
        # `'f' * 64` is SQLite INTEGER arithmetic (0), so written in SQL it
        # would fail the digest CHECK first and this statement would never reach
        # the timestamp-binding CHECK it exists to exercise.
        mismatched_digest = "f" * 64
        document = '{"observed_at_utc":"2026-01-01T00:00:00Z"}'
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                f"INSERT INTO strategy_library_native_semantic_attestations ({columns}) "
                "VALUES (?, 'design-lib-pub-01', 'camp_lib_pub', 'cand-lib-pub-01', "
                "?, ?, '2025-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (mismatched_digest, document, sha256_hex(document.encode())),
            )
        conn.rollback()
        # The CONTROL: the same row with the column and the document AGREEING is
        # accepted, which is what proves the refusal above came from the
        # timestamp binding rather than from any other constraint.
        conn.execute(
            f"INSERT INTO strategy_library_native_semantic_attestations ({columns}) "
            "VALUES (?, 'design-lib-pub-01', 'camp_lib_pub', 'cand-lib-pub-01', "
            "?, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (mismatched_digest, document, sha256_hex(document.encode())),
        )
        # This connection is `isolation_level=None` (autocommit), so the accepted
        # control row is durable: the table holds the ORIGINAL attestation plus
        # it, and the original row is untouched.
        assert (
            conn.execute(
                "SELECT count(*) FROM strategy_library_native_semantic_attestations"
            ).fetchone()
            == (2,)
        )
        assert (
            conn.execute(
                "SELECT observed_at_utc FROM strategy_library_native_semantic_attestations "
                "WHERE provenance_sha256 = ?",
                (row[0],),
            ).fetchone()
            == (_NOW,)
        )

    def test_a_second_verdict_for_one_chain_is_refused_not_chosen_between(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(conn, tmp_path, metadata=None)
        provenance = service.resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
        )
        conflicting = SemanticObservation(
            outcome="REFUTED",
            records_observed=1,
            evidence_floor_cleared=True,
            observed_at_utc=_LATER,
        )

        with pytest.raises(StrategyLibraryConflictError, match="different native"):
            service._record_attestation(
                provenance=provenance,
                observation=conflicting,
                recorded_at_utc=_LATER,
            )

        # The replay of the SAME observation converges instead of conflicting.
        stored = service.native_semantic_attestation(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
        )
        assert stored is not None
        assert stored.observed_at_utc == _NOW
        assert SemanticObservation.from_document(stored.document).outcome == "VERIFIED"
        assert result.attested_evidence == ("semantic",)

    def test_pending_and_evidence_rows_are_completely_write_once(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(conn, tmp_path, metadata=None)
        assert result.status == "registration_pending"
        pending_id = result.pending_id

        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute(
                "UPDATE strategy_library_registration_pending SET reason='rewritten'"
            )
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute("DELETE FROM strategy_library_registration_pending")
        conn.rollback()

        columns = (
            "pending_id, library_strategy_id, design_id, campaign_id, candidate_id, "
            "provenance_sha256, authored_source_sha256, missing_metadata_json, "
            "missing_metadata_sha256, reason, created_at_utc"
        )
        # Domain-key REPLACE: the same pending identity, different content.
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute(
                f"INSERT OR REPLACE INTO strategy_library_registration_pending ({columns}) "
                "VALUES (?, 'strategy-other', 'design-lib-pub-01', 'camp_lib_pub', "
                "'cand-lib-pub-01', ?, ?, '[]', ?, 'other', '2026-01-01T00:00:00Z')",
                (pending_id, "a" * 64, "b" * 64, sha256_hex(b"[]")),
            )
        conn.rollback()
        # Rowid REPLACE: a different identity colliding on the primary key.
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute(
                f"INSERT OR REPLACE INTO strategy_library_registration_pending (id, {columns}) "
                "VALUES (1, 'pending-other', 'strategy-other', 'design-lib-pub-01', "
                "'camp_lib_pub', 'cand-lib-pub-01', ?, ?, '[]', ?, 'other', "
                "'2026-01-01T00:00:00Z')",
                ("a" * 64, "b" * 64, sha256_hex(b"[]")),
            )
        conn.rollback()

        assert conn.execute(
            "SELECT count(*) FROM strategy_library_registration_pending"
        ).fetchone() == (1,)
        assert service.list_pending_registrations()[0].missing_metadata

    def test_evidence_is_append_only_and_bound_to_its_version(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(conn, tmp_path)
        version_id = result.version_id
        assert version_id is not None
        evidence_id = service.list_technical_evidence(version_id)[0].evidence_id

        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE strategy_library_technical_evidence SET state='passed'")
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM strategy_library_technical_evidence")
        conn.rollback()

        columns = (
            "evidence_id, version_id, provenance_sha256, check_kind, state, "
            "subject_source_sha256, subject_ex5_sha256, design_id, campaign_id, "
            "candidate_id, context_json, context_sha256, detail_json, detail_sha256, "
            "observed_at_utc, recorded_at_utc"
        )
        # Domain-key REPLACE on an existing evidence identity.
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute(
                f"INSERT OR REPLACE INTO strategy_library_technical_evidence ({columns}) "
                "VALUES (?, ?, ?, 'smoke', 'passed', ?, ?, 'design-lib-pub-01', "
                "'camp_lib_pub', 'cand-lib-pub-01', '{}', ?, '{}', ?, "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (
                    evidence_id,
                    version_id,
                    result.provenance_sha256,
                    "d" * 64,
                    "e" * 64,
                    sha256_hex(b"{}"),
                    sha256_hex(b"{}"),
                ),
            )
        conn.rollback()
        # Rowid REPLACE: a new identity colliding on the primary key.
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute(
                f"INSERT OR REPLACE INTO strategy_library_technical_evidence (id, {columns}) "
                "VALUES (1, 'ev-other', ?, ?, 'smoke', 'passed', ?, ?, "
                "'design-lib-pub-01', 'camp_lib_pub', 'cand-lib-pub-01', '{}', ?, '{}', ?, "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (
                    version_id,
                    result.provenance_sha256,
                    "d" * 64,
                    "e" * 64,
                    sha256_hex(b"{}"),
                    sha256_hex(b"{}"),
                ),
            )
        conn.rollback()

        # A version whose recorded provenance digest differs cannot carry this
        # evidence: the trigger is what makes "matching evidence" structural.
        with pytest.raises(sqlite3.IntegrityError, match="bind its version provenance"):
            conn.execute(
                f"INSERT INTO strategy_library_technical_evidence ({columns}) "
                "VALUES ('ev-unbound', ?, ?, 'smoke', 'passed', ?, ?, 'design-lib-pub-01', "
                "'camp_lib_pub', 'cand-lib-pub-01', '{}', ?, '{}', ?, "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (
                    version_id,
                    "f" * 64,
                    "d" * 64,
                    "e" * 64,
                    sha256_hex(b"{}"),
                    sha256_hex(b"{}"),
                ),
            )
        conn.rollback()
        assert len(service.list_technical_evidence(version_id)) == len(LIBRARY_CHECK_KINDS)

    def test_a_verdict_state_requires_the_subject_it_was_observed_against(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _service, result = _published(conn, tmp_path)
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                "INSERT INTO strategy_library_technical_evidence ("
                "evidence_id, version_id, provenance_sha256, check_kind, state, "
                "design_id, campaign_id, candidate_id, context_json, context_sha256, "
                "detail_json, detail_sha256, observed_at_utc, recorded_at_utc) VALUES ("
                "'ev-subjectless',?,?,'smoke','passed','design-lib-pub-01','camp_lib_pub',"
                "'cand-lib-pub-01','{}',?,'{}',?,'2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')",
                (result.version_id, result.provenance_sha256, sha256_hex(b"{}"), sha256_hex(b"{}")),
            )
        conn.rollback()

    def test_digest_columns_are_structurally_bound_to_their_json(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _service_instance, result = _published(conn, tmp_path, metadata=None)
        columns = (
            "pending_id, library_strategy_id, design_id, campaign_id, candidate_id, "
            "provenance_sha256, authored_source_sha256, missing_metadata_json, "
            "missing_metadata_sha256, reason, created_at_utc"
        )
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                f"INSERT INTO strategy_library_registration_pending ({columns}) "
                "VALUES ('pending-bad', 'strategy-x', 'design-lib-pub-01', 'camp_lib_pub', "
                "'cand-lib-pub-01', ?, ?, '[]', ?, 'reason', '2026-01-01T00:00:00Z')",
                (result.provenance_sha256, result.authored_source_sha256, "c" * 64),
            )
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                f"INSERT INTO strategy_library_registration_pending ({columns}) "
                "VALUES ('pending-bad2', 'strategy-x', 'design-lib-pub-01', 'camp_lib_pub', "
                "'cand-lib-pub-01', ?, ?, '[]', ?, 'reason', '2026-01-01T00:00:00Z')",
                (result.provenance_sha256, result.authored_source_sha256, "c" * 64),
            )
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            conn.execute(
                "INSERT INTO strategy_library_registration_pending ("
                "pending_id, library_strategy_id, design_id, campaign_id, candidate_id, "
                "provenance_sha256, authored_source_sha256, missing_metadata_json, "
                "missing_metadata_sha256, reason, created_at_utc) VALUES ("
                "'pending-notarray', 'strategy-x', 'design-lib-pub-01', 'camp_lib_pub', "
                "'cand-lib-pub-01', ?, ?, '{}', ?, 'reason', '2026-01-01T00:00:00Z')",
                (result.provenance_sha256, result.authored_source_sha256, sha256_hex(b"{}")),
            )
        conn.rollback()


# --- provenance resolution ------------------------------------------------


class TestProvenanceResolution:
    def test_resolves_the_whole_chain_from_native_authority(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )

        provenance = _service(conn, tmp_path).resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
        )

        assert provenance.design_id == "design-lib-pub-01"
        assert provenance.campaign_row_id == campaign.id
        assert provenance.symbol == "EURUSD"
        assert provenance.timeframe == "M15"
        assert provenance.authored_source.startswith("//")
        assert provenance.authored_source_sha256 == sha256_hex(
            provenance.authored_source_bytes
        )
        # No generation authority exists for this campaign, so the workspace IS
        # the authored source.
        assert provenance.generation_attempt_id is None
        assert provenance.authored_source_sha256 == provenance.instrumented_source_sha256
        assert provenance.receipt_source_sha256 == provenance.instrumented_source_sha256
        assert provenance.receipt_ex5_sha256 == provenance.ex5_sha256
        assert provenance.kernel_version == _KERNEL_VERSION
        assert provenance.kernel_files and all(
            isinstance(item, LibraryDependency) and item.path.startswith("Include/RTB/")
            for item in provenance.kernel_files
        )
        assert provenance.provenance_sha256 == sha256_hex(
            json.dumps(
                provenance.to_document(),
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode()
        )
        assert provenance.provenance_sha256 != provenance.authored_source_sha256

    def test_the_authored_source_comes_from_the_seed_not_the_instrumented_file(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        authored, instrumented = _install_generation_authority(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
        )

        provenance = _service(conn, tmp_path).resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
        )

        assert provenance.generation_attempt_id is not None
        assert provenance.authored_source == authored
        assert provenance.authored_source_sha256 == sha256_hex(authored.encode("utf-8"))
        assert provenance.instrumented_source_sha256 == sha256_hex(instrumented.encode("utf-8"))
        assert provenance.authored_source_sha256 != provenance.instrumented_source_sha256
        assert provenance.authored_source_bytes == authored.encode("utf-8")

    def test_an_instrumented_workspace_without_generation_authority_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        instrumented = instrument_mql_lifecycle(
            _GOOD_SOURCE, generation_input_sha256="a" * 64, inputs={"FastPeriod": "int"}
        )
        assert instrumented != _GOOD_SOURCE
        # The workspace now holds INSTRUMENTED bytes -- with a matching receipt
        # and the binary the mint recorded -- but NO generation authority exists
        # to say what the original was. Exactly the state in which a naive
        # publication would file instrumented source as the reusable original.
        mq5 = (
            _workspace_root(tmp_path) / "design-lib-pub-01" / "Experts"
            / f"{design.strategy_id}.mq5"
        )
        mq5.write_text(instrumented, encoding="utf-8")
        _write_receipt(tmp_path, "design-lib-pub-01", design.strategy_id)

        with pytest.raises(ProvenanceUnavailableError, match="instrumentation"):
            _service(conn, tmp_path).resolve_provenance(
                design_id="design-lib-pub-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-lib-pub-01",
            )

    def test_absent_provenance_is_refused_without_a_typed_guess(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _campaign(conn)
        service = _service(conn, tmp_path)
        with pytest.raises(ProvenanceUnavailableError, match="not registered"):
            service.resolve_provenance(
                design_id="design-absent-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-absent-01",
            )

        design = _design()
        _register(conn, tmp_path, design=design, design_id="design-lib-pub-01", campaign=campaign)
        with pytest.raises(ProvenanceUnavailableError, match="has not minted"):
            service.resolve_provenance(
                design_id="design-lib-pub-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-lib-pub-01",
            )

        minted = _design(strategy_id="lib-pub-02")
        _native_mint(
            conn,
            tmp_path,
            design=minted,
            design_id="design-lib-pub-02",
            candidate_id="cand-lib-pub-02",
            campaign=campaign,
        )
        with pytest.raises(ProvenanceUnavailableError, match="candidate .* is not registered"):
            service.resolve_provenance(
                design_id="design-lib-pub-02",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-absent-01",
            )

    def test_identity_mismatches_are_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        other = _campaign(conn, campaign_id="camp_lib_pub_other")
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        candidate = CandidateRepository(conn).get("cand-lib-pub-01")
        CandidateRepository(conn).create(
            campaign_id=other.id,
            candidate_id="cand-other-01",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-02-02T00:00:00Z",
        )
        service = _service(conn, tmp_path)
        with pytest.raises(ProvenanceMismatchError, match="belongs to campaign row"):
            service.resolve_provenance(
                design_id="design-lib-pub-01",
                campaign_id=other.campaign_id,
                candidate_id="cand-lib-pub-01",
            )
        with pytest.raises(ProvenanceMismatchError, match="belongs to campaign row"):
            service.resolve_provenance(
                design_id="design-lib-pub-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-other-01",
            )
        assert candidate.campaign_id == campaign.id

    def test_a_malformed_receipt_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        receipt = (
            _workspace_root(tmp_path) / "design-lib-pub-01" / ".rtb-verification"
            / "compile-receipt.json"
        )
        receipt.write_text("{not json", encoding="utf-8")

        with pytest.raises(ProvenanceUnavailableError, match="receipt"):
            _service(conn, tmp_path).resolve_provenance(
                design_id="design-lib-pub-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-lib-pub-01",
            )

    def test_a_receipt_that_does_not_describe_the_current_artifacts_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        mq5 = (
            _workspace_root(tmp_path) / "design-lib-pub-01" / "Experts"
            / f"{design.strategy_id}.mq5"
        )
        mq5.write_text(_GOOD_SOURCE + "\n// edited after the receipted compile\n", encoding="utf-8")

        with pytest.raises(ProvenanceMismatchError, match="does not describe the current"):
            _service(conn, tmp_path).resolve_provenance(
                design_id="design-lib-pub-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-lib-pub-01",
            )

    def test_a_binary_that_no_longer_matches_the_minted_code_digest_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        ex5 = _ex5_path(tmp_path, "design-lib-pub-01", design.strategy_id)
        ex5.write_bytes(b"a-different-binary")
        mq5 = ex5.with_suffix(".mq5")
        verification_module._write_compile_receipt(
            ex5.parent.parent,
            "design-lib-pub-01",
            design.strategy_id,
            verification_module.hash_ea_source(mq5),
            verification_module._hash_ex5(ex5),
        )

        with pytest.raises(ProvenanceMismatchError, match="minted code digest"):
            _service(conn, tmp_path).resolve_provenance(
                design_id="design-lib-pub-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-lib-pub-01",
            )


# --- publication ----------------------------------------------------------


class TestPublication:
    def test_native_mint_appends_a_candidate_bound_reuse_link_and_retry_converges(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        source_service, source_result = _published(conn, tmp_path)
        assert source_result.version_id is not None
        campaign = CampaignRepository(conn).get(source_result.campaign_id)
        target_design = _design(strategy_id="reuse-target-library-01")
        target_design_id = "design-reuse-target-library-01"
        target_candidate_id = "candidate-reuse-target-library-01"
        _register(
            conn,
            tmp_path,
            design=target_design,
            design_id=target_design_id,
            campaign=campaign,
        )
        source_version = source_service.library.repository.get_version(source_result.version_id)
        assert source_version is not None
        preliminary_id = f"reuse-{target_design_id}"
        inputs = {"InpMagicNumber": 781234}
        StrategyLibraryRepository(conn, artifacts=_artifacts(tmp_path)).register_evaluation_link(
            evaluation_link_id=preliminary_id,
            version_id=source_version.version_id,
            effective_inputs=inputs,
            created_at_utc=_NOW,
            campaign_id=campaign.id,
            design_id=target_design_id,
            symbol=target_design.market.symbol,
            timeframe=target_design.market.timeframe,
        )
        _write_receipt(tmp_path, target_design_id, target_design.strategy_id)
        sink = source_service.mint_publication_sink(metadata=_METADATA)
        minted = freeze_and_mint(
            VerificationWorkspace(
                conn=conn,
                workspace_root=_workspace_root(tmp_path),
                kernel_root=DEFAULT_KERNEL_ROOT,
            ),
            _deps(),
            design_id=target_design_id,
            campaign_id=campaign.campaign_id,
            candidate_id=target_candidate_id,
            generation=1,
            complexity_score=1.0,
            now_utc=_NOW,
            usage_fn=_usage_fn,
            publication_sink=sink,
        )
        assert minted["status"] == "minted"
        first = minted["publication"]
        expected_link_id = f"reuse-{target_design_id}-candidate-{target_candidate_id}"
        assert first["status"] == "linked"
        assert first["evaluation_link_id"] == expected_link_id
        assert first["version_id"] == source_version.version_id
        assert first["manifest_sha256"] == source_version.manifest_sha256
        typed = PublicationResult.from_payload(first)
        assert typed.status == "linked"
        assert typed.evaluation_link_id == expected_link_id

        repo = StrategyLibraryPublicationRepository(conn)
        preliminary = repo.get_evaluation_link(preliminary_id)
        completed = repo.get_evaluation_link(expected_link_id)
        target_candidate = CandidateRepository(conn).get(target_candidate_id)
        assert preliminary is not None and completed is not None
        assert preliminary.candidate_id is None
        assert completed.candidate_id == target_candidate.id
        assert completed.version_id == preliminary.version_id
        assert completed.manifest_sha256 == preliminary.manifest_sha256
        assert completed.effective_inputs_json == preliminary.effective_inputs_json
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute(
                "UPDATE strategy_library_evaluation_links SET candidate_id = NULL "
                "WHERE evaluation_link_id = ?",
                (expected_link_id,),
            )
        assert repo.get_evaluation_link(expected_link_id) == completed
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (1,)
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_semantic_attestations"
        ).fetchone() == (2,)

        stored_semantic = json.loads(
            conn.execute(
                "SELECT attestation_json FROM strategy_library_native_semantic_attestations "
                "WHERE design_id = ?",
                (target_design_id,),
            ).fetchone()[0]
        )
        replay = sink(
            MintPublicationRequest(
                design_id=target_design_id,
                campaign_id=campaign.campaign_id,
                candidate_id=target_candidate_id,
                now_utc="2020-02-03T00:00:00Z",
                semantic=MintSemanticObservation(
                    outcome=stored_semantic["outcome"],
                    records_observed=stored_semantic["records_observed"],
                    cleared_evidence_floor=stored_semantic["evidence_floor_cleared"],
                    example_verdicts=tuple(
                        tuple(item) for item in stored_semantic["example_verdicts"]
                    ),
                ),
            )
        )
        assert replay["status"] == "linked"
        assert replay["created"] is False
        assert replay["evaluation_link_id"] == expected_link_id
        assert repo.get_evaluation_link(preliminary_id) == preliminary
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_evaluation_links WHERE version_id = ?",
            (source_version.version_id,),
        ).fetchone() == (2,)
        assert conn.execute("SELECT count(*) FROM candidates").fetchone() == (2,)

    def test_mismatched_mint_identity_appends_no_candidate_link_or_attestation(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(conn, tmp_path)
        assert result.version_id is not None
        campaign = CampaignRepository(conn).get(result.campaign_id)
        target_id = result.design_id
        other_design = _design(strategy_id="reuse-target-negative-other-01")
        other_candidate_id = "candidate-reuse-target-negative-other-01"
        _native_mint(
            conn,
            tmp_path,
            design=other_design,
            design_id="design-reuse-target-negative-other-01",
            candidate_id=other_candidate_id,
            campaign=campaign,
        )
        StrategyLibraryRepository(conn, artifacts=_artifacts(tmp_path)).register_evaluation_link(
            evaluation_link_id=f"reuse-{target_id}",
            version_id=result.version_id,
            effective_inputs={"InpMagicNumber": 781235},
            created_at_utc=_NOW,
            campaign_id=campaign.id,
            design_id=target_id,
            symbol="EURUSD",
            timeframe="M15",
        )

        with pytest.raises(ProvenanceMismatchError):
            service.mint_publication_sink(metadata=_METADATA)(
                _native_semantic_request(
                    design_id=target_id,
                    campaign_id=campaign.campaign_id,
                    candidate_id=other_candidate_id,
                    now_utc=_NOW,
                )
            )

        assert conn.execute(
            "SELECT count(*) FROM strategy_library_evaluation_links WHERE design_id = ?",
            (target_id,),
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_semantic_attestations "
            "WHERE design_id = ?",
            (target_id,),
        ).fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (1,)

    def test_publishes_the_exact_original_bytes_and_pins_the_chain(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(conn, tmp_path)

        assert result.status == "published"
        assert result.created is True
        assert result.missing_metadata == ()
        assert result.library_strategy_id == "strategy-design-lib-pub-01"
        version = service.library.repository.get_version(result.version_id)
        assert version is not None
        assert version.provenance_sha256 == result.provenance_sha256
        assert version.source_sha256 == result.authored_source_sha256
        assert version.manifest.description == _METADATA.version_description
        assert service.library.recover_version_source(result.version_id) == (
            service.resolve_provenance(
                design_id="design-lib-pub-01",
                campaign_id="camp_lib_pub",
                candidate_id="cand-lib-pub-01",
            ).authored_source_bytes
        )
        strategy = service.library.repository.get_strategy("strategy-design-lib-pub-01")
        assert strategy is not None and strategy.name == _METADATA.name

    def test_the_published_bytes_are_the_original_not_the_instrumented_text(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        authored, instrumented = _install_generation_authority(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
        )
        service = _service(conn, tmp_path)

        result = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
            now_utc=_NOW,
            metadata=_METADATA,
        )

        stored = service.library.recover_version_source(result.version_id)
        assert stored == authored.encode("utf-8")
        assert stored != instrumented.encode("utf-8")
        assert result.authored_source_sha256 == sha256_hex(authored.encode("utf-8"))
        assert result.authored_source_sha256 != sha256_hex(instrumented.encode("utf-8"))

    def test_publication_is_idempotent_and_a_retry_never_remints(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        service = _service(conn, tmp_path)
        sink = service.mint_publication_sink(metadata=_METADATA)

        first = PublicationResult.from_payload(
            sink(
                _native_semantic_request(
                    campaign_id=campaign.campaign_id, now_utc=_NOW
                )
            )
        )
        candidates_before = conn.execute("SELECT count(*) FROM candidates").fetchone()[0]
        attempts_before = conn.execute("SELECT count(*) FROM generation_attempts").fetchone()[0]
        second = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )

        assert first.version_id == second.version_id
        assert first.created is True and second.created is False
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == candidates_before
        assert (
            conn.execute("SELECT count(*) FROM generation_attempts").fetchone()[0]
            == attempts_before
        )

    def test_different_metadata_for_one_authorship_cannot_redefine_its_version(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, published = _published(conn, tmp_path)
        different = PublicationMetadata(
            name=_METADATA.name,
            strategy_description=_METADATA.strategy_description,
            version_description="A different description of the same authorship.",
            supported_inputs=_METADATA.supported_inputs,
        )

        with pytest.raises(StrategyLibraryConflictError):
            service.register_native_authorship(
                design_id="design-lib-pub-01",
                campaign_id="camp_lib_pub",
                candidate_id="cand-lib-pub-01",
                now_utc=_LATER,
                metadata=different,
            )
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (1,)
        assert service.library.repository.get_version(published.version_id) is not None

    def test_missing_metadata_creates_a_durable_pending_item(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(conn, tmp_path, metadata=None)

        assert result.status == "registration_pending"
        assert result.created is True
        assert result.version_id is None
        assert result.missing_metadata == (
            "name",
            "strategy_description",
            "version_description",
            "supported_inputs",
        )
        row = service.get_pending_registration(result.pending_id)
        assert row is not None
        assert row.design_id == "design-lib-pub-01"
        assert row.provenance_sha256 == result.provenance_sha256
        # Stored sorted (one canonical digest for one missing set); reported in
        # the canonical field order every payload uses.
        assert sorted(row.missing_metadata) == sorted(result.missing_metadata)
        assert result.missing_metadata == (
            "name",
            "strategy_description",
            "version_description",
            "supported_inputs",
        )
        assert row.library_strategy_id == "strategy-design-lib-pub-01"

        # The SAME unresolved call converges on the same durable item.
        replay = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
        )
        assert replay.pending_id == result.pending_id
        assert replay.created is False
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_registration_pending"
        ).fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (0,)

    def test_partial_metadata_names_only_the_missing_fields(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(
            conn,
            tmp_path,
            metadata=PublicationMetadata(
                name="   ",
                strategy_description=_METADATA.strategy_description,
                supported_inputs=(),
            ),
        )

        assert result.status == "registration_pending"
        assert result.missing_metadata == ("name", "version_description")

    def test_a_pending_item_is_completed_later_without_re_minting(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, pending = _published(conn, tmp_path, metadata=None)
        candidates_before = conn.execute("SELECT count(*) FROM candidates").fetchone()[0]

        completed = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )

        assert completed.status == "published"
        assert completed.created is True
        assert completed.pending_id is None
        assert conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == candidates_before
        # The pending item remains as history, and its completion is DERIVED
        # from the version that now carries the same provenance digest.
        assert service.get_pending_registration(pending.pending_id) is not None
        assert [
            version.version_id
            for version in service.library.repository.versions_for_provenance(
                pending.provenance_sha256
            )
        ] == [completed.version_id]

    def test_a_pending_item_reports_the_native_attestation_it_will_replay(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The mint's verdict is DURABLE while the registration is pending.

        This is the defect the durable attestation closes. The mint observed a
        semantic verdict, the metadata was not confirmed yet, so no version
        exists -- and the verdict must not be lost with the process. Reporting
        `attested_evidence` is what keeps that distinguishable from a chain that
        has no semantic evidence at all, and the row it names is what the later
        completion REPLAYS rather than restates.
        """
        service, result = _published(
            conn,
            tmp_path,
            metadata=None,
        )

        assert result.status == "registration_pending"
        assert result.attested_evidence == ("semantic",)
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_semantic_attestations"
        ).fetchone() == (1,)
        assert (
            conn.execute("SELECT count(*) FROM strategy_library_technical_evidence").fetchone()
            == (0,)
        )

        completed = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )

        assert completed.status == "published"
        assert completed.technical_qualification is not None
        assert completed.technical_qualification.state_of("semantic") == "passed"
        semantic = [
            row
            for row in service.list_technical_evidence(completed.version_id)
            if row.check_kind == "semantic"
        ]
        assert [row.state for row in semantic] == ["passed"]
        # The replayed observation keeps the MINT's own timestamp, because it is
        # the observation that was made -- not the moment it was re-read.
        assert semantic[0].observed_at_utc == _NOW

    def test_a_pending_call_without_a_native_attestation_says_so(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """No attestation is reported as an absence, never as a pending PASS."""
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        service = _service(conn, tmp_path)
        pending = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
        )

        assert pending.status == "registration_pending"
        assert pending.attested_evidence == ()
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_semantic_attestations"
        ).fetchone() == (0,)

    def test_an_input_the_design_does_not_declare_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, _result = _published(conn, tmp_path, metadata=None)
        with pytest.raises(PublicationContractError, match="not declared by design"):
            service.register_native_authorship(
                design_id="design-lib-pub-01",
                campaign_id="camp_lib_pub",
                candidate_id="cand-lib-pub-01",
                now_utc=_NOW,
                metadata=PublicationMetadata(
                    name="x",
                    strategy_description="y",
                    version_description="z",
                    supported_inputs=(
                        LibrarySupportedInput(name="NotAParameter", kind="float", required=False),
                    ),
                ),
            )
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (0,)

    @pytest.mark.parametrize(
        ("declared", "expected_message"),
        (
            # A real parameter, wrong type: the design says `int`.
            (
                LibrarySupportedInput(name="FastPeriod", kind="float", required=True),
                "declared kind 'float'",
            ),
            (
                LibrarySupportedInput(
                    name="FastPeriod", kind="integer", required=True, minimum=1, maximum=50
                ),
                "below the frozen design's own lower bound",
            ),
            (
                LibrarySupportedInput(
                    name="FastPeriod", kind="integer", required=True, minimum=2, maximum=500
                ),
                "above the frozen design's own upper bound",
            ),
            (
                LibrarySupportedInput(
                    name="FastPeriod", kind="integer", required=True, maximum=50
                ),
                "omits its frozen lower bound",
            ),
            (
                LibrarySupportedInput(
                    name="FastPeriod", kind="integer", required=True, minimum=2
                ),
                "omits its frozen upper bound",
            ),
            # A kernel-owned input whose real MQL5 type is `bool`.
            (
                LibrarySupportedInput(name="InpDiagnosticMode", kind="integer", required=False),
                "declared kind 'integer'",
            ),
            (
                LibrarySupportedInput(
                    name="InpDiagnosticMode",
                    kind="boolean",
                    required=False,
                    minimum=0,
                    maximum=1,
                ),
                "numeric bounds cannot describe it",
            ),
            # A fixed-lot design pins `InpRiskPerTrade` to zero.
            (
                LibrarySupportedInput(
                    name="InpRiskPerTrade", kind="float", required=False, minimum=0, maximum=50
                ),
                "above the frozen design's own upper bound",
            ),
        ),
    )
    def test_a_contract_the_frozen_design_contradicts_is_refused(
        self,
        conn: sqlite3.Connection,
        tmp_path: Path,
        declared: LibrarySupportedInput,
        expected_message: str,
    ) -> None:
        """A NAME is not a contract: the TYPE and the RANGE are checked too.

        Every case here is a claim the frozen design refutes -- and each one
        would otherwise be buried in an immutable manifest digest, so the refusal
        has to happen before publication rather than be reported afterwards.
        """
        service, _result = _published(conn, tmp_path, metadata=None)
        with pytest.raises(PublicationContractError, match=expected_message):
            service.register_native_authorship(
                design_id="design-lib-pub-01",
                campaign_id="camp_lib_pub",
                candidate_id="cand-lib-pub-01",
                now_utc=_NOW,
                metadata=PublicationMetadata(
                    name="x",
                    strategy_description="y",
                    version_description="z",
                    supported_inputs=(declared,),
                ),
            )
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (0,)

    def test_the_frozen_range_is_source_specific_not_a_global_ceiling(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design().model_copy(update={
            "parameters": (
                _design().parameters[0].model_copy(update={"default": 60, "maximum": 100}),
            ),
        })
        metadata = PublicationMetadata(
            name="higher-bound source",
            strategy_description="A separate source with its own larger input range.",
            version_description="The source's explicit range extends to 100.",
            supported_inputs=(
                LibrarySupportedInput(
                    name="FastPeriod", kind="integer", required=True, minimum=2, maximum=100
                ),
            ),
        )

        service, result = _published(
            conn, tmp_path, strategy_id=design.strategy_id, metadata=metadata, design=design
        )

        assert result.status == "published"
        version = service.library.repository.get_version(result.version_id)
        assert version is not None
        (supported,) = version.manifest.supported_inputs
        assert (supported.minimum, supported.maximum) == (2, 100)

    def test_a_narrower_contract_inside_the_frozen_range_is_accepted(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Narrowing is legitimate; only widening contradicts the design."""
        service, _result = _published(conn, tmp_path, metadata=None)
        published = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_NOW,
            metadata=PublicationMetadata(
                name="x",
                strategy_description="y",
                version_description="z",
                supported_inputs=(
                    LibrarySupportedInput(
                        name="FastPeriod", kind="integer", required=True, minimum=5, maximum=20
                    ),
                ),
            ),
        )

        assert published.status == "published"
        pinned = service.library.repository.get_version(published.version_id)
        assert pinned is not None
        (declared,) = pinned.manifest.supported_inputs
        assert (declared.minimum, declared.maximum) == (5, 20)


# --- technical evidence --------------------------------------------------


def _subject(service: StrategyLibraryPublicationService) -> tuple[str, str]:
    provenance = service.resolve_provenance(
        design_id="design-lib-pub-01",
        campaign_id="camp_lib_pub",
        candidate_id="cand-lib-pub-01",
    )
    return provenance.instrumented_source_sha256, provenance.ex5_sha256


class TestTechnicalEvidence:
    def test_a_mint_without_smoke_is_retained_but_not_qualified(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(conn, tmp_path)
        qualification = result.technical_qualification

        assert qualification is not None
        assert qualification.state_of("compile") == "passed"
        assert qualification.state_of("static") == "passed"
        assert qualification.state_of("semantic") == "passed"
        assert qualification.state_of("smoke") == "missing"
        assert qualification.qualified is False
        assert qualification.eligible_for_compatibility_execution is False
        # ...and it is still retained and readable.
        assert service.library.repository.get_version(result.version_id) is not None

    def test_a_native_smoke_record_is_historical_context_never_a_pass(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A lifecycle record still qualifies nothing, now that receipts exist.

        `_drive_native_smoke` runs the real boundary writers, so the row it
        leaves is the best case the native path can produce -- and it is still
        not a PASS. The row stores no source digest and no binary digest, and
        `rtb.campaign.machine.transition()` reaches `SMOKE_TEST_PASSED` with no
        report behind it, so the state can never be bound to the compiled binary
        this version pins. This chain has no migration-089 receipt, and the
        honest projection is `unavailable`: retained and readable as history, and
        NOT qualified. `TestNativeSmokeEvidence` proves the same chain qualifies
        once the RUN itself records what it observed.
        """
        service, result = _published(conn, tmp_path)
        _drive_native_smoke(conn, tmp_path, candidate_id="cand-lib-pub-01")

        completed = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )

        assert completed.version_id == result.version_id
        assert completed.technical_qualification is not None
        assert completed.technical_qualification.state_of("smoke") == "unavailable"
        assert completed.technical_qualification.qualified is False
        assert completed.technical_qualification.eligible_for_compatibility_execution is False
        smoke = completed.technical_qualification.to_document()["checks"]["smoke"]
        assert smoke["state"] == "unavailable"
        # The absence describes an observation taken NOW, never the lifecycle
        # record's own moment dressed up as the moment a check ran.
        assert smoke["observed_at_utc"] == _LATER
        assert "2020-02-04T00:00:00Z" in smoke["detail"]["reason"]
        assert "historical context" in smoke["detail"]["reason"]
        # Disclosure only: the record's own reason text stated a trade count.
        assert smoke["detail"]["trades"] == 5
        assert smoke["context"]["design_id"] == "design-lib-pub-01"
        # The stored row carries NO subject, because nothing was observed
        # against this chain's source or binary.
        stored = [
            row
            for row in service.list_technical_evidence(result.version_id)
            if row.check_kind == "smoke"
        ]
        assert stored[-1].state == "unavailable"
        assert stored[-1].subject_source_sha256 is None
        assert stored[-1].subject_ex5_sha256 is None

    def test_an_observation_of_other_artifacts_is_recorded_stale_never_passed(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The subject guard, pinned at the level it is implemented.

        NO CALLER can reach this branch any more -- every SUBJECT-BEARING
        observation the service records is derived from authority, so its subject
        IS the chain's (smoke carries no subject at all; see
        `_native_smoke_observation()`). The guard stays because it is what keeps
        a FUTURE native source honest: if a resolver ever paired one authority's
        verdict with another authority's artifacts, this is the code that would
        downgrade it to `stale` instead of letting it qualify a version. Pinned
        directly, on the private recorder, precisely because the public surface
        no longer can.
        """
        service, result = _published(conn, tmp_path)
        provenance = service.resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
        )

        service._record_observation(
            version_id=result.version_id,
            provenance=provenance,
            observation=TechnicalEvidenceObservation(
                check_kind="smoke",
                state="passed",
                observed_at_utc=_LATER,
                subject_source_sha256="a" * 64,
                subject_ex5_sha256="b" * 64,
                detail=CheckDetail(trades=9),
            ),
            context=provenance.evidence_context(),
            recorded_at_utc=_LATER,
        )

        qualification = service.qualification_for_version(result.version_id)
        assert qualification.state_of("smoke") == "stale"
        assert qualification.qualified is False
        smoke = qualification.to_document()["checks"]["smoke"]
        assert smoke["detail"]["subject_mismatch"] == [
            {
                "expected": _subject(service)[0],
                "field": "subject_source_sha256",
                "observed": "a" * 64,
            },
            {
                "expected": _subject(service)[1],
                "field": "subject_ex5_sha256",
                "observed": "b" * 64,
            },
        ]

    def test_a_semantic_verdict_that_never_cleared_the_floor_is_not_qualified(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The native verdict is mapped, never assumed from its presence.

        The sink is handed the mint's own observation -- including one that did
        NOT clear the evidence floor, which the native gate would normally
        prevent. The mapping must report what it read rather than a PASS, so the
        projection's contract does not depend on a caller having gated first.
        """
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        service = _service(conn, tmp_path)

        payload = service.mint_publication_sink(metadata=_METADATA)(
            _native_semantic_request(
                campaign_id=campaign.campaign_id,
                now_utc=_NOW,
                records_observed=1,
                cleared_evidence_floor=False,
            )
        )
        result = PublicationResult.from_payload(payload)

        qualification = result.technical_qualification
        assert qualification is not None
        assert qualification.state_of("semantic") == "failed"
        assert qualification.qualified is False

    def test_a_version_with_no_recorded_evidence_reports_missing_not_approved(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, _result = _published(conn, tmp_path)
        provenance = service.resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
        )
        # A version written through the storage facade alone -- no projection --
        # is a real state (T1-era or direct registry access), and it must read
        # as `missing`, never as qualified.
        service.library.repository.register_strategy(
            library_strategy_id="strategy-direct-only",
            name="direct",
            description="direct registration fixture",
            created_at_utc=_NOW,
        )
        manifest = build_version_manifest(
            library_strategy_id="strategy-direct-only",
            version_id="v-direct-only",
            description="no evidence recorded for this version",
            source_sha256=provenance.authored_source_sha256,
            dependencies=LibraryDependencyManifest(
                kernel_version=provenance.kernel_version,
                dependencies=provenance.kernel_files,
            ),
            supported_inputs=(),
            provenance_sha256=provenance.provenance_sha256,
        )
        published = service.library.publish_version(
            manifest=manifest,
            source_bytes=provenance.authored_source_bytes,
            registration_request_id="req-direct-only",
            created_at_utc=_NOW,
        )

        qualification = service.qualification_for_version(published.version.version_id)

        assert qualification.qualified is False
        for check in qualification.checks:
            assert check.recorded is False
            assert check.state == "missing"
        assert [check.check_kind for check in qualification.checks] == list(LIBRARY_CHECK_KINDS)

    def test_a_smoke_transition_with_an_unusable_timestamp_is_unavailable(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Fail closed: an unattributable timestamp is not a PASS.

        The evidence table only stores canonical UTC timestamps, and the service
        must not coerce one to make a native record fit -- a smoke PASS whose
        moment cannot be stated is reported as `unavailable` rather than passed.
        """
        service, result = _published(conn, tmp_path, metadata=None)
        candidate = CandidateRepository(conn).get("cand-lib-pub-01")
        TransitionLogRepository(conn).append(
            campaign_id=candidate.campaign_id,
            candidate_id=candidate.id,
            from_state="COMPILED",
            to_state="SMOKE_TEST_PASSED",
            reason="smoke:passed:trades=5:min=1",
            occurred_at_utc="2020-02-04 00:00:00",
        )

        published = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_NOW,
            metadata=_METADATA,
        )

        qualification = published.technical_qualification
        assert qualification is not None
        assert qualification.state_of("smoke") == "unavailable"
        assert qualification.qualified is False
        smoke = qualification.to_document()["checks"]["smoke"]
        # The unreadable moment is DESCRIBED, never embedded: no unchecked text
        # from a lifecycle row reaches an immutable evidence row.
        assert "2020-02-04 00:00:00" not in smoke["detail"]["reason"]
        assert "not a canonical UTC timestamp" in smoke["detail"]["reason"]
        assert result.pending_id is not None

    def test_a_public_state_transition_cannot_qualify_smoke(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """THE NEGATIVE TRANSITION: no report, no receipt, no qualification.

        This is the exact reachability the earlier revision missed, pinned from
        the other side of `_drive_native_smoke`. `rtb.campaign.machine.
        transition()` is public and guards only the write-once targets, so
        `COMPILED -> SMOKE_TEST_PASSED` is written here by a caller with a usage
        snapshot, no `BacktestReport` anywhere, and a reason that says outright
        that no smoke run happened. The version must still refuse to call that
        row a PASS, because the row cannot be bound to the binary the chain
        pins -- a state name is not evidence.
        """
        from rtb.campaign.machine import transition as machine_transition
        from rtb.campaign.pipeline import record_compile_result
        from rtb.campaign.states import CandidateState

        service, result = _published(conn, tmp_path)
        campaign_row = CampaignRepository(conn).get("camp_lib_pub")
        candidate = CandidateRepository(conn).get("cand-lib-pub-01")
        compiled = record_compile_result(
            conn,
            campaign=campaign_row,
            candidate=candidate,
            usage=_usage(),
            now_utc="2020-02-03T00:00:00Z",
            ex5_path=_ex5_path(tmp_path, "design-lib-pub-01", "lib-pub-01"),
        )
        machine_transition(
            conn,
            campaign=campaign_row,
            candidate=compiled,
            target_state=CandidateState.SMOKE_TEST_PASSED,
            now_utc="2020-02-04T00:00:00Z",
            usage=_usage(),
            reason="no smoke run happened; this row is hand-written",
        )

        # The public machine really does permit the state, with no report.
        rows = TransitionLogRepository(conn).list_for_candidate(candidate.id)
        assert rows[-1].to_state == "SMOKE_TEST_PASSED"
        assert rows[-1].reason == "no smoke run happened; this row is hand-written"

        completed = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )

        qualification = completed.technical_qualification
        assert qualification is not None
        assert completed.version_id == result.version_id
        assert qualification.state_of("smoke") == "unavailable"
        assert qualification.qualified is False
        assert qualification.eligible_for_compatibility_execution is False
        smoke = qualification.to_document()["checks"]["smoke"]
        # No `trades=<n>` token was ever stated, and none is invented.
        assert "trades" not in smoke["detail"]

    def test_the_newest_observation_for_a_check_kind_is_the_current_one(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The absence placeholder is written FIRST, then superseded.

        Both rows are real: the first registration ran before the candidate had
        a lifecycle record, and the second ran after the pipeline wrote one. The
        projection reports the newest row per check kind -- and the newer row is
        the historical-context reading, because a lifecycle record can never
        qualify smoke. Reacting to it is still worth doing: the version stays
        readable, and the reason now names the transition it found.
        """
        service, result = _published(conn, tmp_path)
        assert service.qualification_for_version(result.version_id).state_of("smoke") == "missing"

        _drive_native_smoke(conn, tmp_path, candidate_id="cand-lib-pub-01")
        service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
        )

        history = [
            row.state
            for row in service.list_technical_evidence(result.version_id)
            if row.check_kind == "smoke"
        ]
        assert history == ["missing", "unavailable"]
        current = service.qualification_for_version(result.version_id)
        assert current.state_of("smoke") == "unavailable"
        assert current.qualified is False

    def test_a_completion_call_never_erases_an_observed_verdict(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The regression this rule exists for, at the level it was caused.

        `_published` published with the semantic VERIFIED verdict the native
        mint attested. A later completion call has no new semantic observation
        to add (the verdict cannot be re-obtained without another terminal
        backtest), so the service must not re-assert `semantic: missing` at a
        LATER rowid -- and because the newest row for a check kind is the
        version's current state, doing so would silently disqualify the version
        it was completing.
        """
        service, result = _published(conn, tmp_path)
        _drive_native_smoke(conn, tmp_path, candidate_id="cand-lib-pub-01")

        completed = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
        )

        qualification = completed.technical_qualification
        assert qualification is not None
        assert qualification.state_of("semantic") == "passed"
        # The smoke row is re-observed and stays unqualified; the SEMANTIC
        # verdict is the one whose later-rowid absence would erase it.
        assert qualification.state_of("smoke") == "unavailable"
        assert qualification.qualified is False
        semantics = [
            row
            for row in service.list_technical_evidence(result.version_id)
            if row.check_kind == "semantic"
        ]
        assert [row.state for row in semantics] == ["passed"]

    def test_a_native_smoke_run_cannot_invent_the_semantic_verdict(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The other direction of the same rule, and the honest one.

        Nothing attested a semantic verdict here (the projection never ran at
        the mint boundary), so the absence IS recorded -- a value the suppressed
        rule must not skip -- and a later native lifecycle record refreshes only
        the smoke row, which it cannot turn into a PASS. The version stays
        retained and NOT eligible for reuse: mint status never substitutes for a
        check nobody observed, and this is exactly the state the audit requires
        to be visible rather than green.
        """
        service, result = _published_without_semantic(conn, tmp_path)
        _drive_native_smoke(conn, tmp_path, candidate_id="cand-lib-pub-01")

        completed = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
        )

        qualification = completed.technical_qualification
        assert qualification is not None
        assert qualification.state_of("compile") == "passed"
        assert qualification.state_of("static") == "passed"
        assert qualification.state_of("smoke") == "unavailable"
        assert qualification.state_of("semantic") == "missing"
        assert qualification.qualified is False
        assert qualification.eligible_for_compatibility_execution is False
        assert service.library.repository.get_version(result.version_id) is not None
        semantic = qualification.to_document()["checks"]["semantic"]
        assert "native semantic attestation" in semantic["detail"]["reason"]

    def test_a_link_call_still_records_absence_while_nothing_was_observed(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Suppression is scoped to EVIDENCE THAT EXISTS, not to the link path.

        A version written through the storage facade alone (T1-era or direct
        registry access) carries no evidence rows, and the first projection over
        it must still record what is genuinely unobserved -- otherwise a
        reachable chain could never report, or later complete, its absent checks.
        """
        design = _design()
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )
        service = _service(conn, tmp_path)
        provenance = service.resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
        )
        service.library.repository.register_strategy(
            library_strategy_id="strategy-direct-only",
            name="direct",
            description="direct registration fixture",
            created_at_utc=_NOW,
        )
        direct = service.library.publish_version(
            manifest=build_version_manifest(
                library_strategy_id="strategy-direct-only",
                version_id="v-direct-only",
                description="no evidence recorded for this version",
                source_sha256=provenance.authored_source_sha256,
                dependencies=LibraryDependencyManifest(
                    kernel_version=provenance.kernel_version,
                    dependencies=provenance.kernel_files,
                ),
                supported_inputs=(),
                provenance_sha256=provenance.provenance_sha256,
            ),
            source_bytes=provenance.authored_source_bytes,
            registration_request_id="req-direct-only",
            created_at_utc=_NOW,
        )

        linked = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
        )

        assert linked.version_id == direct.version.version_id
        qualification = service.qualification_for_version(direct.version.version_id)
        assert qualification.state_of("compile") == "passed"
        assert qualification.state_of("static") == "passed"
        assert qualification.state_of("smoke") == "missing"
        assert qualification.state_of("semantic") == "missing"
        assert qualification.qualified is False


# --- publication payload round trip ---------------------------------------


class TestPublicationPayloadRoundTrip:
    """`to_payload()` / `from_payload()` is a contract, not a test convenience.

    The projection is what an MCP/HTTP consumer actually holds, so reading it
    back has to be lossless -- including the four-check qualification, whose
    `qualified` flag is DERIVED from the states rather than trusted from the
    document.
    """

    def test_a_qualified_publication_round_trips_exactly(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The `qualified: true` branch is pinned through the PRIVATE recorder.

        No PUBLIC path can produce a qualified version any more: there is no
        authenticated subject-bound smoke receipt, so the resolver reports
        `unavailable` and a caller can declare nothing (the MCP adapter refuses
        an `observations` key by name). The payload contract still has to carry
        the branch, so it is driven at the level it is implemented -- one
        subject-matched `passed` row -- and what is asserted is that reading the
        payload back RE-DERIVES `qualified` instead of trusting the document.
        """
        service, published = _published(conn, tmp_path)
        provenance = service.resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
        )
        subject_source, subject_ex5 = _subject(service)
        service._record_observation(
            version_id=published.version_id,
            provenance=provenance,
            observation=TechnicalEvidenceObservation(
                check_kind="smoke",
                state="passed",
                observed_at_utc=_LATER,
                subject_source_sha256=subject_source,
                subject_ex5_sha256=subject_ex5,
                detail=CheckDetail(trades=5),
            ),
            context=provenance.evidence_context(),
            recorded_at_utc=_LATER,
        )
        completed = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
        )
        payload = completed.to_payload()
        assert payload["technical_qualification"]["qualified"] is True

        rebuilt = PublicationResult.from_payload(payload)

        assert rebuilt.to_payload() == payload
        assert rebuilt.version_id == published.version_id
        assert rebuilt.technical_qualification is not None
        assert rebuilt.technical_qualification.qualified is True
        assert [
            check.check_kind for check in rebuilt.technical_qualification.checks
        ] == list(LIBRARY_CHECK_KINDS)

    def test_a_pending_payload_round_trips_without_inventing_a_version(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _service_instance, pending = _published(conn, tmp_path, metadata=None)
        payload = pending.to_payload()

        rebuilt = PublicationResult.from_payload(payload)

        assert rebuilt.to_payload() == payload
        assert rebuilt.version_id is None
        assert rebuilt.technical_qualification is None
        assert rebuilt.attested_evidence == ("semantic",)

    def test_a_payload_that_omits_a_mandatory_identity_is_refused(self) -> None:
        with pytest.raises(PublicationContractError, match="must carry status"):
            PublicationResult.from_payload({})
        with pytest.raises(PublicationContractError, match="must carry reason"):
            PublicationResult.from_payload({"status": "published"})
        with pytest.raises(PublicationContractError, match="created"):
            PublicationResult.from_payload(
                {
                    "status": "published",
                    "reason": "why",
                    "design_id": "d",
                    "campaign_id": "c",
                    "candidate_id": "k",
                    "library_strategy_id": "s",
                    "provenance_sha256": "a" * 64,
                    "authored_source_sha256": "b" * 64,
                }
            )


# --- mint boundary --------------------------------------------------------


class TestMintBoundaryProjection:
    def test_a_successful_mint_publishes_beside_its_native_result(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        service = _service(conn, tmp_path)

        result = _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
            publication_sink=service.mint_publication_sink(metadata=_METADATA),
        )

        assert result["status"] == "minted"
        publication = result["publication"]
        assert publication["status"] == "published"
        assert publication["design_id"] == "design-lib-pub-01"
        assert publication["technical_qualification"]["checks"]["semantic"]["state"] == "passed"
        assert publication["technical_qualification"]["checks"]["smoke"]["state"] == "missing"
        assert publication["technical_qualification"]["qualified"] is False

    def test_a_failing_projection_leaves_the_native_mint_successful_and_retryable(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        service = _service(conn, tmp_path)
        failing = PublicationMetadata(
            name="x",
            strategy_description="y",
            version_description="z",
            supported_inputs=(
                LibrarySupportedInput(name="NotAParameter", kind="float", required=False),
            ),
        )

        result = _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
            publication_sink=service.mint_publication_sink(metadata=failing),
        )

        assert result["status"] == "minted"
        assert result["candidate_state"] == "GENERATED"
        assert result["publication"]["status"] == "failed"
        assert result["publication"]["error"] == "PublicationContractError"
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (0,)
        candidates_before = conn.execute("SELECT count(*) FROM candidates").fetchone()[0]
        # The native verdict survived the fault: the projection persists the
        # attestation BEFORE it validates any metadata, which is the whole reason
        # the failed call is recoverable without minting again.
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_semantic_attestations"
        ).fetchone() == (1,)

        # The retry calls publication ALONE: no re-mint, no recompile, no
        # backtest, and no new candidate or generation attempt. The semantic
        # verdict is REPLAYED from the durable attestation rather than restated
        # by this caller -- it has no way to state one.
        retried = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
            now_utc=_NOW,
            metadata=_METADATA,
        )
        assert retried.status == "published"
        assert retried.attested_evidence == ("semantic",)
        assert retried.technical_qualification is not None
        assert retried.technical_qualification.state_of("semantic") == "passed"
        assert conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == candidates_before
        assert conn.execute("SELECT count(*) FROM generation_attempts").fetchone()[0] == 0

    def test_an_absent_sink_leaves_the_native_payload_unchanged(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        result = _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )

        assert "publication" not in result
        assert result["status"] == "minted"
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (0,)

    def test_a_sink_returning_a_non_mapping_is_reported_as_a_failure(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design()
        campaign = _campaign(conn)
        result = _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
            publication_sink=lambda request: "not-a-payload",
        )

        assert result["status"] == "minted"
        assert result["publication"] == {
            "status": "failed",
            "error": "PublicationPayloadError",
            "message": "the publication sink returned str, not a mapping payload",
        }

    def test_a_sink_fault_reports_a_bounded_kind_and_never_its_message(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The post-mint projection's fault travels as a KIND, not as text.

        The sink is application-supplied, so its exception can carry anything --
        here a path-shaped and secret-shaped message on purpose. The payload is
        a tool result handed to a client, so the message must not travel: the
        type name is bounded and enough to act on, and the details stay in the
        process that produced them.
        """
        design = _design()
        campaign = _campaign(conn)
        secret = "C:/Users/operator/private/authority-token-9f3c.json"

        def _exploding_sink(request: object) -> dict[str, object]:
            del request
            raise RuntimeError(f"failed to open {secret}")

        result = _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
            publication_sink=_exploding_sink,
        )

        assert result["status"] == "minted"
        publication = result["publication"]
        assert publication["status"] == "failed"
        assert publication["error"] == "RuntimeError"
        assert secret not in json.dumps(publication)
        assert "failed to open" not in json.dumps(publication)

    def test_a_dynamically_named_error_is_reported_as_a_bounded_kind(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Even a type NAME is untrusted input, so it is bounded too."""
        design = _design()
        campaign = _campaign(conn)
        hostile_name = "token-" + ("A" * 200)
        hostile_type = type(hostile_name, (Exception,), {})

        def _exploding_sink(request: object) -> dict[str, object]:
            del request
            raise hostile_type("whatever")

        result = _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
            publication_sink=_exploding_sink,
        )

        assert result["publication"]["error"] == "PublicationProjectionError"
        assert hostile_name not in json.dumps(result["publication"])


# --- work unit T3.1: subject-bound native smoke evidence ------------------


def _advancing_clock(*, start_second: int = 0):
    """A clock that MOVES on every read, the way a real one does.

    The causality tests depend on the durable ORDER of several runs, and a
    frozen clock would collapse distinct measurements onto one moment. The same
    instant is exercised deliberately in its own test, where it is the point.
    """
    state = {"second": start_second}

    def _now() -> str:
        state["second"] += 1
        return (
            datetime(2020, 2, 3, tzinfo=UTC)
            + timedelta(seconds=state["second"])
        ).strftime("%Y-%m-%dT%H:%M:%SZ")

    return _now


def _service_sink(service: StrategyLibraryPublicationService, *, now_fn=None):
    """The PRODUCTION sink shape: one callable, and the service sees every phase."""
    clock = now_fn or (lambda: _NOW)
    return lambda request: service.record_native_smoke_evidence(
        request, now_utc=clock()
    )


def _native_smoke_run(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    service: StrategyLibraryPublicationService,
    design_id: str,
    smoke_fn=None,
    sink=None,
    now_fn=None,
) -> dict[str, object]:
    """Run the REAL `verify_smoke` seam against the service's own producer.

    Nothing is stubbed but the terminal itself: `verify_smoke` hashes both
    artifacts and the compile receipt on each side of the injected smoke run,
    and the sink is the production `record_native_smoke_evidence`. Both phases
    travel through it, so a caller that overrides `sink` is replacing the
    durable store -- which is exactly how the persistence-failure case is
    exercised.
    """
    return verify_smoke(
        VerificationWorkspace(
            conn=conn,
            workspace_root=_workspace_root(tmp_path),
            kernel_root=DEFAULT_KERNEL_ROOT,
        ),
        VerificationDeps(
            compile_fn=_default_compile_fn,
            smoke_fn=smoke_fn or _default_smoke_fn,
            diagnostic_backtest_fn=_default_diagnostic_fn,
        ),
        design_id=design_id,
        evidence_sink=sink or _service_sink(service, now_fn=now_fn),
    )


def _published_with_native_smoke(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design_id: str = "design-lib-pub-01",
    candidate_id: str = "cand-lib-pub-01",
    strategy_id: str = "lib-pub-01",
    metadata: PublicationMetadata | None = _METADATA,
    smoke_fn=None,
) -> tuple[StrategyLibraryPublicationService, PublicationResult, dict[str, object]]:
    """Smoke FIRST (pre-mint, as production does), then mint, then project.

    The ordering is the point rather than convenience: `run_smoke` is an
    authoring tool, so its receipt is written before any candidate exists, and
    the publication path that runs after the mint is what links it to a version.
    """
    design = _design(strategy_id=strategy_id)
    campaign = _campaign(conn)
    _register(conn, tmp_path, design=design, design_id=design_id, campaign=campaign)
    _write_receipt(tmp_path, design_id, design.strategy_id)
    service = _service(conn, tmp_path)
    smoke = _native_smoke_run(
        conn, tmp_path, service=service, design_id=design_id, smoke_fn=smoke_fn
    )
    minted = freeze_and_mint(
        VerificationWorkspace(
            conn=conn,
            workspace_root=_workspace_root(tmp_path),
            kernel_root=DEFAULT_KERNEL_ROOT,
        ),
        _deps(),
        design_id=design_id,
        campaign_id=campaign.campaign_id,
        candidate_id=candidate_id,
        generation=1,
        complexity_score=1.0,
        now_utc="2020-02-02T00:00:00Z",
        usage_fn=_usage_fn,
    )
    assert minted["status"] == "minted"
    payload = service.mint_publication_sink(metadata=metadata)(
        _native_semantic_request(
            design_id=design_id,
            campaign_id=campaign.campaign_id,
            candidate_id=candidate_id,
            now_utc=_NOW,
        )
    )
    return service, PublicationResult.from_payload(payload), smoke


def _smoke_state(result: PublicationResult) -> str:
    assert result.technical_qualification is not None
    return result.technical_qualification.state_of("smoke")


def _smoke_receipt_insert(
    conn: sqlite3.Connection,
    *,
    receipt_id: str,
    design_id: str,
    campaign_row_id: int,
    campaign_id: str,
    strategy_id: str,
    subject_source_sha256: str,
    subject_ex5_sha256: str,
    passed: bool = True,
    trades: int = 5,
    attempt_id: str | None = None,
    document: dict[str, object] | None = None,
    observed_at_utc: str = _NOW,
    run_identity: str = "0" * 31 + "1",
    phase: str = "observed",
    with_claim: bool = True,
) -> None:
    """Insert one smoke row DIRECTLY, as a tamperer with SQL access would.

    The schema is the only thing standing between this and a stored observation,
    so the tests below use it to build rows that are internally consistent --
    and then check that the SERVICE, which knows what an observation is, refuses
    the ones the schema cannot describe.

    AN OBSERVED ROW NOW OWES ITS RUN'S CLAIM, so this helper writes the `claimed`
    companion FIRST -- same run identity, same nine subject columns -- whenever the
    caller asks for an `observed` row. The CLAIM's document is always the
    well-formed one, which leaves the row UNDER TEST as the only forged thing in
    the pair: a helper that forged both halves would no longer be testing the
    observation, it would be testing the claim. A caller that wants to prove the
    claim-requirement trigger itself does so by calling this with
    `phase="observed"` and a run identity no claim names, which is exactly what
    `TestNativeSmokeClaims` does; `with_claim=False` suppresses the companion so
    that case can be built at all.
    """
    if phase == "observed" and with_claim:
        _smoke_receipt_insert(
            conn,
            receipt_id=f"{receipt_id}-claim",
            design_id=design_id,
            campaign_row_id=campaign_row_id,
            campaign_id=campaign_id,
            strategy_id=strategy_id,
            subject_source_sha256=subject_source_sha256,
            subject_ex5_sha256=subject_ex5_sha256,
            attempt_id=attempt_id,
            observed_at_utc=observed_at_utc,
            run_identity=run_identity,
            phase="claimed",
        )
    payload = (
        document
        if document is not None
        else _smoke_document(
            design_id=design_id,
            campaign_id=campaign_id,
            strategy_id=strategy_id,
            attempt_id=attempt_id,
            subject_source_sha256=subject_source_sha256,
            subject_ex5_sha256=subject_ex5_sha256,
            run_identity=run_identity,
            observed_at_utc=observed_at_utc,
            passed=passed,
            trades=trades,
            phase=phase,
        )
    )
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    conn.execute(
        "INSERT INTO strategy_library_native_smoke_receipts ("
        "smoke_receipt_id, run_identity, phase, design_id, campaign_row_id, campaign_id, "
        "strategy_id, generation_attempt_id, subject_source_sha256, subject_ex5_sha256, "
        "receipt_source_sha256, receipt_ex5_sha256, passed, trades, receipt_json, "
        "receipt_sha256, observed_at_utc, recorded_at_utc) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            receipt_id,
            run_identity,
            phase,
            design_id,
            campaign_row_id,
            campaign_id,
            strategy_id,
            attempt_id,
            subject_source_sha256,
            subject_ex5_sha256,
            subject_source_sha256,
            subject_ex5_sha256,
            None if phase == "claimed" else int(passed),
            None if phase == "claimed" else trades,
            encoded,
            sha256_hex(encoded.encode()),
            observed_at_utc,
            observed_at_utc,
        ),
    )


def _smoke_document(
    *,
    design_id: str,
    campaign_id: str,
    strategy_id: str,
    attempt_id: str | None,
    subject_source_sha256: str,
    subject_ex5_sha256: str,
    run_identity: str,
    observed_at_utc: str,
    passed: bool,
    trades: int,
    phase: str,
) -> dict[str, object]:
    """The stored document shape of one phase, built by hand."""
    payload: dict[str, object] = {
        "campaign_id": campaign_id,
        "design_id": design_id,
        "generation_attempt_id": attempt_id,
        "kernel_version": _KERNEL_VERSION,
        "observed_at_utc": observed_at_utc,
        "receipt_ex5_sha256": subject_ex5_sha256,
        "receipt_source_sha256": subject_source_sha256,
        "run_identity": run_identity,
        "strategy_id": strategy_id,
        "subject_ex5_sha256": subject_ex5_sha256,
        "subject_source_sha256": subject_source_sha256,
        "symbol": "EURUSD",
        "timeframe": "M15",
    }
    if phase == "observed":
        payload["passed"] = passed
        payload["trades"] = trades
    return payload


class TestMigration089Schema:
    def test_089_adds_the_append_only_native_smoke_receipt(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            apply_migrations(conn, target_version=88)
            assert current_version(conn) == 88
            apply_migrations(conn)

            assert current_version(conn) == latest_version()
            assert verify_migration_attestation(conn).verdict == "verified"
            assert audit_non_positive_rowids(conn).verdict == "clean"
            assert {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE "
                    "'strategy_library_native_smoke_receipts%'"
                )
            } == {
                "strategy_library_native_smoke_receipts_no_update",
                "strategy_library_native_smoke_receipts_no_delete",
                "strategy_library_native_smoke_receipts_no_reinsert",
                "strategy_library_native_smoke_receipts_subject",
                "strategy_library_native_smoke_receipts_observation_requires_claim",
            }
            # 086-088 are untouched by this migration and still attested as executed.
            for version in (86, 87, 88, 89):
                assert conn.execute(
                    "SELECT source FROM schema_migrations WHERE version=?", (version,)
                ).fetchone() == ("executed",)
        finally:
            conn.close()

    def test_the_receipt_row_is_write_once_and_reinsert_proof(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _service_instance, result, smoke = _published_with_native_smoke(conn, tmp_path)
        assert smoke["smoke_evidence"]["status"] == "recorded"
        row = conn.execute(
            "SELECT smoke_receipt_id, design_id, campaign_row_id, campaign_id, strategy_id, "
            "passed, trades, generation_attempt_id, observed_at_utc "
            "FROM strategy_library_native_smoke_receipts WHERE phase='observed'"
        ).fetchone()
        assert row is not None
        assert row[1] == "design-lib-pub-01"
        assert row[3] == "camp_lib_pub"
        assert row[4] == "lib-pub-01"
        assert row[5] == 1
        assert row[6] == 5
        assert row[7] is None
        assert row[8] == _NOW
        assert _smoke_state(result) == "passed"
        # BOTH phases of the run are durable: the pre-run claim states the
        # subject and no verdict, the observation states what came back.
        claim = conn.execute(
            "SELECT passed, trades, run_identity FROM strategy_library_native_smoke_receipts "
            "WHERE phase='claimed'"
        ).fetchone()
        assert claim is not None
        assert claim[0] is None and claim[1] is None
        assert claim[2] == conn.execute(
            "SELECT run_identity FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone()[0]

        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute("UPDATE strategy_library_native_smoke_receipts SET id=id")
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM strategy_library_native_smoke_receipts")
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute(
                "INSERT OR REPLACE INTO strategy_library_native_smoke_receipts ("
                "smoke_receipt_id, run_identity, phase, design_id, campaign_row_id, "
                "campaign_id, strategy_id, subject_source_sha256, subject_ex5_sha256, "
                "receipt_source_sha256, receipt_ex5_sha256, passed, trades, receipt_json, "
                "receipt_sha256, observed_at_utc, recorded_at_utc) SELECT smoke_receipt_id, "
                "run_identity, phase, design_id, campaign_row_id, campaign_id, strategy_id, "
                "subject_source_sha256, subject_ex5_sha256, receipt_source_sha256, "
                "receipt_ex5_sha256, passed, trades, receipt_json, receipt_sha256, "
                "observed_at_utc, recorded_at_utc "
                "FROM strategy_library_native_smoke_receipts"
            )
        conn.rollback()
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts"
        ).fetchone() == (2,)

    def test_the_receipt_refuses_a_subject_that_is_not_the_designs(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published_with_native_smoke(conn, tmp_path)
        other = CampaignRepository(conn).create(
            campaign_id="camp_lib_other",
            spec_json="{}",
            limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z",
            train_end_utc="2021-01-01T00:00:00Z",
            validation_start_utc="2021-01-01T00:00:00Z",
            validation_end_utc="2021-06-01T00:00:00Z",
            oos_start_utc="2021-06-01T00:00:00Z",
            oos_end_utc="2022-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        # Every column is internally consistent and the document agrees with all
        # of it; the SUBJECT is another campaign's. Only the trigger can catch
        # this, and it does: the design does not belong to the named campaign.
        with pytest.raises(sqlite3.IntegrityError, match="subjects are invalid"):
            _smoke_receipt_insert(
                conn,
                receipt_id="smoke-forged-campaign",
                design_id="design-lib-pub-01",
                campaign_row_id=other.id,
                campaign_id="camp_lib_other",
                strategy_id="lib-pub-01",
                subject_source_sha256="a" * 64,
                subject_ex5_sha256="b" * 64,
                passed=True,
                trades=5,
            )
        conn.rollback()
        with pytest.raises(sqlite3.IntegrityError, match="subjects are invalid"):
            _smoke_receipt_insert(
                conn,
                receipt_id="smoke-forged-strategy",
                design_id="design-lib-pub-01",
                campaign_row_id=1,
                campaign_id="camp_lib_pub",
                strategy_id="some-other-strategy",
                subject_source_sha256="a" * 64,
                subject_ex5_sha256="b" * 64,
                passed=True,
                trades=5,
            )
        conn.rollback()
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (1,)

    def test_the_receipt_binds_its_columns_to_its_own_document(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published_with_native_smoke(conn, tmp_path)
        row = conn.execute(
            "SELECT campaign_row_id, subject_source_sha256, subject_ex5_sha256 "
            "FROM strategy_library_native_smoke_receipts WHERE phase='observed'"
        ).fetchone()
        # The document says the run FAILED while its `passed` column says it did
        # not. Whichever one a reader trusted, the row would be lying; the
        # schema refuses the disagreement instead of choosing a side.
        with pytest.raises(sqlite3.IntegrityError):
            _smoke_receipt_insert(
                conn,
                receipt_id="smoke-forged-verdict",
                design_id="design-lib-pub-01",
                campaign_row_id=row[0],
                campaign_id="camp_lib_pub",
                strategy_id="lib-pub-01",
                subject_source_sha256=row[1],
                subject_ex5_sha256=row[2],
                passed=True,
                trades=5,
                document={
                    "campaign_id": "camp_lib_pub",
                    "design_id": "design-lib-pub-01",
                    "generation_attempt_id": None,
                    "kernel_version": _KERNEL_VERSION,
                    "observed_at_utc": _NOW,
                    "passed": False,
                    "receipt_ex5_sha256": row[2],
                    "receipt_source_sha256": row[1],
                    "run_identity": "0" * 31 + "7",
                    "strategy_id": "lib-pub-01",
                    "subject_ex5_sha256": row[2],
                    "subject_source_sha256": row[1],
                    "symbol": "EURUSD",
                    "timeframe": "M15",
                    "trades": 5,
                },
                run_identity="0" * 31 + "7",
            )
        conn.rollback()


class TestNativeSmokeEvidence:
    """The smoke receipt the RUN wrote, consumed by the publication path.

    Every test here drives the real `verify_smoke` seam and the real service;
    only the terminal backtest is faked. Nothing in this class accepts a verdict
    from a caller, because nothing anywhere does.
    """

    def test_a_native_smoke_run_qualifies_the_version_it_observed(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result, smoke = _published_with_native_smoke(conn, tmp_path)

        assert smoke["passed"] is True
        assert smoke["trades"] == 5
        assert result.status == "published"
        assert result.version_id is not None
        assert _smoke_state(result) == "passed"
        assert result.technical_qualification is not None
        assert result.technical_qualification.qualified is True
        assert {
            check.state for check in result.technical_qualification.checks
        } == {"passed"}

        receipt = conn.execute(
            "SELECT subject_source_sha256, subject_ex5_sha256, receipt_source_sha256, "
            "receipt_ex5_sha256, observed_at_utc FROM "
            "strategy_library_native_smoke_receipts"
        ).fetchone()
        evidence = conn.execute(
            "SELECT state, subject_source_sha256, subject_ex5_sha256, detail_json, "
            "observed_at_utc FROM strategy_library_technical_evidence "
            "WHERE check_kind='smoke' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert evidence is not None
        assert evidence[0] == "passed"
        # The version's smoke evidence names EXACTLY the artifacts the run
        # observed -- the receipt is not a parallel record, it is the source.
        assert (evidence[1], evidence[2]) == (receipt[0], receipt[1]) == (
            receipt[2],
            receipt[3],
        )
        assert evidence[4] == receipt[4]
        detail = json.loads(evidence[3])
        assert detail["passed"] is True
        assert detail["trades"] == 5
        assert "native smoke backtest" in detail["basis"]

    def test_a_failed_native_smoke_run_is_persisted_and_never_qualifies(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _service_instance, result, smoke = _published_with_native_smoke(
            conn,
            tmp_path,
            smoke_fn=lambda ex5_path, inputs: SmokeReport(passed=False, trades=2),
        )

        assert smoke["passed"] is False
        row = conn.execute(
            "SELECT passed, trades FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone()
        # The FAILURE is durable: a later reader can tell "smoke ran and failed"
        # from "smoke never ran".
        assert row == (0, 2)
        assert _smoke_state(result) == "failed"
        assert result.technical_qualification is not None
        assert result.technical_qualification.qualified is False

    def test_a_receipt_for_a_replaced_binary_is_stale_not_missing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        from rtb.campaign.manifest import hash_ea_source

        design = _design()
        campaign = _campaign(conn)
        _register(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            campaign=campaign,
        )
        _write_receipt(tmp_path, "design-lib-pub-01", design.strategy_id)
        service = _service(conn, tmp_path)
        _native_smoke_run(
            conn, tmp_path, service=service, design_id="design-lib-pub-01"
        )
        # A LATER compile produces a different binary from the same source, with
        # a fresh receipt that binds the new pair. The smoke receipt still names
        # the old one, so it describes artifacts this chain no longer has.
        ex5_path = _ex5_path(tmp_path, "design-lib-pub-01", design.strategy_id)
        ex5_path.write_bytes(b"a-different-binary-pair")
        verification_module._write_compile_receipt(
            ex5_path.parent.parent,
            "design-lib-pub-01",
            design.strategy_id,
            hash_ea_source(ex5_path.with_suffix(".mq5")),
            verification_module._hash_ex5(ex5_path),
        )
        minted = freeze_and_mint(
            VerificationWorkspace(
                conn=conn,
                workspace_root=_workspace_root(tmp_path),
                kernel_root=DEFAULT_KERNEL_ROOT,
            ),
            _deps(),
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )
        assert minted["status"] == "minted"

        result = PublicationResult.from_payload(
            service.mint_publication_sink(metadata=_METADATA)(
                _native_semantic_request(now_utc=_NOW)
            )
        )

        assert _smoke_state(result) == "stale"
        assert result.technical_qualification is not None
        assert result.technical_qualification.qualified is False
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (1,)

    def test_a_receipt_naming_another_generation_attempt_is_a_mismatch(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, published = _published(conn, tmp_path)
        assert published.version_id is not None
        assert _smoke_state(published) == "missing"
        provenance = service.resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
        )
        campaign_row_id = CampaignRepository(conn).get("camp_lib_pub").id
        # The subject digests are the version's REAL ones, so the digest match is
        # not what refuses this row -- the borrowed generation lineage is.
        _smoke_receipt_insert(
            conn,
            receipt_id="smoke-borrowed-attempt",
            design_id="design-lib-pub-01",
            campaign_row_id=campaign_row_id,
            campaign_id="camp_lib_pub",
            strategy_id="lib-pub-01",
            subject_source_sha256=provenance.instrumented_source_sha256,
            subject_ex5_sha256=provenance.ex5_sha256,
            passed=True,
            trades=5,
            attempt_id="attempt-from-another-chain",
            observed_at_utc=_LATER,
        )

        linked = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )

        assert _smoke_state(linked) == "stale"
        assert linked.technical_qualification is not None
        assert linked.technical_qualification.qualified is False

    def test_a_receipt_the_service_cannot_rebuild_is_refused_not_an_absence(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, published = _published(conn, tmp_path)
        assert published.version_id is not None
        provenance = service.resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
        )
        campaign_row_id = CampaignRepository(conn).get("camp_lib_pub").id
        # Every CHECK the schema has for this column set is satisfied -- and the
        # document is not a smoke observation, because it is missing context the
        # schema does not bind. A tampered row must NOT travel as an ordinary
        # incomplete version, so this is a refusal rather than a blank.
        _smoke_receipt_insert(
            conn,
            receipt_id="smoke-truncated-document",
            design_id="design-lib-pub-01",
            campaign_row_id=campaign_row_id,
            campaign_id="camp_lib_pub",
            strategy_id="lib-pub-01",
            subject_source_sha256=provenance.instrumented_source_sha256,
            subject_ex5_sha256=provenance.ex5_sha256,
            passed=True,
            trades=5,
            document={
                "campaign_id": "camp_lib_pub",
                "design_id": "design-lib-pub-01",
                "observed_at_utc": _LATER,
                "passed": True,
                "run_identity": "0" * 31 + "9",
                "strategy_id": "lib-pub-01",
                "subject_ex5_sha256": provenance.ex5_sha256,
                "subject_source_sha256": provenance.instrumented_source_sha256,
                "trades": 5,
            },
            observed_at_utc=_LATER,
            run_identity="0" * 31 + "9",
        )

        with pytest.raises(ProvenanceMismatchError, match="not a usable observation"):
            service.register_native_authorship(
                design_id="design-lib-pub-01",
                campaign_id="camp_lib_pub",
                candidate_id="cand-lib-pub-01",
                now_utc=_LATER,
                metadata=_METADATA,
            )

    def test_two_actual_runs_are_two_measurements_and_a_retry_converges(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Identity comes from the EXECUTION, not from the artifacts or the result.

        Two actual runs against one unchanged artifact pair are TWO
        measurements, even when they agree on everything else -- including the
        instant they were taken. Conflating them is what made a repeated
        measurement unrecoverable, and it is what let a third run's real result
        collide with the first run's row. A RETRY of one of those runs,
        submitted with the same identity and the same observation, is the same
        measurement and converges on its row.
        """
        design = _design()
        campaign = _campaign(conn)
        _register(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            campaign=campaign,
        )
        _write_receipt(tmp_path, "design-lib-pub-01", design.strategy_id)
        service = _service(conn, tmp_path)

        # ONE instant for every run and every write: the adversarial case, where
        # no timestamp can tell the measurements apart.
        first = _native_smoke_run(
            conn, tmp_path, service=service, design_id="design-lib-pub-01"
        )
        second = _native_smoke_run(
            conn, tmp_path, service=service, design_id="design-lib-pub-01"
        )
        third = _native_smoke_run(
            conn,
            tmp_path,
            service=service,
            design_id="design-lib-pub-01",
            smoke_fn=lambda ex5_path, inputs: SmokeReport(passed=True, trades=9),
        )

        assert first["smoke_evidence"]["created"] is True
        # NOT a replay: this is a second measurement, and it takes its own row.
        assert second["smoke_evidence"]["created"] is True
        assert (
            second["smoke_evidence"]["smoke_receipt_id"]
            != first["smoke_evidence"]["smoke_receipt_id"]
        )
        assert (
            second["smoke_evidence"]["run_identity"]
            != first["smoke_evidence"]["run_identity"]
        )
        assert third["smoke_evidence"]["created"] is True
        assert (
            third["smoke_evidence"]["run_identity"]
            not in {
                first["smoke_evidence"]["run_identity"],
                second["smoke_evidence"]["run_identity"],
            }
        )
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (3,)
        assert {row[0] for row in conn.execute(
            "SELECT trades FROM strategy_library_native_smoke_receipts WHERE phase='observed'"
        )} == {5, 9}

        # The SAME run, re-submitted: same identity, same observation, ONE row.
        captured: list[object] = []

        def _capture(request: object) -> dict[str, object]:
            captured.append(request)
            return _service_sink(service)(request)

        replayed = _native_smoke_run(
            conn, tmp_path, service=service, design_id="design-lib-pub-01", sink=_capture
        )
        assert replayed["smoke_evidence"]["created"] is True
        rows_before = conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts"
        ).fetchone()[0]
        observation_request = captured[-1]
        assert isinstance(observation_request.evidence, SmokeEvidenceObservation)
        replay = service.record_native_smoke_evidence(observation_request, now_utc=_NOW)
        assert replay["created"] is False
        assert (
            replay["smoke_receipt_id"]
            == replayed["smoke_evidence"]["smoke_receipt_id"]
        )
        claim_request = captured[-2]
        replay_claim = service.record_native_smoke_evidence(claim_request, now_utc=_NOW)
        assert replay_claim["created"] is False
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts"
        ).fetchone()[0] == rows_before

    def test_missing_metadata_keeps_the_smoke_evidence_for_the_completion(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, pending, smoke = _published_with_native_smoke(
            conn, tmp_path, metadata=None
        )

        assert smoke["smoke_evidence"]["created"] is True
        assert pending.status == "registration_pending"
        assert pending.version_id is None
        assert "name" in pending.missing_metadata
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_technical_evidence"
        ).fetchone() == (0,)

        completed = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )

        assert completed.status == "published"
        assert completed.created is True
        assert _smoke_state(completed) == "passed"
        assert completed.technical_qualification is not None
        assert completed.technical_qualification.qualified is True

    def test_a_profile_bound_pre_mint_smoke_goes_stale_and_a_post_mint_retry_qualifies(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Both halves of the profile-bound smoke story, on ONE authorship.

        The mint of a PROFILE-BOUND campaign does not leave the authored bytes in
        place: `_ensure_mcp_generation_authority()` writes the instrumented text
        into the workspace `.mq5` and recompiles it, and
        `_install_generation_authority()` installs exactly that state here (its
        own docstring states the equivalence). So the PRE-mint smoke receipt --
        the ordinary `run_smoke` an authoring session takes before anything is
        minted -- observed bytes this version no longer pins, and it reads
        `stale` rather than `passed`.

        Asserting only that half would leave `stale` looking like a permanent
        bar. It is the EXPIRY of one observation, not a verdict on the
        mechanism: a smoke run taken AFTER the mint hashes the instrumented
        artifact the version DOES pin, so the registration retry links it and the
        version becomes qualified -- with no second mint, no second candidate and
        no second version.
        """
        design = _design()
        campaign = _campaign(conn)
        # The generation-authority path re-runs static analysis with dependency
        # declarations REQUIRED (`require_dependency_declarations=True`), and this
        # fixture's kernel source creates an `iMA` handle -- so the authored text
        # must declare that handle for the chain to be able to qualify at all.
        authored_source = (
            "// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE
        )
        _register(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            campaign=campaign,
            source=authored_source,
        )
        _write_receipt(tmp_path, "design-lib-pub-01", design.strategy_id)
        service = _service(conn, tmp_path)

        pre_mint = _native_smoke_run(
            conn, tmp_path, service=service, design_id="design-lib-pub-01"
        )
        assert pre_mint["passed"] is True

        minted = freeze_and_mint(
            VerificationWorkspace(
                conn=conn,
                workspace_root=_workspace_root(tmp_path),
                kernel_root=DEFAULT_KERNEL_ROOT,
            ),
            _deps(),
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )
        assert minted["status"] == "minted"
        authored, instrumented = _install_generation_authority(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            source=authored_source,
        )
        assert sha256_hex(authored.encode("utf-8")) != sha256_hex(
            instrumented.encode("utf-8")
        )

        published = PublicationResult.from_payload(
            service.mint_publication_sink(metadata=_METADATA)(_native_semantic_request())
        )

        assert published.technical_qualification is not None
        assert _smoke_state(published) == "stale"
        assert published.technical_qualification.qualified is False
        assert published.technical_qualification.state_of("compile") == "passed"
        assert published.technical_qualification.state_of("semantic") == "passed"
        # The instrumented source is what the run must observe; the authored
        # text is what the version PUBLISHES, and the two are never conflated.
        assert published.authored_source_sha256 == sha256_hex(authored.encode("utf-8"))

        post_mint = _native_smoke_run(
            conn, tmp_path, service=service, design_id="design-lib-pub-01"
        )
        assert post_mint["passed"] is True

        linked = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )

        assert linked.created is False
        assert linked.version_id == published.version_id
        assert _smoke_state(linked) == "passed"
        assert linked.technical_qualification is not None
        assert linked.technical_qualification.qualified is True
        assert {
            check.state for check in linked.technical_qualification.checks
        } == {"passed"}
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_versions"
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT count(*) FROM candidates"
        ).fetchone() == (1,)
        # Both observations are retained: the expired one is history, not a row
        # the newer run overwrote.
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (2,)

    def test_a_smoke_run_after_the_mint_is_linked_by_the_retry(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, published = _published(conn, tmp_path)
        assert published.version_id is not None
        assert _smoke_state(published) == "missing"
        candidates = conn.execute("SELECT count(*) FROM candidates").fetchone()[0]

        # The qualifying run arrives AFTER the mint: the design keeps its
        # artifacts, so the receipt describes the version's exact pair.
        smoke = _native_smoke_run(
            conn, tmp_path, service=service, design_id="design-lib-pub-01"
        )
        assert smoke["smoke_evidence"]["status"] == "recorded"

        linked = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id="camp_lib_pub",
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )

        assert linked.created is False
        assert linked.version_id == published.version_id
        assert _smoke_state(linked) == "passed"
        # The retry re-links evidence: it never re-mints and never re-runs smoke.
        assert conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == candidates
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_versions"
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (1,)




class TestSmokePhaseDocuments:
    """ONE writer, TWO phases: neither may be stored half-formed.

    The verdict is the whole difference between a claim and an observation, and
    the schema says so. The repository refuses the same two shapes BY NAME, so
    the failure a writer sees is a typed contract error rather than a raw CHECK
    violation -- and `passed=False` on a claim would be the worst of them, since
    a run that has not returned has not failed.
    """

    def _claim(self, **overrides: object) -> dict[str, object]:
        arguments: dict[str, object] = {
            "smoke_receipt_id": "claim-forged-phase",
            "run_identity": "0" * 31 + "5",
            "design_id": "design-lib-pub-01",
            "campaign_row_id": 1,
            "campaign_id": "camp_lib_pub",
            "strategy_id": "lib-pub-01",
            "generation_attempt_id": None,
            "subject_source_sha256": "a" * 64,
            "subject_ex5_sha256": "b" * 64,
            "receipt_source_sha256": "a" * 64,
            "receipt_ex5_sha256": "b" * 64,
            "claim": {"pass": True},
            "observed_at_utc": _NOW,
            "recorded_at_utc": _NOW,
        }
        arguments.update(overrides)
        return arguments

    def test_a_claim_may_not_state_a_verdict(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published_with_native_smoke(conn, tmp_path)
        repository = StrategyLibraryPublicationRepository(conn)

        with pytest.raises(StrategyLibraryContractError, match="must not state a verdict"):
            repository.register_native_smoke_claim(
                **self._claim(claim={"passed": False, "trades": 5})
            )
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='claimed'"
        ).fetchone() == (1,)

    def test_an_observation_may_not_be_stored_without_a_verdict(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published_with_native_smoke(conn, tmp_path)
        repository = StrategyLibraryPublicationRepository(conn)

        with pytest.raises(StrategyLibraryContractError, match="must state its verdict"):
            repository.register_native_smoke_receipt(
                smoke_receipt_id="smoke-forged-phase",
                run_identity="0" * 31 + "6",
                design_id="design-lib-pub-01",
                campaign_row_id=1,
                campaign_id="camp_lib_pub",
                strategy_id="lib-pub-01",
                generation_attempt_id=None,
                subject_source_sha256="a" * 64,
                subject_ex5_sha256="b" * 64,
                receipt_source_sha256="a" * 64,
                receipt_ex5_sha256="b" * 64,
                passed=True,
                trades=5,
                receipt={"pass": True},
                observed_at_utc=_NOW,
                recorded_at_utc=_NOW,
            )
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (1,)


def _passing_smoke(ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
    del ex5_path, inputs
    return SmokeReport(passed=True, trades=5)


def _failing_smoke(ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
    del ex5_path, inputs
    return SmokeReport(passed=False, trades=2)


class _LosingSink:
    """The production sink, except a run's RESULT never reaches the store.

    The CLAIM still does, and that asymmetry is the case under test: the run
    happened, its pre-run claim is durable, and its result is not -- which is
    exactly what "the sink error is isolated" used to hide while the previous
    reading stayed at the head of the history.
    """

    def __init__(self, service: StrategyLibraryPublicationService, now_fn, *, results_kept: int):
        self._recording = _service_sink(service, now_fn=now_fn)
        self._remaining = results_kept

    def __call__(self, request: object) -> dict[str, object]:
        if isinstance(request.evidence, SmokeEvidenceObservation):
            if self._remaining <= 0:
                raise RuntimeError("the durable store refused the run's result")
            self._remaining -= 1
        return self._recording(request)


def _run_smoke_sequence(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    smoke_fns: list,
    now_fn,
    sink_factory=None,
    design_id: str = "design-lib-pub-01",
) -> tuple[StrategyLibraryPublicationService, Campaign, list[dict[str, object]]]:
    """Register ONE authorship and take `smoke_fns` measurements in order.

    The terminal is the only faked participant: every run goes through the real
    `verify_smoke` seam, and the sink is the production service callable unless
    a factory replaces the durable store for a failure case.
    """
    design = _design()
    campaign = _campaign(conn)
    _register(conn, tmp_path, design=design, design_id=design_id, campaign=campaign)
    _write_receipt(tmp_path, design_id, design.strategy_id)
    service = _service(conn, tmp_path)
    sink = None if sink_factory is None else sink_factory(service=service, now_fn=now_fn)
    runs = [
        _native_smoke_run(
            conn,
            tmp_path,
            service=service,
            design_id=design_id,
            smoke_fn=smoke_fn,
            sink=sink,
            now_fn=now_fn,
        )
        for smoke_fn in smoke_fns
    ]
    return service, campaign, runs


def _project_after_mint(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    service: StrategyLibraryPublicationService,
    campaign: Campaign,
    design_id: str = "design-lib-pub-01",
    candidate_id: str = "cand-lib-pub-01",
) -> PublicationResult:
    """Mint, then project -- the real publication path, after the runs."""
    minted = freeze_and_mint(
        VerificationWorkspace(
            conn=conn,
            workspace_root=_workspace_root(tmp_path),
            kernel_root=DEFAULT_KERNEL_ROOT,
        ),
        _deps(),
        design_id=design_id,
        campaign_id=campaign.campaign_id,
        candidate_id=candidate_id,
        generation=1,
        complexity_score=1.0,
        now_utc="2020-02-02T00:00:00Z",
        usage_fn=_usage_fn,
    )
    assert minted["status"] == "minted"
    return PublicationResult.from_payload(
        service.mint_publication_sink(metadata=_METADATA)(
            _native_semantic_request(
                design_id=design_id,
                campaign_id=campaign.campaign_id,
                candidate_id=candidate_id,
                now_utc=_LATER,
            )
        )
    )


def _smoke_detail(result: PublicationResult) -> dict[str, object]:
    assert result.technical_qualification is not None
    document = result.technical_qualification.to_document()
    return document["checks"]["smoke"]["detail"]


class TestNativeSmokeRunCausality:
    """The T3.1 correction: one identity per ACTUAL run, newest reading wins.

    Every test here drives the real `verify_smoke` seam, the real service and
    the real publication path; only the terminal backtest is faked, and the
    clock ADVANCES the way a real one does because the ORDER of the runs is part
    of what is being asserted. The failure case is exercised by making the run's
    RESULT fail to reach the durable store, which is the one thing the seam
    cannot prevent and the thing the claim exists to make visible.
    """

    def test_two_runs_at_one_instant_are_two_measurements(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The frozen clock: no timestamp can separate these runs, so identity must.

        Before the run identity, two identical measurements at one instant
        produced ONE row, so a repeated measurement was unrecoverable -- and a
        third run at that instant whose result differed was refused as a
        conflict against the first, leaving the previous verdict at the head of
        the history.
        """
        service, campaign, runs = _run_smoke_sequence(
            conn,
            tmp_path,
            smoke_fns=[_passing_smoke, _passing_smoke, _passing_smoke],
            now_fn=lambda: _NOW,
        )

        assert [run["smoke_evidence"]["created"] for run in runs] == [True, True, True]
        assert len({run["smoke_evidence"]["run_identity"] for run in runs}) == 3
        assert len({run["smoke_evidence"]["smoke_receipt_id"] for run in runs}) == 3
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts WHERE phase='observed'"
        ).fetchone() == (3,)
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts WHERE phase='claimed'"
        ).fetchone() == (3,)

        publication = _project_after_mint(
            conn, tmp_path, service=service, campaign=campaign
        )
        assert _smoke_state(publication) == "passed"

    def test_a_fail_after_a_pass_and_a_fail_is_the_reading_that_counts(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """FAIL -> PASS -> FAIL on UNCHANGED artifacts, all three durable.

        The third run returns a verdict the FIRST run also returned. Deriving
        the row identity from the subject and the verdict alone made that a
        conflict against the first row, so the run's real result never became
        durable and the publication read the PASS in the middle as the current
        one. Each run now carries its own identity, all three persist, and the
        newest reading is the FAIL.
        """
        service, campaign, runs = _run_smoke_sequence(
            conn,
            tmp_path,
            smoke_fns=[_failing_smoke, _passing_smoke, _failing_smoke],
            now_fn=_advancing_clock(),
        )

        assert [run["passed"] for run in runs] == [False, True, False]
        assert [run["smoke_evidence"]["created"] for run in runs] == [True, True, True]
        assert len({run["smoke_evidence"]["run_identity"] for run in runs}) == 3
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts WHERE phase='observed'"
        ).fetchone() == (3,)

        publication = _project_after_mint(
            conn, tmp_path, service=service, campaign=campaign
        )

        assert _smoke_state(publication) == "failed"
        assert publication.technical_qualification is not None
        assert publication.technical_qualification.qualified is False
        # The reading is the THIRD run's observation, not the PASS between them.
        assert _smoke_detail(publication)["trades"] == 2

    def test_a_result_that_never_persisted_does_not_leave_the_older_pass_latest(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The fail-closed half: a durable claim with no durable result.

        This is the case the sink's own error isolation used to hide. The
        second run DOES execute and the harness sees its verdict, but its result
        never reaches the store; only its pre-run claim does. Reading the older
        PASS as the current one is the defect, so the version must come back
        unqualified and name the outstanding run instead.
        """
        now_fn = _advancing_clock()
        service, campaign, runs = _run_smoke_sequence(
            conn,
            tmp_path,
            smoke_fns=[_passing_smoke, _failing_smoke],
            now_fn=now_fn,
            sink_factory=lambda *, service, now_fn: _LosingSink(
                service, now_fn, results_kept=1
            ),
        )

        assert runs[0]["smoke_evidence"]["status"] == "recorded"
        # The fault is isolated: the run happened and its verdict is reported.
        assert runs[1]["passed"] is False
        assert runs[1]["smoke_evidence"]["status"] == "failed"
        assert runs[1]["smoke_evidence_claim"]["created"] is True
        outstanding = runs[1]["smoke_evidence_claim"]["run_identity"]

        publication = _project_after_mint(
            conn, tmp_path, service=service, campaign=campaign
        )

        assert _smoke_state(publication) == "unavailable"
        assert publication.technical_qualification is not None
        assert publication.technical_qualification.qualified is False
        detail = _smoke_detail(publication)
        assert detail["pending_run_identity"] == outstanding
        assert "passed" not in detail
        # The older PASS is still stored -- as history, not as the reading.
        assert conn.execute(
            "SELECT passed FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchall() == [(1,)]

        # A later run over the SAME artifacts settles it, because the newest
        # row about them is then an observation again.
        settled = _native_smoke_run(
            conn,
            tmp_path,
            service=service,
            design_id="design-lib-pub-01",
            smoke_fn=_passing_smoke,
            now_fn=now_fn,
        )
        assert settled["smoke_evidence"]["created"] is True
        linked = service.register_native_authorship(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
            now_utc=_LATER,
            metadata=_METADATA,
        )
        assert _smoke_state(linked) == "passed"


class TestNativeSmokeClaims:
    """An observation is the second half of a run that CLAIMED first (T3.1).

    The claim is not bookkeeping: it is the row that makes a lost result visible
    instead of letting an older verdict stand at the head of the history, and it
    is the row that states what the run was about to observe. So an observation
    must have one -- the SAME run identity, and the SAME nine subject columns --
    and both the schema and the sanctioned writer refuse the two shapes that
    break that: no claim at all, and a claim taken against other artifacts.
    """

    def _observed_row(self, conn: sqlite3.Connection) -> tuple[object, ...]:
        row = conn.execute(
            "SELECT design_id, campaign_row_id, campaign_id, strategy_id, "
            "subject_source_sha256, subject_ex5_sha256 FROM "
            "strategy_library_native_smoke_receipts WHERE phase='observed'"
        ).fetchone()
        assert row is not None
        return tuple(row)

    def test_an_observation_with_no_claim_at_all_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published_with_native_smoke(conn, tmp_path)
        design_id, campaign_row_id, campaign_id, strategy_id, source, ex5 = (
            self._observed_row(conn)
        )

        # A run identity NO claim names: riding on an unrelated run's claim is
        # refused for the same reason a missing one is, because a reader could
        # tell neither apart afterwards.
        with pytest.raises(sqlite3.IntegrityError, match="requires a matching claim"):
            _smoke_receipt_insert(
                conn,
                receipt_id="smoke-with-no-claim",
                design_id=str(design_id),
                campaign_row_id=int(campaign_row_id),
                campaign_id=str(campaign_id),
                strategy_id=str(strategy_id),
                subject_source_sha256=str(source),
                subject_ex5_sha256=str(ex5),
                run_identity="0" * 31 + "8",
                with_claim=False,
            )
        conn.rollback()
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (1,)

    def test_an_observation_whose_claim_names_other_artifacts_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published_with_native_smoke(conn, tmp_path)
        design_id, campaign_row_id, campaign_id, strategy_id, source, ex5 = (
            self._observed_row(conn)
        )
        run_identity = "0" * 31 + "9"
        # A well-formed CLAIM for this run -- about a DIFFERENT pair of
        # artifacts. Every column is legal, its document agrees with itself, and
        # only the pairing with the observation below is wrong.
        _smoke_receipt_insert(
            conn,
            receipt_id="claim-for-other-artifacts",
            design_id=str(design_id),
            campaign_row_id=int(campaign_row_id),
            campaign_id=str(campaign_id),
            strategy_id=str(strategy_id),
            subject_source_sha256="c" * 64,
            subject_ex5_sha256="d" * 64,
            run_identity=run_identity,
            phase="claimed",
        )

        with pytest.raises(sqlite3.IntegrityError, match="requires a matching claim"):
            _smoke_receipt_insert(
                conn,
                receipt_id="observation-for-other-artifacts",
                design_id=str(design_id),
                campaign_row_id=int(campaign_row_id),
                campaign_id=str(campaign_id),
                strategy_id=str(strategy_id),
                subject_source_sha256=str(source),
                subject_ex5_sha256=str(ex5),
                run_identity=run_identity,
                with_claim=False,
            )
        conn.rollback()
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (1,)

    def test_the_repository_refuses_a_missing_claim_by_name(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published_with_native_smoke(conn, tmp_path)
        repository = StrategyLibraryPublicationRepository(conn)
        design_id, campaign_row_id, campaign_id, strategy_id, source, ex5 = (
            self._observed_row(conn)
        )
        run_identity = "0" * 31 + "a"

        with pytest.raises(StrategyLibraryConflictError, match="has no durable claim"):
            repository.register_native_smoke_receipt(
                smoke_receipt_id="smoke-repository-no-claim",
                run_identity=run_identity,
                design_id=str(design_id),
                campaign_row_id=int(campaign_row_id),
                campaign_id=str(campaign_id),
                strategy_id=str(strategy_id),
                generation_attempt_id=None,
                subject_source_sha256=str(source),
                subject_ex5_sha256=str(ex5),
                receipt_source_sha256=str(source),
                receipt_ex5_sha256=str(ex5),
                passed=True,
                trades=5,
                receipt=_smoke_document(
                    design_id=str(design_id),
                    campaign_id=str(campaign_id),
                    strategy_id=str(strategy_id),
                    attempt_id=None,
                    subject_source_sha256=str(source),
                    subject_ex5_sha256=str(ex5),
                    run_identity=run_identity,
                    observed_at_utc=_NOW,
                    passed=True,
                    trades=5,
                    phase="observed",
                ),
                observed_at_utc=_NOW,
                recorded_at_utc=_NOW,
            )
        # Nothing was written, and no claim was manufactured on the way.
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE run_identity=?",
            (run_identity,),
        ).fetchone() == (0,)

    def test_the_repository_refuses_a_mismatched_claim_by_name(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published_with_native_smoke(conn, tmp_path)
        repository = StrategyLibraryPublicationRepository(conn)
        design_id, campaign_row_id, campaign_id, strategy_id, source, ex5 = (
            self._observed_row(conn)
        )
        run_identity = "0" * 31 + "b"
        repository.register_native_smoke_claim(
            smoke_receipt_id="claim-repository-mismatch",
            run_identity=run_identity,
            design_id=str(design_id),
            campaign_row_id=int(campaign_row_id),
            campaign_id=str(campaign_id),
            strategy_id=str(strategy_id),
            generation_attempt_id=None,
            subject_source_sha256="c" * 64,
            subject_ex5_sha256="d" * 64,
            receipt_source_sha256="c" * 64,
            receipt_ex5_sha256="d" * 64,
            claim=_smoke_document(
                design_id=str(design_id),
                campaign_id=str(campaign_id),
                strategy_id=str(strategy_id),
                attempt_id=None,
                subject_source_sha256="c" * 64,
                subject_ex5_sha256="d" * 64,
                run_identity=run_identity,
                observed_at_utc=_NOW,
                passed=True,
                trades=5,
                phase="claimed",
            ),
            observed_at_utc=_NOW,
            recorded_at_utc=_NOW,
        )

        with pytest.raises(
            StrategyLibraryConflictError, match="claimed different artifacts"
        ):
            repository.register_native_smoke_receipt(
                smoke_receipt_id="observation-repository-mismatch",
                run_identity=run_identity,
                design_id=str(design_id),
                campaign_row_id=int(campaign_row_id),
                campaign_id=str(campaign_id),
                strategy_id=str(strategy_id),
                generation_attempt_id=None,
                subject_source_sha256=str(source),
                subject_ex5_sha256=str(ex5),
                receipt_source_sha256=str(source),
                receipt_ex5_sha256=str(ex5),
                passed=True,
                trades=5,
                receipt=_smoke_document(
                    design_id=str(design_id),
                    campaign_id=str(campaign_id),
                    strategy_id=str(strategy_id),
                    attempt_id=None,
                    subject_source_sha256=str(source),
                    subject_ex5_sha256=str(ex5),
                    run_identity=run_identity,
                    observed_at_utc=_NOW,
                    passed=True,
                    trades=5,
                    phase="observed",
                ),
                observed_at_utc=_NOW,
                recorded_at_utc=_NOW,
            )
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE run_identity=? AND phase='observed'",
            (run_identity,),
        ).fetchone() == (0,)


class TestReadProjectionsFollowTheNewestDurableClaim:
    """The READ must be as new as the newest durable row, with no retry (T3.1).

    `strategy_library_technical_evidence` is a snapshot taken when a publication
    ran. A smoke run afterwards appends migration-089 rows and does not touch it,
    so a projection that read only the snapshot kept reporting an older PASS that
    a newer durable CLAIM had already superseded -- until somebody happened to
    re-register, which is the retry the read is supposed to make unnecessary.
    Nothing here executes a backtest: the only new fact is a persisted row.
    """

    def test_an_older_pass_is_invalidated_by_a_newer_durable_claim(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        now_fn = _advancing_clock()
        service, campaign, _first = _run_smoke_sequence(
            conn, tmp_path, smoke_fns=[_passing_smoke], now_fn=now_fn
        )
        published = _project_after_mint(
            conn, tmp_path, service=service, campaign=campaign
        )
        assert _smoke_state(published) == "passed"
        assert published.technical_qualification is not None
        assert published.technical_qualification.qualified is True
        assert published.version_id is not None
        candidates = conn.execute("SELECT count(*) FROM candidates").fetchone()[0]

        # A SECOND run over the SAME artifacts: its claim is durable and its
        # result never reaches the store.
        lost = _native_smoke_run(
            conn,
            tmp_path,
            service=service,
            design_id="design-lib-pub-01",
            smoke_fn=_failing_smoke,
            sink=_LosingSink(service, now_fn, results_kept=0),
            now_fn=now_fn,
        )
        assert lost["passed"] is False
        assert lost["smoke_evidence"]["status"] == "failed"
        outstanding = lost["smoke_evidence_claim"]["run_identity"]

        # NO register retry. The read projection alone must report the newest
        # durable fact, and it must name the outstanding run.
        qualification = service.qualification_for_version(published.version_id)
        assert qualification.state_of("smoke") == "unavailable"
        assert qualification.qualified is False
        detail = qualification.to_document()["checks"]["smoke"]["detail"]
        assert detail["pending_run_identity"] == outstanding
        assert "passed" not in detail

        # The stored SNAPSHOT is untouched -- the older PASS is still history,
        # and the overlay is what makes the READ current rather than a rewrite.
        stored = conn.execute(
            "SELECT state FROM strategy_library_technical_evidence "
            "WHERE version_id=? AND check_kind='smoke' ORDER BY id DESC LIMIT 1",
            (published.version_id,),
        ).fetchone()
        assert stored == ("passed",)

        # The other read projection -- the library versions a caller lists for
        # reuse -- agrees with the service, because both walk the same rows.
        preview = StrategyLibraryPreviewService(
            conn,
            artifact_root=_artifacts(tmp_path).root,
            kernel_root=DEFAULT_KERNEL_ROOT,
        )
        version_views = [
            view
            for strategy in preview.list_library()
            for view in strategy.versions
            if view.version_id == published.version_id
        ]
        assert len(version_views) == 1
        preview_qualification = version_views[0].qualification
        assert preview_qualification is not None
        assert preview_qualification.state_of("smoke") == "unavailable"
        assert preview_qualification.qualified is False

        # A read is not a measurement: no candidate and no backtest appeared.
        assert conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == candidates
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (1,)

    def test_a_newer_observation_is_reflected_without_a_register_retry(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The other direction, so the overlay is not just a downgrade rule.

        A publication whose smoke was `missing` -- the qualifying run happened
        after the mint -- must read `passed` as soon as the run's own row is
        durable, again with no `register_native_authorship()` call in between.
        """
        service, published = _published(conn, tmp_path)
        assert published.version_id is not None
        assert _smoke_state(published) == "missing"

        smoke = _native_smoke_run(
            conn, tmp_path, service=service, design_id="design-lib-pub-01"
        )
        assert smoke["smoke_evidence"]["created"] is True

        qualification = service.qualification_for_version(published.version_id)
        assert qualification.state_of("smoke") == "passed"
        assert qualification.qualified is True
        assert qualification.to_document()["checks"]["smoke"]["detail"]["trades"] == 5


def _canonical_digest(document: dict[str, object]) -> str:
    """The digest of one provenance document, computed the module's own way.

    Re-derived here rather than imported, because the claim under test is exactly
    that the PUBLISHED digest is the digest of a document a reader can rebuild --
    a helper import would make the test agree with the implementation by
    construction.
    """
    return sha256_hex(
        json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    )


def test_the_fixture_declaration_matches_the_direction_its_own_example_asserts() -> None:
    """T4b drift guard: the fixture's declaration and the fixture's own example
    must keep meaning the same thing.

    The declaration is derived here FROM the example rather than restated beside
    it, because the failure this guards is exactly the two drifting apart: a
    future edit that flips the example to `expected_short_signal=True`, or that
    widens the declaration to BOTH, would otherwise leave a fixture whose
    declared scope no longer matches what it demonstrates -- and every direction
    verdict in this module and in `test_strategy_library_preview.py` is measured
    against both.
    """
    design = _design()

    asserted = {
        direction
        for example in design.acceptance_examples
        for direction, signal in (
            (Direction.LONG, example.expected_long_signal),
            (Direction.SHORT, example.expected_short_signal),
        )
        if signal is True
    }

    assert asserted == {Direction.LONG}, (
        "the fixture design's acceptance examples no longer assert exactly LONG, "
        "so the declaration below is no longer the one its own evidence supports"
    )
    assert design.declared_directions == _FIXTURE_DECLARED_DIRECTIONS
    assert set(design.declared_directions) == asserted


class TestDeclaredDirectionsEnterTheVersionIdentity:
    """Feature `reusable-strategy-library`, work unit T4a, on the PUBLICATION path.

    The declaration has to be part of the version's IDENTITY, not a note beside
    it. It is therefore inside the canonical provenance document whose digest is
    `provenance_sha256` -- and `version_id` is `v-<provenance_sha256[:32]>` -- so
    a declaration cannot be added, removed or changed without producing a
    different version.

    ADDITIVE, NOT A REWRITE: the two keys are written together and ONLY when a
    declaration exists, so every already-published chain keeps the exact
    historical document, digest and version id it was published under. That is
    what these tests pin first, and the second half of the class proves the
    declaration reaches the version's OWN evidence context and the preview's
    direction criterion through the real native publication path.
    """

    def test_an_undeclared_chain_keeps_the_exact_historical_provenance_document(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _campaign(conn)
        # `None` is written EXPLICITLY: this test's subject is the historical
        # undeclared chain, which is not the fixture's default any more, and
        # `_admit_or_draft_design()` produces that row through the sanctioned
        # repository write because admission refuses it.
        _native_mint(
            conn,
            tmp_path,
            design=_design(declared_directions=None),
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )

        provenance = _service(conn, tmp_path).resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
        )
        document = provenance.to_document()

        assert provenance.declared_directions is None
        assert "declared_directions" not in document
        assert document["provenance_schema"] == 1
        assert provenance.provenance_sha256 == _canonical_digest(document)

    def test_the_declaration_is_never_inferred_from_the_acceptance_examples(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The fixture design's one example asserts `expected_long_signal=True`,
        and the chain still records NO declaration. An example proves a signal on
        matching bars; only the author's declaration says which directions the
        version is for, and the two must not be conflated.

        The `None` is written EXPLICITLY for the same reason: the fixture now
        declares the LONG its example already asserts, so an undeclared design
        whose example asserts LONG is the only shape that can show the inference
        does not happen -- and it is drafted, never registered.
        """
        campaign = _campaign(conn)
        design = _design(declared_directions=None)
        assert design.acceptance_examples[0].expected_long_signal is True
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )

        provenance = _service(conn, tmp_path).resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
        )

        assert provenance.declared_directions is None
        assert "declared_directions" not in provenance.to_document()

    def test_a_declared_chain_binds_the_declaration_into_the_hashed_document(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _campaign(conn)
        _native_mint(
            conn,
            tmp_path,
            design=_design(declared_directions=(Direction.LONG,)),
            design_id="design-lib-pub-01",
            candidate_id="cand-lib-pub-01",
            campaign=campaign,
        )

        provenance = _service(conn, tmp_path).resolve_provenance(
            design_id="design-lib-pub-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-lib-pub-01",
        )
        document = provenance.to_document()
        without_declaration = {
            key: value
            for key, value in document.items()
            if key not in ("declared_directions", "provenance_schema")
        }
        without_declaration["provenance_schema"] = 1

        assert provenance.declared_directions == ("LONG",)
        assert document["declared_directions"] == ["LONG"]
        assert document["provenance_schema"] == 2
        assert provenance.provenance_sha256 == _canonical_digest(document)
        # The declaration is INSIDE the hashed document: dropping those two keys
        # yields a different identity, which is what makes a direction a fact
        # about this exact version rather than an annotation on it.
        assert provenance.provenance_sha256 != _canonical_digest(without_declaration)

    def test_the_published_version_is_identified_by_the_declared_chain(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(conn, tmp_path, declared_directions=(Direction.LONG,))

        assert result.status == "published"
        assert result.provenance_sha256 is not None
        assert result.version_id == f"v-{result.provenance_sha256[:32]}"
        record = service.library.repository.get_version(str(result.version_id))
        assert record is not None
        assert record.provenance_sha256 == result.provenance_sha256

    def test_the_published_evidence_context_records_the_declaration(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        service, result = _published(conn, tmp_path, declared_directions=(Direction.LONG,))
        assert result.version_id is not None

        rows = service.list_technical_evidence(result.version_id)

        assert rows
        assert {row.check_kind for row in rows} == set(LIBRARY_CHECK_KINDS)
        for row in rows:
            assert json.loads(row.context_json)["declared_directions"] == ["LONG"]

    def test_an_undeclared_version_records_no_declaration_key_in_its_context(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # The historical undeclared chain, asked for EXPLICITLY: the fixture's
        # own declaration now says LONG, so the absent shape has to be an input
        # and the row is drafted through the repository rather than registered.
        service, result = _published(conn, tmp_path, declared_directions=None)
        assert result.version_id is not None

        rows = service.list_technical_evidence(result.version_id)

        assert rows
        assert all(
            "declared_directions" not in json.loads(row.context_json) for row in rows
        )

    def test_the_native_semantic_verdict_of_the_declared_direction_reaches_the_preview(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The whole path, with no fixtures on either side of it: the design
        declares LONG, the native mint observes a VERIFIED example asserting it
        and its attestation is persisted, and the read-only preview reports the
        direction as compatible -- while every other criterion keeps whatever
        state its own authority supplies.
        """
        service, result = _published(
            conn,
            tmp_path,
            declared_directions=(Direction.LONG,),
            semantic_example_verdicts=(("ex-structured", "VERIFIED"),),
        )
        assert result.version_id is not None
        preview_service = StrategyLibraryPreviewService(
            conn, artifact_root=service.artifact_root, kernel_root=service.kernel_root
        )

        preview = preview_service.preview_reuse(
            StrategyReuseRequest(version_id=result.version_id, direction="LONG")
        )

        criterion = preview.criterion("direction")
        assert criterion.status == "compatible"
        assert "ex-structured" in criterion.reason
        assert criterion.evidence["authority"]["declared_directions"] == ["LONG"]
        assert criterion.evidence["authority"]["native_verdict_source"] == "recorded"
    def test_a_mint_that_observed_no_verified_direction_example_stays_unknown(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The same path, with the native run's verdict REFUTING the declared
        direction: the declaration is published and the direction still stays
        `unknown` -- what the human confirmed and what the terminal observed are
        two different facts, and the library keeps them apart."""
        service, result = _published(
            conn,
            tmp_path,
            declared_directions=(Direction.LONG,),
            semantic_example_verdicts=(("ex-structured", "REFUTED"),),
        )
        assert result.version_id is not None
        preview_service = StrategyLibraryPreviewService(
            conn, artifact_root=service.artifact_root, kernel_root=service.kernel_root
        )

        preview = preview_service.preview_reuse(
            StrategyReuseRequest(version_id=result.version_id, direction="LONG")
        )

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert "REFUTED" in criterion.reason
        assert preview.executable is False


# --- automatic catalogue origins (feature `automatic-strategy-catalogue`, AC1) ---


def _durable_conn(tmp_path: Path) -> sqlite3.Connection:
    """A FILE-BACKED research database: the only kind of source that HAS an origin.

    The `conn` fixture is `:memory:` and stays that way. Nothing in this module's
    existing coverage needed a main database FILE, and a memory database has no
    path and no physical identity, so there is nothing a shared catalogue could
    point at. The durable cases below take their own connection rather than
    changing the fixture every other test already builds its world on.
    """
    return db.connect(tmp_path / "catalogue-origin-source.db")


def _main_database_path(conn: sqlite3.Connection) -> Path:
    """The resolved main FILE this connection actually opened.

    Derived from SQLite itself -- `PRAGMA database_list`, the same authority the
    production writer is required to use -- and not from the path the test
    happens to know, so an origin that merely echoed a caller's string would not
    satisfy the assertions below.
    """
    rows = conn.execute("PRAGMA database_list").fetchall()
    main = [row for row in rows if row[1] == "main"]
    assert len(main) == 1, f"expected exactly one main database, saw {rows!r}"
    return Path(main[0][2]).resolve()


def _physical_identity(path: Path) -> dict[str, int]:
    """The device + file index a durable origin must pin beside the path."""
    stat = os.stat(path)
    return {"device": stat.st_dev, "file_index": stat.st_ino}


def _origin_descriptors(service: StrategyLibraryPublicationService) -> list[Path]:
    """Every shared-catalogue origin descriptor under the application's root."""
    origins = service.artifact_root / "origins"
    return sorted(origins.glob("*.json")) if origins.is_dir() else []


def _registered_origin(
    service: StrategyLibraryPublicationService, conn: sqlite3.Connection
) -> dict[str, object]:
    """The ONE origin descriptor a durable publication must have registered.

    The failure message carries the measured artifact-root listing, because on a
    tree without this feature the honest observation is "publication succeeded
    and registered nothing shared" -- not a bare `IndexError` that reads like a
    broken test.

    THE v1 DOCUMENT THIS EXPECTS, stated so the writer is not guessed at:
    `schema_version` (1), `origin_key` (the 64-lowerhex name), `database_path`
    (the canonical main file path) and `database_identity` (device + file
    index). Nothing else is required, and nothing copied out of a research row
    may appear -- this is a REFERENCE to a database, which is the whole reason
    it can be shared without merging anyone's catalogue.
    """
    descriptors = _origin_descriptors(service)
    root = service.artifact_root
    listing = sorted(str(path) for path in root.rglob("*")) if root.is_dir() else []
    assert len(descriptors) == 1, (
        "a durable publication must leave exactly one shared catalogue origin under "
        f"{root / 'origins'} so an API served from another database can see this "
        f"database's catalogue; found {descriptors} with the artifact root holding "
        f"{listing}"
    )
    descriptor = descriptors[0]
    raw = descriptor.read_text(encoding="utf-8")
    document = json.loads(raw)

    assert descriptor.parent.name == "origins"
    # An OPAQUE key: 64 lowercase hex, derived by the writer, never a path.
    assert len(descriptor.stem) == 64
    assert set(descriptor.stem) <= set("0123456789abcdef")
    assert document["schema_version"] == 1
    assert document["origin_key"] == descriptor.stem
    database = _main_database_path(conn)
    assert Path(str(document["database_path"])).resolve() == database
    assert document["database_identity"] == _physical_identity(database)
    # A REFERENCE, never a copy: the research row's own JSON must not travel.
    assert "design_json" not in raw
    assert "spec_json" not in raw
    return document


class TestAutomaticCatalogueOriginRegistration:
    """AC1: a durable publication registers its origin in the SHARED library root.

    The shared library already holds source blobs for every database, while the
    catalogue ROWS stay per-database -- so a `/strategies` reader served from one
    database cannot see a version published into another. The missing half is
    the reference these tests demand: PUBLICATION (not a human, not a crawl, not
    a hardcoded mission list) records where a durable database is, and the
    descriptor is a strict reference to that database rather than a copy of it.

    Both outcomes register. A `registration_pending` item is a durable catalogue
    fact about an authorship that is waiting only on human metadata, and hiding
    it from the shared index would be a visibility decision nobody made.
    """

    def test_a_published_durable_publication_registers_its_origin(
        self, tmp_path: Path
    ) -> None:
        conn = _durable_conn(tmp_path)
        try:
            service, result = _published(conn, tmp_path)
            # Publication must have SUCCEEDED before any absence below is read as
            # a missing registration: a failed publish also has no descriptor,
            # and that is a different defect with a different remedy.
            assert result.status == "published"
            assert result.version_id is not None
            assert conn.execute(
                "SELECT count(*) FROM strategy_library_versions WHERE version_id = ?",
                (result.version_id,),
            ).fetchone() == (1,)

            _registered_origin(service, conn)
            # The UI-visible half: the same fact reaches the payload the MCP/HTTP
            # consumer holds, and a successful index carries no warning at all.
            assert result.catalogue_visibility == "indexed"
            assert result.to_payload()["catalogue_visibility"] == "indexed"
            assert "catalogue_warning" not in result.to_payload()
        finally:
            conn.close()

    def test_a_pending_registration_also_registers_its_origin(
        self, tmp_path: Path
    ) -> None:
        conn = _durable_conn(tmp_path)
        try:
            service, result = _published(conn, tmp_path, metadata=None)
            assert result.status == "registration_pending"
            assert conn.execute(
                "SELECT count(*) FROM strategy_library_registration_pending"
            ).fetchone() == (1,)

            _registered_origin(service, conn)
        finally:
            conn.close()

    def test_a_retry_replays_the_version_without_a_second_origin(
        self, tmp_path: Path
    ) -> None:
        conn = _durable_conn(tmp_path)
        try:
            service, result = _published(conn, tmp_path)
            first = _registered_origin(service, conn)
            descriptor = _origin_descriptors(service)[0]
            before = descriptor.read_bytes()

            retry = service.register_native_authorship(
                design_id=result.design_id,
                campaign_id=result.campaign_id,
                candidate_id=result.candidate_id,
                now_utc=_LATER,
                metadata=_METADATA,
            )

            # A retry re-mints nothing and reruns nothing: it replays the same
            # immutable version, so it must also converge on the same origin.
            # BYTE-identical on purpose: the descriptor describes the DATABASE,
            # never the publication event, so a replay has nothing new to say
            # about it and must not rewrite it.
            assert retry.status == "published"
            assert retry.version_id == result.version_id
            assert retry.created is False
            assert conn.execute(
                "SELECT count(*) FROM strategy_library_versions"
            ).fetchone() == (1,)
            assert _registered_origin(service, conn) == first
            assert descriptor.read_bytes() == before
        finally:
            conn.close()

    def test_an_in_memory_database_has_no_durable_origin(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The `:memory:` fixture is NOT a durable origin and must never get one.

        This is the honesty half of the feature: an in-memory publication is real
        but LOCAL, and a descriptor naming a path nothing can reopen would make
        the shared catalogue promise a database no reader could ever reach.
        """
        service, result = _published(conn, tmp_path)
        assert result.status == "published"

        assert _origin_descriptors(service) == []

    def test_a_failed_origin_registration_is_reported_and_never_rolled_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The shared index is a VISIBILITY fact: losing it must not cost the mint.

        The fault is injected at the seam the service calls, which is the only way
        to make a filesystem failure deterministic. What is asserted is the whole
        contract: the local publication row survives, the payload says
        `unavailable` rather than `indexed`, the warning is the stable code with no
        internal path in it, the new value round-trips, an unknown token is
        refused, and no descriptor exists for a claim nobody could make.
        """
        unavailable = publication_service_module.CATALOGUE_ORIGIN_UNAVAILABLE

        def refuse_index(*, conn: sqlite3.Connection, artifact_root: Path) -> None:
            del conn, artifact_root
            raise publication_service_module.OriginRegistrationError("injected index fault")

        monkeypatch.setattr(publication_service_module, "register_origin", refuse_index)
        conn = _durable_conn(tmp_path)
        try:
            service, result = _published(conn, tmp_path)

            assert result.status == "published"
            assert result.version_id is not None
            assert conn.execute(
                "SELECT count(*) FROM strategy_library_versions WHERE version_id = ?",
                (result.version_id,),
            ).fetchone() == (1,)
            assert result.catalogue_visibility == "unavailable"
            assert result.catalogue_warning == unavailable
            payload = result.to_payload()
            assert payload["catalogue_visibility"] == "unavailable"
            assert payload["catalogue_warning"] == unavailable
            assert str(_main_database_path(conn)) not in json.dumps(payload)
            assert PublicationResult.from_payload(payload).to_payload() == payload
            with pytest.raises(PublicationContractError):
                PublicationResult.from_payload({**payload, "catalogue_visibility": "maybe"})
            assert _origin_descriptors(service) == []
        finally:
            conn.close()



def test_post_mint_build_proof_pins_receipt_bytes_or_the_selected_limit_bake():
    """A minted LIMIT bake has no authored receipt; its grant pins the selected
    generation instead of hashing an absent receipt (native grant refusal 2026-11-29)."""
    import hashlib
    from types import SimpleNamespace

    import pytest

    from rtb.strategy_library.post_mint_validation import _build_proof_sha256

    native = SimpleNamespace(generation_attempt_id="attempt-1",
                             instrumented_source_sha256="a" * 64, ex5_sha256="b" * 64)
    assert _build_proof_sha256(b"{}", native) == hashlib.sha256(b"{}").hexdigest()
    pinned = _build_proof_sha256(None, native)
    assert len(pinned) == 64 and pinned == _build_proof_sha256(None, native)
    assert pinned != _build_proof_sha256(None, SimpleNamespace(
        generation_attempt_id="attempt-1", instrumented_source_sha256="a" * 64,
        ex5_sha256="c" * 64))
    with pytest.raises(ValueError, match="selected generation"):
        _build_proof_sha256(None, SimpleNamespace(
            generation_attempt_id=None, instrumented_source_sha256="a" * 64,
            ex5_sha256="b" * 64))
