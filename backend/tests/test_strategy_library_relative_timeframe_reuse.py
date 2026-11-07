"""U2: source portability is not a target RUN's native qualification.

All profiles, databases, keys and blobs are synthetic. Only native compile,
smoke and diagnostic adapters are fake; publication/admission/authority are real.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json

import pytest

from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.verification import VerificationWorkspace, freeze_and_mint
from rtb.storage import db
from rtb.storage.campaigns import ExecutionProfileRepository
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.storage.strategy_library import StrategyLibraryArtifactStore
from rtb.strategy_library.authority import DurableVersionAuthority
from rtb.strategy_library.models import PublicationResult
from rtb.strategy_library.preview import StrategyLibraryPreviewService, StrategyReuseRequest
from rtb.strategy_library.service import StrategyLibraryPublicationService
from tests import test_relative_dependency_timeframe as relative
from tests import test_strategy_library_preview as pv
from tests import test_strategy_library_publication as pub

_NOW = "2026-10-29T00:00:00Z"
_KEY = b"u2-synthetic-durable-authority-key-001"
_ORIGIN_DESIGN = "relative-origin-design"
_ORIGIN_CANDIDATE = "relative-origin-candidate"


def _profile(conn, monkeypatch, period):
    original = pv._symbol_manifest_for
    with monkeypatch.context() as patch:
        patch.setattr(pv, "_SYMBOL", "")
        patch.setattr(pv, "_symbol_manifest_for", lambda symbol: dataclasses.replace(
            original(symbol), period=period,
        ))
        return pv._store_profile(conn, symbol="EURUSD")


def _source(*, mixed=False, literal=False):
    if mixed:
        return relative._recheck_mixed_source()
    if literal:
        return relative._source("PERIOD_H1", "PERIOD_H1", "PERIOD_H1")
    return relative._source()


def _indicator_free_source():
    text = relative._FIXTURE.read_text(encoding="utf-8")
    text = text.replace("_Symbol, PERIOD_M15, InpMaxPositions", "_Symbol, _Period, InpMaxPositions")
    text = text.replace("int g_ma_handle = INVALID_HANDLE;", "")
    text = text.replace(
        "   g_ma_handle = iMA(_Symbol, PERIOD_M15, FastPeriod, 0, MODE_SMA, PRICE_CLOSE);\n"
        "   if(g_ma_handle == INVALID_HANDLE)\n      return INIT_FAILED;\n", "",
    )
    text = text.replace(
        "   if(g_ma_handle != INVALID_HANDLE)\n      IndicatorRelease(g_ma_handle);", ""
    )
    text = text.replace("double ma_buffer[];", "MqlRates ma_buffer[];")
    text = text.replace("CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer)",
                        "CopyRates(_Symbol, _Period, 0, FastPeriod, ma_buffer)")
    text = text.replace("ma_buffer[0] > ma_buffer[1]", "ma_buffer[0].close > ma_buffer[1].close")
    return text.replace("ma_buffer[0] < ma_buffer[1]", "ma_buffer[0].close < ma_buffer[1].close")


@pytest.mark.parametrize("tick_size_query", [False, True])
def test_indicator_free_qualified_version_previews_and_materializes_m30(
    tmp_path, monkeypatch, fake_mt5, tick_size_query,
):
    from tests import test_mcp_strategy_library as mcp

    authored = _indicator_free_source()
    if tick_size_query:
        authored = authored.replace(
            "   MqlRates ma_buffer[];",
            "   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);\n"
            "   MqlRates ma_buffer[];",
        )
        assert "SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE)" in authored
    result, design, source = _origin(
        tmp_path, monkeypatch, source=authored, period="M15"
    )
    conn, campaign, profile, workspace, design_id, target = _target(
        tmp_path, monkeypatch, "M30", design
    )
    server = _server(conn, tmp_path, workspace, campaign, fake_mt5)
    args = _arguments(_request(result, profile, period="M30"))
    preview = mcp._dispatch(server, args, tool="preview_strategy_reuse")
    assert preview["executable"] is True, preview
    materialized = mcp._dispatch(server, {**args, "design_id": design_id,
                                "campaign_id": campaign.campaign_id},
                                tool="materialize_strategy_version")
    assert materialized["outcome"] == "materialized", materialized
    destination = pub._workspace_root(workspace) / design_id / "Experts" / (
        target.strategy_id + ".mq5"
    )
    assert destination.read_bytes() == source.encode()
    from rtb.flow.errors import FlowError
    with pytest.raises(FlowError):
        freeze_and_mint(
            VerificationWorkspace(conn=conn, workspace_root=pub._workspace_root(workspace),
                                  kernel_root=DEFAULT_KERNEL_ROOT),
            pub._deps(), design_id=design_id, campaign_id=campaign.campaign_id,
            candidate_id="unvalidated-target", generation=1, complexity_score=1.0,
            now_utc=_NOW, usage_fn=pub._usage_fn,
        )
    for tool, field, expected in (
        ("run_static_checks", "passed", True), ("compile_project", "status", "ok"),
        ("run_smoke", "passed", True), ("run_semantic", "outcome", "VERIFIED"),
    ):
        observed = mcp._dispatch(server, {"design_id": design_id}, tool=tool)
        assert observed[field] == expected, observed
    minted = freeze_and_mint(
        VerificationWorkspace(conn=conn, workspace_root=pub._workspace_root(workspace),
                              kernel_root=DEFAULT_KERNEL_ROOT),
        pub._deps(), design_id=design_id, campaign_id=campaign.campaign_id,
        candidate_id="validated-target", generation=1, complexity_score=1.0,
        now_utc=_NOW, usage_fn=pub._usage_fn,
        publication_sink=_publication(conn, tmp_path, workspace).mint_publication_sink(
            metadata=pub._METADATA,
        ),
    )
    assert minted["status"] == "minted", minted
    assert minted["publication"]["status"] == "linked", minted
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    selected = GenerationAttemptRepository(conn).selected("validated-target")
    plan = json.loads(selected.seed.plan_json)
    assert plan["authored_source"] == source
    assert plan["authored_source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
    assert plan["dependencies"] == []
    conn.close()


def _library_root(root):
    return root / "library-artifacts"


def _durable(root):
    return DurableVersionAuthority(_library_root(root), authority=HmacEvidenceAuthority(_KEY))


def _publication(conn, root, workspace):
    return StrategyLibraryPublicationService(
        conn=conn, artifacts=StrategyLibraryArtifactStore(_library_root(root)),
        workspace_root=pub._workspace_root(workspace), kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=_durable(root),
    )


def _origin(root, monkeypatch, *, source=None, period="H1"):
    """Publish a NEW profile-bound H1 version through actual native-authority flow."""
    workspace = root / "origin"
    workspace.mkdir(parents=True)
    conn = db.connect(workspace / "origin.db")
    campaign = pub._campaign(conn, campaign_id="relative-origin-campaign")
    _profile_id, profile = _profile(conn, monkeypatch, period)
    ExecutionProfileRepository(conn).bind_once(
        campaign.id, profile=profile, recorded_at_utc="2020-01-01T00:00:00Z",
    )
    design = pub._design(strategy_id="relative-origin-strategy")
    design = design.model_copy(update={
        "market": design.market.model_copy(update={"timeframe": period}),
    })
    authored = _source() if source is None else source
    pub._register(conn, workspace, design=design, design_id=_ORIGIN_DESIGN,
                  campaign=campaign, source=authored)
    pub._write_receipt(workspace, _ORIGIN_DESIGN, design.strategy_id)
    service = _publication(conn, root, workspace)
    minted = freeze_and_mint(
        VerificationWorkspace(conn=conn, workspace_root=pub._workspace_root(workspace),
                              kernel_root=DEFAULT_KERNEL_ROOT),
        pub._deps(), design_id=_ORIGIN_DESIGN, campaign_id=campaign.campaign_id,
        candidate_id=_ORIGIN_CANDIDATE, generation=1, complexity_score=1.0,
        now_utc="2020-02-02T00:00:00Z", usage_fn=pub._usage_fn,
        publication_sink=service.mint_publication_sink(metadata=pub._METADATA),
    )
    assert minted["status"] == "minted", minted
    result = PublicationResult.from_payload(minted["publication"])
    # The mint's new instrumented subject needs its OWN post-mint smoke receipt.
    smoke = pub._native_smoke_run(
        conn, workspace, service=service, design_id=_ORIGIN_DESIGN,
        now_fn=pub._advancing_clock(start_second=900),
    )
    assert smoke["passed"] is True, smoke
    _durable(root).retain(conn, version_id=result.version_id,
                          workspace_root=pub._workspace_root(workspace),
                          kernel_root=DEFAULT_KERNEL_ROOT)
    view = _durable(root).load(result.version_id)
    assert view.qualification.qualified is True
    assert view.version.source_sha256 == hashlib.sha256(authored.encode()).hexdigest()
    conn.close()
    return result, design, authored


def _target(root, monkeypatch, period, design):
    workspace = root / f"target-{period}"
    workspace.mkdir()
    conn = db.connect(workspace / "target.db")
    campaign = pub._campaign(conn, campaign_id=f"relative-target-{period.lower()}")
    profile_id, profile = _profile(conn, monkeypatch, period)
    ExecutionProfileRepository(conn).bind_once(
        campaign.id, profile=profile, recorded_at_utc="2020-01-01T00:00:00Z",
    )
    target_design = design.model_copy(update={
        "strategy_id": f"relative-target-{period.lower()}",
        "market": design.market.model_copy(update={"timeframe": period}),
    })
    design_id = f"relative-target-design-{period.lower()}"
    register_strategy_design(
        AuthoringWorkspace(conn=conn, workspace_root=pub._workspace_root(workspace),
                           kernel_root=DEFAULT_KERNEL_ROOT),
        design=target_design, design_id=design_id, campaign_id=campaign.id, created_at_utc=_NOW,
    )
    return conn, campaign, profile_id, workspace, design_id, target_design


def _request(result, profile_id, *, period="M15", **overrides):
    return StrategyReuseRequest(**{
        "version_id": result.version_id, "expected_manifest_sha256": result.manifest_sha256,
        "symbol": "EURUSD", "timeframe": period, "direction": "LONG",
        "profile_id": profile_id, "requested_capital": 10_000.0,
        "requested_inputs": {"FastPeriod": 10}, "evaluation_windows": pv._PROFILE_WINDOWS,
        **overrides,
    })


def _preview(conn, root, request):
    return StrategyLibraryPreviewService(
        conn, artifact_root=_library_root(root), kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=_durable(root),
    ).preview_reuse(request)


@pytest.mark.parametrize("mixed", [False, True])
def test_verified_relative_source_admits_a_supported_different_timeframe(
    tmp_path, monkeypatch, mixed,
):
    result, design, authored = _origin(tmp_path, monkeypatch, source=_source(mixed=mixed))
    conn, _campaign, profile_id, _workspace, _design_id, _design = _target(
        tmp_path, monkeypatch, "M15", design,
    )
    preview = _preview(conn, tmp_path, _request(result, profile_id))
    assert preview.qualified is True
    assert preview.criterion("source_integrity").status == "compatible"
    assert preview.criterion("timeframe").status == "compatible"
    assert "portability" in preview.criterion("timeframe").reason
    assert "target" in preview.criterion("timeframe").reason
    assert preview.executable is True, preview.blockers
    assert preview.source_sha256 == hashlib.sha256(authored.encode()).hexdigest()
    conn.close()


@pytest.mark.parametrize("period", [None, "H1", "M15", "M2"])
def test_literal_timeframe_verdict_is_unchanged(tmp_path, monkeypatch, period):
    result, design, _source_text = _origin(tmp_path, monkeypatch, source=_source(literal=True))
    conn, _campaign, profile_id, *_ = _target(tmp_path, monkeypatch, "M15", design)
    preview = _preview(conn, tmp_path, _request(result, profile_id, period=period))
    assert preview.criterion("timeframe").status == (
        "compatible" if period in (None, "H1") else "unknown"
    )
    conn.close()


def _arguments(request):
    return {
        "version_id": request.version_id,
        "expected_manifest_sha256": request.expected_manifest_sha256,
        "symbol": request.symbol, "timeframe": request.timeframe, "direction": request.direction,
        "profile_id": request.profile_id, "requested_capital": request.requested_capital,
        "requested_inputs": dict(request.requested_inputs or {}),
        "evaluation_windows": [list(window) for window in request.evaluation_windows or ()],
    }


def _server(conn, root, workspace, campaign, fake_mt5):
    from rtb.mcp.campaign_binding import BoundCampaign
    from rtb.mcp.server import RtbMcpServer
    from rtb.mcp.strategy_library import StrategyLibraryContext
    from tests import test_mcp_strategy_library as mcp

    bound = BoundCampaign(row_id=campaign.id, public_id=campaign.campaign_id)
    return RtbMcpServer(
        mcp._terminal_config(mcp.Mode.RESEARCH, "research_relative_reuse_01"),
        mcp._connected(fake_mt5),
        authoring_context=dataclasses.replace(
            mcp._authoring_context(conn, workspace), campaign=bound,
        ),
        verification_context=dataclasses.replace(
            mcp._verification_context(conn, workspace, deps=pub._deps()), campaign=bound,
        ),
        strategy_library_context=StrategyLibraryContext(
            conn=conn, service=_publication(conn, root, workspace),
            now_fn=lambda: _NOW, campaign=bound,
        ),
    )


def _snapshot(conn, root):
    # SELECT all tables first so the physical SHM read marks are stable before hashing.
    tables = tuple(row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ))
    rows = {table: tuple(conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid'))
            for table in tables}
    files = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(root.rglob("*")) if p.is_file()}
    return rows, files


@pytest.mark.parametrize("mixed", [False, True])
def test_one_h1_version_validates_and_links_both_target_run_timeframes(
    tmp_path, monkeypatch, fake_mt5, mixed,
):
    from rtb.flow.errors import FlowError
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    from rtb.storage.strategy_library import StrategyLibraryRepository
    from rtb.strategy_library.models import ProvenanceMismatchError, ProvenanceUnavailableError
    from rtb.strategy_library.service import verify_reuse_dispatch_provenance
    from rtb.tester.attestation import parse_mql_dependency_plan
    from tests import test_mcp_strategy_library as mcp

    result, design, authored = _origin(tmp_path, monkeypatch, source=_source(mixed=mixed))
    original = _durable(tmp_path).load(result.version_id)
    original_blob = _library_root(tmp_path) / "sources" / original.version.source_sha256
    original_bytes = original_blob.read_bytes()
    source_digest = hashlib.sha256(original_bytes).hexdigest()
    retained_before = {p.relative_to(_library_root(tmp_path)).as_posix(): p.read_bytes()
                       for p in _library_root(tmp_path).rglob("*") if p.is_file()}
    proof_digests = []
    for period in ("H1", "M15"):
        conn, campaign, profile_id, workspace, design_id, target_design = _target(
            tmp_path, monkeypatch, period, design,
        )
        server = _server(conn, tmp_path, workspace, campaign, fake_mt5)
        request = _request(result, profile_id, period=period)
        arguments = _arguments(request)
        preview = mcp._dispatch(server, arguments, tool="preview_strategy_reuse")
        assert preview["executable"] is True, preview
        materialized = mcp._dispatch(
            server, {**arguments, "design_id": design_id, "campaign_id": campaign.campaign_id},
            tool="materialize_strategy_version",
        )
        assert materialized["outcome"] == "materialized", materialized
        destination = pub._workspace_root(workspace) / design_id / "Experts" / (
            target_design.strategy_id + ".mq5"
        )
        assert destination.read_bytes() == original_bytes
        candidate_id = f"relative-target-candidate-{period.lower()}"
        before = _snapshot(conn, tmp_path)
        with pytest.raises((KeyError, ProvenanceMismatchError, ProvenanceUnavailableError)):
            verify_reuse_dispatch_provenance(
                conn, workspace_root=pub._workspace_root(workspace),
                design_id=design_id, candidate_id=candidate_id,
            )
        assert _snapshot(conn, tmp_path) == before
        # A materialized blob is not compilation or target validation evidence.
        with pytest.raises(FlowError):
            freeze_and_mint(
                VerificationWorkspace(conn=conn, workspace_root=pub._workspace_root(workspace),
                                      kernel_root=DEFAULT_KERNEL_ROOT),
                pub._deps(), design_id=design_id, campaign_id=campaign.campaign_id,
                candidate_id=candidate_id, generation=1, complexity_score=1.0,
                now_utc=_NOW, usage_fn=pub._usage_fn,
            )
        assert _snapshot(conn, tmp_path) == before
        for tool, field, expected in (
            ("run_static_checks", "passed", True), ("compile_project", "status", "ok"),
            ("run_smoke", "passed", True), ("run_semantic", "outcome", "VERIFIED"),
        ):
            observed = mcp._dispatch(server, {"design_id": design_id}, tool=tool)
            assert observed[field] == expected, observed
        minted = freeze_and_mint(
            VerificationWorkspace(conn=conn, workspace_root=pub._workspace_root(workspace),
                                  kernel_root=DEFAULT_KERNEL_ROOT),
            pub._deps(), design_id=design_id, campaign_id=campaign.campaign_id,
            candidate_id=candidate_id, generation=1, complexity_score=1.0,
            now_utc=_NOW, usage_fn=pub._usage_fn,
            publication_sink=_publication(conn, tmp_path, workspace).mint_publication_sink(
                metadata=pub._METADATA,
            ),
        )
        assert minted["status"] == "minted", minted
        assert minted["publication"]["status"] == "linked", minted
        link_id = f"reuse-{design_id}-candidate-{candidate_id}"
        repository = StrategyLibraryRepository(
            conn, artifacts=StrategyLibraryArtifactStore(_library_root(tmp_path)),
        )
        link = repository.get_evaluation_link(link_id)
        assert link.version_id == result.version_id
        assert repository.get_version(link.version_id).source_sha256 == source_digest
        selected = GenerationAttemptRepository(conn).selected(candidate_id)
        plan = json.loads(selected.seed.plan_json)
        assert plan["authored_source"] == authored
        assert plan["authored_source_sha256"] == source_digest
        expected_manifest = (
            [["EMA", period, 20], ["RSI", "H4", 14]] if mixed else [["iMA", period, 20]]
        )
        assert plan["dependencies"] == expected_manifest
        assert [list(entry) for entry in parse_mql_dependency_plan(
            destination.read_text(encoding="utf-8"), run_timeframe=period,
        )[1]] == expected_manifest
        proof_digests.append(selected.seed.source_sha256)
        verify_reuse_dispatch_provenance(
            conn, workspace_root=pub._workspace_root(workspace),
            design_id=design_id, candidate_id=candidate_id,
        )
        # A foreign candidate cannot borrow this target's own native proof.
        before = _snapshot(conn, tmp_path)
        with pytest.raises((KeyError, ProvenanceMismatchError, ProvenanceUnavailableError)):
            verify_reuse_dispatch_provenance(
                conn, workspace_root=pub._workspace_root(workspace),
                design_id=design_id, candidate_id="foreign-relative-candidate",
            )
        assert _snapshot(conn, tmp_path) == before
        conn.close()
    assert proof_digests[0] != proof_digests[1]
    assert original_blob.read_bytes() == original_bytes
    retained_after = {p.relative_to(_library_root(tmp_path)).as_posix(): p.read_bytes()
                      for p in _library_root(tmp_path).rglob("*") if p.is_file()}
    assert all(retained_after[name] == content for name, content in retained_before.items())
    # Existing native mint publication registers each target as a catalogue origin;
    # it does not publish another EA/version or replace any origin proof bytes.
    additions = set(retained_after) - set(retained_before)
    assert len(additions) == 2
    assert all(name.startswith("origins/") for name in additions)


@pytest.mark.parametrize("fault", ["pending", "altered_blob", "failed_native_smoke"])
def test_relative_portability_never_overrides_source_trust_or_qualification(
    tmp_path, monkeypatch, fault,
):
    from rtb.flow.deps import SmokeReport
    from rtb.strategy_library.authority import RequiredOriginRow
    from rtb.strategy_library.preview import StrategyLibraryPreviewRefusedError

    result, design, _authored = _origin(tmp_path, monkeypatch)
    conn, _campaign, profile_id, *_ = _target(tmp_path, monkeypatch, "M15", design)
    if fault == "pending":
        _durable(tmp_path).begin_intent(
            version_id=result.version_id, intent_key="pending-u2-native-smoke",
            purpose="native_smoke_claim",
            required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "pending-u2"}),),
        )
    elif fault == "altered_blob":
        view = _durable(tmp_path).load(result.version_id)
        (_library_root(tmp_path) / "sources" / view.version.source_sha256).write_bytes(
            b"// unrelated substituted bytes\n"
        )
    else:
        origin = db.connect(tmp_path / "origin" / "origin.db")
        pub._native_smoke_run(
            origin, tmp_path / "origin",
            service=_publication(origin, tmp_path, tmp_path / "origin"),
            design_id=_ORIGIN_DESIGN, smoke_fn=lambda *_: SmokeReport(passed=False, trades=0),
            now_fn=pub._advancing_clock(start_second=1800),
        )
        origin.close()
    before = _snapshot(conn, tmp_path)
    if fault == "failed_native_smoke":
        preview = _preview(conn, tmp_path, _request(result, profile_id))
        assert preview.qualified is False
        assert preview.executable is False
        assert preview.criterion("timeframe").status == "unknown"
    else:
        with pytest.raises(StrategyLibraryPreviewRefusedError):
            _preview(conn, tmp_path, _request(result, profile_id))
    assert _snapshot(conn, tmp_path) == before
    conn.close()


@pytest.mark.parametrize("period", [None, "H1", "M2", "W1"])
def test_relative_same_missing_and_unsupported_timeframes_do_not_gain_new_claims(
    tmp_path, monkeypatch, period,
):
    result, design, _authored = _origin(tmp_path, monkeypatch)
    conn, _campaign, profile_id, *_ = _target(tmp_path, monkeypatch, "M15", design)
    before = _snapshot(conn, tmp_path)
    criterion = _preview(
        conn, tmp_path, _request(result, profile_id, period=period),
    ).criterion("timeframe")
    assert criterion.status == ("compatible" if period in (None, "H1") else "unknown")
    assert dict(criterion.evidence) == {"recorded_timeframe": "H1", "requested_timeframe": period}
    assert _snapshot(conn, tmp_path) == before
    conn.close()


@pytest.mark.parametrize("fault", ["missing_root", "wrong_manifest"])
def test_unavailable_source_or_wrong_manifest_cannot_authorize_materialization(
    tmp_path, monkeypatch, fault,
):
    from rtb.strategy_library.materialization import (
        StrategyLibraryMaterializationService,
        StrategyMaterializationRequest,
    )
    from rtb.strategy_library.preview import StrategyLibraryPreviewError

    result, design, _authored = _origin(tmp_path, monkeypatch)
    conn, campaign, profile_id, workspace, design_id, _design = _target(
        tmp_path, monkeypatch, "M15", design,
    )
    request = _request(result, profile_id, **(
        {"expected_manifest_sha256": "0" * 64} if fault == "wrong_manifest" else {}
    ))
    root = _library_root(tmp_path) if fault == "wrong_manifest" else tmp_path / "not-configured"
    preview = StrategyLibraryPreviewService(
        conn, artifact_root=root, kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=_durable(tmp_path),
    ).preview_reuse(request)
    assert preview.executable is False
    if fault == "missing_root":
        assert preview.criterion("timeframe").status == "unknown"
    else:
        assert preview.criterion("selection").status == "incompatible"
    service = StrategyLibraryMaterializationService(
        conn, artifact_root=root, workspace_root=pub._workspace_root(workspace),
        kernel_root=DEFAULT_KERNEL_ROOT, durable_authority=_durable(tmp_path),
    )
    before = _snapshot(conn, tmp_path)
    with pytest.raises(StrategyLibraryPreviewError):
        service.materialize(
            StrategyMaterializationRequest(reuse=request, design_id=design_id,
                                           campaign_id=campaign.campaign_id),
            campaign_row_id=campaign.id, now_utc=_NOW,
        )
    assert _snapshot(conn, tmp_path) == before
    conn.close()


def test_a_token_substring_is_not_a_portable_source_contract(tmp_path, monkeypatch):
    authored = _source(literal=True) + "\n// PERIOD_CURRENT is not declared here.\n"
    result, design, _authored = _origin(tmp_path, monkeypatch, source=authored)
    conn, _campaign, profile_id, *_ = _target(tmp_path, monkeypatch, "M15", design)
    preview = _preview(conn, tmp_path, _request(result, profile_id))
    assert preview.qualified is True
    assert preview.criterion("timeframe").status == "unknown"
    assert preview.executable is False
    conn.close()


def test_u2_public_period_and_other_guard_boundaries(tmp_path, monkeypatch, fake_mt5):
    from rtb.causal_manifest import CAUSAL_TIMEFRAME_SECONDS
    from tests import test_mcp_strategy_library as mcp
    from tests import test_strategy_library_relative_timeframe_reuse as u2
    result, design, _ = u2._origin(tmp_path, monkeypatch)
    for period in CAUSAL_TIMEFRAME_SECONDS:
        conn, campaign, profile, workspace, *_ = u2._target(tmp_path, monkeypatch, period, design)
        server = u2._server(conn, tmp_path, workspace, campaign, fake_mt5)
        before = u2._snapshot(conn, tmp_path)
        args = u2._arguments(u2._request(result, profile, period=period))
        preview = mcp._dispatch(server, args, tool="preview_strategy_reuse")
        assert preview["executable"] is True, preview
        assert u2._snapshot(conn, tmp_path) == before
        if period == "M15":
            for override, criterion in (
                ({"requested_capital": 0}, "capital"),
                ({"requested_inputs": {"FastPeriod": True}}, "supported_inputs"),
                ({"requested_inputs": {"unknown": 1}}, "supported_inputs"),
                ({"direction": "SHORT"}, "direction"),
                ({"profile_id": 99999}, "profile"),
                ({"expected_manifest_sha256": "0" * 64}, "selection"),
                ({"evaluation_windows": None}, "profile"),
            ):
                value = mcp._dispatch(server, {**args, **override}, tool="preview_strategy_reuse")
                assert value["executable"] is False, value
                criterion_value = next(c for c in value["criteria"] if c["name"] == criterion)
                assert criterion_value["status"] != "compatible"
                assert u2._snapshot(conn, tmp_path) == before
            for unsupported in ("M2", "W1", "MN1", "PERIOD_CURRENT", "_Period", "m15", " M15"):
                value = mcp._dispatch(
                    server, {**args, "timeframe": unsupported}, tool="preview_strategy_reuse")
                assert value["executable"] is False, value
                criterion_value = next(c for c in value["criteria"] if c["name"] == "timeframe")
                assert criterion_value["status"] == "unknown"
                assert u2._snapshot(conn, tmp_path) == before
            for key in (
                "source_portability", "source_sha256", "qualified", "artifact_root", "source",
            ):
                value = mcp._dispatch(server, {**args, key: True}, tool="preview_strategy_reuse")
                assert value["error"] == "UnexpectedArgumentError", value
                expected = (f"unexpected argument {key!r}: this tool accepts "
                            + "library/version identifiers, an expected manifest digest, "
                            + "and the proposed "
                            + "evaluation's symbol, timeframe, direction, profile, "
                            + "capital, inputs and window set"
                            + " -- never a filesystem path, source text or source bytes")
                assert value["message"] == expected
                assert u2._snapshot(conn, tmp_path) == before
        conn.close()


def test_u2_materialization_rechecks_an_earlier_portable_preview(tmp_path, monkeypatch, fake_mt5):
    from rtb.strategy_library.authority import RequiredOriginRow
    from tests import test_mcp_strategy_library as mcp
    from tests import test_strategy_library_relative_timeframe_reuse as u2
    result, design, _ = u2._origin(tmp_path, monkeypatch)
    conn, campaign, profile, workspace, design_id, _ = u2._target(
        tmp_path, monkeypatch, "M15", design)
    server = u2._server(conn, tmp_path, workspace, campaign, fake_mt5)
    args = u2._arguments(u2._request(result, profile))
    assert mcp._dispatch(server, args, tool="preview_strategy_reuse")["executable"] is True
    u2._durable(tmp_path).begin_intent(
        version_id=result.version_id, intent_key="independent-pending",
        purpose="native_smoke_claim",
        required=(RequiredOriginRow(
            "native_smoke_receipts", {"run_identity": "independent-pending"}),),
    )
    before = u2._snapshot(conn, tmp_path)
    value = mcp._dispatch(
        server, {**args, "design_id": design_id, "campaign_id": campaign.campaign_id},
                          tool="materialize_strategy_version")
    assert value["ok"] is False and value["error"] == "StrategyLibraryPreviewRefusedError", value
    assert u2._snapshot(conn, tmp_path) == before
    conn.close()


def test_u2_failed_smoke_cannot_reuse_an_earlier_preview(tmp_path, monkeypatch, fake_mt5):
    from rtb.flow.deps import SmokeReport
    from rtb.storage import db
    from tests import test_mcp_strategy_library as mcp
    from tests import test_strategy_library_relative_timeframe_reuse as u2
    result, design, _ = u2._origin(tmp_path, monkeypatch)
    conn, campaign, profile, workspace, design_id, _ = u2._target(
        tmp_path, monkeypatch, "M15", design)
    server = u2._server(conn, tmp_path, workspace, campaign, fake_mt5)
    args = u2._arguments(u2._request(result, profile))
    assert mcp._dispatch(server, args, tool="preview_strategy_reuse")["executable"] is True
    origin = db.connect(tmp_path / "origin/origin.db")
    u2.pub._native_smoke_run(origin, tmp_path / "origin",
        service=u2._publication(origin, tmp_path, tmp_path / "origin"),
        design_id=u2._ORIGIN_DESIGN, smoke_fn=lambda *_: SmokeReport(passed=False, trades=0),
        now_fn=u2.pub._advancing_clock(start_second=1800))
    origin.close()
    before = u2._snapshot(conn, tmp_path)
    value = mcp._dispatch(
        server, {**args, "design_id": design_id, "campaign_id": campaign.campaign_id},
                          tool="materialize_strategy_version")
    assert value["ok"] is False, value
    assert u2._snapshot(conn, tmp_path) == before
    conn.close()


def test_u2_each_real_target_seed_contains_its_concrete_observer(tmp_path, monkeypatch, fake_mt5):
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    from tests import test_strategy_library_relative_timeframe_reuse as u2
    original = GenerationAttemptRepository.append_seed
    seen = set()
    def observe(self, **kwargs):
        seed = original(self, **kwargs)
        attempt = self.get(kwargs["attempt_id"])
        if attempt.design_id.startswith("relative-target-design-"):
            period = attempt.design_id.rsplit("-", 1)[-1].upper()
            assert f"iTime(_Symbol,PERIOD_{period}," in seed.source_text
            assert "iTime(_Symbol,PERIOD_H4," in seed.source_text
            assert "iTime(_Symbol,PERIOD_CURRENT," not in seed.source_text
            seen.add(period)
        return seed
    monkeypatch.setattr(GenerationAttemptRepository, "append_seed", observe)
    u2.test_one_h1_version_validates_and_links_both_target_run_timeframes(
        tmp_path, monkeypatch, fake_mt5, mixed=True)
    assert seen == {"H1", "M15"}


def test_u2_decode_failure_does_not_establish_portability(tmp_path, monkeypatch):
    from rtb.strategy_library.preview import StrategyLibraryPreviewService
    from tests import test_strategy_library_relative_timeframe_reuse as u2
    result, design, _ = u2._origin(tmp_path, monkeypatch)
    conn, _, profile, *_ = u2._target(tmp_path, monkeypatch, "M15", design)
    service = StrategyLibraryPreviewService(conn, artifact_root=u2._library_root(tmp_path),
        kernel_root=u2.DEFAULT_KERNEL_ROOT, durable_authority=u2._durable(tmp_path))
    real = service._artifacts.verify_source
    calls = []
    def invalid_utf8(digest):
        data = real(digest)
        calls.append(digest)
        # Fault injection at the verified-byte boundary, not a forged durable qualification.
        return data if len(calls) == 1 else b"\xff"
    monkeypatch.setattr(service._artifacts, "verify_source", invalid_utf8)
    before = u2._snapshot(conn, tmp_path)
    preview = service.preview_reuse(u2._request(result, profile))
    assert preview.criterion("timeframe").status == "unknown"
    assert preview.executable is False
    assert len(calls) == 2
    assert u2._snapshot(conn, tmp_path) == before
    conn.close()


def test_u2_relative_http_preview_uses_the_same_contract(tmp_path, monkeypatch):
    import json

    from fastapi.testclient import TestClient

    from rtb.api.app import create_app
    from rtb.api.deps import ApiSettings
    from rtb.api.routes.strategy_library import _DURABLE_SOURCE_REFUSED_DETAIL
    from rtb.strategy_library.authority import RequiredOriginRow
    from tests import test_strategy_library_relative_timeframe_reuse as u2
    monkeypatch.setattr(u2, "_library_root", lambda root: root / "strategy-library")
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", u2._KEY.hex())
    result, design, _ = u2._origin(tmp_path, monkeypatch)
    conn, _, profile, workspace, *_ = u2._target(tmp_path, monkeypatch, "M15", design)
    request = u2._request(result, profile, library_strategy_id=result.library_strategy_id)
    expected = u2._preview(conn, tmp_path, request).to_document()
    params = u2._arguments(request)
    params.pop("version_id")
    params["inputs_json"] = json.dumps(params.pop("requested_inputs"))
    params["evaluation_windows_json"] = json.dumps(params.pop("evaluation_windows"))
    settings = ApiSettings(db_path=workspace / "target.db", registry_path=tmp_path / "absent.yaml",
                           generation_root=tmp_path / "generation")
    path = (f"/strategy-library/{result.library_strategy_id}/versions/"
            f"{result.version_id}/reuse-preview")
    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        # Establish SQLite's read marks before hashing physical WAL/SHM state.
        response = client.get(path, params=params)
        assert response.status_code == 200 and response.json() == expected
        before = u2._snapshot(conn, tmp_path)
        assert client.get(path, params=params).json() == expected
        assert u2._snapshot(conn, tmp_path) == before
        u2._durable(tmp_path).begin_intent(version_id=result.version_id, intent_key="http-pending",
            purpose="native_smoke_claim", required=(RequiredOriginRow("native_smoke_receipts",
                {"run_identity": "http-pending"}),))
        before = u2._snapshot(conn, tmp_path)
        response = client.get(path, params=params)
        assert response.status_code == 409
        assert response.json() == {"detail": _DURABLE_SOURCE_REFUSED_DETAIL}
        assert u2._snapshot(conn, tmp_path) == before
    conn.close()
