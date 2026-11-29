"""A library EA chosen by name runs through the EXISTING runner contract (T3c).

The documented path, end to end at its public seams: the exact-name lookup
(`list_strategy_versions` with `name`) returns candidates over a synthetic
durable library whose origin is closed; the caller explicitly picks ONE
candidate's `version_id` and manifest digest; the unattended client is given the
existing complete `library` declaration with the RUN's own fields; and the
REAL `materialize_strategy_version` handler writes the retained source into the
target's own DRAFTED design. No source is authored and the runner has no name
API: choosing among candidates is the caller's step.

The remaining native and mission tools use the existing fake MCP replies of
`test_unattended_mission_client` (no MT5); only the library tools are real.
Every origin, target, library root and key is synthetic under pytest's
temporary directory.
"""

from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from pathlib import Path

import pytest
from mcp import types

from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.strategy_library import (
    StrategyLibraryContext,
    build_strategy_library_tool_definitions,
)
from rtb.mcp.unattended_client import MissionClientError, UnattendedMissionClient
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.strategy_library.service import StrategyLibraryPublicationService
from tests import test_strategy_library_durable_discovery as disc
from tests import test_strategy_library_durable_reuse as du
from tests import test_strategy_library_preview as pv
from tests import test_strategy_library_publication as pub
from tests import test_unattended_mission_client as uc
from tests.test_strategy_library_durable_reuse import (  # noqa: F401
    _no_real_local_authority,
    _verified_semantic_example,
    unreachable_origins,
)

pytestmark = pytest.mark.usefixtures("unreachable_origins")

_CANDIDATE = "cand-lib-target-01"
_LIBRARY_TOOLS = ("list_strategy_versions", "materialize_strategy_version")


def _library_tools(target, tmp_path: Path) -> dict[str, object]:
    """The REAL library tools of a research session bound to the target campaign."""
    service = StrategyLibraryPublicationService(
        conn=target.conn, artifacts=pub._artifacts(tmp_path),
        workspace_root=pub._workspace_root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=du._durable(tmp_path))
    context = StrategyLibraryContext(
        conn=target.conn, service=service, now_fn=lambda: du._NOW,
        campaign=BoundCampaign(row_id=target.campaign_row_id, public_id=du._TARGET_CAMPAIGN))
    return {item.tool.name: item.handler
            for item in build_strategy_library_tool_definitions(context)}


class _LibrarySession(uc.FakeSession):
    """The existing fake MCP session, with the library tools answered for real."""

    def __init__(self, replies, tools) -> None:
        super().__init__(replies)
        self._tools = tools

    async def call_tool(self, name, arguments):
        if name not in _LIBRARY_TOOLS:
            return await super().call_tool(name, arguments)
        self.calls.append((name, deepcopy(arguments)))
        (text,) = self._tools[name](None, dict(arguments))
        self.result_texts.setdefault(name, []).append(text.text)
        return types.CallToolResult(content=[text], isError=False)


def _lookup(tools, name: str) -> dict[str, object]:
    (text,) = tools["list_strategy_versions"](None, {"name": name})
    return json.loads(text.text)


def _declaration(target, version: dict[str, object]) -> dict[str, object]:
    """The existing exact `library` declaration: the chosen version plus the RUN's fields."""
    return {
        "version_id": version["version_id"],
        "expected_manifest_sha256": version["manifest_sha256"],
        "symbol": "EURUSD",
        "timeframe": "M15",
        "direction": "LONG",
        "profile_id": target.profile_id,
        "requested_capital": 10_000.0,
        "requested_inputs": {"FastPeriod": 10},
        "evaluation_windows": [list(window) for window in pv._PROFILE_WINDOWS],
    }


