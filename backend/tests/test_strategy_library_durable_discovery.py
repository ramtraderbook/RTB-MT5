"""Durable library discovery and exact-name candidates (T3b).

A fresh RUN must be able to FIND a retained library version without its origin
database: the program library list and detail read the durable authority with
the same verified source precedence the preview uses, never importing rows. An
optional exact, case-sensitive name filter returns every matching candidate and
selects nothing. A version whose durable proof is pending stays visible but
carries no current qualification; an entry that cannot be authenticated fails
the whole listing rather than disappearing.

Every origin, target, library root and signing key is SYNTHETIC under pytest's
temporary directory; origins are closed and every origin lookup is refused.
Authority records a test damages are MOVED inside that directory, never deleted.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlencode

import pytest

import rtb.strategy_library.authority as authority_module
import rtb.strategy_library.catalogue as catalogue_module
import rtb.strategy_library.catalogue_origins as catalogue_origins
import rtb.strategy_library.preview as preview_module
from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.strategy_library import (
    StrategyLibraryContext,
    build_strategy_library_tool_definitions,
)
from rtb.storage import db
from rtb.storage.errors import StorageError
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.strategy_library.authority import RequiredOriginRow
from rtb.strategy_library.preview import (
    StrategyLibraryPreviewRefusedError,
    StrategyLibraryPreviewService,
)
from rtb.strategy_library.service import StrategyLibraryPublicationService
from tests import test_strategy_library_authored_account as aa
from tests import test_strategy_library_durable_reuse as du
from tests import test_strategy_library_publication as pub
from tests import test_strategy_library_source_resolution as sr
from tests.test_strategy_library_durable_reuse import (  # noqa: F401
    _no_real_local_authority,
    _verified_semantic_example,
    unreachable_origins,
)

pytestmark = pytest.mark.usefixtures("unreachable_origins")

_NAME = pub._METADATA.name
_REAL_ORIGIN_LOOKUP = (catalogue_origins.open_origin, catalogue_origins.resolve_origin)


# --- fixtures ------------------------------------------------------------


def _retained(tmp_path: Path):
    """A qualified, bound, durably retained native chain whose origin is CLOSED."""
    origin, result = du._origin(tmp_path)
    origin.close()
    return result


def _second_strategy(tmp_path: Path):
    """Another authored RUN publishing a DIFFERENT strategy under the SAME display name."""
    origin = db.connect(tmp_path / "origin2.db")
    _service, result, _smoke = pub._published_with_native_smoke(
        origin, tmp_path, design_id="design-lib-pub-02", candidate_id="cand-lib-pub-02",
        strategy_id="lib-pub-02")
    aa._bind(origin)
    aa._retain(du._durable(tmp_path), origin, tmp_path, result)
    origin.close()
    return result


def _tool(target, tmp_path: Path, tool: str, arguments: dict[str, object]):
    """Drive one library tool exactly as the MCP dispatch loop would."""
    service = StrategyLibraryPublicationService(
        conn=target.conn, artifacts=pub._artifacts(tmp_path),
        workspace_root=pub._workspace_root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=du._durable(tmp_path))
    context = StrategyLibraryContext(
        conn=target.conn, service=service, now_fn=lambda: du._NOW,
        campaign=BoundCampaign(row_id=target.campaign_row_id, public_id=du._TARGET_CAMPAIGN))
    definitions = {
        item.tool.name: item for item in build_strategy_library_tool_definitions(context)}
    (text,) = definitions[tool].handler(None, arguments)
    return json.loads(text.text)


def _versions(listing: dict[str, object]) -> dict[str, dict[str, object]]:
    return {version["version_id"]: version
            for strategy in listing["strategies"] for version in strategy["versions"]}


def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The operator API over the target database and the SAME synthetic library root."""
    from fastapi.testclient import TestClient

    from rtb.api.app import create_app
    from rtb.api.deps import ApiSettings

    monkeypatch.setattr(preview_module, "default_library_artifact_root",
                        lambda _generation_root: sr._root(tmp_path))
    monkeypatch.setattr(authority_module, "load_professional_evidence_authority",
                        lambda required: HmacEvidenceAuthority(du._KEY))
    settings = ApiSettings(db_path=tmp_path / "target.db",
                           registry_path=tmp_path / "terminals.yaml",
                           generation_root=pub._workspace_root(tmp_path))
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def _move(path: Path, tmp_path: Path) -> None:
    """Take one authority record out of the store without deleting it."""
    parked = tmp_path / "parked-authority-records"
    parked.mkdir(exist_ok=True)
    path.rename(parked / path.name)


