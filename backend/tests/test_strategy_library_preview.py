"""Acceptance coverage for the read-only reuse preview (feature
`reusable-strategy-library`, work unit T3).

What this file pins, and why each item is worth a test:

- the catalog, the dossier and the compatibility preview are READ-ONLY: a
  preview can be `incompatible` or `unknown` and the database and the managed
  artifact root are byte-for-byte what they were, with no campaign, request,
  candidate, job or research row created;
- every criterion reports `compatible` / `incompatible` / `unknown` from a NAMED
  authority, and an unproven premise is never reported as agreement: an
  unpinned selection, an unrestorable account currency and an unrecorded
  direction support are `unknown`, never a guess and never a conversion;
- `incompatible` is a refusal the authority supports: a selection digest that
  names other content, a retained blob that is missing or altered, a pinned
  kernel dependency whose bytes differ, an input outside the published
  contract, a profile that is not admissible, a conflicting reference capital,
  an account currency that is not the one the version was validated under, and
  a declared lot bound outside the symbol's volume contract;
- `executable` requires BOTH `status == "compatible"` and a technically
  qualified version, so `unknown` never executes and a missing native check
  blocks a compatible contract;
- nothing in the API surface is reachable from a caller: no request carries a
  filesystem path or source bytes, and an identifier carrying a separator,
  whitespace or non-ASCII text is refused before any lookup.

The fixtures build a REAL published state: a campaign and a registered design
through the production writers, a version published through
`StrategyLibrary.publish_version()` (which verifies the blob before committing
the row), evidence rows appended through the sanctioned append-only repository,
and a stored professional execution profile through the same envelope the doctor
capture path writes. Everything runs on a temporary database, a temporary
workspace and a temporary artifact root -- no production database, no campaign
drive, no MT5, no OOS and no remote operation.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import pytest

from rtb.evaluation_dataset import parse_evaluation_dataset_manifest
from rtb.flow.generation import DEFAULT_KERNEL_ROOT, DEFAULT_WORKSPACE_ROOT
from rtb.flow.models import StrategyDesign
from rtb.storage import db
from rtb.storage.campaigns import (
    Campaign,
    CampaignExecutionProfileInput,
    CampaignRepository,
    ExecutionProfileRepository,
)
from rtb.storage.strategy_library import (
    LIBRARY_CHECK_KINDS,
    LibraryDependency,
    LibraryDependencyManifest,
    LibrarySupportedInput,
    StrategyLibrary,
    StrategyLibraryArtifactStore,
    StrategyLibraryPublicationRepository,
    build_version_manifest,
    sha256_hex,
)
from rtb.strategy_library.preview import (
    LIBRARY_PREVIEW_CRITERIA,
    LIBRARY_PREVIEW_STATUSES,
    REDACTED_NATIVE_RESULT_REFERENCE,
    StrategyLibraryPreviewContractError,
    StrategyLibraryPreviewNotFoundError,
    StrategyLibraryPreviewService,
    StrategyReuseRequest,
    default_kernel_root,
    default_library_artifact_root,
    public_native_result_reference,
)
from rtb.tester.professional_profile import symbol_contract_sha256
from rtb.tester.tickdata import (
    EvaluationDatasetManifestV2,
    canonical_evaluation_manifest_json,
)
from tests.conftest import read_kernel_version
from tests.test_api_campaign_create import _LIMITS, _professional_profile_values
from tests.test_strategy_library_publication import (
    _GOOD_SOURCE,
    _admit_or_draft_design,
    _design,
)

_DESIGN_ID = "20260923-preview-design-001"
_CAMPAIGN_ID = "20260923-preview-campaign-001"
_CANDIDATE_ID = "20260923-preview-cand-001"
_PROVENANCE = "b" * 64
_EX5_SHA256 = "c" * 64
_SOURCE = (
    "#property strict\n"
    "// Retained authored source used only by the reuse-preview tests.\n"
    "void OnTick() { }\n"
)
_SOURCE_SHA256 = sha256_hex(_SOURCE.encode("utf-8"))
_NOW = "2026-09-24T00:00:00Z"
_TIMEFRAME = "H1"
_SYMBOL = "EURUSD"
_DEPOSIT = 10_000.0

_DECLARED_DIRECTIONS = ("LONG",)
"""The direction the shared fixture design states, as the CLOSED LABEL strings.

This is `test_strategy_library_publication._design()`'s own declaration written
in the vocabulary a version's published evidence context records
(`LIBRARY_DIRECTIONS`), and it is the default for `_build_env()` so the fixture
keeps saying what its design already says now that registration REQUIRES a
declaration (T4a).

Both halves move together or the criterion below fails: a declaration the design
carries and a declaration its own evidence context does not record is exactly
the `disagreement` source, which is why `test_the_fixture_declaration_and_its_
recorded_evidence_agree` pins them against each other rather than trusting the
two constants to stay in step. `None` stays expressible and means the historical
UNDECLARED chain -- an explicit input, never the default.
"""

_PROFILE_MANIFEST = parse_evaluation_dataset_manifest(
    _professional_profile_values()["dataset_snapshot_json"], decisive=True
)
_PROFILE_WINDOWS: tuple[tuple[str, str], ...] = tuple(
    (window.start_utc, window.end_utc) for window in _PROFILE_MANIFEST.windows
)
"""The fixture profile's OWN decisive window set.

