from __future__ import annotations

import json
from dataclasses import replace

import pytest

from rtb.mcp.authoring import build_authoring_tool_definitions
from rtb.storage import db
from rtb.storage.authored_revisions import AuthoredRevisionBinding, AuthoredRevisionRepository
from tests.test_mcp_authoring import _authoring_context, _design_payload, _make_campaign


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()


def _call(ctx, args):
    handler = build_authoring_tool_definitions(ctx)[0].handler
    return json.loads(handler(None, args)[0].text)


def _args(campaign):
    return {"design": _design_payload(), "design_id": "20261115-eurusd-h1-test-001",
            "campaign_id": campaign.id}


def _binding(args):
    return AuthoredRevisionBinding(
        design_id=args["design_id"], campaign_id=args["campaign_id"],
        parent_version_id="v-parent", expected_manifest_sha256="a" * 64,
        parent_provenance_sha256="b" * 64, library_strategy_id="strategy-parent",
        group_name="Parent", group_description="Original group",
        group_created_at_utc="2026-01-01T00:00:00Z")


def test_explicit_selector_without_resolver_refuses_before_effects(conn, tmp_path):
    campaign = _make_campaign(conn)
    ctx = _authoring_context(conn, tmp_path)
    args = _args(campaign)
    args["authored_revision"] = {"version_id": "v-parent", "expected_manifest_sha256": "a" * 64}
    before = conn.total_changes
    result = _call(ctx, args)
    assert result["ok"] is False
    assert conn.total_changes == before
    assert not ctx.workspace.workspace_root.exists()


def test_valid_selector_binds_native_design_atomically(conn, tmp_path):
    campaign = _make_campaign(conn)
    args = _args(campaign)
    binding = _binding(args)
    ctx = replace(_authoring_context(conn, tmp_path),
                  prepare_authored_revision=lambda design_id, campaign_id, declaration: binding)
    args["authored_revision"] = {"version_id": "v-parent", "expected_manifest_sha256": "a" * 64}
    assert _call(ctx, args)["ok"] is True
    assert AuthoredRevisionRepository(conn).get(args["design_id"]) == binding
    before = conn.total_changes
    assert _call(ctx, args)["ok"] is False
    assert conn.total_changes == before
    assert AuthoredRevisionRepository(conn).get(args["design_id"]) == binding


@pytest.mark.parametrize("selector", [
    None, {}, {"version_id": "v-parent", "expected_manifest_sha256": "a" * 64, "extra": 1},
])
def test_invalid_selector_refuses_without_effects(conn, tmp_path, selector):
    campaign = _make_campaign(conn)
    ctx = _authoring_context(conn, tmp_path)
    args = _args(campaign)
    args["authored_revision"] = selector
    before = conn.total_changes
    assert _call(ctx, args)["ok"] is False
    assert conn.total_changes == before
    assert not ctx.workspace.workspace_root.exists()


def test_omitted_selector_preserves_legacy_registration(conn, tmp_path):
    campaign = _make_campaign(conn)
    ctx = _authoring_context(conn, tmp_path)
    args = _args(campaign)
    assert _call(ctx, args)["ok"] is True
    assert AuthoredRevisionRepository(conn).get(args["design_id"]) is None


def test_wrong_target_from_resolver_refuses_before_workspace(conn, tmp_path):
    campaign = _make_campaign(conn)
    args = _args(campaign)
    binding = replace(_binding(args), campaign_id=campaign.id + 1)
    ctx = replace(_authoring_context(conn, tmp_path),
                  prepare_authored_revision=lambda design_id, campaign_id, declaration: binding)
    args["authored_revision"] = {"version_id": "v-parent", "expected_manifest_sha256": "a" * 64}
    before = conn.total_changes
    assert _call(ctx, args)["ok"] is False
    assert conn.total_changes == before
    assert not ctx.workspace.workspace_root.exists()