def _run(target, tmp_path: Path, monkeypatch, declaration, *, sessions=None):
    """Drive the existing unattended client with the library declaration."""
    for name, value in (("CAMPAIGN_ID", du._TARGET_CAMPAIGN), ("DESIGN_ID", du._TARGET_DESIGN),
                        ("CANDIDATE_ID", _CANDIDATE)):
        monkeypatch.setattr(uc, name, value)
    design = json.loads(StrategyDesignRepository(target.conn).get(du._TARGET_DESIGN).design_json)
    replies = uc._success()
    replies.pop("write_project_file")
    replies["freeze_and_mint"] = [uc._result({
        "ok": True, "design_id": du._TARGET_DESIGN, "candidate_id": _CANDIDATE,
        "candidate_state": "GENERATED",
        "publication": {
            "status": "linked", "design_id": du._TARGET_DESIGN, "candidate_id": _CANDIDATE,
            "version_id": declaration["version_id"],
            "manifest_sha256": declaration["expected_manifest_sha256"],
            "evaluation_link_id": f"reuse-{du._TARGET_DESIGN}-candidate-{_CANDIDATE}",
        },
    })]
    session = _LibrarySession(replies, _library_tools(target, tmp_path))
    if sessions is not None:
        sessions.append(session)
    config = uc._config(
        bundle={
            "campaign": {
                "campaign_id": du._TARGET_CAMPAIGN,
                "execution_profile_id": target.profile_id,
                "train_start_utc": "2020-01-01T00:00:00Z",
                "oos_end_utc": "2030-01-01T00:00:00Z",
                "limits": {"max_strategy_complexity_score": 2.0},
            },
            "strategy_design": design,
            "strategy_request": {"reference_capital": 10_000.0},
        },
        design=design, design_id=du._TARGET_DESIGN, candidate_id=_CANDIDATE,
        source="", source_relpath="", source_mode="library", library_declaration=declaration)
    outcome = asyncio.run(UnattendedMissionClient(session, sleep_fn=uc._sleep).run(config))
    return session, outcome


def _blob(tmp_path: Path, version_id: str) -> bytes:
    digest = du._durable(tmp_path).load(version_id).version.source_sha256
    return (du.sr._root(tmp_path) / "sources" / digest).read_bytes()


def test_a_unique_name_candidate_runs_without_authoring_source(tmp_path, monkeypatch):
    result = disc._retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    tools = _library_tools(target, tmp_path)
    listing = _lookup(tools, disc._NAME)
    assert listing["strategy_count"] == 1 and listing["version_count"] == 1
    (version,) = listing["strategies"][0]["versions"]
    declaration = _declaration(target, version)

    session, outcome = _run(target, tmp_path, monkeypatch, declaration)

    names = [name for name, _ in session.calls]
    assert "write_project_file" not in names and "generate_strategy" not in names
    assert names.index("register_strategy_design") < names.index("materialize_strategy_version")
    assert names.index("materialize_strategy_version") < names.index("compile_project")
    assert uc._args(session, "materialize_strategy_version") == {
        **declaration, "design_id": du._TARGET_DESIGN, "campaign_id": du._TARGET_CAMPAIGN}
    materialized = json.loads(session.result_texts["materialize_strategy_version"][0])
    assert (materialized["outcome"], materialized["version_id"]) == (
        "materialized", result.version_id)
    assert json.loads(outcome["author_hash_inputs"]["evidence_document"])[0]["stage"] == (
        "materialize")
    destination = du._destination(tmp_path)
    assert destination.read_bytes() == _blob(tmp_path, result.version_id)
    rows = target.conn.execute(
        "SELECT version_id, manifest_sha256 FROM strategy_library_versions").fetchall()
    assert rows == [(result.version_id, version["manifest_sha256"])]
    assert target.conn.execute(
        "SELECT design_id, version_id FROM strategy_library_pending_reuses").fetchall() == [
        (du._TARGET_DESIGN, result.version_id)]
    assert target.conn.execute(
        "SELECT COUNT(*) FROM strategy_library_technical_evidence").fetchone()[0] == 0