This is what a real caller derives from the campaign configuration the
prospective evaluation would run under (`required_evaluation_windows_for_configs`),
which is the same set `require_professionally_eligible()` is handed at campaign
creation. Using the fixture's stored manifest keeps the two in step without a
hand-kept copy: a window set that no longer matches the profile makes the
criteria below fail rather than pass quietly. The mismatch cases are what prove
this is a real comparison rather than a tautology.
"""

def _symbol_manifest_for(symbol: str) -> EvaluationDatasetManifestV2:
    """The fixture's decisive manifest, re-declared for another symbol.

    A profile IS a profile for one market: admission compares the manifest's own
    symbol against the requested one and the symbol contract digest against the
    profile's contract fields, so a fixture that merely renamed `symbol` would
    describe a manifest whose contract still belongs to EURUSD. Only the symbol
    and its contract digest change; the window set, terminal and period are the
    fixture's own, and the windows do not depend on the instrument.
    """
    values = _professional_profile_values()
    base = _PROFILE_MANIFEST
    return EvaluationDatasetManifestV2(
        base.manifest_version,
        base.terminal_id,
        base.terminal_build,
        base.model,
        symbol.casefold(),
        symbol_contract_sha256(
            name=symbol,
            digits=int(values["symbol_digits"]),
            point=float(values["point"]),
            trade_contract_size=float(values["contract_size"]),
            volume_min=float(values["volume_min"]),
            volume_max=float(values["volume_max"]),
            volume_step=float(values["volume_step"]),
            trade_stops_level=int(values["stops_level_points"]),
            trade_freeze_level=int(values["freeze_level_points"]),
        ),
        base.period,
        base.windows,
    )


_LOT_CONTRACT: tuple[LibrarySupportedInput, ...] = (
    LibrarySupportedInput(name="FastPeriod", kind="integer", required=True, minimum=2, maximum=50),
    LibrarySupportedInput(
        name="InpFixedLot", kind="float", required=False, minimum=0.01, maximum=1.0
    ),
    LibrarySupportedInput(
        name="InpRiskPerTrade", kind="float", required=False, minimum=0.0, maximum=50.0
    ),
)


@dataclass(frozen=True, slots=True)
class _Env:
    """One published version on a temporary database with a stored profile.

    `version_id`/`profile_id` are `None` in the pending-registration fixture,
    which deliberately has NOTHING published -- it exists to prove that an
    authorship waiting for publication metadata is still listed, with the gap
    visible rather than filled by a guess.
    """

    conn: sqlite3.Connection
    tmp_path: Path
    campaign: Campaign
    profile_id: int | None
    version_id: str | None
    artifact_root: Path
    kernel_root: Path

    def service(self, *, kernel_root: Path | None = None) -> StrategyLibraryPreviewService:
        return StrategyLibraryPreviewService(
            self.conn,
            artifact_root=self.artifact_root,
            kernel_root=self.kernel_root if kernel_root is None else kernel_root,
        )


# --- fixtures ------------------------------------------------------------


def _kernel_dependencies() -> tuple[LibraryDependency, ...]:
    """The audited kernel's REAL digests, so a matching check is a real check."""
    return tuple(
        LibraryDependency(
            path=f"Include/RTB/{path.name}",
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in sorted(DEFAULT_KERNEL_ROOT.iterdir())
        if path.is_file()
    )


def _store_profile(
    conn: sqlite3.Connection,
    *,
    currency: str = "USD",
    symbol: str = _SYMBOL,
    captured_at: str = "2026-08-21T00:00:00Z",
) -> tuple[int, CampaignExecutionProfileInput]:
    """Store one READY schema-v2 Model-4 profile with its field authority.

    Mirrors `_seed_product_profile()` in `test_professional_capture_service.py`
    (the doctor capture path's own fixture): the provenance envelope, the
    `execution_profile_fields` rows `_has_persisted_field_authority()` re-checks,
    and the v2 evaluation-dataset manifest. The runtime values are the canonical
    professional set, with only the account currency varied by default.

    `symbol` re-declares the WHOLE symbol contract for another instrument
    (`_symbol_manifest_for()`), because admission compares the manifest's own
    symbol against the requested one -- a profile is a profile FOR a market, and
    a fixture that only renamed the field would be a profile whose manifest
    still says EURUSD.
    """
    values = _professional_profile_values()
    values["currency"] = currency
    if symbol != _SYMBOL:
        snapshot = canonical_evaluation_manifest_json(_symbol_manifest_for(symbol))
        values["symbol"] = symbol
        values["dataset_snapshot_json"] = snapshot
        values["dataset_sha256"] = hashlib.sha256(snapshot.encode()).hexdigest()
    declared = {
        "model",
        "deposit",
        "tester_agent",
        "commission_per_lot",
        "slippage_points",
        "sessions",
        "timezone",
    }
    payload = {
        name: {
            "value": value,
            "source_kind": "declared" if name in declared else "observed",
            "source_identity": "professional-capture" if name in declared else "research_01",
            "captured_at": captured_at,
            "verification": "verified",
        }
        for name, value in values.items()
    }
    for name in ("dataset_snapshot_json", "dataset_sha256"):
        payload[name]["source_kind"] = "observed"
        payload[name]["source_identity"] = "research_01"
    profile_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    cursor = conn.execute(
        "INSERT INTO tester_execution_profiles VALUES (NULL,?,?,?,?,?)",
        (2, 4, profile_json, hashlib.sha256(profile_json.encode()).hexdigest(), captured_at),
    )
    profile_id = int(cursor.lastrowid)
    conn.executemany(
        "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
        [
            (
                profile_id,
                name,
                json.dumps(field["value"], separators=(",", ":")),
                field["source_kind"],
                field["source_identity"],
                field["captured_at"],
                field["verification"],
            )
            for name, field in payload.items()
        ],
    )
    return profile_id, CampaignExecutionProfileInput(
        schema_version=2,
        model=4,
        profile_json=profile_json,
        profile_sha256=hashlib.sha256(profile_json.encode()).hexdigest(),
    )


def _publish_version(
    env_paths: Path,
    conn: sqlite3.Connection,
    *,
    source: str = _SOURCE,
    dependencies: tuple[LibraryDependency, ...] | None = None,
    supported_inputs: tuple[LibrarySupportedInput, ...] = _LOT_CONTRACT,
    version_suffix: str = "",
    provenance: str | None = _PROVENANCE,
    artifact_root: Path | None = None,
) -> str:
    store = StrategyLibraryArtifactStore(
        env_paths / "library-artifacts" if artifact_root is None else artifact_root
    )
    version_id = f"v-{(_PROVENANCE if provenance is None else provenance)[:32]}{version_suffix}"
    library = StrategyLibrary(conn, artifacts=store)
    library.repository.register_strategy(
        library_strategy_id=f"strategy-{_DESIGN_ID}",
        name="Turtle Donchian H1 Long",
        description="Long-only Donchian breakout family, evaluated per market.",
        created_at_utc=_NOW,
    )
    source_bytes = source.encode("utf-8")
    source_sha256 = sha256_hex(source_bytes)
    manifest = build_version_manifest(
        library_strategy_id=f"strategy-{_DESIGN_ID}",
        version_id=version_id,
        description="Long-only breakout fixture retained for reuse-preview tests.",
        source_sha256=source_sha256,
        dependencies=LibraryDependencyManifest(
            kernel_version=read_kernel_version(),
            dependencies=_kernel_dependencies() if dependencies is None else dependencies,
        ),
        supported_inputs=supported_inputs,
        provenance_sha256=provenance,
    )
    library.publish_version(
        manifest=manifest,
        source_bytes=source_bytes,
        registration_request_id=f"req-preview-001{version_suffix}",
        created_at_utc=_NOW,
    )
    return version_id


def _record_checks(
    conn: sqlite3.Connection,
    version_id: str,
    *,
    states: dict[str, str] | None = None,
    campaign_id: str = _CAMPAIGN_ID,
    declared_directions: tuple[str, ...] | None = None,
    design_id: str = _DESIGN_ID,
    evidence_id: str = "ev-preview",
    source_sha256: str = _SOURCE_SHA256,
) -> None:
    """Append one evidence row per native check through the sanctioned writer.

    The states are FIXTURE INPUT, not a production path: nothing in the service
    can record a `passed` smoke row, and this helper exists so the preview's
    COMBINATION rule (`executable`) can be exercised from a complete observed
    state as well as from the honest incomplete one every real chain has today.

    `declared_directions` writes exactly the key
    `NativeAuthorshipProvenance.evidence_context()` writes when a design declares
    its directions, and OMITS it otherwise -- so the fixtures reproduce the real
    version-bound record rather than a shape of their own invention.
    """
    publication = StrategyLibraryPublicationRepository(conn)
    resolved = dict(states or {})
    context: dict[str, object] = {
        "campaign_id": campaign_id,
        "candidate_id": _CANDIDATE_ID,
        "design_id": design_id,
        "symbol": _SYMBOL,
        "timeframe": _TIMEFRAME,
    }
    if declared_directions is not None:
        context["declared_directions"] = list(declared_directions)
    for check_kind in LIBRARY_CHECK_KINDS:
        state = resolved.get(check_kind, "missing")
        qualified = state not in ("missing", "unavailable")
        publication.register_technical_evidence(
            evidence_id=f"{evidence_id}-{check_kind}-{state}",
            version_id=version_id,
            provenance_sha256=_PROVENANCE,
            check_kind=check_kind,
            state=state,
            subject_source_sha256=source_sha256 if qualified else None,
            subject_ex5_sha256=_EX5_SHA256 if qualified else None,
            design_id=design_id,
            campaign_id=campaign_id,
            candidate_id=_CANDIDATE_ID,
            context=context,
            detail={"reason": f"fixture observation for {check_kind}"},
            observed_at_utc=_NOW,
            recorded_at_utc=_NOW,
        )


def _record_native_attestation(
    conn: sqlite3.Connection,
    *,
    design_id: str = _DESIGN_ID,
    provenance_sha256: str = _PROVENANCE,
    example_verdicts: tuple[tuple[str, str], ...] = (),
    outcome: str = "VERIFIED",
) -> None:
    """Persist ONE native semantic attestation through the append-only writer.

    The document is shaped exactly as the native mint boundary's own
    `SemanticObservation.to_document()` produces it, `observed_at_utc` included,
    because the row's columns and its JSON are bound to each other on insert. The
    VERDICTS are fixture input -- a test chooses what the native run observed,
    which is the one thing no production caller may choose.
    """
    StrategyLibraryPublicationRepository(conn).register_native_semantic_attestation(
        provenance_sha256=provenance_sha256,
        design_id=design_id,
        campaign_id=_CAMPAIGN_ID,
        candidate_id=_CANDIDATE_ID,
        attestation={
            "evidence_floor_cleared": True,
            "example_verdicts": [
                [example_id, verdict] for example_id, verdict in example_verdicts
            ],
            "observed_at_utc": _NOW,
            "outcome": outcome,
            "records_observed": 2,
        },
        observed_at_utc=_NOW,
        recorded_at_utc=_NOW,
    )


def _build_env(
    tmp_path: Path,
    *,
    bind_profile: bool = True,
    currency: str = "USD",
    symbol: str = _SYMBOL,
    checks: dict[str, str] | None = None,
    dependencies: tuple[LibraryDependency, ...] | None = None,
    supported_inputs: tuple[LibrarySupportedInput, ...] = _LOT_CONTRACT,
    version_suffix: str = "",
    publish: bool = True,
    artifact_root: Path | None = None,
    declared_directions: tuple[str, ...] | None = _DECLARED_DIRECTIONS,
    semantic_verdicts: tuple[tuple[str, str], ...] | None = None,
    attestation_design_id: str | None = None,
    design_id: str = _DESIGN_ID,
    design: StrategyDesign | None = None,
    extra_design_ids: tuple[str, ...] = (),
    source: str = _SOURCE,
    database_path: Path | None = None,
) -> _Env:
    """One published version on a temporary database with a stored profile.

    `declared_directions` defaults to the direction the shared fixture design
    states about itself (T4b) and is threaded into BOTH the design the version is
    published from and the declaration this version's own evidence context
    records, because a version whose two records disagree establishes no
    direction at all. Passing `None` EXPLICITLY asks for the historical
    undeclared chain: that design is drafted through the sanctioned repository
    write rather than registered, and its context records no declaration key.

    `semantic_verdicts` is the other T4a knob and defaults to no observation.
    When it is supplied an attestation row is written for this version's own
    provenance chain, optionally naming ANOTHER design through
    `attestation_design_id` -- which is how the borrowing guard is exercised.

    `design` replaces the design the VERSION is published from, which is the one
    a reuse must agree with; `symbol` re-declares the stored professional
    profile's whole symbol contract. Both default to the fixture's own shapes.
    """
    managed_root = tmp_path / "library-artifacts" if artifact_root is None else artifact_root
    conn = db.connect(database_path or tmp_path / "research.db")
    campaign = CampaignRepository(conn).create(
        campaign_id=_CAMPAIGN_ID,
        spec_json=json.dumps({"symbol": _SYMBOL, "timeframe": _TIMEFRAME}),
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    design_value = (
        _design(
            strategy_id="preview-fixture-strategy", declared_directions=declared_directions
        )
        if design is None
        else design
    )
    _admit_or_draft_design(
        conn,
        tmp_path,
        design=design_value,
        design_id=design_id,
        campaign_id=campaign.id,
    )
    for extra_design_id in extra_design_ids:
        _admit_or_draft_design(
            conn,
            tmp_path,
            design=_design(
                strategy_id=f"preview-extra-{extra_design_id}",
                declared_directions=declared_directions,
            ),
            design_id=extra_design_id,
            campaign_id=campaign.id,
        )
    if not publish:
        conn.commit()
        return _Env(
            conn=conn,
            tmp_path=tmp_path,
            campaign=campaign,
            profile_id=None,
            version_id=None,
            artifact_root=managed_root,
            kernel_root=DEFAULT_KERNEL_ROOT,
        )
    profile_id, profile_input = _store_profile(conn, currency=currency, symbol=symbol)
    if bind_profile:
        ExecutionProfileRepository(conn).bind_once(
            campaign.id, profile=profile_input, recorded_at_utc="2020-02-02T00:00:00Z"
        )
    version_id = _publish_version(
        tmp_path,
        conn,
        source=source,
        dependencies=dependencies,
        supported_inputs=supported_inputs,
        version_suffix=version_suffix,
        artifact_root=managed_root,
    )
    _record_checks(
        conn,
        version_id,
        states=checks,
        declared_directions=declared_directions,
        design_id=design_id,
        source_sha256=sha256_hex(source.encode("utf-8")),
    )
    if semantic_verdicts is not None:
        _record_native_attestation(
            conn,
            design_id=_DESIGN_ID if attestation_design_id is None else attestation_design_id,
            example_verdicts=semantic_verdicts,
        )
    conn.commit()
    return _Env(
        conn=conn,
        tmp_path=tmp_path,
        campaign=campaign,
        profile_id=profile_id,
        version_id=version_id,
        artifact_root=managed_root,
        kernel_root=DEFAULT_KERNEL_ROOT,
    )


@pytest.fixture
def env(tmp_path: Path) -> _Env:
    """The honest chain: compile/static observed, smoke/semantic not."""
    return _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})


