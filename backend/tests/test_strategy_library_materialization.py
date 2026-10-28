"""Acceptance coverage for confined library materialization (feature
`reusable-strategy-library`, work unit T4b, part 1).

WHAT THIS FILE PINS, and why each item is worth a test:

- a materialization cannot even be CONSTRUCTED from an incomplete declaration,
  because an omitted field is what a preview reports as `unknown` and nothing
  unknown may be written;
- the compatibility verdict is RE-MEASURED at the moment of use, so a version
  that is `unknown`, `incompatible` or unqualified is refused BEFORE the first
  byte, and a target design that does not describe the evaluation is refused
  too;
- the bytes written are the RETAINED ORIGINAL, exactly, verified against the
  digest the version records and re-verified between the preview and the write:
  a manifest, a source digest or a blob that changes in that window fails closed;
- the destination is DERIVED (`<target design strategy_id>.mq5`) and the write
  goes through the native authoring confinement, so a redirected `Experts/`
  directory refuses instead of writing outside the design;
- NO compiled `.ex5` and NO compile receipt are copied, so the target compiles
  its own binary from these bytes;
- the result carries identifiers, the bare filename, a byte count and digests --
  never the source and never a filesystem location, including in a refusal.

Every fixture is a temporary database, a temporary workspace and a temporary
artifact root. No MT5, no campaign drive, no out-of-sample look and no
production database.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

import rtb.strategy_library.materialization as materialization_module
from rtb.flow.authoring import (
    AuthoringWorkspace,
    read_project_file,
    register_strategy_design,
    write_project_file,
)
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.models import (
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
    TARGET_MAGIC_INPUT_NAME,
    build_authoring_input_map,
)
from rtb.storage.campaigns import CampaignRepository
from rtb.storage.repositories import StrategyRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import (
    LibrarySupportedInput,
    StrategyLibrary,
    StrategyLibraryArtifactStore,
)
from rtb.strategy_library.materialization import (
    DEFAULT_STRATEGY_VERSION,
    SAME_LOGIC_SOURCE_LABEL,
    StrategyLibraryMaterializationRefusedError,
    StrategyLibraryMaterializationService,
    StrategyMagicBindingRefusedError,
    StrategyMaterializationRequest,
    StrategyReuseMagicAuthority,
    _effective_inputs,
    _kernel_input_values,
)
from rtb.strategy_library.preview import (
    StrategyLibraryPreviewContractError,
    StrategyLibraryPreviewNotFoundError,
    StrategyLibraryPreviewService,
    StrategyReuseRequest,
)
from rtb.strategy_library.service import AUTHORING_INPUT_NAMES, _frozen_input_contract
from tests.test_api_campaign_create import _LIMITS
from tests.test_strategy_library_preview import (
    _CAMPAIGN_ID,
    _DEPOSIT,
    _DESIGN_ID,
    _LOT_CONTRACT,
    _PROFILE_WINDOWS,
    _SOURCE,
    _SYMBOL,
    _TIMEFRAME,
    _build_env,
    _Env,
    _request,
)
from tests.test_strategy_library_publication import _admit_or_draft_design, _design

_TARGET_DESIGN_ID = "20260924-eurusd-h1-reuse-target-001"
_TARGET_STRATEGY_ID = "reuse-target-h1"
_OTHER_CAMPAIGN_ID = "20260924-materialize-other-campaign-001"
_OTHER_DESIGN_ID = "20260924-eurusd-h1-other-001"
_NOW = "2026-09-24T00:00:00Z"

_MATERIALIZED_SOURCE = _SOURCE.encode("utf-8")
_MATERIALIZED_SOURCE_SHA256 = hashlib.sha256(_MATERIALIZED_SOURCE).hexdigest()
_MATERIALIZED_RELPATH = f"{_TARGET_STRATEGY_ID}.mq5"
_AUTHORED_SOURCE = (
    "#property strict\n"
    "// Authored by hand for a DIFFERENT strategy, never by this library.\n"
    "void OnTick() { }\n"
)
_NEW_MARKET = "AUDCAD"

_KERNEL_CONTRACT_ENTRIES: tuple[LibrarySupportedInput, ...] = (
    LibrarySupportedInput(
        name="InpMaxPositions", kind="integer", required=False, minimum=1, maximum=1
    ),
    LibrarySupportedInput(name="InpDiagnosticMode", kind="boolean", required=False),
)
"""The kernel-owned inputs EVERY authored design already carries.