def _commits(tmp_path: Path, result) -> Path:
    return sr._root(tmp_path) / "authority-commits"


# --------------------------------------------------------------------------
# discovery with the origin unavailable
# --------------------------------------------------------------------------


class TestDiscovery:
    def test_mcp_list_discovers_a_durable_only_version(self, tmp_path, monkeypatch):
        result = _retained(tmp_path)
        target = du._target(tmp_path, monkeypatch)
        view = du._durable(tmp_path).load(result.version_id)

        listing = _tool(target, tmp_path, "list_strategy_versions", {})

        assert listing["status"] == "ok", listing
        (strategy,) = listing["strategies"]
        assert strategy["library_strategy_id"] == view.strategy.library_strategy_id
        assert strategy["name"] == _NAME and strategy["pending_registrations"] == []
        version = _versions(listing)[result.version_id]
        assert version["manifest_sha256"] == view.version.manifest_sha256
        assert version["qualified"] is True
        assert version["technical_qualification"] == view.qualification.to_document()

    def test_mcp_get_describes_the_durable_source_proof(self, tmp_path, monkeypatch):
        result = _retained(tmp_path)
        target = du._target(tmp_path, monkeypatch)
        view = du._durable(tmp_path).load(result.version_id)

        detail = _tool(target, tmp_path, "get_strategy_version",
                       {"version_id": result.version_id})

        assert detail["status"] == "ok", detail
        assert detail["version"]["version"]["qualified"] is True
        assert [item["evidence_id"] for item in detail["version"]["evidence"]] == [
            item.evidence_id for item in view.evidence]
        assert detail["version"]["evaluation_links"] == []  # target-scoped: none here

    def test_a_catalog_install_is_listed_with_its_durable_qualification(
        self, tmp_path, monkeypatch
    ):
        result = _retained(tmp_path)
        target = du._target(tmp_path, monkeypatch)
        du._materialize(target, tmp_path, result)

        listing = _tool(target, tmp_path, "list_strategy_versions", {})
        detail = _tool(target, tmp_path, "get_strategy_version",
                       {"version_id": result.version_id})

        assert _versions(listing)[result.version_id]["qualified"] is True
        assert detail["version"]["version"]["qualified"] is True
        links = detail["version"]["evaluation_links"]
        assert [link["design_id"] for link in links] == [du._TARGET_DESIGN]

    def test_listing_and_detail_write_nothing(self, tmp_path, monkeypatch):
        result = _retained(tmp_path)
        target = du._target(tmp_path, monkeypatch)
        before = du._snapshot(target, tmp_path)

        _tool(target, tmp_path, "list_strategy_versions", {})
        _tool(target, tmp_path, "get_strategy_version", {"version_id": result.version_id})

        assert du._snapshot(target, tmp_path) == before


# --------------------------------------------------------------------------
# exact-name candidates: every match, nothing selected
# --------------------------------------------------------------------------


class TestExactNameCandidates:
    def test_every_strategy_with_the_exact_name_is_returned(self, tmp_path, monkeypatch):
        first = _retained(tmp_path)
        second = _second_strategy(tmp_path)
        target = du._target(tmp_path, monkeypatch)

        listing = _tool(target, tmp_path, "list_strategy_versions", {"name": _NAME})

        assert listing["status"] == "ok", listing
        assert listing["strategy_count"] == 2
        assert set(_versions(listing)) == {first.version_id, second.version_id}
        assert target.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_versions").fetchone()[0] == 0

    @pytest.mark.parametrize("name", [_NAME.lower(), _NAME + " ", "Unknown strategy"])
    def test_a_name_that_is_not_exact_matches_nothing(self, tmp_path, monkeypatch, name):
        _retained(tmp_path)
        target = du._target(tmp_path, monkeypatch)

        listing = _tool(target, tmp_path, "list_strategy_versions", {"name": name})

        assert listing == {"ok": True, "status": "ok", "strategies": [], "strategy_count": 0,
                           "version_count": 0}

    def test_a_name_narrows_together_with_the_strategy_id(self, tmp_path, monkeypatch):
        first = _retained(tmp_path)
        _second_strategy(tmp_path)
        target = du._target(tmp_path, monkeypatch)
        strategy_id = du._durable(tmp_path).load(first.version_id).strategy.library_strategy_id

        listing = _tool(target, tmp_path, "list_strategy_versions",
                        {"name": _NAME, "library_strategy_id": strategy_id})

        assert set(_versions(listing)) == {first.version_id}