@pytest.fixture
def undeclared_env(tmp_path: Path) -> _Env:
    """The HISTORICAL chain: nothing declares which directions the version is for.

    An explicit fixture rather than the module default, because the shared
    fixture design now states its own long-only intent (T4b) and admission since
    T4a REFUSES a design that declares nothing. An absent declaration is
    therefore a fact only a test that asks for it can observe -- and the row is
    drafted through the sanctioned repository write
    (`_admit_or_draft_design()`), exactly as the pre-T4a code produced it, never
    through a fallback direction. The two T4a tests that need the `absent` source
    request this fixture by name so their legacy assertions keep meaning what
    they have always meant.
    """
    return _build_env(
        tmp_path,
        checks={"compile": "passed", "static": "passed"},
        declared_directions=None,
    )


def test_the_fixture_declaration_and_its_recorded_evidence_agree(env: _Env) -> None:
    """T4b drift guard: the two halves of the fixture's declaration agree.

    A version establishes a direction only when the design it was published from
    AND the declaration its own published evidence context recorded agree, so the
    fixture's design default and the labels `_record_checks()` writes must move
    together. A silent edit to either one alone lands on the `disagreement`
    source -- every direction verdict in this file and in
    `test_mcp_strategy_library.py` would then be measured against a version that
    establishes nothing -- and this fails HERE instead.
    """
    preview = env.service().preview_reuse(_request(env, direction="LONG"))

    authority = preview.criterion("direction").evidence["authority"]
    assert authority["source"] == "declared"
    assert authority["declared_directions"] == list(_DECLARED_DIRECTIONS)


def test_build_env_accepts_an_optional_full_lifecycle_source(
    tmp_path: Path,
) -> None:
    env = _build_env(tmp_path, source=_GOOD_SOURCE)
    assert env.version_id is not None
    assert _SOURCE == (
        "#property strict\n"
        "// Retained authored source used only by the reuse-preview tests.\n"
        "void OnTick() { }\n"
    )
    retained = env.artifact_root / "sources" / sha256_hex(_GOOD_SOURCE.encode("utf-8"))
    assert retained.read_bytes() == _GOOD_SOURCE.encode("utf-8")
    version = env.service().get_version(env.version_id).version
    assert version.source_sha256 == sha256_hex(_GOOD_SOURCE.encode("utf-8"))
    assert version.qualified is False


def _request(env: _Env, **overrides: object) -> StrategyReuseRequest:
    """A COMPLETE, plausible evaluation declaration, overridable per test.

    Complete is the point: market, timeframe, profile and the required
evaluation-window SET are all declared, because every one of them is an input
to the admission authority rather than a filter. A test that wants the
"declared nothing" state overrides exactly one of them.
    """
    assert env.version_id is not None
    assert env.profile_id is not None
    base: dict[str, object] = {
        "version_id": env.version_id,
        "expected_manifest_sha256": env.service().get_version(
            env.version_id
        ).version.manifest_sha256,
        "library_strategy_id": f"strategy-{_DESIGN_ID}",
        "symbol": _SYMBOL,
        "timeframe": _TIMEFRAME,
        "profile_id": env.profile_id,
        "requested_inputs": {"FastPeriod": 10},
        "evaluation_windows": _PROFILE_WINDOWS,
    }
    base.update(overrides)
    return StrategyReuseRequest(**base)  # type: ignore[arg-type]


def _status(preview, name: str) -> str:
    return preview.criterion(name).status


# --- the catalog and the dossier -----------------------------------------


class TestLibraryProjectionsAreHonest:
    def test_the_catalog_reports_the_version_and_each_checks_current_state(
        self, env: _Env
    ) -> None:
        (strategy,) = env.service().list_library()

        assert strategy.library_strategy_id == f"strategy-{_DESIGN_ID}"
        assert strategy.name == "Turtle Donchian H1 Long"
        (version,) = strategy.versions
        assert version.version_id == env.version_id
        assert version.source_sha256 == _SOURCE_SHA256
        assert version.subject_symbol == _SYMBOL
        assert version.subject_timeframe == _TIMEFRAME
        # Incomplete evidence is shown as incomplete, never as a verdict.
        assert version.qualified is False
        assert version.eligible_for_compatibility_execution is False
        assert version.qualification is not None
        assert version.qualification.state_of("compile") == "passed"
        assert version.qualification.state_of("static") == "passed"
        assert version.qualification.state_of("smoke") == "missing"
        assert version.qualification.state_of("semantic") == "missing"
        assert strategy.pending_registrations == ()

    def test_a_pending_registration_is_listed_without_invented_metadata(
        self, tmp_path: Path
    ) -> None:
        env = _build_env(tmp_path, publish=False)
        StrategyLibraryPublicationRepository(env.conn).register_pending_registration(
            pending_id="pending-preview-0001",
            library_strategy_id=f"strategy-{_DESIGN_ID}",
            design_id=_DESIGN_ID,
            campaign_id=_CAMPAIGN_ID,
            candidate_id=_CANDIDATE_ID,
            provenance_sha256=_PROVENANCE,
            authored_source_sha256=_SOURCE_SHA256,
            missing_metadata=("name", "supported_inputs"),
            reason="user-confirmed publication metadata is incomplete: name, supported_inputs",
            created_at_utc=_NOW,
        )
        env.conn.commit()

        (strategy,) = env.service().list_library()

        # The grouping is visible with the gap made visible rather than filled.
        assert strategy.name is None
        assert strategy.description is None
        assert strategy.created_at_utc is None
        assert strategy.versions == ()
        (pending,) = strategy.pending_registrations
        assert pending.pending_id == "pending-preview-0001"
        assert pending.missing_metadata == ("name", "supported_inputs")
        assert pending.resolved_version_id is None

    def test_the_dossier_reports_the_contract_dependencies_and_evidence(
        self, env: _Env
    ) -> None:
        detail = env.service().get_version(
            env.version_id, library_strategy_id=f"strategy-{_DESIGN_ID}"
        )

        assert detail.version.version_id == env.version_id
        assert detail.version.dependencies.kernel_version == read_kernel_version()
        assert {item.path for item in detail.version.dependencies.dependencies} == {
            f"Include/RTB/{path.name}"
            for path in DEFAULT_KERNEL_ROOT.iterdir()
            if path.is_file()
        }
        assert [item.name for item in detail.version.supported_inputs] == [
            "FastPeriod",
            "InpFixedLot",
            "InpRiskPerTrade",
        ]
        assert {item.check_kind for item in detail.evidence} == set(LIBRARY_CHECK_KINDS)
        assert detail.evaluation_links == ()
        assert detail.strategy.library_strategy_id == f"strategy-{_DESIGN_ID}"

    def test_an_unknown_version_or_a_mismatched_strategy_is_a_typed_not_found(
        self, env: _Env
    ) -> None:
        service = env.service()
        with pytest.raises(StrategyLibraryPreviewNotFoundError):
            service.get_version("v-does-not-exist")
        with pytest.raises(StrategyLibraryPreviewNotFoundError):
            service.get_version(env.version_id, library_strategy_id="strategy-something-else")

    @pytest.mark.parametrize(
        "identifier",
        ["../etc/passwd", "a/b", "a\\b", "v 1", "v\u00e9", ""],
    )
    def test_an_identifier_that_could_name_a_location_is_refused(
        self, env: _Env, identifier: str
    ) -> None:
        # Refused at the CONTRACT, before any lookup: a library identity is
        # echoed into projections and used to address rows, so a separator,
        # whitespace or non-ASCII text has no legitimate meaning in one.
        with pytest.raises(StrategyLibraryPreviewContractError):
            StrategyReuseRequest(version_id=identifier)
        if identifier == "":
            return
        with pytest.raises(StrategyLibraryPreviewContractError):
            env.service().get_version(identifier)

    def test_a_request_carries_no_path_and_no_source(self) -> None:
        with pytest.raises(TypeError):
            StrategyReuseRequest(version_id="v-1", source="void OnTick(){}")  # type: ignore[call-arg]
        with pytest.raises(TypeError):
            StrategyReuseRequest(version_id="v-1", path="C:/tmp/x.mq5")  # type: ignore[call-arg]


