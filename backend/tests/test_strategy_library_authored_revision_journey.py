"""Native authored-revision journey with a synthetic, durable-only parent."""
from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

import rtb.storage.evidence as evidence
import rtb.strategy_library.authority as authority_module
import rtb.strategy_library.preview as preview_module
from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.mcp.server import RtbMcpServer
from rtb.mcp.session import (
    ResearchBindingValues,
    ResearchSessionInfrastructure,
    build_live_research_session,
)
from rtb.registry.models import Mode
from rtb.requests.repository import ResearchRequestRepository
from rtb.storage import db
from rtb.storage.authored_revisions import AuthoredRevisionRepository
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.strategy_library.authority import RequiredOriginRow
from rtb.strategy_library.catalogue_origins import resolve_origin
from tests import test_mcp_authoring as native
from tests import test_mcp_requests as requests
from tests import test_strategy_library_source_resolution as signed


@pytest.fixture
def journey(tmp_path, monkeypatch, fake_mt5):
    monkeypatch.setattr(evidence, "_local_authority_path", lambda: tmp_path / "no-key")
    monkeypatch.setattr(authority_module, "load_professional_evidence_authority",
                        lambda required: HmacEvidenceAuthority(signed._KEY))
    monkeypatch.setattr(preview_module, "default_library_artifact_root",
                        lambda _root: signed._root(tmp_path))
    origin, parent = signed._retained_origin(tmp_path)
    origin.close()
    parent_view = signed._durable(tmp_path).load(parent.version_id)
    conn = db.connect(tmp_path / "target.db")
    campaign = native._make_campaign(conn)
    assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone()[0] == 0
    infra = ResearchSessionInfrastructure(
        conn=conn, approved=object(), binding_path=tmp_path / "binding.json",
        workspace_root=tmp_path / "target-generation", kernel_root=DEFAULT_KERNEL_ROOT,
        library_artifact_root=signed._root(tmp_path), report_base_url="", reports_enabled=False,
        now_fn=lambda: "2026-08-14T00:00:00Z",
        compile_factory=lambda *_: native._unused_verify_fn,
        smoke_factory=lambda *a, **k: native._unused_verify_fn,
        diagnostic_factory=lambda *a, **k: native._unused_verify_fn,
    )
    session = build_live_research_session(
        infra, campaign, min_trades=1, staging_root=str(tmp_path / "stage"),
        startup_values=ResearchBindingValues(campaign.campaign_id, "EURUSD", "H1",
                                             "2020-01-01", "2020-12-31", 1, "stage"),
    )
    server = RtbMcpServer(
        native._terminal_config(Mode.RESEARCH, "revision_journey"), native._connected(fake_mt5),
        authoring_context=session.authoring_context,
        verification_context=session.verification_context,
        strategy_library_context=session.strategy_library_context,
    )
    yield conn, campaign, parent, parent_view, server, infra
    conn.close()


def call(server, name, args):
    return json.loads(server.dispatch(name, args)[0].text)