`_LOT_CONTRACT` (the preview fixture's own contract) supplies the declared
parameter and the two sizing inputs; these two are the entries a partial
catalog contract typically omits, and the ones the effective-input rule has to
see listed before a version may execute. `InpMaxPositions` is pinned at exactly
the fixture design's own `execution.max_positions` of 1, because the effective
value it contributes IS that field and the contract has to admit it.
"""

_COMPLETE_CONTRACT: tuple[LibrarySupportedInput, ...] = _LOT_CONTRACT + _KERNEL_CONTRACT_ENTRIES
"""The EXECUTABLE contract: every effective input of the default target design.

Complete is the property under test, not a convenience: a materialization
requires the version's published contract to list every input the target would
actually configure, kernel-owned ones included, so every honest case in this
file starts from this tuple and the partial shapes below are derived from it by
REMOVING or NARROWING exactly one thing.
"""

_CONTRACT_OMITTING_FAST_PERIOD: tuple[LibrarySupportedInput, ...] = tuple(
    item for item in _COMPLETE_CONTRACT if item.name != "FastPeriod"
)
"""Complete for the kernel-owned inputs, and missing the declared parameter.

This is the shape a caller-subset check cannot see at all: nobody requests
`FastPeriod`, so nothing the caller supplied is illegal -- and the design's own
DEFAULT still configures it on every run.
"""


def _qualified_env(tmp_path: Path, **overrides: object) -> _Env:
    """The honest EXECUTABLE chain: qualified, LONG declared and VERIFIED.

    `overrides` reach `_build_env`, so a test can take exactly one property away
    (an undeclared direction, an unobserved smoke run, a PARTIAL supported-input
    contract) and assert that the materialization refuses for that reason alone.
    The default contract is the COMPLETE one, because a partial contract is a
    catalog entry and never an executable materialization.
    """
    settings: dict[str, object] = {
        "checks": {
            "compile": "passed",
            "static": "passed",
            "smoke": "passed",
            "semantic": "passed",
        },
        "declared_directions": ("LONG",),
        "semantic_verdicts": (("ex-structured", "VERIFIED"),),
        "supported_inputs": _COMPLETE_CONTRACT,
    }
    settings.update(overrides)
    return _build_env(tmp_path, **settings)  # type: ignore[arg-type]


def _target_design(
    *,
    strategy_id: str = _TARGET_STRATEGY_ID,
    symbol: str = _SYMBOL,
    timeframe: str = _TIMEFRAME,
    declared_directions: object = ("LONG",),
) -> StrategyDesign:
    """The TARGET design: same market and direction the reuse declares.

    Built from the publication fixture's own design and narrowed to this
    evaluation's market, so the frozen parameters, risk mode and acceptance
    example are the ones every other library fixture already uses.
    """
    design = _design(strategy_id=strategy_id, declared_directions=declared_directions)  # type: ignore[arg-type]
    return design.model_copy(
        update={"market": MarketSpec(symbol=symbol, timeframe=timeframe)}
    )


def _workspace_root(env: _Env) -> Path:
    return env.tmp_path / "generation"


def _register_target(
    env: _Env,
    design: StrategyDesign | None = None,
    *,
    design_id: str = _TARGET_DESIGN_ID,
    campaign_row_id: int | None = None,
) -> StrategyDesign:
    """Create the target design row the way its OWN declaration allows.

    A design that DECLARES its directions is created through the real admission
    route, `register_strategy_design()`. A design that declares NOTHING is the
    pre-T4a HISTORICAL shape, and admission now REFUSES exactly that shape -- so
    the tests that need an undeclared target ask for the row through the same
    sanctioned repository draft write a database holding a pre-T4a design
    already contains (`_admit_or_draft_design()`), never through a fallback
    declaration invented here.
    """
    target = _target_design() if design is None else design
    campaign = env.campaign.id if campaign_row_id is None else campaign_row_id
    if target.declared_directions is None:
        _admit_or_draft_design(
            env.conn,
            env.tmp_path,
            design=target,
            design_id=design_id,
            campaign_id=campaign,
        )
    else:
        register_strategy_design(
            AuthoringWorkspace(
                conn=env.conn,
                workspace_root=_workspace_root(env),
                kernel_root=DEFAULT_KERNEL_ROOT,
            ),
            design=target,
            design_id=design_id,
            campaign_id=campaign,
            created_at_utc=_NOW,
        )
    env.conn.commit()
    return target


def _other_campaign_row(env: _Env) -> int:
    """A SECOND campaign in the same database, for cross-campaign refusals."""
    campaign = CampaignRepository(env.conn).create(
        campaign_id=_OTHER_CAMPAIGN_ID,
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
    env.conn.commit()
    return campaign.id


def _service(env: _Env) -> StrategyLibraryMaterializationService:
    return StrategyLibraryMaterializationService(
        env.conn,
        artifact_root=env.artifact_root,
        workspace_root=_workspace_root(env),
        kernel_root=env.kernel_root,
    )


def _request_for(env: _Env, **overrides: object) -> StrategyReuseRequest:
    """A COMPLETE evaluation declaration: market, direction, capital, inputs.

    `_request()` from the preview fixtures already supplies the version, the
    manifest digest, the profile and the whole required window set; the three
    fields this call adds are the ones a PREVIEW may legitimately omit and a
    MATERIALIZATION may not.
    """
    base: dict[str, object] = {
        "direction": "LONG",
        "requested_capital": _DEPOSIT,
    }
    base.update(overrides)
    return _request(env, **base)


def _materialization_request(
    env: _Env,
    *,
    design_id: str = _TARGET_DESIGN_ID,
    campaign_id: str = _CAMPAIGN_ID,
    **overrides: object,
) -> StrategyMaterializationRequest:
    return StrategyMaterializationRequest(
        reuse=_request_for(env, **overrides),
        design_id=design_id,
        campaign_id=campaign_id,
    )


def _write_authored_source(env: _Env, content: str = _AUTHORED_SOURCE) -> None:
    """Put DIFFERENT bytes at the destination through the native writer.

    The realistic source of a conflicting file: the LLM-authored path writes
    the same `Experts/<strategy_id>.mq5` a materialization targets, so the two
    cannot coexist and neither may be silently replaced by the other.
    """
    write_project_file(
        AuthoringWorkspace(
            conn=env.conn,
            workspace_root=_workspace_root(env),
            kernel_root=DEFAULT_KERNEL_ROOT,
        ),
        design_id=_TARGET_DESIGN_ID,
        relpath=_MATERIALIZED_RELPATH,
        content=content,
    )


def _materialize_arguments(
    env: _Env,
    *,
    design_id: str = _TARGET_DESIGN_ID,
    campaign_id: str = _CAMPAIGN_ID,
    **overrides: object,
) -> dict[str, object]:
    """The MCP tool arguments for one complete materialization.

    Derived from the SAME typed declaration `_materialization_request()` wraps,
    so the two surfaces cannot drift: the argument names are the request field
    names, and a field added to one without the other fails here rather than in
    a caller.
    """
    reuse = _request_for(env, **overrides)
    return {
        "version_id": reuse.version_id,
        "expected_manifest_sha256": reuse.expected_manifest_sha256,
        "design_id": design_id,
        "campaign_id": campaign_id,
        "symbol": reuse.symbol,
        "timeframe": reuse.timeframe,
        "direction": reuse.direction,
        "profile_id": reuse.profile_id,
        "requested_capital": reuse.requested_capital,
        "requested_inputs": dict(reuse.requested_inputs or {}),
        "evaluation_windows": [list(window) for window in (reuse.evaluation_windows or ())],
    }


def _source_path(
    env: _Env, *, design_id: str = _TARGET_DESIGN_ID, strategy_id: str = _TARGET_STRATEGY_ID
) -> Path:
    return _workspace_root(env) / design_id / "Experts" / f"{strategy_id}.mq5"


def _workspace_files(root: Path) -> dict[str, str]:
    """Every file under `root` by design-root-relative path, with its digest.

    A WHOLE-TREE snapshot, so "nothing else moved" is asserted without
    enumerating what the test expects to be there: a deleted, added or rewritten
    file all show up as a difference.
    """
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


def _materialize(env: _Env, **overrides: object):
    """Materialize the qualified version into the registered target design."""
    return _service(env).materialize(
        _materialization_request(env, **overrides),
        campaign_row_id=env.campaign.id,
        now_utc=_NOW,
    )


def _prepare(tmp_path: Path, **env_overrides: object) -> _Env:
    """The standard fixture: an executable version AND its DRAFTED target."""
    return _materialization_env(tmp_path, **env_overrides)


def _materialization_env(
    tmp_path: Path,
    *,
    target_directions: object = ("LONG",),
    target_symbol: str = _SYMBOL,
    target_design: StrategyDesign | None = None,
    **env_overrides: object,
) -> _Env:
    """An executable version plus the target design a reuse is written into.

    `target_directions` is a knob on the TARGET design, separate from the
    version's own declaration reached through `env_overrides`, so a test can
    show which of the two authorities refused. `target_symbol` and
    `target_design` are the reuse-side knobs: a DIFFERENT market is a legitimate
    reuse (`symbol`, with a stored profile for that market), while a wholly
    different design is how a target whose logic diverges is exercised.
    """
    env = _qualified_env(tmp_path, **env_overrides)
    _register_target(
        env,
        _target_design(symbol=target_symbol, declared_directions=target_directions)
        if target_design is None
        else target_design,
    )
    return env


def _junction_or_skip(link: Path, target: Path) -> None:
    """A real Windows directory junction, or a skip where unavailable.

    Mirrors the repository's existing helper (`test_strategy_library.py`): it is
    deliberately NOT skipped on Windows, where `mklink /J` needs no elevated
    privilege and where the junction-blindness this guards against exists.
    """
    if os.name != "nt":
        pytest.skip("directory junctions are a Windows-only construct")
    completed = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        pytest.skip(f"junction creation unavailable: {completed.stderr or completed.stdout}")
    assert not os.path.islink(str(link))


# --- the declaration contract --------------------------------------------


class TestAMaterializationCannotBeConstructedIncomplete:
    @pytest.mark.parametrize(
        "omitted",
        [
            "version_id",
            "expected_manifest_sha256",
            "symbol",
            "timeframe",
            "direction",
            "profile_id",
            "requested_capital",
            "requested_inputs",
            "evaluation_windows",
        ],
    )
    def test_an_omitted_field_is_refused_by_name(self, omitted: str) -> None:
        """Every one of the nine is REQUIRED, and the refusal names which.

        A preview answers an incomplete question with `unknown`; a
        materialization cannot write under one, so the shape layer refuses it
        rather than letting the service decide what to do with a gap.
        """
        reuse = StrategyReuseRequest(**{omitted: None})

        with pytest.raises(StrategyLibraryPreviewContractError) as refused:
            StrategyMaterializationRequest(
                reuse=reuse, design_id=_TARGET_DESIGN_ID, campaign_id=_CAMPAIGN_ID
            )

        assert omitted in str(refused.value)

    def test_a_bare_reuse_request_is_not_a_materialization(self) -> None:
        with pytest.raises(StrategyLibraryPreviewContractError) as refused:
            StrategyMaterializationRequest(  # type: ignore[arg-type]
                reuse="v-1", design_id=_TARGET_DESIGN_ID, campaign_id=_CAMPAIGN_ID
            )

        assert "StrategyReuseRequest" in str(refused.value)

    @pytest.mark.parametrize(
        "identifier",
        ["../escape", "with space", "with/slash", "con", "with:colon"],
    )
    def test_an_identifier_that_is_not_a_path_segment_is_refused(
        self, identifier: str
    ) -> None:
        """Identifiers are looked up AND echoed, so a separator never gets in."""
        reuse = StrategyReuseRequest(version_id="v-1")
        with pytest.raises(StrategyLibraryPreviewContractError):
            StrategyMaterializationRequest(
                reuse=reuse, design_id=identifier, campaign_id=_CAMPAIGN_ID
            )
        with pytest.raises(StrategyLibraryPreviewContractError):
            StrategyMaterializationRequest(
                reuse=reuse, design_id=_TARGET_DESIGN_ID, campaign_id=identifier
            )


# --- the bytes that are written ------------------------------------------


class TestTheMaterializedBytesAreTheRetainedOriginal:
    def test_exactly_the_retained_source_lands_in_the_target_workspace(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        result = _materialize(env)

        written = _source_path(env)
        assert written.read_bytes() == _MATERIALIZED_SOURCE
        assert result.source_sha256 == _MATERIALIZED_SOURCE_SHA256
        assert result.relpath == _MATERIALIZED_RELPATH
        assert result.bytes_written == len(_MATERIALIZED_SOURCE)
        assert result.design_id == _TARGET_DESIGN_ID
        assert result.campaign_id == _CAMPAIGN_ID
        assert result.version_id == env.version_id
        assert result.manifest_sha256 != result.source_sha256
        assert result.provenance_sha256 == "b" * 64

    def test_the_native_read_path_sees_the_same_file(self, tmp_path: Path) -> None:
        """The destination is the location the authoring tools read, not a peer.

        This is the whole point of deriving the name from the design's own
        `strategy_id`: `freeze_and_mint`, `compile_project` and `run_smoke`
        resolve `Experts/<strategy_id>.mq5`, so a materialization that landed
        anywhere else would report success and then fail with
        `SourceArtifactMissingError`.
        """
        env = _prepare(tmp_path)

        _materialize(env)

        read_back = read_project_file(
            AuthoringWorkspace(
                conn=env.conn,
                workspace_root=_workspace_root(env),
                kernel_root=DEFAULT_KERNEL_ROOT,
            ),
            design_id=_TARGET_DESIGN_ID,
            relpath=f"Experts/{_TARGET_STRATEGY_ID}.mq5",
        )
        assert read_back["content"] == _SOURCE

    def test_a_second_materialization_of_the_same_version_is_idempotent(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        first = _materialize(env)
        second = _materialize(env)

        assert first.to_document() == second.to_document()
        assert _source_path(env).read_bytes() == _SOURCE.encode("utf-8")

    def test_conflicting_identity_pending_marker_blocks_authoring_and_exact_retry(
        self, tmp_path: Path
    ) -> None:
        from rtb.flow.errors import DesignRegistrationError
        from rtb.orchestrator.errors import IdentityMismatchError

        env = _prepare(tmp_path)
        conflicting_identity = _register_native_identity(
            env,
            strategy_id=_TARGET_STRATEGY_ID,
            magic_number=8675309,
            symbol="AUDCAD",
        )

        with pytest.raises(IdentityMismatchError, match="disagrees.*symbol"):
            _materialize(env)

        source_path = _source_path(env)
        assert source_path.read_bytes() == _MATERIALIZED_SOURCE
        version = _library_repository(env).get_version(env.version_id)
        assert version is not None
        marker = env.conn.execute(
            "SELECT version_id,manifest_sha256,source_sha256 "
            "FROM strategy_library_pending_reuses WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone()
        assert marker == (
            env.version_id,
            version.manifest_sha256,
            version.source_sha256,
        )
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_evaluation_links WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (0,)

        with pytest.raises(
            DesignRegistrationError, match="ordinary source writes are refused"
        ):
            _write_authored_source(env)
        assert source_path.read_bytes() == _MATERIALIZED_SOURCE

        with pytest.raises(IdentityMismatchError, match="disagrees.*symbol"):
            _materialize(env)

        assert source_path.read_bytes() == _MATERIALIZED_SOURCE
        assert env.conn.execute(
            "SELECT version_id,manifest_sha256,source_sha256 "
            "FROM strategy_library_pending_reuses WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == marker
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_evaluation_links WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (0,)
        assert StrategyRepository(env.conn).get(
            _TARGET_STRATEGY_ID, DEFAULT_STRATEGY_VERSION
        ) == conflicting_identity

    def test_pending_marker_is_committed_before_source_write_and_exact_retry_recovers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from rtb.flow.errors import DesignRegistrationError

        env = _prepare(tmp_path)
        writes = 0

        def interrupt_after_marker(service, request, **kwargs):
            nonlocal writes
            writes += 1
            assert env.conn.execute(
                "SELECT version_id,manifest_sha256,source_sha256 "
                "FROM strategy_library_pending_reuses WHERE design_id=?",
                (_TARGET_DESIGN_ID,),
            ).fetchone() == (
                env.version_id,
                _library_repository(env).get_version(env.version_id).manifest_sha256,
                _library_repository(env).get_version(env.version_id).source_sha256,
            )
            assert not _source_path(env).exists()
            with pytest.raises(StrategyMagicBindingRefusedError, match="unresolved"):
                StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                    design_id=_TARGET_DESIGN_ID, campaign_row_id=env.campaign.id
                )
            raise OSError("simulated process interruption before source create")

        with monkeypatch.context() as patch:
            patch.setattr(
                materialization_module.StrategyLibraryMaterializationService,
                "_write",
                interrupt_after_marker,
            )
            with pytest.raises(OSError, match="interruption"):
                _materialize(env)

        # Ordinary authoring cannot convert the interrupted reuse into an
        # unlinked authored design; it leaves both the marker and workspace intact.
        with pytest.raises(DesignRegistrationError, match="ordinary source writes are refused"):
            _write_authored_source(env)
        assert writes == 1
        assert not _source_path(env).exists()
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_evaluation_links WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (0,)

        recovered = _materialize(env)
        assert recovered.version_id == env.version_id
        assert _source_path(env).read_bytes() == _SOURCE.encode("utf-8")
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_evaluation_links WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (1,)
        assert StrategyReuseMagicAuthority(env.conn).dispatch_binding(
            design_id=_TARGET_DESIGN_ID, campaign_row_id=env.campaign.id
        ) is not None

    def test_concurrent_exact_callers_converge_on_one_write_ahead_marker(
        self, tmp_path: Path
    ) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from rtb.storage import db
        from rtb.storage.strategy_library import StrategyLibrary, StrategyLibraryArtifactStore

        env = _prepare(tmp_path)
        version = _library_repository(env).get_version(env.version_id)
        assert version is not None
        barrier = Barrier(2)
        connections = [
            db.connect(tmp_path / "research.db", check_same_thread=False)
            for _ in range(2)
        ]

        def register(conn):
            barrier.wait(timeout=5)
            repository = StrategyLibrary(
                conn, artifacts=StrategyLibraryArtifactStore(env.artifact_root)
            ).repository
            return repository.register_pending_reuse_marker(
                design_id=_TARGET_DESIGN_ID,
                version_id=version.version_id,
                manifest_sha256=version.manifest_sha256,
                source_sha256=version.source_sha256,
                created_at_utc=_NOW,
            )

        try:
            with ThreadPoolExecutor(max_workers=2) as executor:
                markers = list(executor.map(register, connections))
        finally:
            for conn in connections:
                conn.close()

        assert markers[0] == markers[1]
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_pending_reuses WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (1,)
        assert not _source_path(env).exists()

    def test_post_write_provision_failure_stays_blocked_until_verified_retry(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from rtb.flow.errors import DesignRegistrationError

        env = _prepare(tmp_path)
        real_provision = StrategyReuseMagicAuthority.provision

        def fail_provision(*_args, **_kwargs):
            raise StrategyMagicBindingRefusedError("simulated provision interruption")

        with monkeypatch.context() as patch:
            patch.setattr(StrategyReuseMagicAuthority, "provision", fail_provision)
            with pytest.raises(StrategyMagicBindingRefusedError, match="interruption"):
                _materialize(env)

        assert _source_path(env).read_bytes() == _SOURCE.encode("utf-8")
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_pending_reuses WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (1,)
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_evaluation_links WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (0,)
        with pytest.raises(StrategyMagicBindingRefusedError, match="unresolved"):
            StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                design_id=_TARGET_DESIGN_ID, campaign_row_id=env.campaign.id
            )
        with pytest.raises(DesignRegistrationError, match="ordinary source writes are refused"):
            _write_authored_source(env)

        recovered = _materialize(env)
        assert recovered.version_id == env.version_id
        assert _source_path(env).read_bytes() == _SOURCE.encode("utf-8")
        assert StrategyReuseMagicAuthority(env.conn).dispatch_binding(
            design_id=_TARGET_DESIGN_ID, campaign_row_id=env.campaign.id
        ) is not None
        assert real_provision is StrategyReuseMagicAuthority.provision

    def test_no_compiled_artifact_and_no_compile_receipt_are_copied(
        self, tmp_path: Path
    ) -> None:
        """A borrowed `.ex5` or receipt would be evidence of ANOTHER build.

        The target design compiles its own binary from these bytes, so the
        workspace must hold the source and nothing that claims a build.
        """
        env = _prepare(tmp_path)

        _materialize(env)

        design_root = _workspace_root(env) / _TARGET_DESIGN_ID
        assert not list(design_root.rglob("*.ex5"))
        assert not list(design_root.rglob("compile-receipt.json"))
        assert not (design_root / ".rtb-verification").exists()

    def test_legacy_unbounded_manifest_cannot_widen_the_source_design_range(
        self, tmp_path: Path
    ) -> None:
        from rtb.flow.models import ParameterDefinition

        unbounded = (
            LibrarySupportedInput(
                name="FastPeriod", kind="integer", required=True
            ),
            *tuple(item for item in _COMPLETE_CONTRACT if item.name != "FastPeriod"),
        )
        target = _target_design()
        widened_parameter = target.parameters[0].model_copy(
            update={"default": 60, "maximum": 100}
        )
        target = target.model_copy(update={"parameters": (widened_parameter,)})
        assert isinstance(widened_parameter, ParameterDefinition)
        env = _materialization_env(
            tmp_path, target_design=target, supported_inputs=unbounded
        )
        before = _workspace_files(_workspace_root(env))

        with pytest.raises(
            StrategyLibraryMaterializationRefusedError,
            match="above the original source design's upper bound 50",
        ):
            _materialize(env, requested_inputs={"FastPeriod": 60})

        assert _workspace_files(_workspace_root(env)) == before
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_evaluation_links WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (0,)

    def test_the_library_catalog_is_unchanged_by_a_materialization(
        self, tmp_path: Path
    ) -> None:
        """Materialization reads the library and writes the DESIGN's workspace.

        No version is published, no evidence is appended and no blob moves, so
        the operation is repeatable and cannot make a version look better
        qualified by being used.

        THE ONE ROW IT ADDS IS THE REUSE LINK (work unit T4b, part 2), and that
        row belongs to the TARGET rather than to the library catalog: it records
        which version this design was provisioned from and which native strategy
        identity it owns. It is asserted separately and exactly -- one link, for
        this design, naming this version -- so the catalog property above stays
        an assertion about the library rather than a loosened one.
        """
        env = _prepare(tmp_path)
        before = _library_state(env)

        result = _materialize(env)

        assert _library_state(env) == before
        links = StrategyLibrary(
            env.conn, artifacts=StrategyLibraryArtifactStore(env.artifact_root)
        ).repository.list_evaluation_links(env.version_id)
        assert [link.evaluation_link_id for link in links] == [result.evaluation_link_id]
        assert links[0].design_id == _TARGET_DESIGN_ID
        assert links[0].symbol == _SYMBOL
        assert links[0].timeframe == _TIMEFRAME

    def test_the_result_document_never_carries_the_source_or_a_location(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        document = _materialize(env).to_document()
        rendered = json.dumps(document)

        assert set(document) == {
            "bytes_written",
            "campaign_id",
            "design_id",
            "evaluation_link_id",
            "library_strategy_id",
            "manifest_sha256",
            "provenance_sha256",
            "relpath",
            "source_label",
            "source_sha256",
            "target_magic_number",
            "target_strategy_id",
            "target_strategy_version",
            "version_id",
        }
        assert _SOURCE not in rendered
        assert "C:" not in rendered
        assert str(tmp_path) not in rendered
        assert "generation" not in rendered


def _library_state(env: _Env) -> tuple[object, ...]:
    """Everything a use must leave alone: catalog rows and managed blob bytes."""
    counts = tuple(
        env.conn.execute(f"SELECT count(*) FROM {table}").fetchone()
        for table in (
            "strategy_library_strategies",
            "strategy_library_versions",
            "strategy_library_technical_evidence",
        )
    )
    blobs = tuple(
        sorted(
            (path.name, hashlib.sha256(path.read_bytes()).hexdigest())
            for path in env.artifact_root.rglob("*")
            if path.is_file()
        )
    )
    return counts, blobs


# --- refusals, all of them before a byte is written ----------------------


class TestTheWriteHappensOnlyOnAFreshExecutableVerdict:
    def test_an_unqualified_version_never_writes(self, tmp_path: Path) -> None:
        """Retained and compatible is still not EXECUTABLE.

        The observed-but-incomplete chain (compile and static only) is exactly
        what a real mint produces before the smoke receipt exists, and
        materializing it would put a strategy on the pipeline whose own chain
        never observed it running.
        """
        env = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            declared_directions=("LONG",),
            semantic_verdicts=(("ex-structured", "VERIFIED"),),
        )
        _register_target(env)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "technical_qualification" in str(refused.value)
        assert not _source_path(env).exists()

    def test_an_undeclared_version_direction_never_writes(self, tmp_path: Path) -> None:
        """`unknown` is not agreement, and it blocks the write.

        The version's own design declared nothing, so a LONG evaluation is
        unverified for it -- this is T4a's rule reaching the write boundary.
        """
        env = _prepare(tmp_path, declared_directions=None)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "direction" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_selection_that_is_not_the_pinned_manifest_never_writes(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env, expected_manifest_sha256="d" * 64)

        assert "selection" in str(refused.value)
        assert not _source_path(env).exists()

    def test_an_unknown_version_is_refused_rather_than_answered(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        with pytest.raises(StrategyLibraryPreviewNotFoundError):
            _materialize(env, version_id="v-does-not-exist")

        assert not _source_path(env).exists()


class TestTheTargetDesignIsAuthority:
    def test_an_unregistered_target_design_is_refused(self, tmp_path: Path) -> None:
        env = _qualified_env(tmp_path)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "not registered" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_target_design_of_another_campaign_is_refused(self, tmp_path: Path) -> None:
        env = _qualified_env(tmp_path)
        other_row = _other_campaign_row(env)
        _register_target(env, design_id=_OTHER_DESIGN_ID, campaign_row_id=other_row)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env, design_id=_OTHER_DESIGN_ID)

        assert "campaign row" in str(refused.value)
        assert not _source_path(env, design_id=_OTHER_DESIGN_ID).exists()

    def test_a_campaign_this_session_is_not_bound_to_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _qualified_env(tmp_path)
        other_row = _other_campaign_row(env)
        _register_target(env, design_id=_OTHER_DESIGN_ID, campaign_row_id=other_row)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _service(env).materialize(
                _materialization_request(
                    env, design_id=_OTHER_DESIGN_ID, campaign_id=_OTHER_CAMPAIGN_ID
                ),
                campaign_row_id=env.campaign.id,
                now_utc=_NOW,
            )

        assert "not the campaign this session is bound to" in str(refused.value)
        assert not _source_path(env, design_id=_OTHER_DESIGN_ID).exists()

    def test_a_target_design_that_is_no_longer_drafted_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)
        StrategyDesignRepository(env.conn).finalize_failed(
            design_id=_TARGET_DESIGN_ID,
            failure_stage="static",
            finalized_at_utc=_NOW,
        )

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "not DRAFTED" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_target_design_that_declares_another_symbol_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _qualified_env(tmp_path)
        _register_target(env, _target_design(symbol="AUDCAD"))

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "declares symbol 'AUDCAD'" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_target_design_that_declares_another_timeframe_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _qualified_env(tmp_path)
        _register_target(env, _target_design(timeframe="M15"))

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "declares timeframe 'M15'" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_target_design_that_declares_no_direction_is_refused(
        self, tmp_path: Path
    ) -> None:
        """An absent declaration is `unknown` for the TARGET, never agreement."""
        env = _qualified_env(tmp_path)
        _register_target(env, _target_design(declared_directions=None))

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "declares no direction" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_target_design_that_excludes_the_requested_direction_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _qualified_env(tmp_path)
        _register_target(env, _target_design(declared_directions=("SHORT",)))

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "not the requested 'LONG'" in str(refused.value)
        assert not _source_path(env).exists()

    def test_recorded_inputs_equal_the_actual_authoring_adapter_map(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        result = _materialize(env, requested_inputs={"FastPeriod": 10})

        (link,) = _library_repository(env).list_evaluation_links(env.version_id)
        effective = json.loads(link.effective_inputs_json)
        design_record = StrategyDesignRepository(env.conn).get(_TARGET_DESIGN_ID)
        assert design_record is not None
        design = StrategyDesign.model_validate_json(design_record.design_json)
        dispatched = build_authoring_input_map(design, diagnostic=False)
        dispatched[TARGET_MAGIC_INPUT_NAME] = result.target_magic_number
        assert effective == dispatched

    def test_a_requested_override_not_produced_by_the_authoring_adapter_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        with pytest.raises(
            StrategyLibraryMaterializationRefusedError, match="actually dispatches"
        ):
            _materialize(env, requested_inputs={"FastPeriod": 11})

        assert not _source_path(env).exists()
        assert _library_repository(env).list_evaluation_links(env.version_id) == ()

    def test_a_requested_input_the_target_design_does_not_declare_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env, requested_inputs={"FastPeriod": 10, "NotDeclared": 1})

        assert "NotDeclared" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_requested_input_outside_the_target_designs_own_bounds_is_refused(
        self, tmp_path: Path
    ) -> None:
        """The design's own ceiling is the authority, not the version's contract.

        This fixture design is FIXED_LOT with `fixed_lot = 0.10`, so its own
        `InpFixedLot` ceiling is 0.10 -- a requested 0.50 is inside the VERSION's
        published contract and outside the design that would actually run it.
        """
        env = _prepare(tmp_path)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env, requested_inputs={"FastPeriod": 10, "InpFixedLot": 0.5})

        assert "above the declared maximum" in str(refused.value)
        assert not _source_path(env).exists()

    def test_an_off_shape_evaluation_window_set_is_refused(self, tmp_path: Path) -> None:
        env = _prepare(tmp_path)

        with pytest.raises(StrategyLibraryPreviewContractError):
            _materialize(env, evaluation_windows=[["2020-01-01T00:00:00Z"]])

        assert not _source_path(env).exists()


# --- the re-check between the preview and the write ----------------------


class TestTheVersionIsReCheckedBetweenThePreviewAndTheWrite:
    """The verdict and the bytes must belong to the SAME version.

    The version rows themselves are write-once through every sanctioned writer,
    so a superseded row cannot be produced by a real concurrent caller here.
    Each test therefore changes the SECOND read only, at the boundary the guard
    exists to compare: the preview's own answer, or the blob the store holds.
    """

    def test_a_manifest_digest_that_changes_after_the_preview_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _prepare(tmp_path)
        _alter_preview(monkeypatch, manifest_sha256="f" * 64)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "manifest digest changed" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_source_digest_that_changes_after_the_preview_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _prepare(tmp_path)
        _alter_preview(monkeypatch, source_sha256="f" * 64)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "retained source digest changed" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_blob_deleted_after_the_preview_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _prepare(tmp_path)
        _after_preview(monkeypatch, lambda: _blob_path(env).unlink())

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "does not contain that blob" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_blob_replaced_after_the_preview_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The tampered bytes are refused, and the refusal names no location."""
        env = _prepare(tmp_path)
        _after_preview(monkeypatch, lambda: _blob_path(env).write_bytes(b"tampered"))

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        message = str(refused.value)
        assert "managed filesystem refused" in message
        assert str(tmp_path) not in message
        assert "C:" not in message
        assert not _source_path(env).exists()


def _blob_path(env: _Env, source: str = _SOURCE) -> Path:
    store = StrategyLibraryArtifactStore(env.artifact_root)
    return store.source_path(hashlib.sha256(source.encode("utf-8")).hexdigest())


def _alter_preview(monkeypatch: pytest.MonkeyPatch, **changes: object) -> None:
    """Return a preview whose reported digests differ from the stored row."""
    original = StrategyLibraryPreviewService.preview_reuse

    def altered(self: StrategyLibraryPreviewService, request: StrategyReuseRequest):
        return dataclasses.replace(original(self, request), **changes)  # type: ignore[arg-type]

    monkeypatch.setattr(StrategyLibraryPreviewService, "preview_reuse", altered)


def _after_preview(monkeypatch: pytest.MonkeyPatch, action) -> None:
    """Run `action` exactly once, after the preview has answered."""
    original = StrategyLibraryPreviewService.preview_reuse

    def altered(self: StrategyLibraryPreviewService, request: StrategyReuseRequest):
        preview = original(self, request)
        action()
        return preview

    monkeypatch.setattr(StrategyLibraryPreviewService, "preview_reuse", altered)


# --- the write confinement ----------------------------------------------


class TestTheWriteGoesThroughTheNativeConfinement:
    def test_a_redirected_experts_directory_refuses_and_writes_nothing(
        self, tmp_path: Path
    ) -> None:
        """A junction at `Experts/` is refused, and nothing lands outside it.

        The target design's own workspace is the only place this service may
        write; redirecting that directory is exactly the escape the native
        confinement exists to refuse, and the refusal must leave the redirected
        directory untouched.
        """
        env = _prepare(tmp_path)
        experts = _workspace_root(env) / _TARGET_DESIGN_ID / "Experts"
        outside = tmp_path / "outside-experts"
        outside.mkdir(parents=True, exist_ok=True)
        experts.rmdir()
        _junction_or_skip(experts, outside)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "managed filesystem refused" in str(refused.value)
        assert list(outside.iterdir()) == []
        assert not (outside / f"{_TARGET_STRATEGY_ID}.mq5").exists()

    def test_a_missing_design_workspace_refuses(self, tmp_path: Path) -> None:
        """A DRAFTED row whose workspace is gone cannot be written into."""
        env = _prepare(tmp_path)
        design_root = _workspace_root(env) / _TARGET_DESIGN_ID
        design_root.rename(design_root.with_name("moved-aside-workspace"))

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "managed filesystem refused" in str(refused.value)


# --- the destination that already holds something ------------------------


class TestAnExistingSourceIsNeverSilentlyOverwritten:
    def test_a_different_existing_source_is_refused_and_left_untouched(
        self, tmp_path: Path
    ) -> None:
        """The destination holds AUTHORED content, and it survives the refusal.

        `write_project_file` is the same writer the LLM path uses, so this is
        the realistic collision: one path authored `<strategy_id>.mq5` and a
        materialization must not replace it with a different strategy's bytes
        just because the destination filename matched.
        """
        env = _prepare(tmp_path)
        _write_authored_source(env)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        message = str(refused.value)
        assert "never overwrites a different source" in message
        assert _MATERIALIZED_RELPATH in message
        assert _AUTHORED_SOURCE not in message
        assert _source_path(env).read_bytes() == _AUTHORED_SOURCE.encode("utf-8")
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_pending_reuses WHERE design_id=?",
            (_TARGET_DESIGN_ID,),
        ).fetchone() == (0,)

    def test_the_same_version_written_by_another_route_is_a_verified_no_op(
        self, tmp_path: Path
    ) -> None:
        """Byte equality is what decides, not WHICH route wrote the file."""
        env = _prepare(tmp_path)
        _write_authored_source(env, _SOURCE)

        result = _materialize(env)

        assert result.bytes_written == len(_MATERIALIZED_SOURCE)
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE

    def test_an_exact_retry_is_a_verified_no_op(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A retry COMPARES the destination; it never even attempts a create.

        The exclusive writer is replaced with a spy AFTER the first call, so the
        second materialization can only succeed by not reaching it at all. This
        is the fast path; the create itself is what makes the answer safe when
        the destination changes in between, and that is covered below.
        """
        env = _prepare(tmp_path)
        first = _materialize(env)
        calls: list[str] = []

        def _spy(*args: object, **kwargs: object) -> object:
            calls.append(str(kwargs.get("design_id")))
            raise AssertionError("an exact retry must not attempt an exclusive create")

        monkeypatch.setattr(
            "rtb.strategy_library.materialization.write_project_file_exclusive", _spy
        )

        second = _materialize(env)

        assert calls == []
        assert second.to_document() == first.to_document()
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE

    def test_a_retry_against_a_read_only_destination_cannot_be_a_write(
        self, tmp_path: Path
    ) -> None:
        """The retry path is proven to be a READ, not a rewrite of its own bytes.

        The destination is made read-only, so any attempt to open it for writing
        fails at the OS rather than merely being observed not to happen -- and a
        successful retry is therefore evidence about the code instead of about a
        mock.
        """
        env = _prepare(tmp_path)
        first = _materialize(env)
        destination = _source_path(env)
        os.chmod(destination, 0o444)
        try:
            second = _materialize(env)
        finally:
            os.chmod(destination, 0o666)

        assert second.to_document() == first.to_document()
        assert second.bytes_written == len(_MATERIALIZED_SOURCE)
        assert destination.read_bytes() == _MATERIALIZED_SOURCE


class TestTheDestinationIsNeverReplacedAndAlwaysVerified:
    """The overwrite an initial read cannot prevent, closed at the CREATE.

    `_existing_source_bytes()` answers what is at the destination NOW; it cannot
    answer what will be there when the write happens. The unit that makes the
    answer safe is the OS exclusive create inside the confined authoring helper:
    it either creates the file or fails, and a failed create sends this service
    back through the confined reader for a byte comparison. Each test below
    plants a file in exactly the interval between a check this service performed
    and the create -- the interval a plain `write_bytes` would have written
    through.
    """

    def test_different_bytes_planted_before_the_create_are_refused_and_survive(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """THE RACE: the file appears after the read and before the create.

        The wrapper plants a peer writer's bytes and only then performs the
        exclusive create this service actually asked for, so the ordering is
        deterministic rather than timing-dependent. The planted bytes ARE the
        asset: a refusal that still replaced them would leave this assertion red
        while reporting a refusal.
        """
        env = _prepare(tmp_path)
        planted = b"// planted by a concurrent local writer\n"
        real = materialization_module.write_project_file_exclusive

        def plant_then_create(
            workspace: object, *, design_id: str, content: str,
            pending_reuse: tuple[str, str, str] | None = None,
        ):
            _source_path(env).write_bytes(planted)
            return real(
                workspace, design_id=design_id, content=content, pending_reuse=pending_reuse
            )

        monkeypatch.setattr(
            "rtb.strategy_library.materialization.write_project_file_exclusive",
            plant_then_create,
        )

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        message = str(refused.value)
        assert "was NOT overwritten" in message
        assert _MATERIALIZED_RELPATH in message
        assert _TARGET_DESIGN_ID in message
        assert _SOURCE not in message
        assert _source_path(env).read_bytes() == planted

    def test_identical_bytes_planted_before_the_create_are_a_verified_no_op(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The same race with the SAME bytes succeeds WITHOUT rewriting them.

        A concurrent writer landing the very source being materialized is a
        legitimate outcome, and the destination is left exactly as it was found:
        the wrapper makes the planted file read-only, so a helper that tried to
        create or rewrite it would fail at the OS instead of returning.
        """
        env = _prepare(tmp_path)
        real = materialization_module.write_project_file_exclusive

        def plant_then_create(
            workspace: object, *, design_id: str, content: str,
            pending_reuse: tuple[str, str, str] | None = None,
        ):
            destination = _source_path(env)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(_SOURCE.encode("utf-8"))
            os.chmod(destination, 0o444)
            return real(
                workspace, design_id=design_id, content=content, pending_reuse=pending_reuse
            )

        monkeypatch.setattr(
            "rtb.strategy_library.materialization.write_project_file_exclusive",
            plant_then_create,
        )

        try:
            result = _materialize(env)
        finally:
            os.chmod(_source_path(env), 0o666)

        assert result.bytes_written == len(_MATERIALIZED_SOURCE)
        assert result.source_sha256 == _MATERIALIZED_SOURCE_SHA256
        assert result.relpath == _MATERIALIZED_RELPATH
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE

    def test_a_destination_replaced_after_the_create_is_refused_not_reported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """THE OTHER HALF: the post-read is what makes the report verifiable.

        The create proves the destination is a file this service made; it cannot
        prove the bytes are still there when the result document is composed. A
        swap in that window is DETECTED here -- the call refuses instead of
        reporting a materialization that names bytes no longer on disk -- and the
        replacement is left alone, because deleting somebody else's file is not
        this operation's decision to make.
        """
        env = _prepare(tmp_path)
        planted = b"// substituted after the create\n"
        real = materialization_module.write_project_file_exclusive

        def create_then_replace(
            workspace: object, *, design_id: str, content: str,
            pending_reuse: tuple[str, str, str] | None = None,
        ):
            outcome = real(
                workspace, design_id=design_id, content=content, pending_reuse=pending_reuse
            )
            _source_path(env).write_bytes(planted)
            return outcome

        monkeypatch.setattr(
            "rtb.strategy_library.materialization.write_project_file_exclusive",
            create_then_replace,
        )

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "do not hash to version" in str(refused.value)
        assert _source_path(env).read_bytes() == planted

    def test_the_exclusive_create_deletes_or_rewrites_nothing_it_did_not_create(
        self, tmp_path: Path
    ) -> None:
        """A create touches its own file and nothing else in the workspace.

        The peer source, the compiled binary and the scaffolded metadata are all
        files this operation did not create, so it may neither delete nor rewrite
        them. Asserted as a WHOLE-TREE snapshot, because the failure this guards
        against (a cleanup, or a blanket overwrite) would show up as a difference
        anywhere rather than only at the destination.
        """
        env = _prepare(tmp_path)
        design_root = _workspace_root(env) / _TARGET_DESIGN_ID
        experts = design_root / "Experts"
        peer = experts / "peer-strategy.mq5"
        peer.write_bytes(b"// a peer design's authored source\n")
        compiled = experts / f"{_TARGET_STRATEGY_ID}.ex5"
        compiled.write_bytes(b"\x00not-a-real-binary")
        before = _workspace_files(design_root)

        _materialize(env)

        after = _workspace_files(design_root)
        assert peer.read_bytes() == b"// a peer design's authored source\n"
        assert compiled.read_bytes() == b"\x00not-a-real-binary"
        assert all(after[name] == digest for name, digest in before.items())
        assert set(after) - set(before) == {f"Experts/{_MATERIALIZED_RELPATH}"}


# --- the target must implement the version's own immutable intent --------


def _variant(**updates: object) -> StrategyDesign:
    """The target fixture with exactly one intent component changed."""
    return _target_design().model_copy(update=updates)


def _two_parameter_design(
    strategy_id: str, declared_directions: object = ("LONG",)
) -> StrategyDesign:
    """The fixture design with a SECOND declared parameter.

    Builds the state this rule exists for: the version's OWN immutable design
    declares two parameters while its published contract exposes only the first,
    so a reuse would configure an input the contract never described.
    """
    base = _design(strategy_id=strategy_id, declared_directions=declared_directions)  # type: ignore[arg-type]
    return base.model_copy(
        update={
            "parameters": (
                *base.parameters,
                ParameterDefinition(
                    name="SlowPeriod",
                    type=ParameterType.INT,
                    default=20,
                    minimum=2,
                    maximum=200,
                    step=1,
                    optimizable=True,
                ),
            )
        }
    )


_CONTRACT_WITH_AN_UNSUPPLIED_ENTRY = _COMPLETE_CONTRACT + (
    LibrarySupportedInput(
        name="SlowPeriod", kind="integer", required=False, minimum=2, maximum=200
    ),
)
_CONTRACT_WITH_AN_OPTIONAL_FAST_PERIOD = (
    LibrarySupportedInput(
        name="FastPeriod", kind="integer", required=False, minimum=2, maximum=50
    ),
    *_CONTRACT_OMITTING_FAST_PERIOD,
)
_CONTRACT_NARROWING_A_KERNEL_INPUT = tuple(
    LibrarySupportedInput(
        name="InpMaxPositions", kind="integer", required=False, minimum=2, maximum=4
    )
    if item.name == "InpMaxPositions"
    else item
    for item in _COMPLETE_CONTRACT
)
"""Complete, and NARROWED away from the value one kernel input contributes.

Every entry is listed, so the completeness rule passes; the target design's own
`execution.max_positions` of 1 is outside the declared `2..4`, which is what
proves the kernel-owned effective value is VALIDATED rather than merely counted
as present by the completeness comparison.
"""


# --- the declared direction SET must be the source's own, exactly --------


class TestTheTargetMustDeclareExactlyTheSourcesDirections:
    """The requested direction agreeing is NECESSARY and NOT SUFFICIENT.

    The preview verifies the ONE direction this evaluation asks for against the
    version's own records, and the target-authority rule checks that its own
    declaration CONTAINS it. Both pass for a LONG-only source materialized into
    a target that declares LONG *and* SHORT, and that target would reach native
    stages able to open short positions from source no version ever described
    that way. The declared set is part of the version's ORIGINAL immutable
    design, so it is compared against THAT document -- as a SET, because the
    order an author listed two members is not a declaration about anything.
    """

    def test_a_target_that_adds_a_direction_is_refused(self, tmp_path: Path) -> None:
        env = _materialization_env(tmp_path, target_directions=("LONG", "SHORT"))

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "must declare EXACTLY the direction set" in str(refused.value)
        assert "[LONG, SHORT] vs source [LONG]" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_target_that_removes_a_direction_is_refused(self, tmp_path: Path) -> None:
        """A subset is not the source's set either: it describes LESS strategy."""
        env = _materialization_env(
            tmp_path, declared_directions=("LONG", "SHORT"), target_directions=("LONG",)
        )

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "[LONG] vs source [LONG, SHORT]" in str(refused.value)
        assert not _source_path(env).exists()

    @pytest.mark.parametrize(
        ("source_directions", "target_directions"),
        [
            (("LONG",), ("LONG",)),
            (("LONG", "SHORT"), ("SHORT", "LONG")),
        ],
    )
    def test_a_target_declaring_exactly_the_sources_directions_is_materialized(
        self,
        source_directions: tuple[str, ...],
        target_directions: tuple[str, ...],
        tmp_path: Path,
    ) -> None:
        """The honest target still materializes, including same-set/other-order.

        The second pair is the triangulation: the same two members listed in the
        opposite order are the SAME declaration, so refusing it would make the
        rule an accidental tuple comparison. The observation the version records
        still covers LONG, which is the direction this evaluation requests.
        """
        env = _materialization_env(
            tmp_path,
            declared_directions=source_directions,
            target_directions=target_directions,
        )

        result = _materialize(env)

        assert result.design_id == _TARGET_DESIGN_ID
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE


def _wide_fast_period_target() -> StrategyDesign:
    """The target fixture whose `FastPeriod` DEFAULT is outside the contract."""
    return _target_design().model_copy(
        update={
            "parameters": (
                ParameterDefinition(
                    name="FastPeriod",
                    type=ParameterType.INT,
                    default=100,
                    minimum=2,
                    maximum=999,
                    step=1,
                    optimizable=True,
                ),
            )
        }
    )


class TestTheTargetMustReproduceTheVersionsImmutableIntent:
    @pytest.mark.parametrize(
        ("components", "updates"),
        [
            (
                ("behavior",),
                {"behavior": "An unrelated rule this library never published at all."},
            ),
            (
                ("signals",),
                {
                    "signals": SignalSpec(
                        entry_description="A completely different entry rule.",
                        exit_description=(
                            "Kernel-managed; no explicit exit signal in this fixture."
                        ),
                    )
                },
            ),
            (
                ("execution",),
                {
                    "execution": ExecutionSettings(
                        evaluate_on=EvaluationTiming.TICK, max_positions=1
                    )
                },
            ),
            (
                ("risk_mode",),
                {
                    "risk": PositionSizing(
                        mode=PositionSizingMode.FIXED_CASH_RISK,
                        risk_per_trade=50.0,
                        max_lot=1.0,
                    )
                },
            ),
            (
                ("parameter_signature",),
                {
                    "parameters": (
                        ParameterDefinition(
                            name="FastPeriod",
                            type=ParameterType.DOUBLE,
                            default=10,
                            minimum=2,
                            maximum=50,
                            step=1,
                            optimizable=True,
                        ),
                    )
                },
            ),
        ],
    )
    def test_a_target_with_a_different_intent_is_refused(
        self, components: tuple[str, ...], updates: dict[str, object], tmp_path: Path
    ) -> None:
        """Same symbol, same requested inputs, DIFFERENT strategy: refused.

        The comparison is against the version's OWN immutable design, which is
        exactly the check a market-only comparison cannot make -- the symbol and
        every requested input agree, and the two designs are still not the same
        strategy. The expected component set is asserted EXACTLY, so a failure
        that also moved some other component is reported instead of passing.
        """
        env = _qualified_env(tmp_path)
        _register_target(env, _variant(**updates))

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert (
            ", ".join(components) + " differ from the design this version was published from"
            in str(refused.value)
        )
        assert not _source_path(env).exists()

    def test_a_version_whose_own_design_cannot_be_read_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """FAIL CLOSED: no comparable original means no materialization.

        The stored design is write-once and cannot be deleted through any
        sanctioned writer, so the branch is reached by making the lookup answer
        `None` for the ORIGINAL design only -- the target's own lookup must keep
        working, or this would exercise a different refusal. TWO layers refuse
        that state and BOTH are fail-closed: the fresh preview's direction
        authority cannot read a declaration from a design that is gone (that is
        what speaks below, and the assertion pins the message it produces), and
        the materialization's own original-design lookup refuses after it. What
        is asserted here is the observable contract either way -- a refusal that
        names the missing design, and not one byte written.
        """
        env = _prepare(tmp_path)
        original_get = StrategyDesignRepository.get

        def _missing_original(self: StrategyDesignRepository, design_id: str):
            if design_id == _DESIGN_ID:
                return None
            return original_get(self, design_id)

        monkeypatch.setattr(StrategyDesignRepository, "get", _missing_original)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert _DESIGN_ID in str(refused.value)
        assert "is not registered" in str(refused.value)
        assert not _source_path(env).exists()


class TestTheWholeEffectiveInputSetIsCompared:
    def test_an_omitted_kernel_owned_input_is_inherited_at_the_originals_value(
        self, tmp_path: Path
    ) -> None:
        """The inputs NOBODY names are inherited only at the ORIGINAL's pinned value.

        `_LOT_CONTRACT` is the partial shape: it lists the declared parameter and
        the two sizing inputs, and omits the kernel-owned pair. Every run of this
        design configures `InpMaxPositions` and `InpDiagnosticMode` from its own
        fields, and the version's ORIGINAL immutable design pins exactly the same
        values, so the reuse configures nothing the version was not built with.
        """
        env = _materialization_env(tmp_path, supported_inputs=_LOT_CONTRACT)

        _materialize(env)

        inputs = _linked_effective_inputs(env)
        assert inputs["InpMaxPositions"] == 1
        assert inputs["InpDiagnosticMode"] is False
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE

    def test_an_omitted_parameter_is_inherited_only_at_the_originals_default(
        self, tmp_path: Path
    ) -> None:
        """The caller requests NOTHING, and the default still configures an input.

        Every kernel-owned input is listed here; the omitted entry is the design's
        own declared PARAMETER, which no request mentions. Its default (10) is the
        value the version's ORIGINAL design pins, so it is inherited unchanged.
        """
        env = _materialization_env(tmp_path, supported_inputs=_CONTRACT_OMITTING_FAST_PERIOD)

        _materialize(env, requested_inputs={})

        assert _linked_effective_inputs(env)["FastPeriod"] == 10
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE

    def test_a_kernel_owned_effective_value_outside_the_contract_is_refused(
        self, tmp_path: Path
    ) -> None:
        """Listed is not the same as VALID: the kernel value is checked too.

        The contract names every effective input, so completeness passes, and the
        range it declares for `InpMaxPositions` (2..4) excludes the value the
        design's own `execution.max_positions` of 1 contributes. A completeness
        comparison that only counted names would call this executable.
        """
        env = _materialization_env(
            tmp_path, supported_inputs=_CONTRACT_NARROWING_A_KERNEL_INPUT
        )

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "the EFFECTIVE input 'InpMaxPositions'" in str(refused.value)
        assert "below the declared minimum 2" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_contract_entry_the_target_cannot_supply_is_refused(
        self, tmp_path: Path
    ) -> None:
        """The design carries no value for an input the version exposes.

        `SlowPeriod` is OPTIONAL in the contract, so the caller's requested
        subset passes the preview untouched -- and the reuse would still drop an
        input the version declares. That omission is refused, not ignored.
        """
        env = _materialization_env(
            tmp_path, supported_inputs=_CONTRACT_WITH_AN_UNSUPPLIED_ENTRY
        )

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "carries no effective value for it" in str(refused.value)
        assert "SlowPeriod" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_parameter_default_outside_the_versions_contract_is_refused(
        self, tmp_path: Path
    ) -> None:
        """The DEFAULT is what runs when the caller names nothing.

        `FastPeriod` is optional in the contract and the caller requests no
        inputs at all, so a caller-subset check sees nothing to compare -- while
        the design's own default of 100 is configured and lies above the
        contract's declared ceiling of 50.
        """
        env = _qualified_env(
            tmp_path, supported_inputs=_CONTRACT_WITH_AN_OPTIONAL_FAST_PERIOD
        )
        _register_target(env, _wide_fast_period_target())

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env, requested_inputs={})

        assert "the EFFECTIVE input 'FastPeriod'" in str(refused.value)
        assert "above the declared maximum 50" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_design_parameter_the_versions_contract_never_exposed_is_refused(
        self, tmp_path: Path
    ) -> None:
        """An input the contract omits is refused, never silently run.

        Both designs declare `SlowPeriod` -- so the intent and the caller's
        requested subset both agree -- while the published contract exposes only
        `FastPeriod`. The source is fixed, so nothing else can vouch for the
        parameter the contract never described.
        """
        target = _two_parameter_design(_TARGET_STRATEGY_ID)
        target = target.model_copy(update={
            "market": MarketSpec(symbol=_SYMBOL, timeframe=_TIMEFRAME),
            "parameters": (target.parameters[0],
                           target.parameters[1].model_copy(update={"default": 30})),
        })
        env = _materialization_env(
            tmp_path, design=_two_parameter_design("preview-fixture-strategy"),
            target_design=target,
        )
        before = (_library_state(env), _workspace_files(_workspace_root(env)))

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        assert "does not expose" in str(refused.value)
        assert "SlowPeriod" in str(refused.value)
        assert "30" in str(refused.value) and "20" in str(refused.value)
        assert not _source_path(env).exists()
        assert (_library_state(env), _workspace_files(_workspace_root(env))) == before