class TestTheDossierRedactsAnUnsafeNativeResultReference:
    """A stored reference is FREE TEXT at the storage layer, so this projection
    is the only thing between it and a caller: an evaluation link can carry
    whatever a native writer put there, including a filesystem location for an
    artifact nobody is authorized to reach. A token-shaped reference is
    forwarded, anything else becomes an explicit marker, and the marker is
    distinct from `None` because "recorded and withheld" is not "absent".
    """

    def _link(self, env: _Env, reference: str | None) -> None:
        assert env.version_id is not None
        store = StrategyLibraryArtifactStore(env.artifact_root)
        StrategyLibrary(env.conn, artifacts=store).repository.register_evaluation_link(
            evaluation_link_id="link-redaction-0001",
            version_id=env.version_id,
            effective_inputs={"FastPeriod": 10},
            native_result_reference=reference,
            symbol=_SYMBOL,
            timeframe=_TIMEFRAME,
            created_at_utc=_NOW,
        )
        env.conn.commit()

    @pytest.mark.parametrize(
        ("reference", "fragment"),
        [
            ("C:\\MT5\\Research-01\\MQL5\\Experts\\x.ex5", "MT5"),
            ("/home/operator/reports/in-sample-20200101.html", "operator"),
            ("reports/20260601-cand-001/in-sample.html", "in-sample.html"),
            ("\\\\fileserver\\share\\report.htm", "fileserver"),
        ],
    )
    def test_a_path_shaped_reference_never_reaches_the_projection(
        self, env: _Env, reference: str, fragment: str
    ) -> None:
        self._link(env, reference)

        detail = env.service().get_version(env.version_id)
        (link,) = detail.evaluation_links
        rendered = json.dumps(detail.to_document())

        assert link.native_result_reference == REDACTED_NATIVE_RESULT_REFERENCE
        assert fragment not in rendered

    def test_a_token_shaped_reference_is_forwarded_verbatim(self, env: _Env) -> None:
        self._link(env, "winner-revalidation#row-12")

        (link,) = env.service().get_version(env.version_id).evaluation_links

        assert link.native_result_reference == "winner-revalidation#row-12"

    def test_an_absent_reference_stays_absent_rather_than_redacted(self, env: _Env) -> None:
        self._link(env, None)

        (link,) = env.service().get_version(env.version_id).evaluation_links

        assert link.native_result_reference is None

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, None),
            ("v-20260923", "v-20260923"),
            ("winner-revalidation#row=12", "winner-revalidation#row=12"),
            ("a" * 200, "a" * 200),
            ("a" * 201, REDACTED_NATIVE_RESULT_REFERENCE),
            ("", REDACTED_NATIVE_RESULT_REFERENCE),
            ("stage winner", REDACTED_NATIVE_RESULT_REFERENCE),
            ("informe-se\u00f1al", REDACTED_NATIVE_RESULT_REFERENCE),
            ("C:x.ex5", REDACTED_NATIVE_RESULT_REFERENCE),
            ("relative/x.html", REDACTED_NATIVE_RESULT_REFERENCE),
            ("relative\\x.html", REDACTED_NATIVE_RESULT_REFERENCE),
            (42, REDACTED_NATIVE_RESULT_REFERENCE),
        ],
    )
    def test_the_reference_rule_keeps_tokens_and_withholds_everything_else(
        self, value: object, expected: str | None
    ) -> None:
        assert public_native_result_reference(value) == expected


# --- criteria ------------------------------------------------------------


class TestSelectionCriterion:
    def test_the_confirmed_manifest_digest_is_compatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env))

        assert _status(preview, "selection") == "compatible"
        assert preview.manifest_sha256 is not None

    def test_an_unpinned_selection_is_unknown_and_never_executable(self, env: _Env) -> None:
        preview = env.service().preview_reuse(
            _request(env, expected_manifest_sha256=None)
        )

        assert _status(preview, "selection") == "unknown"
        assert preview.status == "unknown"
        assert preview.executable is False

    def test_a_selection_naming_other_content_is_incompatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(
            _request(env, expected_manifest_sha256="d" * 64)
        )

        assert _status(preview, "selection") == "incompatible"
        assert preview.status == "incompatible"
        assert preview.executable is False

    def test_a_malformed_expected_digest_is_refused_before_any_lookup(self, env: _Env) -> None:
        with pytest.raises(StrategyLibraryPreviewContractError):
            _request(env, expected_manifest_sha256="not-a-digest")


class TestSourceIntegrityCriterion:
    def test_the_retained_blob_is_verified(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env))

        assert _status(preview, "source_integrity") == "compatible"

    def test_a_missing_blob_is_incompatible(self, env: _Env) -> None:
        (blob,) = (env.artifact_root / "sources").iterdir()
        blob.unlink()

        preview = env.service().preview_reuse(_request(env))

        assert _status(preview, "source_integrity") == "incompatible"
        assert preview.executable is False

    def test_an_altered_blob_is_incompatible(self, env: _Env) -> None:
        (blob,) = (env.artifact_root / "sources").iterdir()
        blob.write_bytes(b"#property strict\n// other bytes\n")

        preview = env.service().preview_reuse(_request(env))

        assert _status(preview, "source_integrity") == "incompatible"

    def test_an_unreadable_artifact_root_is_unknown_not_incompatible(self, env: _Env) -> None:
        # A root this surface cannot read is "cannot establish", never a claim
        # that the version's retained bytes are gone.
        service = StrategyLibraryPreviewService(
            env.conn,
            artifact_root=env.tmp_path / "no-such-artifact-root",
            kernel_root=env.kernel_root,
        )

        preview = service.preview_reuse(_request(env))

        assert _status(preview, "source_integrity") == "unknown"
        assert preview.status == "unknown"


class TestKernelDependenciesCriterion:
    def test_the_audited_kernel_matches_the_pinned_digests(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env))

        assert _status(preview, "kernel_dependencies") == "compatible"

    def test_a_missing_kernel_root_is_unknown(self, env: _Env) -> None:
        service = StrategyLibraryPreviewService(
            env.conn,
            artifact_root=env.artifact_root,
            kernel_root=env.tmp_path / "no-such-kernel",
        )

        criterion = service.preview_reuse(_request(env)).criterion("kernel_dependencies")

        assert criterion.status == "unknown"

    def test_a_modified_kernel_is_incompatible(self, env: _Env) -> None:
        copied = env.tmp_path / "kernel-copy"
        copied.mkdir()
        for path in DEFAULT_KERNEL_ROOT.iterdir():
            if path.is_file():
                (copied / path.name).write_bytes(path.read_bytes())
        context = copied / "StrategyContext.mqh"
        context.write_bytes(context.read_bytes() + b"\n// altered after the version was built\n")

        criterion = env.service(kernel_root=copied).preview_reuse(_request(env)).criterion(
            "kernel_dependencies"
        )

        assert criterion.status == "incompatible"
        assert "pinned" in criterion.reason

    def test_a_pinned_dependency_outside_the_audited_layout_is_incompatible(
        self, tmp_path: Path
    ) -> None:
        other = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            dependencies=(LibraryDependency(path="Include/Other/Thing.mqh", sha256="d" * 64),),
            version_suffix="-other",
        )

        criterion = other.service().preview_reuse(
            _request(other, expected_manifest_sha256=None)
        ).criterion("kernel_dependencies")

        assert criterion.status == "incompatible"
        assert "Include/Other/Thing.mqh" in criterion.reason