# --------------------------------------------------------------------------
# inspection never admits: pending is visible and blocked
# --------------------------------------------------------------------------


def test_a_pending_version_is_listed_without_a_current_qualification(tmp_path, monkeypatch):
    result = _retained(tmp_path)
    du._durable(tmp_path).begin_intent(
        version_id=result.version_id, intent_key="claim-never-retained",
        purpose="native_smoke_claim",
        required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "never"}),))
    target = du._target(tmp_path, monkeypatch)

    version = _versions(_tool(target, tmp_path, "list_strategy_versions", {}))[result.version_id]
    detail = _tool(target, tmp_path, "get_strategy_version", {"version_id": result.version_id})

    assert version["qualified"] is False and version["technical_qualification"] is None
    assert version["eligible_for_compatibility_execution"] is False
    assert detail["version"]["version"]["qualified"] is False
    with pytest.raises(StrategyLibraryPreviewRefusedError):
        StrategyLibraryPreviewService(
            target.conn, artifact_root=sr._root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT,
            durable_authority=du._durable(tmp_path)).preview_reuse(du._reuse(result, target))


def test_a_retain_racing_the_enumeration_is_listed_coherently(tmp_path, monkeypatch):
    """A newer FAIL committed after the ids were listed is what the entry reports."""
    origin, result = du._origin(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    enumerate_ids = authority_module.DurableVersionAuthority.version_ids
    raced: list[bool] = []

    def racing(self):
        ids = enumerate_ids(self)
        if not raced:
            raced.append(True)
            pub._native_smoke_run(
                origin, tmp_path, service=pub._service(origin, tmp_path), design_id=aa._DESIGN,
                smoke_fn=lambda *_: SmokeReport(passed=False, trades=0),
                now_fn=pub._advancing_clock(start_second=900))
            aa._retain(du._durable(tmp_path), origin, tmp_path, result)
        return ids

    monkeypatch.setattr(authority_module.DurableVersionAuthority, "version_ids", racing)
    version = _versions(_tool(target, tmp_path, "list_strategy_versions", {}))[result.version_id]
    origin.close()

    assert raced and version["qualified"] is False
    assert version["technical_qualification"] == du._durable(tmp_path).load(
        result.version_id).qualification.to_document()


# --------------------------------------------------------------------------
# an entry that cannot be authenticated fails closed, never disappears
# --------------------------------------------------------------------------


@pytest.mark.parametrize("damage", ["tampered", "missing_first", "head_only", "unrecognized"])
def test_an_unverifiable_authority_fails_the_listing(tmp_path, monkeypatch, damage):
    origin, result = du._origin(tmp_path)
    if damage == "missing_first":  # a second commit, then the first one goes missing
        pub._native_smoke_run(origin, tmp_path, service=pub._service(origin, tmp_path),
                              design_id=aa._DESIGN,
                              now_fn=pub._advancing_clock(start_second=700))
        aa._retain(du._durable(tmp_path), origin, tmp_path, result)
    origin.close()
    commits = _commits(tmp_path, result)
    first = commits / f"{result.version_id}.00000001.json"
    if damage == "tampered":
        first.write_bytes(first.read_bytes().replace(b'"sequence":1', b'"sequence":2'))
    elif damage == "missing_first":
        assert (commits / f"{result.version_id}.00000002.json").exists()
        _move(first, tmp_path)
    elif damage == "head_only":
        _move(first, tmp_path)  # only the head record still names the version
    else:
        (commits / "unrecognized-record.json").write_bytes(b"{}")
    target = du._target(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)

    listing = _tool(target, tmp_path, "list_strategy_versions", {})
    detail = _tool(target, tmp_path, "get_strategy_version", {"version_id": result.version_id})

    assert listing["ok"] is False and listing["status"] == "error", listing
    assert detail["ok"] is False, detail
    assert str(tmp_path) not in json.dumps([listing, detail])
    assert du._snapshot(target, tmp_path) == before


# --------------------------------------------------------------------------
# the operator API: program catalogue and exact-name filter
# --------------------------------------------------------------------------


class TestOperatorApi:
    def test_the_program_catalogue_lists_durable_only_entries_with_a_null_origin(
        self, tmp_path, monkeypatch
    ):
        result = _retained(tmp_path)
        target = du._target(tmp_path, monkeypatch)
        target.conn.close()
        client = _client(tmp_path, monkeypatch)

        response = client.get("/strategy-library?include_sources=true")

        assert response.status_code == 200, response.text
        body = response.json()
        primary = [item for item in body["strategies"] if item["origin_key"] is None]
        assert [version["version_id"] for item in primary for version in item["versions"]] == [
            result.version_id]
        assert body["partial"] is True  # the closed origin is still reported unavailable

    def test_the_exact_name_filter_returns_every_candidate(self, tmp_path, monkeypatch):
        first = _retained(tmp_path)
        second = _second_strategy(tmp_path)
        du._target(tmp_path, monkeypatch).conn.close()
        client = _client(tmp_path, monkeypatch)

        matched = client.get(f"/strategy-library?{urlencode({'name': _NAME})}").json()
        missed = client.get(f"/strategy-library?{urlencode({'name': _NAME.upper()})}").json()

        assert {version["version_id"] for item in matched for version in item["versions"]} == {
            first.version_id, second.version_id}
        assert missed == []

    def test_the_detail_answers_a_durable_only_version(self, tmp_path, monkeypatch):
        result = _retained(tmp_path)
        du._target(tmp_path, monkeypatch).conn.close()
        client = _client(tmp_path, monkeypatch)
        strategy_id = du._durable(tmp_path).load(result.version_id).strategy.library_strategy_id

        response = client.get(f"/strategy-library/{strategy_id}/versions/{result.version_id}")

        assert response.status_code == 200, response.text
        assert response.json()["version"]["qualified"] is True

    def test_an_explicit_origin_key_is_never_substituted(self, tmp_path, monkeypatch):
        """An explicit selector is answered by that exact source (unregistered here)."""
        monkeypatch.setattr(catalogue_origins, "open_origin", _REAL_ORIGIN_LOOKUP[0])
        monkeypatch.setattr(catalogue_origins, "resolve_origin", _REAL_ORIGIN_LOOKUP[1])
        result = _retained(tmp_path)
        du._target(tmp_path, monkeypatch).conn.close()
        client = _client(tmp_path, monkeypatch)
        strategy_id = du._durable(tmp_path).load(result.version_id).strategy.library_strategy_id

        response = client.get(f"/strategy-library/{strategy_id}/versions/{result.version_id}"
                              f"?origin_key={'a' * 64}")

        # The existing answer for an unknown source: unavailable, never this program's copy.
        assert response.status_code == 503, response.text
        assert "versions" not in response.json()

    def test_an_unverifiable_authority_is_a_path_free_refusal(self, tmp_path, monkeypatch):
        result = _retained(tmp_path)
        first = _commits(tmp_path, result) / f"{result.version_id}.00000001.json"
        first.write_bytes(first.read_bytes().replace(b'"sequence":1', b'"sequence":2'))
        du._target(tmp_path, monkeypatch).conn.close()
        client = _client(tmp_path, monkeypatch)

        response = client.get("/strategy-library")

        assert response.status_code == 409, response.text
        assert str(tmp_path) not in response.text and "authority-commits" not in response.text


def test_the_catalogue_without_an_authority_is_unchanged(tmp_path, monkeypatch):
    """An old caller of `project_catalogue` (no authority) sees only local rows."""
    result = _retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)

    projection = catalogue_module.project_catalogue(
        target.conn, artifact_root=sr._root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT)

    primary = [group for group in projection.groups if group.origin_key is None]
    assert all(result.version_id not in json.dumps(group.strategies) for group in primary)