# --- the one thing a reuse MAY change -----------------------------------


class TestANewMarketReuseTransfersLogicNotAMarketResult:
    def test_a_target_declaring_another_market_is_accepted_and_labelled(
        self, tmp_path: Path
    ) -> None:
        """Same logic, NEW market: accepted, and the label says exactly that.

        The stored profile is captured for the new instrument, because a profile
        is a profile FOR one market; the version's own design and its recorded
        native evidence stay on the market they were observed on. Nothing about
        that observation transfers -- `source_label` states the same LOGIC and
        refuses a cross-market profitability reading.
        """
        env = _materialization_env(
            tmp_path, symbol=_NEW_MARKET, target_symbol=_NEW_MARKET
        )

        result = _materialize(env, symbol=_NEW_MARKET)

        original = StrategyDesignRepository(env.conn).get(_DESIGN_ID)
        target = StrategyDesignRepository(env.conn).get(_TARGET_DESIGN_ID)
        assert StrategyDesign.model_validate_json(original.design_json).market.symbol == _SYMBOL
        assert (
            StrategyDesign.model_validate_json(target.design_json).market.symbol == _NEW_MARKET
        )
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE
        assert result.source_sha256 == _MATERIALIZED_SOURCE_SHA256
        assert result.source_label == SAME_LOGIC_SOURCE_LABEL
        assert "SAME strategy logic" in result.source_label
        assert "not a cross-market profitability" in result.source_label
        # The version's own observed context is untouched by the reuse.
        detail = env.service().get_version(env.version_id)
        assert detail.version.subject_symbol == _SYMBOL
        assert detail.version.source_sha256 == _MATERIALIZED_SOURCE_SHA256


