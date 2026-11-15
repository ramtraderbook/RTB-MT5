"""Public native mint and durable publication of a signed-parent revision."""
from __future__ import annotations

import hashlib
import json

import pytest

import rtb.storage.evidence as evidence
import rtb.strategy_library.authority as authority_module
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.mcp.server import RtbMcpServer
from rtb.mcp.session import (
    ResearchBindingValues,
    ResearchSessionInfrastructure,
    build_live_research_session,
)
from rtb.registry.models import Mode
from rtb.storage import db
from rtb.storage.authored_revisions import AuthoredRevisionRepository, authored_revision_sha256
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.storage.strategy_library import LIBRARY_CHECK_KINDS
from tests import test_mcp_authoring as native
from tests import test_production_path_integration as production
from tests import test_strategy_library_source_resolution as signed


def call(server, name, args):
    return json.loads(server.dispatch(name, args)[0].text)


@pytest.mark.parametrize("parent_qualified", [True, False])
def test_revision_native_mint_publication_and_durable_retention(
    tmp_path, monkeypatch, fake_mt5, parent_qualified,
):
    monkeypatch.setattr(evidence, "_local_authority_path", lambda: tmp_path / "no-key")
    monkeypatch.setattr(authority_module, "load_professional_evidence_authority",
                        lambda required: HmacEvidenceAuthority(signed._KEY))
    origin, parent = signed._retained_origin(tmp_path, smoke_passed=parent_qualified)
    origin.close()
    authority = signed._durable(tmp_path)
    parent_view = authority.load(parent.version_id)
    assert parent_view.qualification.qualified is parent_qualified
    conn = db.connect(tmp_path / "target.db")
    try:
        campaign = native._make_campaign(conn)
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone()[0] == 0
        infra = ResearchSessionInfrastructure(
            conn=conn, approved=object(), binding_path=tmp_path / "binding.json",
            workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT,
            library_artifact_root=signed._root(tmp_path), report_base_url="", reports_enabled=False,
            # Use the synthetic campaign clock; preserve its actual runtime limit.
            now_fn=lambda: campaign.created_at_utc,
            compile_factory=lambda *_: production._fake_compile_fn,
            smoke_factory=lambda *a, **k: lambda *_: production.SmokeReport(passed=True, trades=5),
            diagnostic_factory=lambda *a, **k: lambda *_: production._verifying_diagnostic_log(),
        )
        session = build_live_research_session(
            infra, campaign, min_trades=1, staging_root=str(tmp_path / "stage"),
            startup_values=ResearchBindingValues(campaign.campaign_id, "EURUSD", "H1",
                                                 "2020-01-01", "2020-12-31", 1, "stage"),
        )
        server = RtbMcpServer(
            native._terminal_config(Mode.RESEARCH, "revision_mint"), native._connected(fake_mt5),
            authoring_context=session.authoring_context,
            verification_context=session.verification_context,
            strategy_library_context=session.strategy_library_context,
        )
        design = production._design(strategy_id="revision-strategy")
        design_id = "20261115-eurusd-h1-revision-001"
        candidate_id = "20261115-eurusd-h1-candidate-001"
        registered = call(server, "register_strategy_design", {
            "design": design.model_dump(mode="json"), "design_id": design_id,
            "campaign_id": campaign.id,
            "authored_revision": {"version_id": parent.version_id,
                                  "expected_manifest_sha256": parent.manifest_sha256},
        })
        assert registered["ok"] is True, registered
        binding = AuthoredRevisionRepository(conn).get(design_id)
        assert binding.parent_version_id == parent.version_id
        assert binding.library_strategy_id == parent.library_strategy_id
        assert not (infra.workspace_root / design_id / "Experts" / "revision-strategy.mq5").exists()
        source = production._GOOD_SOURCE
        written = call(server, "write_project_file", {
            "design_id": design_id, "relpath": "revision-strategy.mq5", "content": source,
        })
        assert written["ok"] is True, written
        for tool in ("compile_project", "run_static_checks", "run_smoke", "run_semantic"):
            result = call(server, tool, {"design_id": design_id})
            assert result["ok"] is True, (tool, result)
        minted = call(server, "freeze_and_mint", {
            "design_id": design_id, "campaign_id": campaign.campaign_id,
            "candidate_id": candidate_id, "generation": 0, "complexity_score": 1.0,
        })
        assert minted["status"] == "minted", minted
        assert (minted["status"], minted["candidate_id"], minted["candidate_state"]) == (
            "minted", candidate_id, "GENERATED"), minted
        assert minted["publication"]["status"] == "registration_pending", minted
        assert minted["publication"]["library_strategy_id"] == parent.library_strategy_id
        metadata = production._library_metadata_arguments(
            design, name=binding.group_name, version_description="New revision metadata")
        metadata["strategy_description"] = binding.group_description
        published = call(server, "register_strategy_version", {
            "design_id": design_id, "campaign_id": campaign.campaign_id,
            "candidate_id": candidate_id, **metadata,
        })
        assert published["status"] == "ok", published
        assert published["library_strategy_id"] == parent.library_strategy_id
        assert published["version_id"] != parent.version_id
        assert published["durable_authority"] == "retained", published
        child = authority.load(published["version_id"])
        assert child.authored_revision == binding
        assert child.version.manifest.authored_revision_sha256 == authored_revision_sha256(binding)
        assert child.version.manifest.source_sha256 == hashlib.sha256(source.encode()).hexdigest()
        assert child.version.provenance_sha256 != parent.provenance_sha256
        assert child.provenance_document["design_id"] == design_id
        # The child passed its OWN checks, even when its parent is unqualified.
        # Inheriting a parent's status or evidence must fail these assertions.
        assert child.qualification.qualified is True
        assert {check.check_kind for check in child.qualification.checks} == set(
            LIBRARY_CHECK_KINDS)
        for check in child.qualification.checks:
            assert check.recorded is True
            assert check.state == "passed"
            assert check.context["design_id"] == design_id
            assert check.context["campaign_id"] == campaign.campaign_id
            assert check.context["candidate_id"] == candidate_id
        assert child.evidence
        for row in child.evidence:
            assert row.version_id == child.version_id
            assert row.provenance_sha256 == child.version.provenance_sha256
            assert row.design_id == design_id
            assert row.campaign_id == campaign.campaign_id
            assert row.candidate_id == candidate_id
        assert conn.execute("SELECT count(*) FROM strategy_library_strategies").fetchone()[0] == 1
        assert conn.execute("SELECT version_id FROM strategy_library_versions").fetchall() == [
            (published["version_id"],)]
        assert authority.load(parent.version_id) == parent_view
    finally:
        conn.close()
    assert authority.load(published["version_id"]) == child