def test_native_registration_source_index_and_catalogues(journey, tmp_path, monkeypatch):
    conn, campaign, parent, parent_view, server, infra = journey
    submitted = requests._submit(requests._tools(conn, campaign), campaign)
    assert submitted["ok"] is True, submitted
    request_id = submitted["request"]["request_id"]
    tools = requests._tools(conn, campaign)
    advanced = requests._payload(tools["advance_research_request"](None, {
        "campaign_id": campaign.id, "request_id": request_id,
        "design": requests._design().model_dump(mode="json"), "idempotency_key": "advance-1",
    }))
    assert advanced["request"]["stage"] == "READY_FOR_AUTHORING"
    design_id = "20261115-eurusd-h1-revision-001"
    client = TestClient(create_app(ApiSettings(
        db_path=tmp_path / "target.db", registry_path=tmp_path / "terminals.yaml",
        generation_root=infra.workspace_root)), base_url="http://127.0.0.1")
    before_http = client.get("/strategy-library").json()
    parent_before, = [group for group in before_http
                      if group["library_strategy_id"] == parent.library_strategy_id
                      and group["origin_key"] is None]
    before_mcp = call(server, "list_strategy_versions", {})
    assert before_mcp["ok"] is True, before_mcp
    args = {"design": requests._design().model_dump(mode="json"), "design_id": design_id,
            "campaign_id": campaign.id, "request_id": request_id,
            "authored_revision": {"version_id": parent.version_id,
                                  "expected_manifest_sha256": parent.manifest_sha256}}
    registered = call(server, "register_strategy_design", args)
    assert registered["ok"] is True, registered
    binding = AuthoredRevisionRepository(conn).get(design_id)
    attributed = ResearchRequestRepository(conn).get_for_campaign(campaign.id, request_id)
    assert attributed.design_id == design_id
    assert binding.parent_version_id == parent.version_id
    assert binding.library_strategy_id == parent.library_strategy_id
    assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone()[0] == 0
    assert not (infra.workspace_root / design_id / "Experts" / "revision.mq5").exists()
    written = call(server, "write_project_file", {"design_id": design_id,
                   "relpath": "revision.mq5", "content": "// revision source\n"})
    assert written["ok"] is True, written
    assert (infra.workspace_root / design_id / "Experts" / "revision.mq5").read_text() == (
        "// revision source\n")
    listing = call(server, "list_strategy_versions", {})
    assert listing["ok"] is True, listing
    assert [g["library_strategy_id"] for g in listing["strategies"]] == [parent.library_strategy_id]
    response = client.get("/strategy-library?include_sources=true")
    assert response.status_code == 200, response.text
    groups = response.json()["strategies"]
    assert all(g["library_strategy_id"] != "strategy-" + design_id for g in groups)
    matching = [g for g in groups if g["library_strategy_id"] == parent.library_strategy_id]
    by_origin = {group["origin_key"]: group for group in matching}
    # Federation preserves origin contributions, not one row per strategy ID.
    assert len(by_origin) == len(matching)
    assert None in by_origin
    group = by_origin[None]
    assert {key: value for key, value in group.items()
            if key != "authored_revision_drafts"} == parent_before
    assert [v["version_id"] for v in group["versions"]] == [parent.version_id]
    drafts = group.get("authored_revision_drafts", [])
    assert [draft["design_id"] for draft in drafts] == [design_id]
    draft = drafts[0]
    assert draft["authorship"] == "authored_draft"
    assert isinstance(draft["origin_key"], str) and len(draft["origin_key"]) == 64
    assert draft["workspace_directory"] == str((infra.workspace_root / design_id).resolve())
    before_by_origin = {item["origin_key"]: item for item in before_http
                        if item["library_strategy_id"] == parent.library_strategy_id}
    assert set(by_origin) == set(before_by_origin)
    for key, origin_group in by_origin.items():
        if key is not None:
            assert origin_group == before_by_origin[key]
    # This source descriptor names the served DB, so federation deliberately
    # overlays its draft on the primary group instead of appending another group.
    registration = resolve_origin(
        artifact_root=infra.library_artifact_root, origin_key=draft["origin_key"],
    )
    target_stat = (tmp_path / "target.db").stat()
    assert (registration.device, registration.file_index) == (
        target_stat.st_dev, target_stat.st_ino,
    )
    assert draft["origin_key"] not in by_origin
    assert client.get("/strategy-library").json() == groups
    mcp_group, = listing["strategies"]
    previous_mcp_group, = before_mcp["strategies"]
    # MCP lists preview versions; source-only drafts belong to HTTP's overlay.
    # Preserve its entire published identity and qualification, not a subset.
    assert mcp_group == previous_mcp_group
    assert "authored_revision_drafts" not in mcp_group
    assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone()[0] == 0
    assert signed._durable(tmp_path).load(parent.version_id) == parent_view


@pytest.mark.parametrize("fault", ["manifest", "pending", "foreign"])
def test_parent_refusal_precedes_registration_effects(journey, tmp_path, monkeypatch, fault):
    conn, campaign, parent, _, server, infra = journey
    if fault == "pending":
        signed._durable(tmp_path).begin_intent(
            version_id=parent.version_id, intent_key="pending-journey",
            purpose="native_smoke_claim",
            required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "missing"}),),
        )
    elif fault == "foreign":
        monkeypatch.setattr(authority_module, "load_professional_evidence_authority",
                            lambda required: HmacEvidenceAuthority(b"f" * 40))
    design_id = "20261115-eurusd-h1-refused-001"
    before, changes = tuple(conn.iterdump()), conn.total_changes
    files = signed._hashes(tmp_path)
    result = call(server, "register_strategy_design", {
        "design": native._design_payload(), "design_id": design_id, "campaign_id": campaign.id,
        "authored_revision": {"version_id": parent.version_id,
                              "expected_manifest_sha256": "0" * 64 if fault == "manifest"
                              else parent.manifest_sha256},
    })
    assert result["ok"] is False, result
    assert tuple(conn.iterdump()) == before and conn.total_changes == changes
    assert signed._hashes(tmp_path) == files
    assert not (infra.workspace_root / design_id).exists()


def test_attribution_failure_rolls_back_design_and_binding(journey, monkeypatch):
    conn, campaign, parent, _, server, _ = journey
    tools = requests._tools(conn, campaign)
    submitted = requests._submit(tools, campaign)
    request_id = submitted["request"]["request_id"]
    advanced = requests._payload(tools["advance_research_request"](None, {
        "campaign_id": campaign.id, "request_id": request_id,
        "design": requests._design().model_dump(mode="json"), "idempotency_key": "advance-1",
    }))
    assert advanced["request"]["stage"] == "READY_FOR_AUTHORING"
    before = tuple(conn.iterdump())

    def fail(*args):
        raise sqlite3.IntegrityError("forced attribution failure")

    monkeypatch.setattr(ResearchRequestRepository, "bind_design_attribution", fail)
    design_id = "20261115-eurusd-h1-rollback-001"
    result = call(server, "register_strategy_design", {
        "design": requests._design().model_dump(mode="json"), "design_id": design_id,
        "campaign_id": campaign.id, "request_id": request_id,
        "authored_revision": {"version_id": parent.version_id,
                              "expected_manifest_sha256": parent.manifest_sha256},
    })
    assert result["ok"] is False, result
    assert tuple(conn.iterdump()) == before
    assert AuthoredRevisionRepository(conn).get(design_id) is None
    request = ResearchRequestRepository(conn).get_for_campaign(campaign.id, request_id)
    assert request.design_id is None