# --- the preview itself stays read-only ----------------------------------


class TestThePreviewRemainsReadOnly:
    def test_a_preview_of_the_same_version_writes_no_source(self, tmp_path: Path) -> None:
        """The writing service is the ONLY writer, and the preview is not it."""
        env = _prepare(tmp_path)
        preview_service = StrategyLibraryPreviewService(
            env.conn, artifact_root=env.artifact_root, kernel_root=env.kernel_root
        )

        preview = preview_service.preview_reuse(_request_for(env))

        assert preview.executable is True
        assert not _source_path(env).exists()

    def test_the_service_reports_the_roots_it_was_built_with(self, tmp_path: Path) -> None:
        env = _prepare(tmp_path)

        service = _service(env)

        assert service.artifact_root == env.artifact_root
        assert service.workspace_root == _workspace_root(env)
        assert service.kernel_root == env.kernel_root


def test_the_declared_target_market_matches_the_reuse_fixture() -> None:
    """The fixture's target design really declares the reused market.

    A guard on the FIXTURE rather than on the code: if the publication fixture's
    design ever moved off EURUSD/H1, the success cases above would exercise the
    cross-market refusal instead of the write, and they would still look green.
    """
    target = _target_design()
    assert target.market.symbol == _SYMBOL
    assert target.market.timeframe == _TIMEFRAME
    assert _TIMEFRAME == "H1"
    assert [member.name for member in target.declared_directions or ()] == ["LONG"]
    assert _DESIGN_ID != _TARGET_DESIGN_ID
    assert len(_PROFILE_WINDOWS) >= 1