def test_with_several_candidates_the_caller_runs_exactly_the_one_it_chose(
    tmp_path, monkeypatch
):
    disc._retained(tmp_path)
    second = disc._second_strategy(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    tools = _library_tools(target, tmp_path)
    listing = _lookup(tools, disc._NAME)
    candidates = {version["version_id"]: version
                  for strategy in listing["strategies"] for version in strategy["versions"]}
    assert len(candidates) == 2  # the lookup never chooses; the caller must

    session, _outcome = _run(target, tmp_path, monkeypatch,
                             _declaration(target, candidates[second.version_id]))

    materialized = json.loads(session.result_texts["materialize_strategy_version"][0])
    assert materialized["version_id"] == second.version_id
    assert target.conn.execute(
        "SELECT version_id FROM strategy_library_versions").fetchall() == [(second.version_id,)]


def test_a_manifest_that_is_not_the_chosen_versions_refuses_before_compile(
    tmp_path, monkeypatch
):
    disc._retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    (version,) = _lookup(_library_tools(target, tmp_path), disc._NAME)["strategies"][0]["versions"]
    declaration = {**_declaration(target, version), "expected_manifest_sha256": "0" * 64}
    before = du._snapshot(target, tmp_path)
    sessions: list[_LibrarySession] = []

    with pytest.raises(MissionClientError) as raised:
        _run(target, tmp_path, monkeypatch, declaration, sessions=sessions)

    assert (raised.value.stage, raised.value.tool) == (
        "materialize", "materialize_strategy_version")
    names = [name for name, _ in sessions[0].calls]
    assert "compile_project" not in names and "write_project_file" not in names
    assert du._snapshot(target, tmp_path) == before

# --------------------------------------------------------------------------
# independent verifier regressions (mvt8a85i-17-iy14), persisted
# --------------------------------------------------------------------------

@pytest.mark.parametrize("overrides,message", [
    ({"profile_id": 0}, "library profile_id must be a positive integer"),
    ({"profile_id": 999}, "library profile_id must match the campaign profile"),
    ({"requested_capital": 0}, "library requested_capital must be finite and positive"),
    ({"requested_capital": 10001}, "library capital must match the strategy request"),
    ({"requested_inputs": {"Undeclared": 1}},
     "library inputs must exactly match target design inputs"),
    ({"requested_inputs": {"FastPeriod": True}}, "library input FastPeriod must be finite numeric"),
    ({"requested_inputs": {"FastPeriod": 999}},
     "library input FastPeriod is outside design bounds"),
    ({"direction": "SHORT"}, "library direction must be declared by the target design"),
    ({"symbol": "AUDCAD"}, "library market must match the registered target design"),
    ({"evaluation_windows": []}, "library evaluation_windows must be non-empty pairs"),
    ({"evaluation_windows": [["2019-01-01T00:00:00Z", "2021-01-01T00:00:00Z"]]},
     "library evaluation window is outside campaign horizon"),
    ({"name": "do-not-select-for-me"}, "library_declaration must be complete and exact"),
])
def test_guidance_bad_run_fields_refuse_before_any_transport(
    tmp_path, monkeypatch, overrides, message
):
    """S2/S5: RUN-owned declarations are checked before even the mission preview."""
    disc._retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    (version,) = _lookup(_library_tools(target, tmp_path), disc._NAME)["strategies"][0]["versions"]
    before = du._snapshot(target, tmp_path)
    sessions = []
    with pytest.raises(MissionClientError) as caught:
        _run(target, tmp_path, monkeypatch,
             {**_declaration(target, version), **overrides}, sessions=sessions)
    assert (caught.value.stage, caught.value.tool, caught.value.original_error) == (
        "config", "run", message)
    assert sessions[0].calls == []
    assert du._snapshot(target, tmp_path) == before


@pytest.mark.parametrize("state", ["pending", "failed"])
def test_guidance_listed_source_does_not_authorize_target_validation(
    tmp_path, monkeypatch, state
):
    """S2/S5: discovery is not admission; refused reuse never falls back to authoring."""
    origin, result = du._origin(tmp_path, smoke_passed=state != "failed")
    origin.close()
    if state == "pending":
        disc._begin_pending(tmp_path, result)
    target = du._target(tmp_path, monkeypatch)
    (version,) = _lookup(_library_tools(target, tmp_path), disc._NAME)["strategies"][0]["versions"]
    assert version["qualified"] is False
    before = du._snapshot(target, tmp_path)
    sessions = []
    with pytest.raises(MissionClientError) as caught:
        _run(target, tmp_path, monkeypatch, _declaration(target, version), sessions=sessions)
    assert (caught.value.stage, caught.value.tool) == (
        "materialize", "materialize_strategy_version")
    assert caught.value.original_payload["ok"] is False
    names = [name for name, _ in sessions[0].calls]
    forbidden = {"write_project_file", "compile_project", "freeze_and_mint", "drive_candidate"}
    assert not forbidden & set(names)
    assert du._snapshot(target, tmp_path) == before


@pytest.mark.parametrize("field,value", [
    ("status", "published"), ("evaluation_link_id", "reuse-wrong-candidate"),
    ("version_id", "another-version"), ("manifest_sha256", "0" * 64),
])
def test_guidance_mint_must_link_the_exact_candidate(tmp_path, monkeypatch, field, value):
    """S2/S5: real materialization does not excuse an unlinked or substituted mint."""
    disc._retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    (version,) = _lookup(_library_tools(target, tmp_path), disc._NAME)["strategies"][0]["versions"]
    original = _LibrarySession.call_tool
    sessions = []

    async def substitute(self, name, arguments):
        result = await original(self, name, arguments)
        if name == "freeze_and_mint":
            payload = json.loads(result.content[0].text)
            payload["publication"][field] = value
            return uc._result(payload)
        return result

    monkeypatch.setattr(_LibrarySession, "call_tool", substitute)
    with pytest.raises(MissionClientError) as caught:
        _run(target, tmp_path, monkeypatch, _declaration(target, version), sessions=sessions)
    assert (caught.value.stage, caught.value.tool, caught.value.original_error) == (
        "mint", "freeze_and_mint",
        "library reuse mint did not report its exact candidate-bound linked publication")
    names = [name for name, _ in sessions[0].calls]
    assert "submit_unattended_mission_result" not in names and "drive_candidate" not in names


def test_guidance_http_candidate_runs_in_a_different_market(tmp_path, monkeypatch):
    """S2/S5: HTTP name discovery feeds the same declaration, not another authoring path."""
    result = disc._retained(tmp_path)
    target = du._target(tmp_path, monkeypatch, symbol="AUDCAD")
    before = du._snapshot(target, tmp_path)
    client = disc._client(tmp_path, monkeypatch)
    response = client.get("/strategy-library", params={"name": disc._NAME})
    assert response.status_code == 200
    (version,) = response.json()[0]["versions"]
    assert du._snapshot(target, tmp_path) == before
    declaration = {**_declaration(target, version), "symbol": "AUDCAD"}
    session, _outcome = _run(target, tmp_path, monkeypatch, declaration)
    assert uc._args(session, "materialize_strategy_version")["version_id"] == result.version_id
    assert du._destination(tmp_path).read_bytes() == _blob(tmp_path, result.version_id)
    assert "write_project_file" not in [name for name, _ in session.calls]


@pytest.fixture(autouse=True)
def _guidance_production_origin_is_this_copy():
    module = __import__("rtb.mcp.unattended_client", fromlist=["__file__"])
    assert Path(module.__file__).resolve().is_relative_to(Path(__file__).resolve().parents[2])


def test_guidance_another_timeframe_remains_unknown(tmp_path, monkeypatch):
    """S2/S5: a retained version does not claim validated cross-timeframe reuse."""
    result = disc._retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)
    preview = disc._inspection_service(target, tmp_path).preview_reuse(
        du._reuse(result, target, timeframe="H1"))
    assert next(item for item in preview.criteria if item.name == "timeframe").status == "unknown"
    assert preview.executable is False
    assert du._snapshot(target, tmp_path) == before