# --------------------------------------------------------------------------
# independent verifier regressions (mvt6fk32-13-fjrg), persisted: discovery is
# inspection, never admission
# --------------------------------------------------------------------------


def _inspection_service(target, path):
    return StrategyLibraryPreviewService(
        target.conn, artifact_root=sr._root(path), kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=du._durable(path))


def _begin_pending(path, result):
    du._durable(path).begin_intent(
        version_id=result.version_id, intent_key="independent-pending",
        purpose="native_smoke_claim",
        required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "missing"}),))


@pytest.mark.parametrize("name", [None, 0, False, [], {}])
def test_explicit_nontext_name_is_refused_not_ignored(tmp_path, monkeypatch, name):
    """S2: malformed explicit lookup must not silently become an unfiltered success."""
    _retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)
    result = _tool(target, tmp_path, "list_strategy_versions", {"name": name})
    assert du._snapshot(target, tmp_path) == before
    assert result == {
        "ok": False, "status": "error", "error": "StrategyLibraryPreviewContractError",
        "message": "name must be a string when supplied"}, result


@pytest.mark.parametrize("name", ["", " ", "Turtle Donchian H1 Long\n", "TURTLE DONCHIAN H1 LONG"])
def test_exact_name_boundaries_leave_every_byte_unchanged(tmp_path, monkeypatch, name):
    """S2/S5: neither normalization nor selection is part of candidate lookup."""
    _retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)
    listing = _tool(target, tmp_path, "list_strategy_versions", {"name": name})
    assert listing == {"ok": True, "status": "ok", "strategies": [],
                       "strategy_count": 0, "version_count": 0}
    assert du._snapshot(target, tmp_path) == before