# --- the target's own native identity (work unit T4b, part 2) ------------


def _library_repository(env: _Env):
    """The sanctioned repository the reuse links are read back through."""
    return StrategyLibrary(
        env.conn, artifacts=StrategyLibraryArtifactStore(env.artifact_root)
    ).repository


def _record_link(
    env: _Env,
    *,
    design_id: str,
    effective_inputs: dict[str, object],
    symbol: str = _SYMBOL,
    timeframe: str = _TIMEFRAME,
):
    """Record a reuse link DIRECTLY, so a dispatch read can be probed alone."""
    return _library_repository(env).register_evaluation_link(
        evaluation_link_id=f"reuse-{design_id}",
        version_id=env.version_id,
        effective_inputs=effective_inputs,
        created_at_utc=_NOW,
        campaign_id=env.campaign.id,
        design_id=design_id,
        symbol=symbol,
        timeframe=timeframe,
    )


def _register_native_identity(
    env: _Env,
    *,
    strategy_id: str,
    magic_number: int,
    symbol: str = _SYMBOL,
    timeframe: str = _TIMEFRAME,
):
    """A `strategies` row registered directly, bypassing the allocation rule."""
    return StrategyRepository(env.conn).register(
        strategy_id=strategy_id,
        version=DEFAULT_STRATEGY_VERSION,
        magic_number=magic_number,
        symbol=symbol,
        timeframe=timeframe,
        created_at_utc=_NOW,
    )