class TestSupportedInputsCriterion:
    def test_declared_inputs_inside_their_bounds_are_compatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env))

        assert _status(preview, "supported_inputs") == "compatible"

    def test_a_required_input_that_was_not_supplied_is_incompatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env, requested_inputs={}))

        assert _status(preview, "supported_inputs") == "incompatible"
        assert "FastPeriod" in preview.criterion("supported_inputs").reason

    def test_an_input_outside_the_contract_is_incompatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(
            _request(env, requested_inputs={"FastPeriod": 10, "SlowPeriod": 30})
        )

        assert _status(preview, "supported_inputs") == "incompatible"
        assert "SlowPeriod" in preview.criterion("supported_inputs").reason

    def test_a_value_of_the_wrong_kind_is_incompatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(
            _request(env, requested_inputs={"FastPeriod": 10.5})
        )

        assert _status(preview, "supported_inputs") == "incompatible"
        assert "integer" in preview.criterion("supported_inputs").reason

    def test_a_value_above_the_declared_maximum_is_incompatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(
            _request(env, requested_inputs={"FastPeriod": 500})
        )

        assert _status(preview, "supported_inputs") == "incompatible"
        assert "above the declared maximum" in preview.criterion("supported_inputs").reason

    def test_inputs_requested_from_a_contract_that_exposes_none_are_incompatible(
        self, tmp_path: Path
    ) -> None:
        bare = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            supported_inputs=(),
            version_suffix="-bare",
        )

        preview = bare.service().preview_reuse(
            _request(bare, requested_inputs={"FastPeriod": 10})
        )

        assert _status(preview, "supported_inputs") == "incompatible"
        assert preview.status == "incompatible"


class TestTimeframeAndDirectionCriteria:
    def test_the_recorded_timeframe_matches(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env))

        assert _status(preview, "timeframe") == "compatible"

    def test_a_different_timeframe_is_unknown_rather_than_refused(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env, timeframe="M15"))

        criterion = preview.criterion("timeframe")
        assert criterion.status == "unknown"
        assert "unverified rather than refused" in criterion.reason
        assert preview.executable is False

    def test_an_undeclared_timeframe_makes_no_claim(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env, timeframe=None))

        assert _status(preview, "timeframe") == "compatible"

    def test_a_declared_direction_cannot_be_established_from_any_stored_authority(
        self, undeclared_env: _Env
    ) -> None:
        preview = undeclared_env.service().preview_reuse(_request(undeclared_env, direction="LONG"))

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert criterion.status != "compatible"
        assert "no stored authority" in criterion.reason
        assert criterion.evidence["authority"]["source"] == "absent"
        assert preview.status == "unknown"
        assert preview.executable is False

    def test_an_undeclared_direction_makes_no_claim(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env, direction=None))

        assert _status(preview, "direction") == "compatible"

    def test_an_unknown_direction_value_is_refused(self, env: _Env) -> None:
        with pytest.raises(StrategyLibraryPreviewContractError):
            _request(env, direction="BOTH")