def test_pending_inspection_never_changes_subsequent_admission(tmp_path, monkeypatch):
    """S2/Risk 2: an inspected source never becomes the execution source/cache."""
    result = _retained(tmp_path)
    _begin_pending(tmp_path, result)
    target = du._target(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)
    service = _inspection_service(target, tmp_path)
    for _ in range(2):
        listing = _tool(target, tmp_path, "list_strategy_versions", {})
        version = _versions(listing)[result.version_id]
        assert version["qualified"] is False
        assert version["technical_qualification"] is None
        assert version["eligible_for_compatibility_execution"] is False
        detail = service.get_version(result.version_id).to_document()
        assert detail["version"] == version
        assert detail["evidence"] and detail["evaluation_links"] == []
        with pytest.raises(StrategyLibraryPreviewRefusedError):
            service.preview_reuse(du._reuse(result, target))
        with pytest.raises(StrategyLibraryPreviewRefusedError) as caught:
            du._materialize(target, tmp_path, result)
        assert "pending" in str(caught.value)
        assert du._snapshot(target, tmp_path) == before


@pytest.mark.parametrize("survivor", ["intent", "account"])
def test_identityless_records_refuse_instead_of_disappearing(tmp_path, monkeypatch, survivor):
    """S2/Risk 2: any surviving record must route to load's verified refusal."""
    result = _retained(tmp_path)
    if survivor == "intent":
        _begin_pending(tmp_path, result)
    directory = sr._root(tmp_path) / "authority-commits"
    for record in list(directory.iterdir()):
        if f".{survivor}." not in record.name:
            _move(record, tmp_path)
    target = du._target(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)
    assert du._durable(tmp_path).version_ids() == (result.version_id,)
    service = _inspection_service(target, tmp_path)
    for operation in (service.list_library,
                      lambda: service.get_version(result.version_id),
                      lambda: service.preview_reuse(du._reuse(result, target))):
        with pytest.raises(StrategyLibraryPreviewRefusedError):
            operation()
        assert du._snapshot(target, tmp_path) == before


@pytest.mark.parametrize("bad_name", [
    "unrecognized-record.json", "unrecognized record.json", "foreign-é.json"])
def test_every_unrecognized_authority_record_refuses_the_whole_list(
    tmp_path, monkeypatch, bad_name
):
    """S2/L51: record enumeration cannot filter out unrecognized names first."""
    result = _retained(tmp_path)
    directory = sr._root(tmp_path) / "authority-commits"
    (directory / bad_name).write_bytes(b"{}")
    target = du._target(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)
    listing = _tool(target, tmp_path, "list_strategy_versions", {})
    detail = _tool(target, tmp_path, "get_strategy_version", {"version_id": result.version_id})
    assert du._snapshot(target, tmp_path) == before
    assert listing["ok"] is False and detail["ok"] is False, (listing, detail)
    assert str(tmp_path) not in str((listing, detail))


def test_record_listing_fault_is_path_free_and_nonmutating(tmp_path, monkeypatch):
    """S2/S5: no shorter successful response when enumeration fails."""
    result = _retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    durable = du._durable(tmp_path)
    service = _inspection_service(target, tmp_path)
    service._durable = durable
    before = du._snapshot(target, tmp_path)
    def fail():
        raise StorageError(str(tmp_path / "private-record-location"))
    monkeypatch.setattr(durable._commits, "names", fail)
    with pytest.raises(StrategyLibraryPreviewRefusedError) as caught:
        service.list_library()
    assert str(tmp_path) not in str(caught.value)
    assert du._snapshot(target, tmp_path) == before
    assert result.version_id