class TestTheTargetsOwnNativeIdentityIsProvisioned:
    """A reuse obtains the TARGET's identity before any of its dispatches.

    Native strategy identity is otherwise allocated at driver start, and the
    authoring verification stages run EARLIER than any drive -- so a completed
    materialization is where a reuse acquires the `(strategy_id, version)` row
    and the globally unique magic every later dispatch of that candidate must
    run under.
    """

    def test_a_materialization_provisions_the_targets_own_magic(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        result = _materialize(env)

        row = StrategyRepository(env.conn).get(_TARGET_STRATEGY_ID, DEFAULT_STRATEGY_VERSION)
        assert row.magic_number > 0
        assert result.target_magic_number == row.magic_number
        assert result.target_strategy_id == _TARGET_STRATEGY_ID
        assert result.target_strategy_version == DEFAULT_STRATEGY_VERSION
        assert (row.symbol, row.timeframe) == (_SYMBOL, _TIMEFRAME)

    def test_the_magic_is_recorded_in_the_link_and_read_back_for_dispatch(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        result = _materialize(env)

        authority = StrategyReuseMagicAuthority(env.conn)
        binding = authority.dispatch_binding(
            design_id=_TARGET_DESIGN_ID, campaign_row_id=env.campaign.id
        )
        assert binding is not None
        assert binding.magic_number == result.target_magic_number
        assert binding.strategy_id == _TARGET_STRATEGY_ID
        assert authority(_TARGET_DESIGN_ID) == result.target_magic_number

    def test_the_link_records_the_complete_effective_input_set_and_the_magic(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        result = _materialize(env)

        links = _library_repository(env).list_evaluation_links(env.version_id)
        assert [link.evaluation_link_id for link in links] == [result.evaluation_link_id]
        recorded = json.loads(links[0].effective_inputs_json)
        expected = dict(_effective_inputs(_target_design(), {}))
        expected["InpMagicNumber"] = result.target_magic_number
        assert recorded == expected
        assert (links[0].symbol, links[0].timeframe) == (_SYMBOL, _TIMEFRAME)
        assert links[0].design_id == _TARGET_DESIGN_ID
        assert links[0].campaign_id == env.campaign.id
        assert links[0].candidate_id is None
        assert links[0].native_result_reference is None

    def test_the_magic_is_not_part_of_the_versions_supported_input_contract(
        self, tmp_path: Path
    ) -> None:
        """Native identity is NOT a reusable version-support fact.

        The published contract is part of a version's immutable publication, so
        a magic added to the effective-input comparison would retroactively make
        every version published before it non-materializable. This fixture's
        COMPLETE contract carries no magic entry and the reuse still materializes.
        """
        assert "InpMagicNumber" not in AUTHORING_INPUT_NAMES
        assert all(item.name != "InpMagicNumber" for item in _COMPLETE_CONTRACT)
        assert "InpMagicNumber" not in _effective_inputs(_target_design(), {})

        env = _prepare(tmp_path)

        result = _materialize(env)

        assert result.target_magic_number > 0

    def test_a_retry_provisions_the_same_identity_and_one_link(
        self, tmp_path: Path
    ) -> None:
        env = _prepare(tmp_path)

        first = _materialize(env)
        second = _materialize(env)

        assert first.target_magic_number == second.target_magic_number
        assert env.conn.execute("SELECT count(*) FROM strategies").fetchone() == (1,)
        assert len(_library_repository(env).list_evaluation_links(env.version_id)) == 1

    def test_two_targets_never_share_one_magic(self, tmp_path: Path) -> None:
        """Globally unique, per TARGET: one version reused twice is two runs."""
        env = _prepare(tmp_path)
        _register_target(
            env, _target_design(strategy_id="second-target-h1"), design_id=_OTHER_DESIGN_ID
        )

        first = _materialize(env)
        second = _materialize(env, design_id=_OTHER_DESIGN_ID)

        assert first.target_magic_number != second.target_magic_number
        assert env.conn.execute("SELECT count(*) FROM strategies").fetchone() == (2,)

    def test_a_design_with_no_reuse_link_is_not_a_reuse(self, tmp_path: Path) -> None:
        """The authored path answers `None`, so nothing about it changes."""
        env = _qualified_env(tmp_path)
        _register_target(env)

        authority = StrategyReuseMagicAuthority(env.conn)

        assert (
            authority.dispatch_binding(
                design_id=_TARGET_DESIGN_ID, campaign_row_id=env.campaign.id
            )
            is None
        )
        assert authority(_TARGET_DESIGN_ID) is None

    def test_a_refused_materialization_provisions_nothing(self, tmp_path: Path) -> None:
        env = _build_env(
            tmp_path,
            checks={"compile": "passed", "static": "passed"},
            declared_directions=("LONG",),
            semantic_verdicts=(("ex-structured", "VERIFIED"),),
        )
        _register_target(env)

        with pytest.raises(StrategyLibraryMaterializationRefusedError):
            _materialize(env)

        assert env.conn.execute("SELECT count(*) FROM strategies").fetchone() == (0,)
        assert _library_repository(env).list_evaluation_links(env.version_id) == ()


class TestAProvisionedReuseIsRefusedBeforeAnyDispatch:
    """A provisioned reuse whose identity disagrees is refused, never defaulted.

    Each case starts from a REAL native identity and then breaks exactly one
    half of the binding, so the refusal is attributable to that half and to
    nothing else. `None` is never the answer for a LINKED design: a design with
    a reuse link is a reuse, and there is no other magic to fall back on.
    """

    def test_a_link_recording_another_magic_is_refused(self, tmp_path: Path) -> None:
        env = _prepare(tmp_path)
        _materialize(env)
        row = StrategyRepository(env.conn).get(_TARGET_STRATEGY_ID, DEFAULT_STRATEGY_VERSION)
        _register_target(
            env, _target_design(strategy_id="other-target-h1"), design_id=_OTHER_DESIGN_ID
        )
        _register_native_identity(
            env, strategy_id="other-target-h1", magic_number=row.magic_number + 1
        )
        _record_link(
            env, design_id=_OTHER_DESIGN_ID, effective_inputs={"InpMagicNumber": row.magic_number}
        )

        with pytest.raises(StrategyMagicBindingRefusedError) as refused:
            StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                design_id=_OTHER_DESIGN_ID, campaign_row_id=env.campaign.id
            )

        assert "is linked to magic" in str(refused.value)

    def test_a_provisioned_reuse_without_an_identity_row_is_refused(
        self, tmp_path: Path
    ) -> None:
        env = _qualified_env(tmp_path)
        _register_target(env)
        _record_link(
            env, design_id=_TARGET_DESIGN_ID, effective_inputs={"InpMagicNumber": 4242}
        )

        with pytest.raises(StrategyMagicBindingRefusedError) as refused:
            StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                design_id=_TARGET_DESIGN_ID, campaign_row_id=env.campaign.id
            )

        assert "no strategies row exists" in str(refused.value)

    def test_a_link_with_no_recorded_magic_is_refused(self, tmp_path: Path) -> None:
        """The `missing binding` case, with the identity otherwise present."""
        env = _prepare(tmp_path)
        _materialize(env)
        _register_target(
            env, _target_design(strategy_id="other-target-h1"), design_id=_OTHER_DESIGN_ID
        )
        _register_native_identity(env, strategy_id="other-target-h1", magic_number=9_000_001)
        _record_link(env, design_id=_OTHER_DESIGN_ID, effective_inputs={"FastPeriod": 14})

        with pytest.raises(StrategyMagicBindingRefusedError) as refused:
            StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                design_id=_OTHER_DESIGN_ID, campaign_row_id=env.campaign.id
            )

        assert "records no InpMagicNumber" in str(refused.value)

    def test_a_link_recorded_for_another_market_is_refused(self, tmp_path: Path) -> None:
        env = _prepare(tmp_path)
        _materialize(env)
        _register_target(
            env, _target_design(strategy_id="other-target-h1"), design_id=_OTHER_DESIGN_ID
        )
        _register_native_identity(env, strategy_id="other-target-h1", magic_number=9_000_002)
        _record_link(
            env,
            design_id=_OTHER_DESIGN_ID,
            effective_inputs={"InpMagicNumber": 9_000_002},
            symbol="AUDCAD",
        )

        with pytest.raises(StrategyMagicBindingRefusedError) as refused:
            StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                design_id=_OTHER_DESIGN_ID, campaign_row_id=env.campaign.id
            )

        assert "was recorded for" in str(refused.value)

    def test_tampered_candidate_link_refuses_before_tester_dispatch(self, tmp_path: Path) -> None:
        from rtb.campaign.states import CandidateState
        from rtb.storage.campaigns import CandidateRepository
        from rtb.storage.strategy_library import StrategyLibraryPublicationRepository
        from tests.test_orchestrator_driver import _advance_candidate

        env = _prepare(tmp_path)
        _materialize(env)
        declaration = _target_design()
        candidate = CandidateRepository(env.conn).create(
            campaign_id=env.campaign.id,
            candidate_id="20260924-eurusd-h1-linked-input-001",
            params_json=json.dumps(
                {parameter.name: parameter.default for parameter in declaration.parameters},
                sort_keys=True,
                separators=(",", ":"),
            ),
            generation=1,
            parameter_count=len(declaration.parameters),
            complexity_score=1.0,
            created_at_utc=_NOW,
        )
        strategy = StrategyRepository(env.conn).get(
            _TARGET_STRATEGY_ID, DEFAULT_STRATEGY_VERSION
        )
        candidate, _ = _advance_candidate(
            env.conn,
            campaign=env.campaign,
            candidate=candidate,
            strategy=strategy,
            target=CandidateState.GENERATED,
        )
        StrategyDesignRepository(env.conn).finalize_generated(
            design_id=_TARGET_DESIGN_ID,
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc=_NOW,
        )
        links = StrategyLibraryPublicationRepository(env.conn)
        preliminary = links.get_evaluation_link(f"reuse-{_TARGET_DESIGN_ID}")
        assert preliminary is not None
        tampered_inputs = json.loads(preliminary.effective_inputs_json)
        tampered_inputs["InpFixedLot"] = float(tampered_inputs["InpFixedLot"]) + 1.0
        _library_repository(env).register_evaluation_link(
            evaluation_link_id=(
                f"reuse-{_TARGET_DESIGN_ID}-candidate-{candidate.candidate_id}"
            ),
            version_id=preliminary.version_id,
            effective_inputs=tampered_inputs,
            created_at_utc=_NOW,
            campaign_id=preliminary.campaign_id,
            design_id=_TARGET_DESIGN_ID,
            candidate_id=candidate.id,
            symbol=preliminary.symbol,
            timeframe=preliminary.timeframe,
            native_result_reference=preliminary.native_result_reference,
        )
        tester_calls: list[object] = []
        authority = StrategyReuseMagicAuthority(env.conn)

        def dispatch_if_authorized() -> None:
            inputs = authority.dispatch_effective_inputs(
                design_id=_TARGET_DESIGN_ID,
                campaign_row_id=env.campaign.id,
                candidate_id=candidate.candidate_id,
            )
            tester_calls.append(inputs)

        with pytest.raises(StrategyMagicBindingRefusedError):
            dispatch_if_authorized()
        assert tester_calls == []

    def test_a_dispatch_in_another_campaign_is_refused(self, tmp_path: Path) -> None:
        env = _prepare(tmp_path)
        _materialize(env)
        other_row = _other_campaign_row(env)

        with pytest.raises(StrategyMagicBindingRefusedError) as refused:
            StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                design_id=_TARGET_DESIGN_ID, campaign_row_id=other_row
            )

        assert "not to the campaign this dispatch belongs to" in str(refused.value)

    def test_an_unregistered_design_is_refused(self, tmp_path: Path) -> None:
        env = _prepare(tmp_path)

        with pytest.raises(StrategyMagicBindingRefusedError) as refused:
            StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                design_id="20260924-eurusd-h1-absent-001", campaign_row_id=env.campaign.id
            )

        assert "is not registered" in str(refused.value)

    def test_a_zero_magic_in_a_link_is_refused(self, tmp_path: Path) -> None:
        env = _qualified_env(tmp_path)
        _register_target(env)
        _record_link(env, design_id=_TARGET_DESIGN_ID, effective_inputs={"InpMagicNumber": 0})

        with pytest.raises(StrategyMagicBindingRefusedError) as refused:
            StrategyReuseMagicAuthority(env.conn).dispatch_binding(
                design_id=_TARGET_DESIGN_ID, campaign_row_id=env.campaign.id
            )

        assert "positive integer" in str(refused.value)