class TestProfileCriteria:
    def test_without_a_selected_profile_every_account_criterion_is_unknown(
        self, env: _Env
    ) -> None:
        preview = env.service().preview_reuse(_request(env, profile_id=None))

        for name in (
            "profile",
            "capital",
            "risk_currency",
            "volume_prerequisites",
        ):
            assert _status(preview, name) == "unknown", name
        assert preview.status == "unknown"
        assert preview.executable is False

    def test_a_ready_profile_admissible_for_the_scope_is_compatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env))

        assert _status(preview, "profile") == "compatible"
        criterion = preview.criterion("profile")
        assert criterion.evidence["currency"] == "USD"
        assert criterion.evidence["deposit"] == _DEPOSIT
        assert criterion.evidence["dataset_windows"] is not None
        # The declared scope is echoed, so a reader can check WHAT was admitted
        # rather than only that something was.
        assert criterion.evidence["requested_symbol"] == _SYMBOL
        assert criterion.evidence["requested_timeframe"] == _TIMEFRAME
        assert criterion.evidence["requested_windows"] == [
            {"end_utc": end, "start_utc": start} for start, end in _PROFILE_WINDOWS
        ]

    @pytest.mark.parametrize(
        "undeclared",
        [
            {"symbol": None},
            {"timeframe": None},
            {"evaluation_windows": None},
        ],
    )
    def test_a_scope_the_request_does_not_declare_is_never_reported_as_agreement(
        self, env: _Env, undeclared: dict[str, object]
    ) -> None:
        """The admission authority SKIPS each scope argument left unset.

        So a request that declares no market and no evaluation window would
        otherwise receive `compatible` from a comparison that never ran, and a
        qualified version would then read `executable: true` for an evaluation
        nobody described. Every one of the three is an input, not a filter.
        """
        preview = env.service().preview_reuse(_request(env, **undeclared))

        criterion = preview.criterion("profile")
        assert criterion.status == "unknown"
        assert "was not declared" in criterion.reason
        assert preview.executable is False
        assert preview.blocked_reason is not None

    def test_a_profile_for_another_symbol_is_incompatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env, symbol="AUDCAD"))

        criterion = preview.criterion("profile")
        assert criterion.status == "incompatible"
        assert "symbol" in criterion.reason

    def test_a_profile_for_another_timeframe_is_incompatible(self, env: _Env) -> None:
        # The dataset period is H1; the request declares a timeframe the
        # profile's own decisive dataset does not cover.
        preview = env.service().preview_reuse(_request(env, timeframe="H4"))

        criterion = preview.criterion("profile")
        assert criterion.status == "incompatible"
        assert "period" in criterion.reason

    def test_a_window_set_the_profile_dataset_does_not_cover_is_incompatible(
        self, env: _Env
    ) -> None:
        # A SUBSET is the case worth pinning: it is exactly what a request would
        # declare if the caller guessed which windows the evaluation needs, and
        # the admission authority compares the whole set.
        preview = env.service().preview_reuse(
            _request(env, evaluation_windows=_PROFILE_WINDOWS[:3])
        )

        criterion = preview.criterion("profile")
        assert criterion.status == "incompatible"
        assert "windows differ" in criterion.reason

    def test_a_conflicting_reference_capital_is_incompatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(
            _request(env, requested_capital=_DEPOSIT + 1.0)
        )

        criterion = preview.criterion("capital")
        assert criterion.status == "incompatible"
        assert "capital authority" in criterion.reason

    def test_the_profile_deposit_is_the_capital_authority_when_none_is_declared(
        self, env: _Env
    ) -> None:
        preview = env.service().preview_reuse(_request(env, requested_capital=None))

        assert _status(preview, "capital") == "compatible"
        assert preview.criterion("capital").evidence["profile_deposit"] == _DEPOSIT

    def test_a_currency_that_is_not_the_authored_one_is_incompatible(
        self, tmp_path: Path
    ) -> None:
        env = _build_env(tmp_path, currency="USD", checks={"compile": "passed"})
        selected_id, _ = _store_profile(env.conn, currency="EUR")
        env.conn.commit()

        preview = env.service().preview_reuse(_request(env, profile_id=selected_id))

        criterion = preview.criterion("risk_currency")
        assert criterion.status == "incompatible"
        assert "no verified conversion exists" in criterion.reason
        assert criterion.evidence["authored_currency"] == "USD"
        assert criterion.evidence["requested_currency"] == "EUR"
        assert preview.status == "incompatible"

    def test_the_authored_currency_is_unknown_without_a_bound_profile(
        self, tmp_path: Path
    ) -> None:
        env = _build_env(
            tmp_path, bind_profile=False, checks={"compile": "passed", "static": "passed"}
        )

        criterion = env.service().preview_reuse(_request(env)).criterion("risk_currency")

        assert criterion.status == "unknown"
        assert "no bound execution profile" in criterion.reason
        assert criterion.evidence["authored_currency"] is None

    def test_a_declared_lot_bound_above_the_symbol_ceiling_is_incompatible(
        self, tmp_path: Path
    ) -> None:
        env = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            supported_inputs=(
                LibrarySupportedInput(
                    name="InpFixedLot", kind="float", required=False, minimum=0.01, maximum=200.0
                ),
            ),
            version_suffix="-wide",
        )

        criterion = env.service().preview_reuse(_request(env)).criterion(
            "volume_prerequisites"
        )

        assert criterion.status == "incompatible"
        assert "maximum volume" in criterion.reason

    def test_a_requested_lot_below_the_symbol_minimum_is_incompatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(
            _request(env, requested_inputs={"FastPeriod": 10, "InpFixedLot": 0.001})
        )

        criterion = preview.criterion("volume_prerequisites")
        assert criterion.status == "incompatible"
        assert "no trade" in criterion.reason

    @pytest.mark.parametrize("lot", [0.03, 0.07, 0.10])
    def test_a_requested_lot_on_the_broker_grid_is_accepted(self, env: _Env, lot: float) -> None:
        preview = env.service().preview_reuse(
            _request(env, requested_inputs={"FastPeriod": 10, "InpFixedLot": lot})
        )

        assert _status(preview, "volume_prerequisites") == "compatible"

    @pytest.mark.parametrize("lot", [0.015, 0.105])
    def test_a_requested_lot_off_the_broker_grid_is_refused_rather_than_rounded(
        self, env: _Env, lot: float
    ) -> None:
        """The broker fills GRID volumes only, and this projection never rounds.

        The requested lot is inside the version's declared bounds and above the
        symbol minimum, which is exactly the state a previous revision called
        `compatible`: the missing check was the STEP. Rounding the value would
        silently place a different position than the one the design declares, and
        a round up from here lands above the ceiling the version was approved
        under, so the request is refused instead.
        """
        preview = env.service().preview_reuse(
            _request(env, requested_inputs={"FastPeriod": 10, "InpFixedLot": lot})
        )

        criterion = preview.criterion("volume_prerequisites")
        assert criterion.status == "incompatible"
        assert "not on this symbol contract's volume grid" in criterion.reason
        assert "does NOT round" in criterion.reason
        assert preview.executable is False

    def test_a_lot_whose_only_round_up_breaches_the_declared_ceiling_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _build_env(
            tmp_path,
            checks={"compile": "passed"},
            supported_inputs=(
                LibrarySupportedInput(
                    name="InpFixedLot", kind="float", required=False, minimum=0.01, maximum=0.045
                ),
            ),
            version_suffix="-ceiling",
        )

        preview = env.service().preview_reuse(
            _request(env, requested_inputs={"InpFixedLot": 0.044})
        )

        criterion = preview.criterion("volume_prerequisites")
        assert criterion.status == "incompatible"
        assert "volume grid" in criterion.reason
        assert criterion.evidence["declared_lot_inputs"]["InpFixedLot"]["maximum"] == 0.045

    @pytest.mark.parametrize(
        "windows",
        [
            "2020-01-01T00:00:00Z",
            [],
            [("2020-01-01T00:00:00Z",)],
            [("2020-01-01T00:00:00Z", "2020-01-01T00:00:00Z")],
            [("2020-01-01T00:00:00Z", "2019-01-01T00:00:00Z")],
            [(1, 2)],
            [("not-a-timestamp", "2020-01-01T00:00:00Z")],
        ],
    )
    def test_an_off_shape_window_document_is_refused_before_any_lookup(
        self, windows: object
    ) -> None:
        with pytest.raises(StrategyLibraryPreviewContractError):
            StrategyReuseRequest(version_id="v-1", evaluation_windows=windows)  # type: ignore[arg-type]

    def test_a_well_formed_window_document_is_normalised_to_pairs(self) -> None:
        request = StrategyReuseRequest(
            version_id="v-1",
            evaluation_windows=[
                ["2020-01-01T00:00:00Z", "2020-04-29T00:00:00Z"],
                ["2021-01-23T00:00:00Z", "2021-05-31T00:00:00Z"],
            ],
        )

        assert request.evaluation_windows == (
            ("2020-01-01T00:00:00Z", "2020-04-29T00:00:00Z"),
            ("2021-01-23T00:00:00Z", "2021-05-31T00:00:00Z"),
        )
        assert request.to_document()["evaluation_windows"] == [
            {"end_utc": "2020-04-29T00:00:00Z", "start_utc": "2020-01-01T00:00:00Z"},
            {"end_utc": "2021-05-31T00:00:00Z", "start_utc": "2021-01-23T00:00:00Z"},
        ]

    def test_an_omitted_lot_is_checked_at_the_original_designs_pinned_lot(
        self, tmp_path: Path
    ) -> None:
        """T3a: a contract without `InpFixedLot` is checked at the ORIGINAL's pinned lot.

        The version's own immutable design dispatches a fixed lot of 0.10 on every
        run; that is the only lot an inherited (unexposed) input may run at, so the
        broker volume contract is checked against it instead of answering `unknown`.
        """
        env = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            supported_inputs=_FAST_PERIOD_ONLY_CONTRACT,
            version_suffix="-nolots",
        )

        criterion = env.service().preview_reuse(_request(env)).criterion(
            "volume_prerequisites"
        )

        assert criterion.status == "compatible"
        assert criterion.evidence["pinned_lot_inputs"] == {"InpFixedLot": 0.1}
        assert "original immutable design" in criterion.reason

    def test_an_original_pinned_lot_off_the_broker_grid_is_incompatible(
        self, tmp_path: Path
    ) -> None:
        original = _design().model_copy(
            update={"risk": _design().risk.model_copy(update={"fixed_lot": 0.015})})
        env = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            supported_inputs=_FAST_PERIOD_ONLY_CONTRACT,
            version_suffix="-offgrid",
            design=original,
        )

        criterion = env.service().preview_reuse(_request(env)).criterion(
            "volume_prerequisites"
        )

        assert criterion.status == "incompatible"
        assert "volume grid" in criterion.reason
        assert criterion.evidence["pinned_lot_inputs"] == {"InpFixedLot": 0.015}

    def test_a_version_without_an_establishable_original_design_stays_unknown(
        self, tmp_path: Path
    ) -> None:
        env = _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})
        bare_version = _publish_version(
            tmp_path, env.conn, version_suffix="-noprov-nolots", provenance=None,
            supported_inputs=_FAST_PERIOD_ONLY_CONTRACT,
        )
        detail = env.service().get_version(bare_version)

        criterion = env.service().preview_reuse(_request(
            env, version_id=bare_version,
            expected_manifest_sha256=detail.version.manifest_sha256,
        )).criterion("volume_prerequisites")

        assert criterion.status == "unknown"
        assert "no lot bounds" in criterion.reason


_FAST_PERIOD_ONLY_CONTRACT: tuple[LibrarySupportedInput, ...] = (
    LibrarySupportedInput(name="FastPeriod", kind="integer", required=False, minimum=2, maximum=50),
)
"""A partial contract that lists no lot input (the kernel-owned lot is omitted)."""


class TestExecutableCombination:
    def test_a_compatible_contract_is_still_not_executable_while_smoke_is_unobserved(
        self, env: _Env
    ) -> None:
        preview = env.service().preview_reuse(_request(env))

        assert preview.status == "compatible"
        assert preview.qualified is False
        assert preview.executable is False
        blockers = preview.blockers
        assert any(blocker.startswith("technical_qualification") for blocker in blockers)
        assert "smoke=missing" in preview.blocked_reason or "smoke=missing" in "".join(blockers)

    def test_every_other_criterion_agrees_so_the_only_blocker_is_qualification(
        self, env: _Env
    ) -> None:
        preview = env.service().preview_reuse(_request(env))

        assert [criterion.name for criterion in preview.criteria] == list(
            LIBRARY_PREVIEW_CRITERIA
        )
        assert all(
            criterion.status == "compatible"
            for criterion in preview.criteria
            if criterion.name
            not in {"timeframe", "direction"}  # not declared, or declared as a claim
        )

    def test_execution_requires_all_four_native_checks_to_have_passed(
        self, tmp_path: Path
    ) -> None:
        # The fixture writes the complete observed state through the sanctioned
        # append-only evidence repository: the subject of this test is the
        # COMBINATION rule, and no production path may fabricate a smoke PASS
        # (that producer is T3.1, and this test does not stand in for it).
        env = _build_env(
            tmp_path,
            checks={
                "compile": "passed",
                "static": "passed",
                "smoke": "passed",
                "semantic": "passed",
            },
        )

        preview = env.service().preview_reuse(_request(env))

        assert preview.qualified is True
        assert preview.executable is True
        assert preview.blockers == ()
        assert preview.blocked_reason is None

    def test_an_unknown_criterion_is_never_executable_even_when_qualified(
        self, tmp_path: Path
    ) -> None:
        env = _build_env(
            tmp_path,
            checks={
                "compile": "passed",
                "static": "passed",
                "smoke": "passed",
                "semantic": "passed",
            },
        )

        preview = env.service().preview_reuse(
            _request(env, expected_manifest_sha256=None)
        )

        assert preview.qualified is True
        assert preview.status == "unknown"
        assert preview.executable is False
        assert preview.blocked_reason is not None

    def test_a_version_with_no_provenance_digest_is_reported_as_unqualified(
        self, tmp_path: Path
    ) -> None:
        # A version published WITHOUT a provenance digest is legal at the
        # storage layer (migration 086 allows NULL), and nothing may be
        # attributed to it: no evidence row can even name it, so the honest
        # projection is "no qualification at all", never an empty PASS.
        env = _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})
        bare_version = _publish_version(
            tmp_path,
            env.conn,
            version_suffix="-noprov",
            provenance=None,
        )

        detail = env.service().get_version(bare_version)
        preview = env.service().preview_reuse(
            StrategyReuseRequest(
                version_id=bare_version,
                expected_manifest_sha256=detail.version.manifest_sha256,
                requested_inputs={"FastPeriod": 10},
            )
        )

        assert detail.version.provenance_sha256 is None
        assert detail.version.qualification is None
        assert detail.version.qualified is False
        assert detail.evidence == ()
        assert preview.status == "unknown"
        assert preview.executable is False
        assert preview.qualification is None