def test_detail_keeps_one_source_when_new_failure_is_retained(tmp_path, monkeypatch):
    """S2/Risk 4: detail's evidence and version refer to one committed snapshot."""
    origin, result = du._origin(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    service = _inspection_service(target, tmp_path)
    old = du._durable(tmp_path).load(result.version_id)
    inspect = service._inspect
    raced = []
    def racing(identifier):
        source = inspect(identifier)
        if not raced:
            raced.append(True)
            pub._native_smoke_run(origin, tmp_path, service=pub._service(origin, tmp_path),
                design_id=aa._DESIGN, smoke_fn=lambda *_: SmokeReport(passed=False, trades=0),
                now_fn=pub._advancing_clock(start_second=800))
            aa._retain(du._durable(tmp_path), origin, tmp_path, result)
        return source
    monkeypatch.setattr(service, "_inspect", racing)
    detail = service.get_version(result.version_id)
    origin.close()
    assert raced
    assert detail.version.qualification == old.qualification
    assert [e.evidence_id for e in detail.evidence] == [e.evidence_id for e in old.evidence]
    assert detail.strategy.versions == (detail.version,)
    assert du._durable(tmp_path).load(result.version_id).qualification.qualified is False


def test_api_pending_inspection_and_exact_name_preserve_bytes(tmp_path, monkeypatch):
    """S2/S5: HTTP pending dossiers are inspection-only and preserve disk bytes."""
    result = _retained(tmp_path)
    _begin_pending(tmp_path, result)
    target = du._target(tmp_path, monkeypatch)
    client = _client(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)
    view = du._durable(tmp_path).load(result.version_id, allow_pending=True)
    base = f"/strategy-library/{view.strategy.library_strategy_id}/versions/{result.version_id}"
    listing = client.get("/strategy-library?" + urlencode({"name": _NAME}))
    assert listing.status_code == 200
    version = listing.json()[0]["versions"][0]
    assert version["qualified"] is False and version["technical_qualification"] is None
    detail = client.get(base)
    assert detail.status_code == 200 and detail.json()["version"] == version
    refusal = client.get(base + "/reuse-preview")
    assert refusal.status_code == 409
    assert refusal.json() == {"detail": (
        "This library version's durable source cannot be admitted: its durable proof is "
        "pending, missing or unverifiable.")}
    assert du._snapshot(target, tmp_path) == before


def test_local_native_evidence_wins_over_broken_durable_copy(tmp_path, monkeypatch):
    """S5/Risk 3: the established native-local precedence stays unchanged."""
    origin, result = du._origin(tmp_path)
    first = sr._root(tmp_path) / "authority-commits" / f"{result.version_id}.00000001.json"
    first.write_bytes(b"{}")
    service = StrategyLibraryPreviewService(origin, artifact_root=sr._root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT, durable_authority=du._durable(tmp_path))
    plain = StrategyLibraryPreviewService(origin, artifact_root=sr._root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT)
    assert service.list_library() == plain.list_library()
    assert service.get_version(result.version_id) == plain.get_version(result.version_id)
    origin.close()


def test_malformed_pending_record_name_cannot_expose_old_pass(tmp_path, monkeypatch):
    """S2/Risks 2/3: a renamed signed intent cannot disappear at enumeration."""
    result = _retained(tmp_path)
    _begin_pending(tmp_path, result)
    directory = sr._root(tmp_path) / "authority-commits"
    intent, = directory.glob("*.intent.*.json")
    intent.rename(intent.with_name(intent.name.replace(".json", " bad.json")))
    target = du._target(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)
    listing = _tool(target, tmp_path, "list_strategy_versions", {})
    assert du._snapshot(target, tmp_path) == before
    assert listing["ok"] is False, listing
    with pytest.raises(StrategyLibraryPreviewRefusedError):
        _inspection_service(target, tmp_path).preview_reuse(du._reuse(result, target))
    with pytest.raises(StrategyLibraryPreviewRefusedError):
        du._materialize(target, tmp_path, result)
    assert du._snapshot(target, tmp_path) == before


@pytest.mark.parametrize("damage", ["commit", "source", "signer"])
def test_unverifiable_http_list_and_detail_are_exact_refusals(tmp_path, monkeypatch, damage):
    """S2/S5: failed HTTP inspection leaves rows, SQLite and library bytes unchanged."""
    result = _retained(tmp_path)
    view = du._durable(tmp_path).load(result.version_id)
    if damage == "commit":
        first = sr._root(tmp_path) / "authority-commits" / f"{result.version_id}.00000001.json"
        first.write_bytes(b"{}")
    elif damage == "source":
        _move(sr._root(tmp_path) / "sources" / view.version.source_sha256, tmp_path)
    target = du._target(tmp_path, monkeypatch)
    client = _client(tmp_path, monkeypatch)
    if damage == "signer":
        monkeypatch.setattr(authority_module, "load_professional_evidence_authority",
                            lambda required: HmacEvidenceAuthority(b"z" * 32))
    before = du._snapshot(target, tmp_path)
    paths = ("/strategy-library", "/strategy-library/" + view.strategy.library_strategy_id
             + "/versions/" + result.version_id)
    for path in paths:
        response = client.get(path)
        assert response.status_code == 409, response.text
        assert response.json() == {"detail": (
            "This library version's durable source cannot be admitted: its durable proof is "
            "pending, missing or unverifiable.")}
        assert du._snapshot(target, tmp_path) == before


def test_renamed_pending_preview_stays_blocked(tmp_path, monkeypatch):
    """S2/Risk 2: demonstrate admission, not merely an enumeration discrepancy."""
    result = _retained(tmp_path)
    _begin_pending(tmp_path, result)
    directory = sr._root(tmp_path) / "authority-commits"
    intent, = directory.glob("*.intent.*.json")
    intent.rename(intent.with_name(intent.name.replace(".json", " bad.json")))
    target = du._target(tmp_path, monkeypatch)
    before = du._snapshot(target, tmp_path)
    try:
        preview = _inspection_service(target, tmp_path).preview_reuse(du._reuse(result, target))
    except StrategyLibraryPreviewRefusedError:
        assert du._snapshot(target, tmp_path) == before
        return
    print(f"RENAMED_PENDING qualified={preview.qualified} executable={preview.executable}")
    assert du._snapshot(target, tmp_path) == before
    assert preview.executable is False


# Scoped B1/B2 recheck regressions (mvt7bmp6-14-ufx0), persisted.


def test_actual_inflight_private_temporary_does_not_break_inspection(tmp_path, monkeypatch):
    result = _retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    durable = du._durable(tmp_path)
    service = _inspection_service(target, tmp_path)
    expected_list = service.list_library()
    expected_detail = service.get_version(result.version_id)
    before = du._snapshot(target, tmp_path)
    first = sr._root(tmp_path) / "authority-commits" / f"{result.version_id}.00000001.json"
    create = durable._commits._create_private_temporary
    observed = []

    def inspect_while_publishing(directory, digest):
        temporary, identity = create(directory, digest)
        assert temporary.is_file()
        during = du._snapshot(target, tmp_path)
        assert durable.version_ids() == (result.version_id,)
        assert service.list_library() == expected_list
        assert service.get_version(result.version_id) == expected_detail
        assert service.preview_reuse(du._reuse(result, target)).executable is True
        assert du._snapshot(target, tmp_path) == during
        observed.append(temporary.name)
        return temporary, identity

    monkeypatch.setattr(durable._commits, "_create_private_temporary", inspect_while_publishing)
    assert durable._commits.publish_exclusive(first.name, first.read_bytes()) is False
    assert len(observed) == 1
    assert du._snapshot(target, tmp_path) == before


@pytest.mark.parametrize("error", [StorageError, OSError])
def test_raw_enumeration_fault_refuses_path_free_without_mutation(tmp_path, monkeypatch, error):
    _retained(tmp_path)
    target = du._target(tmp_path, monkeypatch)
    service = _inspection_service(target, tmp_path)
    before = du._snapshot(target, tmp_path)

    def fail():
        raise error(str(tmp_path / "private-location"))

    monkeypatch.setattr(service._durable, "_record_names", fail)
    with pytest.raises(StrategyLibraryPreviewRefusedError) as caught:
        service.list_library()
    assert str(tmp_path) not in str(caught.value)
    assert du._snapshot(target, tmp_path) == before