# --- the frozen lot contract of a non-FIXED_LOT design -------------------


def _cash_risk_design(*, strategy_id: str = _TARGET_STRATEGY_ID) -> StrategyDesign:
    """A c002-shaped immutable fixed_cash_risk design: min_lot 0.01 / max_lot 100."""
    return _target_design(strategy_id=strategy_id).model_copy(
        update={
            "risk": PositionSizing(
                mode=PositionSizingMode.FIXED_CASH_RISK,
                risk_per_trade=50.0,
                min_lot=0.01,
                max_lot=100.0,
            )
        }
    )


def _clamped_fixed_lot_design() -> StrategyDesign:
    """A FIXED_LOT design whose own min_lot/max_lot clamps are declared."""
    return _target_design().model_copy(
        update={
            "risk": PositionSizing(
                mode=PositionSizingMode.FIXED_LOT,
                fixed_lot=0.10,
                min_lot=0.05,
                max_lot=2.0,
            )
        }
    )


_CASH_RISK_CONTRACT: tuple[LibrarySupportedInput, ...] = (
    LibrarySupportedInput(
        name="FastPeriod", kind="integer", required=True, minimum=2, maximum=50
    ),
    LibrarySupportedInput(
        name="InpFixedLot", kind="float", required=False, minimum=0.0, maximum=0.0
    ),
    LibrarySupportedInput(
        name="InpRiskPerTrade", kind="float", required=False, minimum=0.0, maximum=50.0
    ),
    LibrarySupportedInput(
        name="InpMaxPositions", kind="integer", required=False, minimum=1, maximum=1
    ),
    LibrarySupportedInput(name="InpDiagnosticMode", kind="boolean", required=False),
)
"""The COMPLETE contract for the cash-risk design's effective inputs.

A non-FIXED_LOT design dispatches `InpFixedLot` as the 0.0 sentinel on every
run (`_kernel_input_values` and `build_authoring_input_map` agree), so an
honest contract for it is the zero-width range at exactly that sentinel.
"""