class TestThePreviewIsReadOnly:
    _TABLES = (
        "strategy_library_strategies",
        "strategy_library_versions",
        "strategy_library_evaluation_links",
        "strategy_library_registration_pending",
        "strategy_library_technical_evidence",
        "strategy_library_native_semantic_attestations",
        "campaigns",
        "candidates",
        "strategy_designs",
        "operator_jobs",
        "research_requests",
        "tester_execution_profiles",
        "execution_profile_fields",
        "campaign_execution_profiles",
    )

    def _snapshot(self, env: _Env) -> tuple[dict[str, int], dict[str, tuple[int, bytes]]]:
        counts = {
            table: env.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in self._TABLES
        }
        files = {
            str(path.relative_to(env.tmp_path)): (
                path.stat().st_size,
                hashlib.sha256(path.read_bytes()).digest(),
            )
            for path in sorted(env.artifact_root.rglob("*"))
            if path.is_file()
        }
        return counts, files

    def test_no_row_and_no_artifact_changes_after_several_previews(self, env: _Env) -> None:
        service = env.service()
        before = self._snapshot(env)

        service.list_library()
        service.get_version(env.version_id)
        service.preview_reuse(_request(env))
        service.preview_reuse(_request(env, expected_manifest_sha256=None))
        service.preview_reuse(_request(env, symbol="AUDCAD", direction="SHORT"))
        service.preview_reuse(StrategyReuseRequest())

        assert self._snapshot(env) == before

    def test_an_unselected_preview_reports_unknown_for_every_criterion(
        self, env: _Env
    ) -> None:
        preview = env.service().preview_reuse(StrategyReuseRequest())

        assert preview.version_id is None
        assert [criterion.name for criterion in preview.criteria] == list(
            LIBRARY_PREVIEW_CRITERIA
        )
        assert {criterion.status for criterion in preview.criteria} == {"unknown"}
        assert preview.status == "unknown"
        assert preview.executable is False
        assert preview.qualified is False


class TestTheDefaultRootsMatchTheCompositionRoots:
    """The API derives both roots itself, so the derivation is pinned here.

    Without these two assertions the API could silently point the integrity and
    dependency criteria at a location no composition root uses. A wrong root can
    only ever fail closed (bytes that do not match are never reported as
    agreement), but it would also make every preview `unknown`, which is a
    defect nobody would see.
    """

    def test_the_library_root_is_the_sibling_the_research_session_defaults_to(
        self, tmp_path: Path
    ) -> None:
        from rtb.mcp.session import DEFAULT_STRATEGY_LIBRARY_ROOT

        generation_root = tmp_path / "var" / "generation"
        assert default_library_artifact_root(generation_root) == (
            generation_root.parent / "strategy-library"
        )
        assert (
            default_library_artifact_root(DEFAULT_WORKSPACE_ROOT)
            == DEFAULT_STRATEGY_LIBRARY_ROOT
        )

    def test_the_kernel_root_is_the_audited_kernel_root(self) -> None:
        assert default_kernel_root() == DEFAULT_KERNEL_ROOT


class TestTheStatusVocabularyIsClosed:
    def test_the_aggregate_is_incompatible_when_anything_is_incompatible(
        self, env: _Env
    ) -> None:
        preview = env.service().preview_reuse(
            _request(env, expected_manifest_sha256="d" * 64, timeframe="M15")
        )

        assert preview.status == "incompatible"
        assert preview.blockers[0].startswith("selection: incompatible")

    def test_the_aggregate_is_unknown_when_nothing_is_incompatible(self, env: _Env) -> None:
        preview = env.service().preview_reuse(_request(env, direction="LONG"))

        assert preview.status == "unknown"
        criterion_blockers = [
            blocker.split(":")[0]
            for blocker in preview.blockers
            if not blocker.startswith("technical_qualification")
        ]
        assert criterion_blockers == ["direction"]
        assert preview.blockers[-1].startswith("technical_qualification")

    def test_the_document_carries_every_criterion_and_the_qualification(
        self, env: _Env
    ) -> None:
        preview = env.service().preview_reuse(_request(env))

        document = preview.to_document()

        assert document["status"] in LIBRARY_PREVIEW_STATUSES
        assert [item["name"] for item in document["criteria"]] == list(
            LIBRARY_PREVIEW_CRITERIA
        )
        assert document["qualified"] is False
        assert document["executable"] is False
        assert document["technical_qualification"] is not None
        assert document["requested"]["version_id"] == env.version_id
        assert {
            item["name"]: item["status"] for item in document["criteria"]
        } == {criterion.name: criterion.status for criterion in preview.criteria}

_ALL_NATIVE_CHECKS_PASSED = {
    "compile": "passed",
    "static": "passed",
    "smoke": "passed",
    "semantic": "passed",
}
_THE_FIXTURE_EXAMPLE = "ex-structured"
"""The one structured example the shared publication fixture declares.

It asserts `expected_long_signal=True`, so it is the example a LONG declaration
has to be verified BY, and an attestation that verifies it is the smallest real
native verdict this feature accepts.
"""


class TestTheDeclaredDirectionAuthority:
    """Feature `reusable-strategy-library`, work unit T4a.

    The direction criterion used to have no authority to consult, so a requested
    direction was always `unknown`. It now consults FOUR stored records: the
    write-once design's own declaration, the declaration the version's published
    evidence context recorded, the persisted native semantic attestation keyed by
    THIS version's provenance, and the design's own acceptance examples (which is
    how an example id is tied to a direction).

    What this class pins, in the order the task states it:

    - a historical version with no declaration stays `unknown`, and a request
      that declares no direction makes no claim at all;
    - a declared direction is compatible ONLY when the same immutable design
      carries an example asserting it whose native semantic verdict is VERIFIED
      on the same example id -- a declaration alone, a REFUTED verdict, an
      unobserved example, and an example id belonging to something else are each
      `unknown`, and `unknown` is never executable;
    - a direction the declaration does NOT cover is `incompatible`, because the
      declaration is the authority on what this version is for;
    - the verification cannot be borrowed: an attestation naming another design,
      or a version whose own evidence rows disagree about the declaration, yields
      no labels at all rather than a verdict from the wrong record;
    - the compatible reason states the market and timeframe the example was
      observed on and says so explicitly, because a fresh market needs its own
      full native verification and this is never a profitability or approval
      claim.

    The version-bound side is proved with FIXTURE evidence rows (the same
    sanctioned append-only writer the rest of this file uses), which is enough
    here because this class pins the VERDICT rules; that the declaration really
    enters the provenance digest, the version identity and the published evidence
    context is proved against the real native publication path in
    `test_strategy_library_publication.py`.
    """

    def _declared_env(self, tmp_path: Path, **overrides: object) -> _Env:
        overrides.setdefault("checks", dict(_ALL_NATIVE_CHECKS_PASSED))
        overrides.setdefault("declared_directions", ("LONG",))
        overrides.setdefault("semantic_verdicts", ((_THE_FIXTURE_EXAMPLE, "VERIFIED"),))
        return _build_env(tmp_path, **overrides)  # type: ignore[arg-type]

    def test_a_verified_example_of_the_declared_direction_is_compatible(
        self, tmp_path: Path
    ) -> None:
        env = self._declared_env(tmp_path)

        preview = env.service().preview_reuse(_request(env, direction="LONG"))

        criterion = preview.criterion("direction")
        assert criterion.status == "compatible"
        assert _THE_FIXTURE_EXAMPLE in criterion.reason
        assert f"{_SYMBOL} {_TIMEFRAME}" in criterion.reason
        assert "full native verification" in criterion.reason
        assert criterion.evidence["authority"]["declared_directions"] == ["LONG"]
        assert criterion.evidence["authority"]["source"] == "declared"
        assert criterion.evidence["authority"]["example_verdicts"] == [
            {"example_id": _THE_FIXTURE_EXAMPLE, "verdict": "VERIFIED"}
        ]
        # Every native check passed and every other criterion agrees, so this
        # direction verdict is the difference between executable and not.
        assert preview.status == "compatible"
        assert preview.qualified is True
        assert preview.executable is True

    def test_no_declaration_stays_unknown_for_a_declared_direction(
        self, undeclared_env: _Env
    ) -> None:
        """The historical fixture: nothing declares a direction, so a request that
        declares one cannot be established -- and `unknown` is not a licence to
        execute."""
        preview = undeclared_env.service().preview_reuse(
            _request(undeclared_env, direction="LONG")
        )

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert "no stored authority" in criterion.reason
        assert criterion.evidence["authority"]["declared_directions"] is None
        assert criterion.evidence["authority"]["source"] == "absent"
        assert preview.executable is False

    def test_a_direction_the_declaration_excludes_is_incompatible(self, tmp_path: Path) -> None:
        env = self._declared_env(tmp_path)

        preview = env.service().preview_reuse(_request(env, direction="SHORT"))

        criterion = preview.criterion("direction")
        assert criterion.status == "incompatible"
        assert "LONG" in criterion.reason and "SHORT" in criterion.reason
        assert preview.status == "incompatible"
        assert preview.executable is False

    def test_a_declared_direction_without_a_native_verdict_stays_unknown(
        self, tmp_path: Path
    ) -> None:
        """A declaration is not evidence. Every native check may be green and the
        direction still cannot be executed on, because nothing verified it."""
        env = self._declared_env(tmp_path, semantic_verdicts=None)

        preview = env.service().preview_reuse(_request(env, direction="LONG"))

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert "not observed" in criterion.reason
        assert criterion.evidence["authority"]["native_verdict_source"] == "absent"
        assert preview.qualified is True
        assert preview.executable is False
        assert preview.blocked_reason is not None
        assert preview.blocked_reason.startswith("direction: unknown")

    def test_a_refuted_example_of_the_declared_direction_stays_unknown(
        self, tmp_path: Path
    ) -> None:
        env = self._declared_env(
            tmp_path, semantic_verdicts=((_THE_FIXTURE_EXAMPLE, "REFUTED"),)
        )

        preview = env.service().preview_reuse(_request(env, direction="LONG"))

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert f"{_THE_FIXTURE_EXAMPLE}=REFUTED" in criterion.reason
        assert preview.executable is False

    def test_a_verified_example_this_design_never_asserted_verifies_nothing(
        self, tmp_path: Path
    ) -> None:
        """THE CROSSED EXAMPLE ID. A VERIFIED verdict exists for this provenance
        chain -- but for an example id this immutable design does not declare, so
        it is evidence for no direction this version asserts."""
        env = self._declared_env(
            tmp_path, semantic_verdicts=(("ex-somewhere-else", "VERIFIED"),)
        )

        preview = env.service().preview_reuse(_request(env, direction="LONG"))

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert f"{_THE_FIXTURE_EXAMPLE}=not observed" in criterion.reason
        assert "ex-somewhere-else" not in criterion.reason
        assert preview.executable is False

    def test_an_attestation_naming_another_design_is_never_borrowed(
        self, tmp_path: Path
    ) -> None:
        """The attestation is keyed by provenance digest AND must name the same
        design. A row that names another design, whatever its verdicts say, is not
        evidence about this version."""
        env = self._declared_env(
            tmp_path,
            attestation_design_id="20260923-other-design-001",
            extra_design_ids=("20260923-other-design-001",),
        )

        preview = env.service().preview_reuse(_request(env, direction="LONG"))

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert criterion.evidence["authority"]["native_verdict_source"] == "foreign"
        assert criterion.evidence["authority"]["example_verdicts"] == []
        assert preview.executable is False

    def test_a_declared_direction_this_design_asserts_nowhere_stays_unknown(
        self, tmp_path: Path
    ) -> None:
        """`SHORT` is declared, and the fixture design has no example asserting it
        -- so no native verdict can ever stand behind it. Declaring a direction
        does not create the example that would verify it."""
        env = self._declared_env(tmp_path, declared_directions=("LONG", "SHORT"))

        preview = env.service().preview_reuse(_request(env, direction="SHORT"))

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert "none of the design's acceptance examples asserts it" in criterion.reason
        assert preview.executable is False

    def test_a_verified_id_the_design_does_not_assert_verifies_nothing_either(
        self, tmp_path: Path
    ) -> None:
        """Verifying LONG says nothing about SHORT: the second direction needs its
        own example and its own native verdict, and a VERIFIED entry under some
        other id is not it."""
        env = self._declared_env(
            tmp_path,
            declared_directions=("LONG", "SHORT"),
            semantic_verdicts=(
                (_THE_FIXTURE_EXAMPLE, "VERIFIED"),
                ("ex-short", "VERIFIED"),
            ),
        )

        preview = env.service().preview_reuse(_request(env, direction="SHORT"))

        assert preview.criterion("direction").status == "unknown"
        assert preview.criterion("direction").evidence["authority"][
            "declared_directions"
        ] == ["LONG", "SHORT"]
        assert preview.executable is False

    def test_a_request_with_no_direction_makes_no_claim_but_discloses_the_declaration(
        self, tmp_path: Path
    ) -> None:
        env = self._declared_env(tmp_path)

        preview = env.service().preview_reuse(_request(env, direction=None))

        criterion = preview.criterion("direction")
        assert criterion.status == "compatible"
        assert "no direction claim is being made" in criterion.reason
        assert criterion.evidence["authority"]["declared_directions"] == ["LONG"]
        assert criterion.evidence["requested_direction"] is None

    def test_evidence_rows_that_disagree_about_the_declaration_establish_nothing(
        self, tmp_path: Path
    ) -> None:
        """A version whose OWN records contradict each other is exactly the state
        in which a borrowed example would look authentic, so no labels are
        concluded at all rather than whichever row was read first."""
        env = self._declared_env(tmp_path)
        assert env.version_id is not None
        _record_checks(
            env.conn,
            env.version_id,
            states={"compile": "passed"},
            declared_directions=("SHORT",),
            evidence_id="ev-tampered",
        )
        env.conn.commit()

        preview = env.service().preview_reuse(_request(env, direction="LONG"))

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert "do not agree" in criterion.reason
        assert preview.executable is False

    def test_a_recorded_declaration_that_cannot_be_read_establishes_nothing(
        self, tmp_path: Path
    ) -> None:
        env = self._declared_env(tmp_path)
        assert env.version_id is not None
        StrategyLibraryPublicationRepository(env.conn).register_technical_evidence(
            evidence_id="ev-malformed-declaration",
            version_id=env.version_id,
            provenance_sha256=_PROVENANCE,
            check_kind="compile",
            state="missing",
            subject_source_sha256=None,
            subject_ex5_sha256=None,
            design_id=_DESIGN_ID,
            campaign_id=_CAMPAIGN_ID,
            candidate_id=_CANDIDATE_ID,
            context={
                "candidate_id": _CANDIDATE_ID,
                "campaign_id": _CAMPAIGN_ID,
                "declared_directions": "LONG",
                "design_id": _DESIGN_ID,
                "symbol": _SYMBOL,
                "timeframe": _TIMEFRAME,
            },
            detail={"reason": "a tampered context: a bare string instead of a list"},
            observed_at_utc=_NOW,
            recorded_at_utc=_NOW,
        )
        env.conn.commit()

        preview = env.service().preview_reuse(_request(env, direction="LONG"))

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert "cannot be read" in criterion.reason
        assert preview.executable is False

    def test_a_version_whose_rows_bind_no_provenance_declares_nothing(
        self, tmp_path: Path
    ) -> None:
        """A version with no provenance digest cannot attribute a design at all,
        so no declaration can be established for it -- and the honest answer is
        `unknown` for a declared direction rather than a lookup failure."""
        env = _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})
        bare_version = _publish_version(
            tmp_path, env.conn, version_suffix="-noprov", provenance=None
        )
        env.conn.commit()

        preview = env.service().preview_reuse(
            StrategyReuseRequest(version_id=bare_version, direction="LONG")
        )

        criterion = preview.criterion("direction")
        assert criterion.status == "unknown"
        assert "no provenance digest" in criterion.reason
        assert preview.executable is False

    def test_the_native_verified_verdict_string_is_the_semantic_evaluators(self) -> None:
        """Drift guard for `NATIVE_VERIFIED_VERDICT`, which is a literal in the
        library layer rather than an import of the semantic evaluator (that import
        would pull the evaluator into a read-only projection's graph). A renamed
        member must fail HERE instead of silently disabling every direction
        verification."""
        from rtb.flow.semantics import ExampleVerdict
        from rtb.strategy_library.models import NATIVE_VERIFIED_VERDICT

        assert ExampleVerdict.VERIFIED.value == NATIVE_VERIFIED_VERDICT

    def test_the_direction_vocabulary_is_the_one_the_request_is_validated_against(
        self,
    ) -> None:
        """One closed vocabulary, derived: the request vocabulary, the labels a
        design declares and the labels persisted into an evidence context are the
        same set, and it comes from `Direction` rather than from three copies.

        The request validator is reachable from outside the module only through
        `StrategyReuseRequest`, so this pins BOTH halves: the closed set is the
        flow enum's member names, and a value outside it is refused.
        """
        from rtb.flow.models import Direction
        from rtb.strategy_library.models import LIBRARY_DIRECTIONS

        assert LIBRARY_DIRECTIONS == tuple(member.name for member in Direction)
        for label in LIBRARY_DIRECTIONS:
            assert StrategyReuseRequest(direction=label).direction == label
        with pytest.raises(StrategyLibraryPreviewContractError):
            StrategyReuseRequest(direction="long")