def _prepare_cash_risk(tmp_path: Path) -> _Env:
    """A qualified version published FROM a cash-risk design AND a cash-risk target."""
    return _materialization_env(
        tmp_path,
        design=_cash_risk_design(strategy_id="cash-risk-source-h1"),
        supported_inputs=_CASH_RISK_CONTRACT,
        target_design=_cash_risk_design(),
    )


class TestANonFixedLotDesignsFrozenLotContractIsTheSentinel:
    def test_the_frozen_contract_is_exactly_the_sentinel(self) -> None:
        """A cash-risk design's frozen `InpFixedLot` range is [0.0, 0.0].

        The design dispatches the 0.0 sentinel on every run; publishing its
        min_lot/max_lot clamps as the input's own bounds states a range the
        design can never configure and refuses the sentinel itself.
        """
        contract = _frozen_input_contract(_cash_risk_design())

        assert contract["InpFixedLot"].minimum == 0.0
        assert contract["InpFixedLot"].maximum == 0.0

    def test_the_effective_value_is_the_same_sentinel(self) -> None:
        """The frozen contract and the dispatched value are the SAME number."""
        assert _kernel_input_values(_cash_risk_design())["InpFixedLot"] == 0.0

    def test_a_fixed_lot_design_keeps_its_own_bounds(self) -> None:
        """FIXED_LOT bounds are preserved exactly as they were."""
        contract = _frozen_input_contract(_clamped_fixed_lot_design())

        assert contract["InpFixedLot"].minimum == 0.05
        assert contract["InpFixedLot"].maximum == 2.0

    def test_a_fixed_lot_design_without_clamps_keeps_the_fixture_bounds(self) -> None:
        contract = _frozen_input_contract(_target_design())

        assert contract["InpFixedLot"].minimum == 0.0
        assert contract["InpFixedLot"].maximum == 0.10


class TestACashRiskReuseMaterializesOnItsSentinelContract:
    def test_baseline_materialization_succeeds_with_complete_effective_inputs(
        self, tmp_path: Path
    ) -> None:
        """A c002-shaped reuse materializes: the effective sentinel fits."""
        env = _prepare_cash_risk(tmp_path)

        result = _materialize(env, requested_inputs={"FastPeriod": 10})

        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE
        (link,) = _library_repository(env).list_evaluation_links(env.version_id)
        effective = json.loads(link.effective_inputs_json)
        assert effective["InpFixedLot"] == 0.0
        assert result.version_id == env.version_id

    def test_a_nonzero_fixed_lot_override_refuses(self, tmp_path: Path) -> None:
        """A non-FIXED_LOT design cannot configure a lot; the sentinel says so."""
        env = _prepare_cash_risk(tmp_path)

        with pytest.raises(
            StrategyLibraryMaterializationRefusedError, match="above the declared maximum"
        ):
            _materialize(env, requested_inputs={"FastPeriod": 10, "InpFixedLot": 0.5})

        assert not _source_path(env).exists()
        assert _library_repository(env).list_evaluation_links(env.version_id) == ()

# --- T3a: an omitted input is inherited ONLY at the original's pinned value -------


def _linked_effective_inputs(env: _Env) -> dict[str, object]:
    """The effective inputs the preliminary reuse link recorded for the target."""
    row = env.conn.execute(
        "SELECT effective_inputs_json FROM strategy_library_evaluation_links "
        "WHERE design_id = ? AND candidate_id IS NULL",
        (_TARGET_DESIGN_ID,),
    ).fetchone()
    assert row is not None
    return json.loads(row[0])


_CONTRACT_OMITTING_EVERY_KERNEL_INPUT: tuple[LibrarySupportedInput, ...] = tuple(
    item for item in _COMPLETE_CONTRACT if item.name not in AUTHORING_INPUT_NAMES
)
"""The shape of the real legacy version: design inputs listed, all four kernel inputs not."""


class TestAnOmittedInputIsInheritedOnlyAtTheOriginalsPinnedValue:
    def test_all_omitted_kernel_inputs_are_inherited_for_a_new_market(
        self, tmp_path: Path
    ) -> None:
        env = _materialization_env(
            tmp_path, symbol=_NEW_MARKET, target_symbol=_NEW_MARKET,
            supported_inputs=_CONTRACT_OMITTING_EVERY_KERNEL_INPUT,
        )

        _materialize(env, symbol=_NEW_MARKET)

        inputs = _linked_effective_inputs(env)
        assert {name: inputs[name] for name in AUTHORING_INPUT_NAMES} == (
            _kernel_input_values(_design(strategy_id="preview-fixture-strategy")))
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE

    def test_a_changed_omitted_kernel_value_is_refused_by_name_and_writes_nothing(
        self, tmp_path: Path
    ) -> None:
        """The target's own lot is not the original's: no new configurability."""
        contract = tuple(item for item in _COMPLETE_CONTRACT if item.name != "InpFixedLot")
        target = _target_design()
        target = target.model_copy(
            update={"risk": target.risk.model_copy(update={"fixed_lot": 0.05})})
        env = _materialization_env(tmp_path, supported_inputs=contract, target_design=target)
        before = (_library_state(env), _workspace_files(_workspace_root(env)))
        links = env.conn.execute(
            "SELECT count(*) FROM strategy_library_evaluation_links").fetchone()

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env)

        message = str(refused.value)
        assert "InpFixedLot" in message and "0.05" in message and "0.1" in message
        assert not _source_path(env).exists()
        assert (_library_state(env), _workspace_files(_workspace_root(env))) == before
        assert env.conn.execute(
            "SELECT count(*) FROM strategy_library_evaluation_links").fetchone() == links

    def test_a_changed_omitted_default_is_refused_by_name(self, tmp_path: Path) -> None:
        target = _target_design()
        target = target.model_copy(update={
            "parameters": (target.parameters[0].model_copy(update={"default": 12}),)})
        env = _materialization_env(
            tmp_path, supported_inputs=_CONTRACT_OMITTING_FAST_PERIOD, target_design=target)

        with pytest.raises(StrategyLibraryMaterializationRefusedError) as refused:
            _materialize(env, requested_inputs={})

        assert "FastPeriod" in str(refused.value)
        assert "12" in str(refused.value) and "10" in str(refused.value)
        assert not _source_path(env).exists()

    def test_a_requested_override_of_an_omitted_input_stays_refused(
        self, tmp_path: Path
    ) -> None:
        """Naming an unexposed input asks to configure it: never inherited, even if equal."""
        env = _materialization_env(tmp_path, supported_inputs=_CONTRACT_OMITTING_FAST_PERIOD)

        with pytest.raises(StrategyLibraryMaterializationRefusedError):
            _materialize(env, requested_inputs={"FastPeriod": 10})

        assert not _source_path(env).exists()

    @pytest.mark.parametrize(("pinned", "candidate", "same"), [
        (False, False, True), (False, 0, False), (True, 1, False), (1, True, False),
        (1, 1, True), (1, 1.0, False), (0.1, 0.1, True), (float("nan"), float("nan"), False),
        ("x", "x", True), (1, 2, False),
    ])
    def test_a_pinned_value_matches_only_the_same_type_and_value(
        self, pinned: object, candidate: object, same: bool
    ) -> None:
        assert materialization_module._same_pinned_value(pinned, candidate) is same


@pytest.mark.parametrize(("original", "target", "accepted"), [
    (17.0, 17, False), (17, 17.0, False), (17.0, 17.0, True),
])
def test_an_omitted_double_is_inherited_only_at_the_originals_typed_pin(
    tmp_path: Path, original: object, target: object, accepted: bool
) -> None:
    """Independent-verification regression (T3a): `17` is never `17.0` on inheritance."""

    def with_default(design: StrategyDesign, value: object) -> StrategyDesign:
        parameter = design.parameters[0].model_copy(update={
            "type": ParameterType.DOUBLE, "default": value,
        })
        return design.model_copy(update={"parameters": (parameter,)})

    design = with_default(_target_design(), target)
    env = _materialization_env(
        tmp_path, target_design=design,
        design=with_default(_design(strategy_id="original-pinned"), original),
        supported_inputs=_CONTRACT_OMITTING_FAST_PERIOD,
    )
    before = (_library_state(env), _workspace_files(_workspace_root(env)))
    if not accepted:
        with pytest.raises(StrategyLibraryMaterializationRefusedError):
            _materialize(env, requested_inputs={})
        assert (_library_state(env), _workspace_files(_workspace_root(env))) == before
        return
    result = _materialize(env, requested_inputs={})
    link, = _library_repository(env).list_evaluation_links(env.version_id)
    dispatched = build_authoring_input_map(
        design, diagnostic=False, magic_number=result.target_magic_number,
    )
    assert json.loads(link.effective_inputs_json) == dispatched
