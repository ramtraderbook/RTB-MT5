from __future__ import annotations

# ruff: noqa: E501
import hashlib
import json
import os
import re
import shutil
import sqlite3
from pathlib import Path
from urllib.parse import urljoin

import pytest
from fastapi.testclient import TestClient

from rtb.api import final_results_report
from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.final_results_sources import FinalResultsSource
from rtb.storage import final_results_report as report_projection
from rtb.storage.schema import latest_version
from tests.test_api_final_results import _seed_catalog


def _client(path: Path, tmp_path: Path) -> TestClient:
    app = create_app(ApiSettings(db_path=path, registry_path=tmp_path / "terminals.yaml"))
    return TestClient(app, base_url="http://127.0.0.1")


def test_edge_reference_assets_are_served_with_correct_types(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)
    for name, content_type in (("edge-reference.mjs", "text/javascript"),
                               ("edge-reference.css", "text/css")):
        response = client.get(f"/reports/final-results/{name}")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(content_type)
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.text == final_results_report.report_asset(name)
    unknown = client.get("/reports/final-results/edge-reference-unknown.mjs")
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "not found"}


def test_sensitivity_matrix_stylesheet_is_served(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    response = _client(database, tmp_path).get("/reports/final-results/sensitivity-matrix.css")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.text == final_results_report.report_asset("sensitivity-matrix.css")


def test_optimization_grid_assets_are_served_with_correct_types(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)
    for name, content_type in (("optimization-grid.mjs", "text/javascript"),
                               ("optimization-grid.css", "text/css")):
        response = client.get(f"/reports/final-results/{name}")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(content_type)
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.text == final_results_report.report_asset(name)


@pytest.mark.parametrize("name", [
    "trade-ledger.mjs", "equity-chart.mjs", "trade-breakdowns.mjs",
    "breakdowns-panel.mjs", "trades-table.mjs",
])
def test_analytics_module_route_is_registered(tmp_path: Path, monkeypatch, name: str) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    asset = tmp_path / name
    asset.write_text("export {};", encoding="utf-8")
    monkeypatch.setattr(final_results_report, "_asset_paths", lambda _name: (asset, asset))
    response = _client(database, tmp_path).get(f"/reports/final-results/{name}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.text == "export {};"


def test_visual_report_html_and_each_closed_asset_route_are_servable(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)
    html = client.get("/reports/final-results.html")
    assert html.status_code == 200
    assert html.headers["content-security-policy"].startswith("default-src 'self'")
    # Read off the route's own allowlist rather than a second hand-kept list, so this
    # cannot drift into a fixture that misses an asset the page really needs. What the
    # page needs is checked by walking the served entry, in the test below.
    for asset in sorted(final_results_report.FINAL_RESULTS_ASSETS):
        response = client.get(f"/reports/final-results/{asset}")
        assert response.status_code == 200
        assert response.headers["x-content-type-options"] == "nosniff"
    for name in ("unexpected.js", "chart-fake.mjs", "equity-chart.test.mjs",
                 "trade-breakdowns.test.mjs", "breakdowns-panel.test.mjs"):
        response = client.get(f"/reports/final-results/{name}")
        assert response.status_code == 404
        assert response.json() == {"detail": "not found"}


#: The document a browser is handed, and the flat route its assets come from.
_ENTRY_URL = "/reports/final-results.html"
_ASSET_ROUTE = "/reports/final-results/"

#: A `<script src="...">` the served entry declares, and a relative module
#: specifier inside any JavaScript it reaches. Both are deliberately shape matches
#: over the served text: this walks what the page actually ships instead of owning a
#: parser framework or a list of names somebody has to keep in step with it.
_SCRIPT_SRC = re.compile(r"""<script\b[^>]*\bsrc=["']([^"']+)["']""", re.IGNORECASE)
_MODULE_SPECIFIER = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)["']([^"']+)["']""")


def _served_script_closure(
    client: TestClient, entry: str
) -> dict[str, tuple[int, str, str]]:
    """Every script the served entry can reach, as `url -> (status, type, body)`.

    The walk is the point. Each hop is resolved the way a browser resolves it --
    relative to the document or module that declared it -- so a module this API
    refuses to serve is discovered by following the page, never by consulting a list
    a human maintains beside it. Two confinements keep the walk honest: only relative
    `.js`/`.mjs` specifiers are followed (this route serves a flat list of JavaScript
    names, so a browser could load nothing else from here), and a specifier that
    leaves that flat route fails rather than being skipped.
    """
    pending = [urljoin(entry, src) for src in _SCRIPT_SRC.findall(client.get(entry).text)]
    served: dict[str, tuple[int, str, str]] = {}
    while pending:
        url = pending.pop()
        if url in served:
            continue
        response = client.get(url)
        served[url] = (
            response.status_code,
            response.headers.get("content-type", ""),
            response.text,
        )
        if response.status_code != 200:
            continue
        for specifier in _MODULE_SPECIFIER.findall(response.text):
            if not specifier.startswith(("./", "../")):
                continue
            if not specifier.endswith((".js", ".mjs")):
                continue
            target = urljoin(url, specifier)
            assert target.startswith(_ASSET_ROUTE), (
                f"{url} imports {specifier!r}, which leaves the closed asset route"
            )
            pending.append(target)
    return served


def test_every_script_the_served_report_entry_reaches_is_registered_and_servable(
    tmp_path: Path,
) -> None:
    """The asset closure is walked from the page, not restated by hand.

    The failure this closes was invisible to a hand-kept list: the entry and
    `page.js` both served, and `comparability.mjs` -- which `page.js` imports -- was
    refused by the closed route, so the browser got a 404 for a module the page
    cannot start without. Nothing below restates the asset names: the walk reads the
    entry's own script URLs, follows every relative module specifier it finds, and
    the route's registration is then checked against what the walk found.
    """
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)

    served = _served_script_closure(client, _ENTRY_URL)
    reachable = {url.rpartition("/")[2] for url in served}
    assert len(reachable) > 1, f"the served entry declared no script closure: {served}"

    for url, (status, content_type, body) in served.items():
        assert status == 200, f"{url} is reachable from the entry but not servable"
        assert content_type.startswith("text/javascript"), (url, content_type)
        name = url.rpartition("/")[2]
        source, packaged = final_results_report._asset_paths(name)
        path = source if source.is_file() else packaged
        assert path.is_file(), f"no file backs the served asset {name}"
        # The bytes the browser is handed are the bytes on disk. `read_text` is a
        # universal-newline read and the route serves text, so a CRLF checkout
        # compares equal to its LF-normalised response -- that is the rule the
        # browser sees, and it is not a licence for a route to serve another copy.
        assert body == path.read_text(encoding="utf-8"), name

    # The module the live probe found refused, and the module graph the page cannot
    # run without, both reach this route now.
    assert "page.js" in reachable
    assert "comparability.mjs" in reachable
    assert "summary.mjs" in reachable
    unregistered = sorted(reachable - final_results_report.FINAL_RESULTS_ASSETS)
    assert unregistered == [], unregistered


#: Lightweight Charts 5.2.1, standalone production ESM (bundles fancy-canvas). The
#: vendored copy must stay byte-identical to the published build.
_VENDOR_NAME = "vendor-lightweight-charts.mjs"
_VENDOR_VERSION = "5.2.1"
_VENDOR_SHA256 = "1bb1ee79f9d4dd17261b53d930f7a8995748276f80e7ba0e24412b5068062f5f"
_VENDOR_BUILD = "lightweight-charts.standalone.production.mjs"


def _raw_sha256(path: Path) -> str:
    """sha256 of the file's raw bytes.

    `.gitattributes` keeps the vendored build `-text`, so no checkout rewrites its line
    endings: a CRLF-rewritten copy is a byte drift and must fail, not be folded away.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_vendored_lightweight_charts_matches_the_pinned_published_build() -> None:
    source, packaged = final_results_report._asset_paths(_VENDOR_NAME)
    vendored = source if source.is_file() else packaged
    assert vendored.is_file(), "the vendored chart library is missing"
    assert _VENDOR_NAME in final_results_report.FINAL_RESULTS_ASSETS
    assert _raw_sha256(vendored) == _VENDOR_SHA256

    # When the dependency is installed, the vendored copy must also equal the build
    # npm resolved, and that build must still be the pinned version. Absent
    # node_modules (a clean clone or a wheel), the pinned digest above is the guard.
    package = source.parents[2] / "node_modules" / "lightweight-charts"
    build = package / "dist" / _VENDOR_BUILD
    if not build.is_file():
        return
    manifest = json.loads((package / "package.json").read_text(encoding="utf-8"))
    assert manifest["version"] == _VENDOR_VERSION
    assert _raw_sha256(build) == _raw_sha256(vendored)


def test_the_closed_asset_route_refuses_names_it_does_not_own(tmp_path: Path) -> None:
    """Registration is an allowlist, not a directory listing.

    Every probe reaches the single-segment asset route, so what is under test is the
    route's own refusal: a name nobody registered, two names that exist on disk but
    are not part of the page, the entry asked for under the asset route, a case
    variant, and two traversal spellings that must not resolve to a sibling file.
    """
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)

    for probe in (
        "unexpected.js",
        "page.test.mjs",
        "comparability.test.mjs",
        "index.html",
        "PAGE.js",
        "..%2Fpage.js",
        "%2e%2e%2fpage.js",
    ):
        response = client.get(f"{_ASSET_ROUTE}{probe}")
        assert response.status_code == 404, probe


def test_visual_report_links_to_pipeline_atlas_without_losing_filter_context(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)
    report_url = "/reports/final-results.html?verdict=approved"
    report = client.get(report_url)

    assert report.status_code == 200
    assert 'href="../pipeline-map/pipeline-atlas.html"' in report.text
    assert 'target="_blank" rel="noopener noreferrer"' in report.text
    assert client.get(urljoin(report_url, "../pipeline-map/pipeline-atlas.html")).status_code == 200


def test_visual_catalogue_uses_only_complete_final_evaluations(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    response = _client(database, tmp_path).get("/final-results-report")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert payload["source_coverage"] == [{
        "source_id": "operational", "label": "Operational database", "available": True,
        "count": 2, "schema": payload["source_coverage"][0]["schema"], "cause": None,
    }]
    assert all(item["source"]["id"] == "operational" for item in payload["items"])
    assert all(item["mini_series"]["available"] is False for item in payload["items"])


def test_catalogue_currency_matches_its_final_oos_detail(tmp_path: Path, monkeypatch) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    original = report_projection._detail

    def detail_with_currency(conn, item, artifact_root=None):
        detail = original(conn, item, artifact_root)
        final = detail["final_oos"]
        final["available"] = True
        final["currency"] = ({"status": "available", "value": "USD"}
                             if item.candidate_id == "cand_approved" else None)
        return detail

    monkeypatch.setattr(report_projection, "_detail", detail_with_currency)
    client = _client(database, tmp_path)
    items = client.get("/final-results-report").json()["items"]
    assert len(items) == 2
    for item in items:
        detail = client.get(item["detail_url"]).json()
        assert item["currency"] == detail["final_oos"]["currency"]
    assert {item["candidate_id"]: item["currency"] for item in items}["cand_approved"] == {
        "status": "available", "value": "USD"
    }
    assert any(item["currency"] is None for item in items)


def test_registryless_catalogue_links_resolve_only_the_emitted_source(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)
    items = client.get("/final-results-report").json()["items"]
    for item in items:
        route = f"/final-results-report/sources/{item['source']['id']}/{item['candidate_id']}"
        detail = client.get(route)
        assert detail.status_code == 200
        assert detail.json()["candidate_id"] == item["candidate_id"]
        assert detail.json()["source"]["id"] == "operational"
    assert client.get("/final-results-report/sources/unknown/cand_approved").status_code == 404


def test_rejected_visual_detail_keeps_recorded_summary_when_run_is_unavailable(
    tmp_path: Path,
) -> None:
    import sqlite3

    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        payload = report_projection.get_report_detail(conn, "candidate-rejected")

    assert payload is not None
    assert payload["final_oos"]["available"] is True
    assert payload["final_oos"]["authentication"]["status"] == "recorded_only"
    assert payload["final_oos"]["attempt"] is None
    assert payload["final_oos"]["model"] is None
    assert payload["recorded_summary"] == {
        "verdict": "rejected",
        "completion": "complete",
        "evidence_integrity": "verified",
        "recorded_at_utc": "2024-02-02T00:00:00Z",
        "metrics": {
            "total_net_profit": -25.0,
            "return_to_max_drawdown": None,
            "max_drawdown": 0.0,
            "max_drawdown_percent": None,
            "profit_factor": None,
            "total_trades": 7,
        },
    }


def test_visual_catalogue_uses_recorded_metrics_when_rejected_run_is_unavailable(
    tmp_path: Path,
) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)

    payload = _client(database, tmp_path).get("/final-results-report").json()
    rejected = next(
        item for item in payload["items"] if item["candidate_id"] == "candidate-rejected"
    )

    assert rejected["metrics"] == {
        "total_net_profit": -25.0,
        "return_to_max_drawdown": None,
        "max_drawdown": 0.0,
        "max_drawdown_percent": None,
        "profit_factor": None,
        "total_trades": 7,
    }
    assert rejected["mini_series"]["available"] is False
    assert rejected["mini_series"]["samples"] == []


def test_visual_detail_keeps_missing_selected_revalidation_explicit(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    detail = _client(database, tmp_path).get("/final-results-report/candidate-rejected")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["selected_model4_is"]["available"] is False
    assert payload["combined"]["global_metrics_available"] is False
    assert payload["documents"] == {
        "available": False,
        "unavailable_reason": "report files are not database-bound evidence in this projection",
    }
    assert "path" not in str(payload["documents"]).lower()


def test_foreign_sibling_oos_and_incomplete_candidate_never_enter_visual_catalogue(
    tmp_path: Path,
) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    client = _client(database, tmp_path)

    catalogue = client.get("/final-results-report").json()
    ids = {row["candidate_id"] for row in catalogue["items"]}
    # `_seed_catalog` persists a cross-candidate OOS row for candidate-mismatch.
    assert "candidate-mismatch" not in ids
    assert client.get("/final-results-report/candidate-mismatch").status_code == 404
    assert client.get("/final-results-report/candidate-early").status_code == 404


def test_missing_optional_chart_and_legacy_stage_evidence_stays_explicit(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    payload = _client(database, tmp_path).get("/final-results-report/cand_approved").json()

    assert payload["completion"] == "complete"
    assert payload["final_oos"]["balance"] == {
        "kind": "realized_balance",
        "clock": "broker_server_naive_unknown_offset",
        "samples": [],
        "available": False,
        "unavailable_reason": "persisted balance samples are unavailable",
    }
    # This fixture has classic walk-forward evidence, but retains no true-M4
    # walk-forward attempt: the two stage families remain separate.
    classic = next(row for row in payload["journey"] if row["key"] == "classic_walk_forward")
    true_wfo = next(row for row in payload["journey"] if row["key"] == "true_walk_forward")
    assert classic["available"] is True
    assert true_wfo["available"] is False
    assert true_wfo["unavailable_reason"] == "true walk-forward was not persisted"


@pytest.mark.parametrize("candidate_key", ["cand_approved", "candidate-rejected"])
def test_own_recorded_scalars_survive_missing_extensions_for_every_role(
    tmp_path: Path, candidate_key: str,
) -> None:
    from tests.test_api_final_results import _final_backtest

    database = tmp_path / "own-runs.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        candidate_id = conn.execute(
            "SELECT id FROM candidates WHERE candidate_id=?", (candidate_key,),
        ).fetchone()[0]
        ids = {}
        for role, stage, net, count in (
            ("exploratory_is", "in-sample", 0.0, 0),
            ("selected_model4_is", "winner-revalidation", 123.0, 7),
        ):
            backtest_id = _final_backtest(
                conn, strategy_id=f"own-{role}", strategy_version=1,
                symbol="EURUSD", timeframe="H1", total_net_profit=net,
                max_drawdown=4.0, max_drawdown_percent=2.0,
                profit_factor=None if role == "exploratory_is" else 1.2, total_trades=count,
            )
            conn.execute(
                "INSERT INTO candidate_backtests "
                "(candidate_id,stage,backtest_id,recorded_at_utc) "
                "VALUES (?,?,?,'2024-02-02T00:00:00Z')",
                (candidate_id, stage, backtest_id),
            )
            ids[role] = backtest_id
    before = database.read_bytes()
    detail = _client(database, tmp_path).get(f"/final-results-report/{candidate_key}").json()
    for key, role in (("exploratory_is", "initial_is"),
                      ("selected_model4_is", "selected_is"), ("final_oos", "final_oos")):
        run = detail[key]
        scalar = run["recorded_detail"]
        assert scalar["role"] == role and scalar["backtest_id"] == run["backtest_id"]
        assert scalar["source"] == "persisted_backtest_scalars"
        assert not scalar.get("authentication") and not run.get("archive_detail")
        assert run["snapshot"]["available"] is False
        values = {item["field"]: item for item in scalar["summary"]["values"]}
        assert values["net_profit"]["value"] == run["metrics"]["total_net_profit"]
        assert values["native_total_trades"]["value"] == run["metrics"]["total_trades"]
        if key in ids:
            assert run["backtest_id"] == ids[key]
            if key == "selected_model4_is":
                assert run["authentication"]["status"] == "recorded_only"
            else:
                assert "authentication" not in run  # Initial IS has no professional attempt.
    initial = {item["field"]: item for item in
               detail["exploratory_is"]["recorded_detail"]["summary"]["values"]}
    assert initial["net_profit"]["value"] == 0 and initial["net_profit"]["status"] == "available"
    assert initial["profit_factor"]["value"] is None
    assert initial["profit_factor"]["status"] == "unavailable"
    assert database.read_bytes() == before


def test_missing_opening_keeps_first_retained_balance_derived_in_api(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        candidate = conn.execute(
            "SELECT id FROM candidates WHERE candidate_id='cand_approved'"
        ).fetchone()[0]
        backtest_id = conn.execute(
            "SELECT backtest_id FROM oos_results WHERE candidate_id=?", (candidate,)
        ).fetchone()[0]
        assert conn.execute(
            "SELECT 1 FROM backtest_openings WHERE backtest_id=?", (backtest_id,)
        ).fetchone() is None
        conn.execute(
            "INSERT INTO deals (backtest_id,seq,time_utc,deal_ticket,symbol,type,direction,"
            "volume,price,commission,swap,profit,balance) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (backtest_id, 1, "2024-01-02T00:00:00Z", 91, "EURUSD", "buy", "in", 0.1,
             1.0, 0.0, 0.0, 20.0, 120.0),
        )
    before = database.read_bytes()
    run = _client(database, tmp_path).get("/final-results-report/cand_approved").json()["final_oos"]
    assert run["balance"]["samples"][0]["balance"] == 120.0
    assert run["capital"] == {
        "available": True, "initial": 120.0,
        "at_utc": "2024-01-02T00:00:00Z", "derived": True,
        "clock": "broker_server_naive_unknown_offset",
    }
    assert database.read_bytes() == before


def test_realized_balance_series_seeds_opening_and_tracks_drawdown() -> None:
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE deals (backtest_id INTEGER, time_utc TEXT, balance REAL, seq INTEGER)"
    )
    conn.execute(
        "CREATE TABLE backtest_openings (backtest_id INTEGER, opening_balance REAL, "
        "opening_balance_at_utc TEXT)"
    )
    conn.execute("INSERT INTO backtest_openings VALUES (1,100.0,'2024-01-01T00:00:00Z')")
    conn.executemany(
        "INSERT INTO deals VALUES (?,?,?,?)",
        [(1, "2024-01-02T00:00:00Z", 120.0, 1), (1, "2024-01-03T00:00:00Z", 110.0, 2)],
    )
    assert report_projection._series(conn, 1)["samples"] == [
        {"time_utc": "2024-01-01T00:00:00Z", "balance": 100.0, "drawdown": 0.0},
        {"time_utc": "2024-01-02T00:00:00Z", "balance": 120.0, "drawdown": 0.0},
        {"time_utc": "2024-01-03T00:00:00Z", "balance": 110.0, "drawdown": -10.0},
    ]


def test_final_oos_receipt_mismatches_stay_unavailable(monkeypatch) -> None:
    reservation = {
        "candidate_id": "candidate-1",
        "campaign_id": "campaign-1",
        "model": 4,
        "requested_parameters_json": "{\"period\":20}",
        "requested_window_from_utc": "2024-01-01T00:00:00Z",
        "requested_window_to_utc": "2024-02-01T00:00:00Z",
        "requested_profile_sha256": "a" * 64,
        "requested_period": "H1",
    }
    observed = {
        "model": 4,
        "effective_parameters_json": reservation["requested_parameters_json"],
        "actual_window_from_utc": reservation["requested_window_from_utc"],
        "actual_window_to_utc": reservation["requested_window_to_utc"],
    }

    class Snapshot:
        canonical_sha256 = "f" * 64
        reservation_identity_json = json.dumps(reservation)

        @classmethod
        def from_json(cls, _value: str):
            return cls()

    monkeypatch.setattr(report_projection, "ExecutionReceiptSnapshot", Snapshot)
    receipt = json.dumps({"post_run_evidence": observed, "effective": {"deposit": 10000}})
    identity = {
        "candidate_id": reservation["candidate_id"],
        "campaign_id": reservation["campaign_id"],
        "requested_parameters_json": reservation["requested_parameters_json"],
        "requested_window_from_utc": reservation["requested_window_from_utc"],
        "requested_window_to_utc": reservation["requested_window_to_utc"],
        "requested_profile_sha256": reservation["requested_profile_sha256"],
        "requested_period": reservation["requested_period"],
        "model": 4,
    }
    assert report_projection._receipt_context(
        receipt, candidate_id="candidate-1", campaign_id="campaign-1", attempt_identity=identity,
        receipt_sha256="f" * 64
    )["available"] is True

    for key, wrong in {
        "candidate_id": "other-candidate",
        "campaign_id": "other-campaign",
        "requested_parameters_json": "{\"period\":21}",
        "requested_window_from_utc": "2023-01-01T00:00:00Z",
        "requested_window_to_utc": "2025-01-01T00:00:00Z",
        "requested_profile_sha256": "b" * 64,
        "model": 1,
    }.items():
        mismatch = dict(identity)
        mismatch[key] = wrong
        context = report_projection._receipt_context(
            receipt,
            candidate_id="candidate-1",
            campaign_id="campaign-1",
            attempt_identity=mismatch,
            receipt_sha256="f" * 64,
        )
        assert context["available"] is False
        assert context["reason"] == "authenticated Model4 receipt binding is unavailable"

    observed["model"] = 1
    observed_receipt = json.dumps({"post_run_evidence": observed, "effective": {"deposit": 10000}})
    assert report_projection._receipt_context(
        observed_receipt,
        candidate_id="candidate-1",
        campaign_id="campaign-1",
        attempt_identity=identity,
        receipt_sha256="f" * 64,
    )["available"] is False


def _seed_authenticated_detail(path: Path, monkeypatch) -> None:
    """Seed one disposable, fully bound detail through its SQL read path."""
    import hashlib
    import sqlite3

    _seed_catalog(path)
    receipt = json.dumps({
        "post_run_evidence": {
            "model": 4, "effective_parameters_json": '{"period":20}',
            "actual_window_from_utc": "2024-01-01T00:00:00Z",
            "actual_window_to_utc": "2024-02-01T00:00:00Z",
        },
        "effective": {"deposit": 10_000},
        "report_sha256": "b" * 64,
    })
    reservation = {
        "candidate_id": "cand_approved", "campaign_id": "camp_approved", "model": 4,
        "requested_parameters_json": '{"period":20}',
        "requested_window_from_utc": "2024-01-01T00:00:00Z",
        "requested_window_to_utc": "2024-02-01T00:00:00Z",
        "requested_profile_sha256": "c" * 64, "requested_period": "H1",
        "code_sha256": "d" * 64,
    }

    class Snapshot:
        reservation_identity_json = json.dumps(reservation)

        @classmethod
        def from_json(cls, value: str):
            instance = cls()
            instance.canonical_sha256 = hashlib.sha256(value.encode()).hexdigest()
            return instance

    monkeypatch.setattr(report_projection, "ExecutionReceiptSnapshot", Snapshot)
    identity = json.dumps(reservation)
    selected_receipt = json.dumps({**json.loads(receipt), "selected": True})
    receipt_sha = hashlib.sha256(receipt.encode()).hexdigest()
    selected_receipt_sha = hashlib.sha256(selected_receipt.encode()).hexdigest()
    outcome = '{"outcome":"pass"}'
    from rtb.storage import final_results_evidence
    from rtb.storage.evidence import HmacEvidenceAuthority

    authority = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    monkeypatch.setattr(
        final_results_evidence,
        "load_professional_evidence_authority",
        lambda *, required: authority,
    )
    with sqlite3.connect(path) as conn:
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND "
            "(tbl_name IN ('professional_stage_attempts','final_oos_bindings','candidate_backtests','backtests', "
                "'funnel_calibration_results') "
            "OR name='oos_results_no_update')"
        ):
            conn.execute(f"DROP TRIGGER {row[0]}")
        candidate_id, campaign_id = conn.execute(
            "SELECT c.id,c.campaign_id FROM candidates c WHERE c.candidate_id='cand_approved'"
        ).fetchone()
        oos_id, backtest_id, metrics_json = conn.execute(
            "SELECT id,backtest_id,metrics_json FROM oos_results WHERE candidate_id=?", (candidate_id,)
        ).fetchone()
        run_hash = "e" * 64
        conn.execute("UPDATE backtests SET run_hash=? WHERE id=?", (run_hash, backtest_id))
        conn.execute(
            "INSERT INTO backtest_openings (backtest_id,opening_balance,opening_balance_at_utc) "
            "VALUES (?,100.0,'2024-01-01T00:00:00Z')",
            (backtest_id,)
        )
        conn.executemany(
            "INSERT INTO deals (backtest_id,seq,time_utc,deal_ticket,symbol,type,direction,"
            "volume,price,commission,swap,profit,balance) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(backtest_id, 1, "2024-01-02T00:00:00Z", 1, "EURUSD", "buy", "in", 0.1,
              1.0, 0.0, 0.0, 20.0, 120.0),
             (backtest_id, 2, "2024-01-03T00:00:00Z", 2, "EURUSD", "sell", "out", 0.1,
              1.0, 0.0, 0.0, -10.0, 110.0)],
        )
        conn.executemany(
            "INSERT INTO candidate_backtests (candidate_id,stage,backtest_id,recorded_at_utc) VALUES (?,?,?,?)",
            [(candidate_id, "winner-revalidation", backtest_id, "2024-02-02T00:00:00Z"),
             (candidate_id, "out-of-sample", backtest_id, "2024-02-02T00:00:00Z")],
        )
        conn.execute(
            "INSERT INTO funnel_calibration_results "
            "(candidate_id,campaign_id,outcome,selected_shortlist_position,selected_parameters_json,"
            "model1_winner_model4_rank,first_choice_relative_loss,policy_sha256,recorded_at_utc) "
            "VALUES (?,?, 'FIRST_PASS', 1, ?, 1, 0.0, ?, '2024-02-02T00:00:00Z')",
            (candidate_id, campaign_id, reservation["requested_parameters_json"], "f" * 64),
        )
        for attempt_id, stage, attempt_receipt, attempt_receipt_sha in (
            ("1" * 64, "winner-revalidation", selected_receipt, selected_receipt_sha),
            ("2" * 64, "final-oos", receipt, receipt_sha),
        ):
            conn.execute(
                "INSERT INTO professional_stage_attempts "
                "(attempt_id,candidate_id,stage,ordinal,state,identity_json,outcome_json,receipt_json,"
                "receipt_sha256,verdict,dispatched_at_utc,committed_at_utc,shortlist_position,retry_ordinal) "
                "VALUES (?,?,?,1,'COMMITTED',?,?,?,?,?,'2024-02-01T00:00:00Z',"
                "'2024-02-02T00:00:00Z',1,1)",
                (attempt_id, candidate_id, stage, identity, outcome, attempt_receipt, attempt_receipt_sha, "PASS"),
            )
        binding_material = {
            "attempt_id": "2" * 64,
            "backtest_id": backtest_id,
            "campaign_id": campaign_id,
            "candidate_id": candidate_id,
            "metrics_sha256": hashlib.sha256(metrics_json.encode()).hexdigest(),
            "oos_result_id": oos_id,
            "outcome_sha256": hashlib.sha256(outcome.encode()).hexdigest(),
            "receipt_sha256": receipt_sha,
            "report_sha256": "b" * 64,
            "run_hash": run_hash,
        }
        conn.execute(
            "INSERT INTO final_oos_bindings VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (campaign_id, candidate_id, "2" * 64, receipt_sha, "b" * 64,
             binding_material["outcome_sha256"], backtest_id, run_hash, oos_id,
             binding_material["metrics_sha256"],
             authority.sign(json.dumps(binding_material, sort_keys=True, separators=(",", ":")).encode()),
             "2024-02-02T00:00:00Z"),
        )


def test_authenticated_detail_tampering_preserves_recorded_run_but_removes_authentication(
    tmp_path: Path, monkeypatch
) -> None:
    import sqlite3

    database = tmp_path / "authenticated.db"
    _seed_authenticated_detail(database, monkeypatch)
    mutations = {
        "receipt": "UPDATE professional_stage_attempts SET receipt_sha256='0' || substr(receipt_sha256,2) WHERE stage='final-oos'",
        "selected_parameters": "UPDATE funnel_calibration_results SET selected_parameters_json='{\"period\":21}'",
        "selected_campaign": "UPDATE funnel_calibration_results SET campaign_id=0",
        "selected_position": "UPDATE funnel_calibration_results SET outcome='SECOND_PASS', selected_shortlist_position=2",
        "selected_retry_ordinal": "UPDATE professional_stage_attempts SET retry_ordinal=0 WHERE stage='winner-revalidation'",
        "selected_state": "UPDATE professional_stage_attempts SET state='DISPATCHED' WHERE stage='winner-revalidation'",
        "selected_verdict": "UPDATE professional_stage_attempts SET verdict='FAIL' WHERE stage='winner-revalidation'",
        "final_candidate": "UPDATE professional_stage_attempts SET candidate_id=999 WHERE stage='final-oos'",
        "final_stage": "UPDATE professional_stage_attempts SET stage='other' WHERE stage='final-oos'",
        "final_state": "UPDATE professional_stage_attempts SET state='DISPATCHED' WHERE stage='final-oos'",
        "final_verdict": "UPDATE professional_stage_attempts SET verdict='FAIL' WHERE stage='final-oos'",
        "binding_receipt": "UPDATE final_oos_bindings SET receipt_sha256='0' || substr(receipt_sha256,2)",
        "binding_report": "UPDATE final_oos_bindings SET report_sha256='0' || substr(report_sha256,2)",
        "binding_outcome": "UPDATE final_oos_bindings SET outcome_sha256='0' || printf('%063d',0)",
        "binding_metrics": "UPDATE final_oos_bindings SET metrics_sha256='0' || printf('%063d',0)",
        "binding_authority": "UPDATE final_oos_bindings SET authority_sha256='0' || substr(authority_sha256,2)",
        "binding_backtest": "UPDATE final_oos_bindings SET backtest_id=0",
        "binding_run": "UPDATE final_oos_bindings SET run_hash='0' || substr(run_hash,2)",
        "binding_oos": "UPDATE final_oos_bindings SET oos_result_id=0",
        "stage_link": "UPDATE candidate_backtests SET stage='other' WHERE stage='out-of-sample'",
        "final_parameters": "UPDATE professional_stage_attempts SET identity_json=replace(identity_json,'period\\\":20','period\\\":21') WHERE stage='final-oos'",
        "final_profile": "UPDATE professional_stage_attempts SET identity_json=replace(identity_json,'cccc','eeee') WHERE stage='final-oos'",
        "final_code": "UPDATE professional_stage_attempts SET identity_json=replace(identity_json,'dddd','eeee') WHERE stage='final-oos'",
    }
    with sqlite3.connect(database) as conn:
        clean = report_projection.get_report_detail(conn, "cand_approved")
    assert clean is not None
    assert clean["final_oos"]["authentication"]["status"] == "authenticated"
    assert clean["selected_model4_is"]["authentication"]["status"] == "authenticated"
    assert clean["selected_model4_is"].get("model") is None
    journey = {item["key"]: item for item in clean["journey"]}
    assert all("M4" not in item["label"] for item in journey.values())
    assert clean["exploratory_is"] == journey["exploratory_is_m1"]["evidence"]
    assert clean["selected_is"] == clean["selected_model4_is"]
    assert journey["selected_model4_is"]["evidence"] == clean["selected_model4_is"]
    assert journey["final_oos_m4"]["evidence"] == clean["final_oos"]
    assert clean["selected_model4_is"]["curve_authentication"]["status"] == "candidate_stage_only"
    assert clean["final_oos"]["final_balance"]["value"] is not None
    assert clean["combined"] == {
        "available": True,
        "kind": "independent_runs",
        "global_metrics_available": False,
        "reason": "independent executions retain separate capital and drawdown",
    }
    baseline = (clean["final_oos"]["metrics"], clean["final_oos"]["balance"])

    for name, statement in mutations.items():
        with sqlite3.connect(database) as conn:
            conn.execute("PRAGMA ignore_check_constraints=ON")
            conn.execute("SAVEPOINT tamper")
            conn.execute(statement)
            detail = report_projection.get_report_detail(conn, "cand_approved")
            conn.execute("ROLLBACK TO tamper")
        assert detail is not None, name
        assert (detail["final_oos"]["metrics"], detail["final_oos"]["balance"]) == baseline, name
        assert detail["final_oos"]["balance"]["samples"] == [
            {"time_utc": "2024-01-01T00:00:00Z", "balance": 100.0, "drawdown": 0.0},
            {"time_utc": "2024-01-02T00:00:00Z", "balance": 120.0, "drawdown": 0.0},
            {"time_utc": "2024-01-03T00:00:00Z", "balance": 110.0, "drawdown": -10.0},
        ], name
        assert detail["final_oos"]["authentication"]["status"] != "authenticated", name


def test_professional_attempts_label_does_not_overstate_mixed_receipt_authentication(
    tmp_path: Path, monkeypatch
) -> None:
    import sqlite3

    database = tmp_path / "authenticated.db"
    _seed_authenticated_detail(database, monkeypatch)
    with sqlite3.connect(database) as conn:
        candidate_id = conn.execute(
            "SELECT id FROM candidates WHERE candidate_id='cand_approved'"
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO professional_stage_attempts "
            "(attempt_id,candidate_id,stage,ordinal,state,identity_json,dispatched_at_utc,"
            "shortlist_position,retry_ordinal) VALUES (?,?, 'sensitivity', 2, 'DISPATCHED', "
            "'{}', '2024-02-03T00:00:00Z', 1, 1)",
            ("3" * 64, candidate_id),
        )
        detail = report_projection.get_report_detail(conn, "cand_approved")

    assert detail is not None
    attempts = next(item for item in detail["journey"] if item["key"] == "professional_attempts")
    assert attempts["label"] == "Intentos profesionales registrados"
    assert {item["receipt_authentication"]["status"] for item in attempts["attempts"]} == {
        "authenticated", "unavailable"
    }


def test_packaged_asset_is_used_when_checkout_asset_is_absent(
    tmp_path: Path, monkeypatch
) -> None:
    package_asset = tmp_path / "page.js"
    package_asset.write_text("export {};", encoding="utf-8")
    monkeypatch.setattr(
        final_results_report,
        "_asset_paths",
        lambda _name: (tmp_path / "missing.js", package_asset),
    )
    assert final_results_report.report_asset("page.js") == "export {};"


def test_report_routes_aggregate_explicit_readonly_sources_and_preserve_root_endpoints(
    tmp_path: Path, monkeypatch
) -> None:
    import hashlib
    import sqlite3

    from rtb.api import routes
    from rtb.storage.schema import latest_version

    root = tmp_path / "root.db"
    pilot = tmp_path / "pilot.db"
    scoped = tmp_path / "scoped.db"
    _seed_catalog(root)
    _seed_catalog(pilot)
    _seed_catalog(scoped)
    # Make the pagination tie intentional: only candidate/source may order it.
    for database in (root, pilot):
        tie_conn = sqlite3.connect(database)
        tie_conn.execute("UPDATE oos_results SET recorded_at_utc='2024-02-02T00:00:00Z'")
        tie_conn.commit()
        tie_conn.close()
    non_sqlite = tmp_path / "not-sqlite.db"
    non_sqlite.write_text("not sqlite", encoding="utf-8")
    no_schema = tmp_path / "no-schema.db"
    no_schema_conn = sqlite3.connect(no_schema)
    no_schema_conn.execute("CREATE TABLE foreign_table (id INTEGER)")
    no_schema_conn.close()
    incompatible = tmp_path / "incompatible.db"
    _seed_catalog(incompatible)
    incompatible_conn = sqlite3.connect(incompatible)
    incompatible_conn.execute(f"PRAGMA user_version={latest_version() - 1}")
    incompatible_conn.close()
    config = tmp_path / "sources.json"
    config.write_text(
        json.dumps({
            "schema_version": 1,
            "sources": [
                {"id": "operational", "label": "Operational", "database": "api"},
                {"id": "pilot", "label": "Pilot", "database": "pilot.db"},
                {"id": "missing", "label": "Missing", "database": "missing.db"},
                {"id": "non-sqlite", "label": "Non SQLite", "database": "not-sqlite.db"},
                {"id": "no-schema", "label": "No schema", "database": "no-schema.db"},
                {"id": "incompatible", "label": "Incompatible", "database": "incompatible.db"},
                {"id": "bad-scope", "label": "Bad scope", "database": "scoped.db",
                 "campaign_id": "missing-campaign"},
            ],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(routes.final_results, "_REPO_ROOT", tmp_path)
    app = create_app(
        ApiSettings(
            db_path=root,
            registry_path=tmp_path / "terminals.yaml",
            final_results_sources_path=config,
        )
    )
    before = {path: hashlib.sha256(path.read_bytes()).digest() for path in (root, pilot, scoped)}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        catalogue = client.get("/final-results-report")
        assert catalogue.status_code == 200
        payload = catalogue.json()
        assert payload["total"] == 4
        assert payload["counters"] == {"approved": 2, "rejected": 2, "positive_inconclusive": 0, "total": 4}
        assert payload["groups"] == [
            {"symbol": "EURUSD", "timeframe": "H1", "count": 2},
            {"symbol": "GBPUSD", "timeframe": "M15", "count": 2},
        ]
        assert {item["result_key"] for item in payload["items"]} == {
            "operational:cand_approved", "operational:candidate-rejected",
            "pilot:cand_approved", "pilot:candidate-rejected",
        }
        tied_page = client.get("/final-results-report?limit=2&offset=1").json()["items"]
        assert [item["result_key"] for item in tied_page] == [
            "pilot:cand_approved", "operational:candidate-rejected",
        ]
        assert {item["source"]["label"] for item in payload["items"]} == {"Operational", "Pilot"}
        symbol_page = client.get("/final-results-report?symbol=EURUSD&limit=1&offset=1")
        assert symbol_page.json()["total"] == 2
        assert client.get("/final-results-report?timeframe=H1").json()["total"] == 2
        campaign_id = next(
            item["campaign_id"] for item in payload["items"] if item["symbol"] == "EURUSD"
        )
        assert client.get(f"/final-results-report?campaign_id={campaign_id}").json()["total"] == 2
        assert client.get("/final-results-report?verdict=rejected").json()["total"] == 2
        assert client.get("/final-results-report?search=cand_approved").json()["total"] == 2
        page = client.get("/final-results-report?limit=1&offset=1").json()["items"]
        assert page == client.get("/final-results-report?limit=1&offset=1").json()["items"]
        detail = client.get("/final-results-report/sources/pilot/cand_approved")
        assert detail.status_code == 200
        assert detail.json()["source"]["label"] == "Pilot"
        assert client.get("/final-results-report/sources/unknown/cand_approved").status_code == 404
        path_like = client.get("/final-results-report/sources/%2e%2e%2froot.db/cand_approved")
        assert path_like.status_code == 404
        assert client.get("/final-results").json()["total"] == 2
        coverage = {item["source_id"]: item for item in payload["source_coverage"]}
        unavailable_causes = {
            key: coverage[key]["cause"]
            for key in coverage
            if key not in {"operational", "pilot"}
        }
        assert unavailable_causes == {
            "missing": "missing", "non-sqlite": "not_sqlite", "no-schema": "missing_schema",
            "incompatible": "incompatible_schema", "bad-scope": "missing_campaign",
        }
    assert {path: hashlib.sha256(path.read_bytes()).digest() for path in before} == before


def test_detail_projects_structured_frc03_evidence_fields(tmp_path: Path) -> None:
    import sqlite3

    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        candidate_id, campaign_id = conn.execute(
            "SELECT id,campaign_id FROM candidates WHERE candidate_id='cand_approved'"
        ).fetchone()
        for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name IN "
            "('optimization_results','sensitivity_results','walk_forward_results',"
            "'monte_carlo_results','strategy_designs','professional_stage_attempts')"
        ):
            conn.execute(f"DROP TRIGGER {name}")
        for table in (
            "optimization_results", "sensitivity_results", "walk_forward_results", "monte_carlo_results"
        ):
            conn.execute(f"DELETE FROM {table} WHERE candidate_id=?", (candidate_id,))
        conn.execute(
            "INSERT INTO optimization_results VALUES (NULL,?,2,'{\"period\":20}',"
            "'{bad','[]','[1.2]', 'net_profit',0,'{\"period\":20}',1.2,"
            "'2020-01-01','2020-06-30',1,'2024-02-03T00:00:00Z')",
            (candidate_id,),
        )
        conn.execute(
            "INSERT INTO sensitivity_results VALUES (NULL,?,'{bad','[]','{bad',0.5,"
            "12.0,'2020-01-01','2020-06-30',1,'2024-02-03T00:00:00Z')",
            (candidate_id,),
        )
        conn.execute(
            "INSERT INTO walk_forward_results "
            "(candidate_id,fold_windows_json,fold_metrics_json,profitable_fold_fraction,"
            "max_fold_profit_share,passed,recorded_at_utc,provenance_json,provenance_sha256) "
            "VALUES (?,'[]','{bad',0.5,0.75,1,'2024-02-03T00:00:00Z','{bad',?)",
            (candidate_id, "a" * 64),
        )
        backtest_id = conn.execute(
            "SELECT backtest_id FROM oos_results WHERE candidate_id=?", (candidate_id,)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO monte_carlo_results VALUES (NULL,?,?,1,5.0,'{bad',"
            "'2024-02-03T00:00:00Z')",
            (candidate_id, backtest_id),
        )
        conn.execute(
            "INSERT INTO strategy_designs "
            "(design_id,campaign_id,design_json,status,candidate_id,code_sha256,created_at_utc) "
            "VALUES ('design-projection',?,'{\"behavior\":{\"entry_description\":\"enter\"}}',"
            "'GENERATED',? ,?, '2024-01-01T00:00:00Z')",
            (campaign_id, candidate_id, "b" * 64),
        )
        conn.execute(
            "INSERT INTO professional_stage_attempts "
            "(attempt_id,candidate_id,stage,ordinal,state,identity_json,dispatched_at_utc,"
            "shortlist_position,retry_ordinal) VALUES (?,?, 'sensitivity', 9, 'DISPATCHED', "
            "'{}', '2024-02-03T00:00:00Z', 1, 1)",
            ("c" * 64, candidate_id),
        )
        detail = report_projection.get_report_detail(conn, "cand_approved")

    assert detail is not None
    metrics = detail["final_oos"]["metrics"]
    assert metrics == {
        "total_net_profit": 25.0, "gross_profit": 40.0, "gross_loss": -15.0,
        "profit_factor": 1.5, "return_to_max_drawdown": 5.0, "max_drawdown": 5.0,
        "max_drawdown_percent": 2.5, "total_trades": 12, "expected_payoff": 2.0,
        "final_balance": None,
    }
    journey = {row["key"]: row for row in detail["journey"]}
    optimization = journey["optimization"]["passes"][-1]
    assert optimization["base_params_json"]["value"] == {"period": 20}
    assert optimization["grid_points_json"]["available"] is False
    assert optimization["scores_json"]["value"] == [1.2]
    assert journey["sensitivity"]["base_params_json"]["available"] is False
    assert journey["classic_walk_forward"]["provenance_json"]["available"] is False
    assert journey["classic_walk_forward"]["provenance_sha256"] == "a" * 64
    assert journey["monte_carlo"]["result_json"]["available"] is False
    behavior = detail["design"]["behavior"]
    assert behavior["entry_description"]["value"] == "enter"
    assert behavior["exit_description"]["available"] is False
    assert "source" not in detail["design"]
    professional_attempts = journey["professional_attempts"]
    assert professional_attempts["label"] == "Intentos profesionales registrados"
    attempt = next(row for row in professional_attempts["attempts"] if row["stage"] == "sensitivity")
    assert attempt["shortlist_position"] == 1
    assert attempt["receipt_authentication"]["status"] == "unavailable"


def test_zero_drawdown_ratio_stays_undefined_not_infinite(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    payload = _client(database, tmp_path).get("/final-results/candidate-rejected").json()

    # The fixture's max drawdown is exactly zero. The existing JSON contract
    # represents the ratio as null rather than inventing infinity.
    assert payload["return_to_max_drawdown"] is None


def test_negative_persisted_drawdown_keeps_raw_evidence_and_hides_ratio_on_read_only_get(
    tmp_path: Path,
) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        backtest_id = conn.execute(
            "SELECT backtest_id FROM oos_results WHERE candidate_id=("
            "SELECT id FROM candidates WHERE candidate_id='cand_approved')"
        ).fetchone()[0]
        for (trigger,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='backtests'"
        ):
            conn.execute(f'DROP TRIGGER "{trigger}"')
        conn.execute("UPDATE backtests SET max_drawdown=-5.0 WHERE id=?", (backtest_id,))
    before = database.read_bytes()

    response = _client(database, tmp_path).get("/final-results-report/cand_approved")

    assert response.status_code == 200
    run = response.json()["final_oos"]
    assert run["metrics"]["max_drawdown"] == -5.0
    assert run["metrics"]["return_to_max_drawdown"] is None
    assert run["authentication"]["status"] == "recorded_only"
    assert database.read_bytes() == before


def test_final_results_ratio_controls_remain_truthful_for_valid_zero_missing_and_nonfinite_drawdown(
    tmp_path: Path,
) -> None:
    for value, expected in ((5.0, 5.0), (0.0, None), (None, None), (float("inf"), None)):
        database = tmp_path / f"catalog-{value}.db"
        _seed_catalog(database)
        with sqlite3.connect(database) as conn:
            backtest_id = conn.execute(
                "SELECT backtest_id FROM oos_results WHERE candidate_id=("
                "SELECT id FROM candidates WHERE candidate_id='cand_approved')"
            ).fetchone()[0]
            for (trigger,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='backtests'"
            ):
                conn.execute(f'DROP TRIGGER "{trigger}"')
            conn.execute("UPDATE backtests SET max_drawdown=? WHERE id=?", (value, backtest_id))

        response = _client(database, tmp_path).get("/final-results-report/cand_approved")

        assert response.status_code == 200
        metrics = response.json()["final_oos"]["metrics"]
        assert metrics["max_drawdown"] is None if value is None or value == float("inf") else metrics["max_drawdown"] == value
        assert metrics["return_to_max_drawdown"] == expected


def test_schema_v2_auto_discovery_exposes_terminal_results_and_source_detail(
    tmp_path: Path, monkeypatch
) -> None:
    from rtb.api import routes

    operational = tmp_path / "research.db"
    pilot = tmp_path / "backend" / "var" / "pilots" / "opaque-directory" / "pilot.db"
    pilot.parent.mkdir(parents=True)
    _seed_catalog(operational)
    _seed_catalog(pilot)
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({
        "schema_version": 2,
        "sources": [{"id": "operational", "label": "Operational", "database": "api"}],
        "discovery_roots": [{"root": "backend/var/pilots", "database": "pilot.db"}],
    }), encoding="utf-8")
    monkeypatch.setattr(routes.final_results, "_REPO_ROOT", tmp_path)
    client = TestClient(create_app(ApiSettings(
        db_path=operational,
        registry_path=tmp_path / "terminals.yaml",
        final_results_sources_path=registry,
    )), base_url="http://127.0.0.1")

    payload = client.get("/final-results-report").json()
    discovered = next(item for item in payload["items"] if item["source"]["label"].endswith("opaque-directory"))
    assert payload["total"] == 4
    assert discovered["verdict"] in {"approved", "rejected"}
    assert client.get(discovered["detail_url"]).status_code == 200
    assert client.get("/final-results").json()["total"] == 2


def test_schema_v2_signals_are_not_lost_from_design_behavior() -> None:
    design = {
        "schema_version": 2,
        "behavior": "Original behavior prose",
        "signals": {"entry_description": "Original entry", "exit_description": "Original exit"},
        "risk": {"mode": "fixed_cash_risk", "risk_per_trade": 50},
    }
    assert report_projection._design_field(design, "entry_description")["value"] == "Original entry"
    assert report_projection._design_field(design, "exit_description")["value"] == "Original exit"
    assert report_projection._design_field(design, "risk")["value"] == design["risk"]


def test_identity_bound_historical_report_is_source_scoped_read_only_and_json_safe(tmp_path: Path, monkeypatch) -> None:
    import sqlite3

    from rtb.api.routes import final_results as routes

    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        candidate_id, campaign_db_id = conn.execute("SELECT id,campaign_id FROM candidates WHERE candidate_id='cand_approved'").fetchone()
        # Assemble historical projection evidence in this disposable terminal fixture.
        for trigger in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='strategy_designs'").fetchall():
            conn.execute(f'DROP TRIGGER "{trigger[0]}"')
        conn.execute("INSERT INTO strategy_designs (design_id,campaign_id,design_json,status,candidate_id,code_sha256,created_at_utc) VALUES ('historical-design',?,'{}','GENERATED',?,?,'2024-01-01T00:00:00Z')", (campaign_db_id, candidate_id, "b" * 64))
        identity = report_projection.get_report_detail(conn, "cand_approved")["identity"]
    root = tmp_path / "artifacts"
    target = root / "reports" / "cand_approved" / "in-sample-one.html"
    target.parent.mkdir(parents=True)
    data = {"identity": {"candidate_id": "cand_approved", "campaign_id": "camp_approved", "design_id": "historical-design", "code_sha256": "b" * 64, "symbol": identity["symbol"], "period": identity["timeframe"], "stage": "in-sample", "window_from": "2020-01-01", "window_to": "2021-01-01", "deposit": 100000}, "summary": {"net_profit": 155.3, "trade_count": 130, "max_drawdown": 215.1, "final_balance": 100155.3}, "curve": [["2020-01-01 00:00:00", 100000, 0], ["2021-01-01 00:00:00", 100155.3, 0]]}
    def persist(value: str) -> None:
        target.write_text('<script id="report-data" type="application/json">' + value + '</script>', encoding="utf-8")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"schema_version": 1, "sources": [{"id": "operational", "label": "Operational", "database": "api", "artifact_root": "artifacts"}]}), encoding="utf-8")
    monkeypatch.setattr(routes, "_REPO_ROOT", tmp_path)
    client = TestClient(create_app(ApiSettings(db_path=database, registry_path=tmp_path / "terminals.yaml", final_results_sources_path=registry)), base_url="http://127.0.0.1")
    before = database.read_bytes()
    persist(json.dumps(data))
    response = client.get("/final-results-report/sources/operational/cand_approved")
    assert response.status_code == 200
    payload = response.json()
    assert client.get("/final-results-report/cand_approved").json()["selected_is"] == payload["selected_is"]
    assert payload["selected_is"]["metrics"]["total_net_profit"] == 155.3
    assert payload["selected_is"]["capital"]["initial"] == 100000
    assert payload["selected_is"]["model"] is None
    assert payload["selected_model4_is"]["available"] is False
    from rtb.report_archive_binding import encode_binding, make_binding

    sibling = target.with_name("in-sample-zero.html")
    sibling.write_text('<script id="report-data">{broken}</script>', encoding="utf-8")
    sibling_identity = dict(data["identity"], design_id="foreign-design")
    binding = make_binding(root / "reports", sibling, sibling.read_bytes(), sibling_identity)
    sidecar = sibling.with_suffix(".identity.json")
    sidecar.write_text(encode_binding(binding), encoding="utf-8")
    assert client.get("/final-results-report/sources/operational/cand_approved").json()["selected_is"]["available"] is True
    sidecar.write_bytes(b"{bad binding}")
    assert client.get("/final-results-report/sources/operational/cand_approved").json()["selected_is"]["available"] is False
    sibling.unlink()
    sidecar.unlink()
    for corrupted in ["1e309", "9" * 400, "NaN"]:
        persist(json.dumps(data).replace('"deposit": 100000', '"deposit": ' + corrupted))
        response = client.get("/final-results-report/sources/operational/cand_approved")
        assert response.status_code == 200
        if corrupted == "NaN":
            assert response.json()["selected_is"]["available"] is True
            assert response.json()["selected_is"]["capital"]["source"] == "first_recorded_curve_sample"
        else:
            assert response.json()["selected_is"]["available"] is False
        assert client.get("/final-results-report").json()["total"] == 2
    assert database.read_bytes() == before


def _multi_source_registry(tmp_path: Path, scoped_campaign_id: str) -> Path:
    config = tmp_path / "sources.json"
    config.write_text(
        json.dumps({
            "schema_version": 1,
            "sources": [
                {"id": "operational", "label": "Operational", "database": "api"},
                {"id": "pilot", "label": "Pilot", "database": "pilot.db"},
                {"id": "missing", "label": "Missing", "database": "missing.db"},
                {"id": "non-sqlite", "label": "Non SQLite", "database": "not-sqlite.db"},
                {"id": "bad-scope", "label": "Bad scope", "database": "scoped.db",
                 "campaign_id": scoped_campaign_id},
            ],
        }),
        encoding="utf-8",
    )
    return config


def test_api_projects_both_actual_captured_archives_through_readonly_get(
    tmp_path: Path, monkeypatch
) -> None:
    """The unchanged production identity wiring finds both captured archives."""
    import hashlib

    from rtb.api import routes

    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    captures = {
        "in-sample": json.loads((Path(__file__).parent / "fixtures" / "historical_metrics" / "captured-is-report-data.json").read_text(encoding="utf-8")),
        "out-of-sample": json.loads((Path(__file__).parent / "fixtures" / "historical_metrics" / "captured-oos-report-data.json").read_text(encoding="utf-8")),
    }
    actual_candidate = captures["in-sample"]["identity"]["candidate_id"]
    actual_campaign = captures["in-sample"]["identity"]["campaign_id"]
    actual_design = captures["in-sample"]["identity"]["design_id"]
    actual_code = captures["in-sample"]["identity"]["code_sha256"]
    import sqlite3

    with sqlite3.connect(database) as conn:
        candidate_db_id, campaign_db_id, strategy_id = conn.execute(
            "SELECT c.id,c.campaign_id,c.lineage_strategy_id FROM candidates c WHERE c.candidate_id='cand_approved'"
        ).fetchone()
        for table in ("campaigns", "candidates", "backtests"):
            for (trigger,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,)
            ).fetchall():
                conn.execute(f'DROP TRIGGER "{trigger}"')
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("UPDATE campaigns SET campaign_id=?, train_start_utc=?, train_end_utc=?, oos_start_utc=?, oos_end_utc=? WHERE id=?", (actual_campaign, "2018-01-01T00:00:00", "2023-12-31T23:59:59", "2024-01-01T00:00:00", "2026-08-04T23:59:59", campaign_db_id))
        conn.execute("UPDATE candidates SET candidate_id=? WHERE id=?", (actual_candidate, candidate_db_id))
        conn.execute("UPDATE backtests SET symbol='XAUUSD', timeframe='H4' WHERE strategy_id=?", (strategy_id,))
        for (trigger,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='strategy_designs'"
        ).fetchall():
            conn.execute(f'DROP TRIGGER "{trigger}"')
        conn.execute("INSERT INTO strategy_designs (design_id,campaign_id,design_json,status,candidate_id,code_sha256,created_at_utc) VALUES (?,?,?, 'GENERATED',?,?, '2024-01-01T00:00:00Z')", (actual_design, campaign_db_id, '{}', actual_candidate and candidate_db_id, actual_code))
        conn.commit()
    fixture_root = Path(__file__).parent / "fixtures" / "historical_metrics" / "actual-reports" / "reports" / actual_candidate
    artifact_root = tmp_path / "artifacts"
    report_root = artifact_root / "reports" / actual_candidate
    report_root.mkdir(parents=True)
    for name in ("in-sample-20260805-035944.html", "out-of-sample-20260805-040137.html"):
        shutil.copyfile(fixture_root / name, report_root / name)
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"schema_version": 1, "sources": [{"id": "operational", "label": "Operational", "database": "api", "artifact_root": "artifacts"}]}), encoding="utf-8")
    monkeypatch.setattr(routes.final_results, "_REPO_ROOT", tmp_path)
    before = hashlib.sha256(database.read_bytes()).digest()
    client = TestClient(create_app(ApiSettings(db_path=database, registry_path=tmp_path / "terminals.yaml", final_results_sources_path=registry)), base_url="http://127.0.0.1")
    response = client.get(f"/final-results-report/sources/operational/{actual_candidate}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["candidate_id"] == actual_candidate
    assert body["historical_reported_is"]["kind"] == "historical_reported_is"
    assert body["historical_reported_oos"]["kind"] == "historical_reported_oos"
    assert body["historical_reported_is"]["metrics"]["total_net_profit"] == 3046.61
    assert body["historical_reported_oos"]["metrics"]["total_net_profit"] == 3038.87
    assert body["historical_reported_is"]["artifact_provenance"]["identity"] == captures["in-sample"]["identity"]
    assert body["historical_reported_oos"]["artifact_provenance"]["identity"] == captures["out-of-sample"]["identity"]
    assert body["historical_reported_is"]["window"]["to_utc"] == "2023-12-31"
    assert body["historical_reported_oos"]["window"]["to_utc"] == "2026-08-04"
    output = os.environ.get("RTB_CAPTURED_API_DTO_OUTPUT")
    if output:
        source_documents = []
        for stage, name in (("in-sample", "in-sample-20260805-035944.html"), ("out-of-sample", "out-of-sample-20260805-040137.html")):
            source_path = fixture_root / name
            source_documents.append({
                "stage": stage,
                "filename": name,
                "sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
                "identity": captures[stage]["identity"],
            })
        dto = {
            "schema_id": "rtb.final-results.captured-api-dto",
            "schema_version": 1,
            "source_documents": source_documents,
            "source_identity": {
                "candidate_id": actual_candidate,
                "campaign_id": actual_campaign,
                "design_id": actual_design,
                "code_sha256": actual_code,
            },
            "dto_sha256": hashlib.sha256(
                json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest(),
            "dto": body,
        }
        Path(output).write_text(json.dumps(dto, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    else:
        artifact_path = Path(__file__).parent / "fixtures" / "historical_metrics" / "captured-api-dto.json"
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        schema = json.loads((artifact_path.parent / "captured-api-dto.schema.json").read_text(encoding="utf-8"))
        assert artifact["schema_id"] == schema["$id"] == "rtb.final-results.captured-api-dto"
        assert artifact["schema_version"] == schema["properties"]["schema_version"]["const"] == 1
        assert artifact["source_identity"] == {
            "candidate_id": actual_candidate,
            "campaign_id": actual_campaign,
            "design_id": actual_design,
            "code_sha256": actual_code,
        }
        for document in artifact["source_documents"]:
            stage = document["stage"]
            source_path = fixture_root / document["filename"]
            assert document["identity"] == captures[stage]["identity"]
            assert document["sha256"] == hashlib.sha256(source_path.read_bytes()).hexdigest()
        def captured_shape(value):
            # Preserve the immutable capture exactly; validate additive projections
            # separately before comparing the original response shape.
            if isinstance(value, dict):
                if "recorded_detail" in value:
                    scalar = value["recorded_detail"]
                    assert scalar["source"] == "persisted_backtest_scalars"
                    assert scalar["backtest_id"] == value["backtest_id"]
                    values = {item["field"]: item for item in scalar["summary"]["values"]}
                    assert values["net_profit"]["value"] == value["metrics"]["total_net_profit"]
                    assert values["native_total_trades"]["value"] == value["metrics"]["total_trades"]
                if "opened_operations" in value:
                    # These captures retain closing rows, not opening-lifecycle proof.
                    assert value["opened_operations"]["status"] == "unavailable"
                    assert value["opened_operations"]["value"] is None
                if "trade_ledger" in value:
                    assert value["trade_ledger"]["status"] == "unavailable"
                    assert value["trade_ledger"]["reason"]
                additive = {"recorded_detail", "opened_operations", "oos_outcome", "oos_sample_advisory", "trade_metrics", "trade_ledger"}
                if "clock" in value and (
                    value.get("kind") == "realized_balance"
                    or {"initial", "at_utc"} <= value.keys()
                ):
                    assert value["clock"] == "broker_server_naive_unknown_offset"
                    additive.add("clock")
                if value.get("key") == "optimization":
                    assert value["funnel_search_cost"] is None
                    additive.add("funnel_search_cost")
                    # Additive family search-cost projection (feature
                    # family-search-cost): informational only, old fields intact.
                    assert value["family_search_cost"]["source"] == "strategy-family"
                    additive.add("family_search_cost")
                if value.get("key") == "monte_carlo":
                    # T4.2 additive projection: these archives predate the stored
                    # distribution, so it reads as not recorded -- never recomputed.
                    if value.get("available"):
                        assert value["distribution"] == {"status": "not_recorded", "value": None}
                        assert value["risk_policy"]["status"] in {"declared", "not_declared", "not_recorded"}
                    additive |= {"distribution", "risk_policy"}
                return {key: captured_shape(item) for key, item in value.items()
                        if key not in additive}
            return [captured_shape(item) for item in value] if isinstance(value, list) else value

        historical = captured_shape(body)
        assert artifact["dto"] == historical
        assert artifact["dto_sha256"] == hashlib.sha256(
            json.dumps(historical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_source_scoped_typed_detail_is_confined_and_keeps_operational_endpoints(
    tmp_path: Path, monkeypatch
) -> None:
    """The typed source route resolves ONE declared source and nothing else."""
    import hashlib
    import sqlite3

    from rtb.api import routes

    root = tmp_path / "root.db"
    pilot = tmp_path / "pilot.db"
    scoped = tmp_path / "scoped.db"
    for database in (root, pilot, scoped):
        _seed_catalog(database)
    with sqlite3.connect(scoped) as conn:
        scoped_campaign = conn.execute(
            "SELECT ca.campaign_id FROM candidates c JOIN campaigns ca ON ca.id=c.campaign_id "
            "WHERE c.candidate_id='candidate-rejected'"
        ).fetchone()[0]
    (tmp_path / "not-sqlite.db").write_text("not sqlite", encoding="utf-8")
    config = _multi_source_registry(tmp_path, scoped_campaign)
    monkeypatch.setattr(routes.final_results, "_REPO_ROOT", tmp_path)
    app = create_app(ApiSettings(
        db_path=root,
        registry_path=tmp_path / "terminals.yaml",
        final_results_sources_path=config,
    ))
    before = {path: hashlib.sha256(path.read_bytes()).digest() for path in (root, pilot, scoped)}
    with TestClient(app, base_url="http://127.0.0.1") as client:
        operational = client.get("/final-results/sources/operational/cand_approved")
        from_pilot = client.get("/final-results/sources/pilot/cand_approved")

        assert operational.status_code == 200, operational.text
        assert from_pilot.status_code == 200, from_pilot.text
        # The projection is the EXISTING typed operational detail contract.
        assert operational.json() == client.get("/final-results/cand_approved").json()
        assert set(operational.json()) == {
            "candidate_id", "campaign_id", "verdict", "completion", "evidence_integrity",
            "final_oos_recorded_at_utc", "strategy_id", "strategy_version", "symbol",
            "timeframe", "total_net_profit", "profit_factor", "return_to_max_drawdown",
            "max_drawdown", "max_drawdown_percent", "total_trades", "final_oos_metrics",
            "artifacts", "oos_outcome", "oos_sample_advisory", "demo_package", "trade_metrics",
        }
        # Collision: one candidate id in two sources stays two distinct results.
        assert operational.json()["candidate_id"] == "cand_approved"
        assert from_pilot.json()["candidate_id"] == "cand_approved"
        assert from_pilot.json()["strategy_id"] == operational.json()["strategy_id"]

        # Fail closed: unknown source, unavailable sources, out-of-scope
        # campaign, missing candidate, traversal-shaped source id.
        for route in (
            "/final-results/sources/unknown/cand_approved",
            "/final-results/sources/missing/cand_approved",
            "/final-results/sources/non-sqlite/cand_approved",
            "/final-results/sources/bad-scope/cand_approved",
            "/final-results/sources/pilot/candidate-early",
            "/final-results/sources/%2e%2e%2froot.db/cand_approved",
        ):
            assert client.get(route).status_code == 404, route
        # The bad-scope source still serves the campaign it declares.
        assert client.get(
            "/final-results/sources/bad-scope/candidate-rejected"
        ).status_code == 200

        # Operational-only endpoints stay operational-only and unchanged.
        assert client.get("/final-results").json()["total"] == 2
        assert client.get("/final-results-report").json()["total"] == 5
    assert {path: hashlib.sha256(path.read_bytes()).digest() for path in before} == before


def test_source_scoped_typed_detail_refuses_every_unusable_source(
    tmp_path: Path, monkeypatch
) -> None:
    """Triangulation: each unusable source class stays a closed refusal."""
    import hashlib
    import sqlite3

    from rtb.api import routes
    from rtb.storage.schema import latest_version

    root = tmp_path / "root.db"
    _seed_catalog(root)
    (tmp_path / "not-sqlite.db").write_text("SQLite format 3\x00not really", encoding="utf-8")
    no_schema = sqlite3.connect(tmp_path / "no-schema.db")
    no_schema.execute("CREATE TABLE foreign_table (id INTEGER)")
    no_schema.close()
    incompatible = tmp_path / "incompatible.db"
    _seed_catalog(incompatible)
    with sqlite3.connect(incompatible) as conn:
        conn.execute(f"PRAGMA user_version={latest_version() - 1}")
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"SQLite format 3\x00" + b"\x00" * 128)
    config = tmp_path / "sources.json"
    config.write_text(
        json.dumps({
            "schema_version": 1,
            "sources": [
                {"id": "operational", "label": "Operational", "database": "api"},
                {"id": "missing", "label": "Missing", "database": "missing.db"},
                {"id": "not-sqlite", "label": "Non SQLite", "database": "not-sqlite.db"},
                {"id": "no-schema", "label": "No schema", "database": "no-schema.db"},
                {"id": "incompatible", "label": "Incompatible", "database": "incompatible.db"},
                {"id": "corrupt", "label": "Corrupt", "database": "corrupt.db"},
            ],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(routes.final_results, "_REPO_ROOT", tmp_path)
    app = create_app(ApiSettings(
        db_path=root,
        registry_path=tmp_path / "terminals.yaml",
        final_results_sources_path=config,
    ))
    before = hashlib.sha256(root.read_bytes()).digest()
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/final-results/sources/operational/cand_approved").status_code == 200
        for source_id in ("missing", "not-sqlite", "no-schema", "incompatible", "corrupt"):
            refused = client.get(f"/final-results/sources/{source_id}/cand_approved")
            assert refused.status_code == 404, source_id
            assert refused.json() == {"detail": "completed final evaluation not found"}
        # A refused source never weakens the operational route.
        assert client.get("/final-results/cand_approved").status_code == 200
    assert hashlib.sha256(root.read_bytes()).digest() == before


class _SqliteModuleProxy:
    """`final_results_report`'s `sqlite3` reference with an injectable `connect`.

    Patching the module attribute rather than the global `sqlite3.connect`
    keeps the injection inside the module under test; every other symbol
    (`DatabaseError`, `OperationalError`, ...) still reaches the real module,
    so the except clauses under test keep their real exception types.
    """

    def __init__(self, connect: object) -> None:
        self.connect = connect

    def __getattr__(self, name: str) -> object:
        return getattr(sqlite3, name)


class _Row:
    def __init__(self, value: object) -> None:
        self._value = value

    def fetchone(self) -> object:
        return self._value


class _TrackedConnection:
    """A real read-only connection with a counted close and injectable faults.

    `fail_on` injects the three post-connect failure classes that used to leak:
    the `query_only` pragma, the schema probe query, and the `user_version`
    conversion. `probe` forces the schema-state answers instead.
    """

    def __init__(
        self,
        real: sqlite3.Connection,
        *,
        fail_on: str | None = None,
        probe: str | None = None,
    ) -> None:
        self._real = real
        self._fail_on = fail_on
        self._probe = probe
        self.close_calls = 0

    def execute(self, statement: str, *args: object) -> object:
        if self._fail_on == "pragma" and statement == "PRAGMA query_only=ON":
            raise sqlite3.OperationalError("injected pragma failure")
        if self._fail_on == "query" and statement.startswith("SELECT 1 FROM sqlite_master"):
            raise sqlite3.DatabaseError("injected query failure")
        if statement == "PRAGMA user_version":
            if self._fail_on == "conversion":
                return _Row(("not-an-integer",))
            if self._probe == "incompatible_schema":
                return _Row((latest_version() - 1,))
        if self._probe == "missing_schema" and statement.startswith(
            "SELECT 1 FROM sqlite_master"
        ):
            return _Row(None)
        return self._real.execute(statement, *args)

    def close(self) -> None:
        self.close_calls += 1
        self._real.close()


def test_readonly_source_closes_the_connection_on_every_post_connect_failure(
    tmp_path: Path, monkeypatch
) -> None:
    """A refused source must never leak its handle, whatever refused it."""
    database = tmp_path / "root.db"
    _seed_catalog(database)
    source = FinalResultsSource("operational", "Operational", database, None)
    uri = f"{database.resolve().as_uri()}?mode=ro"

    def open_tracked(*, fail_on: str | None = None) -> _TrackedConnection:
        tracked = _TrackedConnection(sqlite3.connect(uri, uri=True), fail_on=fail_on)
        monkeypatch.setattr(
            report_projection, "sqlite3", _SqliteModuleProxy(lambda *args, **kwargs: tracked)
        )
        return tracked

    for fail_on, expected in (
        ("pragma", sqlite3.OperationalError),
        ("query", sqlite3.DatabaseError),
        ("conversion", ValueError),
    ):
        tracked = open_tracked(fail_on=fail_on)
        with pytest.raises(expected):
            report_projection._readonly_source(source)
        assert tracked.close_calls == 1, fail_on

    # Success hands the connection over: exactly one close, owned by the caller.
    tracked = open_tracked()
    connection = report_projection._readonly_source(source)
    assert tracked.close_calls == 0
    connection.close()
    assert tracked.close_calls == 1


def test_readonly_source_preserves_declared_causes_and_never_connects_before_them(
    tmp_path: Path, monkeypatch
) -> None:
    """The refusal causes are unchanged, and a non-SQLite path is never opened."""
    database = tmp_path / "root.db"
    _seed_catalog(database)
    uri = f"{database.resolve().as_uri()}?mode=ro"
    connects: list[object] = []

    def open_probed(*, probe: str | None = None) -> _TrackedConnection:
        tracked = _TrackedConnection(sqlite3.connect(uri, uri=True), probe=probe)

        def connect(*args: object, **kwargs: object) -> object:
            connects.append(args)
            return tracked

        monkeypatch.setattr(report_projection, "sqlite3", _SqliteModuleProxy(connect))
        return tracked

    raw = tmp_path / "raw.txt"
    raw.write_text("not sqlite", encoding="utf-8")
    for path, cause in (
        (tmp_path / "missing.db", "missing"),
        (raw, "not_sqlite"),
    ):
        with pytest.raises(report_projection._SourceUnavailable) as raised:
            report_projection._readonly_source(
                FinalResultsSource("probe", "Probe", path, None)
            )
        assert raised.value.cause == cause
    assert connects == []

    for probe, expected_cause, expected_schema in (
        ("missing_schema", "missing_schema", latest_version()),
        ("incompatible_schema", "incompatible_schema", latest_version() - 1),
        (None, "missing_campaign", latest_version()),
    ):
        tracked = open_probed(probe=probe)
        campaign_id = "absent-campaign" if expected_cause == "missing_campaign" else None
        with pytest.raises(report_projection._SourceUnavailable) as raised:
            report_projection._readonly_source(
                FinalResultsSource("probe", "Probe", database, campaign_id)
            )
        assert raised.value.cause == expected_cause
        assert raised.value.schema == expected_schema
        assert tracked.close_calls == 1


_PARITY_FIELDS = {
    "gross_profit": 60.0, "gross_loss": -10.0, "final_balance": 10042.0,
    "average_win": 30.0, "average_loss": -10.0,
    "extremes.average_net_win": 28.0, "extremes.average_net_loss": -7.0,
    "extremes.largest_win": 38.0, "extremes.largest_loss": -12.0,
    "max_drawdown": 250.0, "max_drawdown_percent": 0.25,
    "max_stagnation_days": 12.0, "extremes.max_win_streak": 1,
    "extremes.max_loss_streak": 2, "trade_count": 4, "deal_count": 8,
    "paired_win_count": 2, "extremes.net_win_rate_percent": 50.0,
    "extremes.average_hold_days": 3.0, "extremes.median_hold_days": 3.0,
}


def _parity_archive_client(
    tmp_path: Path, monkeypatch, verdict: str = "approved", tamper: str | None = None,
    *, profits: list[float] | None = None,
):
    """Disposable legacy SQL fixture; real archive admission stays unpatched."""
    import hashlib
    from dataclasses import replace
    from datetime import datetime
    from types import SimpleNamespace

    from rtb.api.routes import final_results as routes
    from tests.reporting_builders import build_report
    from tests.test_backtest_snapshot_selected_final import _f2_archived_report_bytes

    database = tmp_path / "parity.db"
    _seed_authenticated_detail(database, monkeypatch)
    report = build_report(
        [40.0, -10.0, 0.0, 20.0] if profits is None else profits,
        commission_per_leg=1.0, start=datetime(2024, 1, 2),
    )
    report = replace(report, opening_balance=10000.0,
                     deals=tuple(replace(d, balance=d.balance - 90000) for d in report.deals))
    reservation = SimpleNamespace(
        requested_window_from_utc="2024-01-01T00:00:00Z",
        requested_window_to_utc="2024-02-01T00:00:00Z",
        requested_period="H1", requested_parameters_json='{"period":20}',
    )
    if tamper == "ambiguous":
        report = replace(report, deals=(replace(report.deals[0], direction="unknown"), *report.deals[1:]))
    raw = _f2_archived_report_bytes(
        report, reservation=reservation, attempt_id=("9" if tamper == "attempt" else "1") * 64,
        window_shift_days=7 if tamper == "window" else 0,
    )
    if tamper == "parameters":
        raw = raw.decode("utf-16").replace("period=20", "period=21").encode("utf-16")
    elif tamper == "malformed":
        raw = b"not a native report"
    digest = hashlib.sha256(raw).hexdigest()
    target = tmp_path / "artifacts/tester_jobs/professional" / ("1" * 64) / "report.htm"
    target.parent.mkdir(parents=True)
    if tamper != "missing":
        target.write_bytes(raw + (b"changed" if tamper == "hash" else b""))
    with sqlite3.connect(database) as conn:
        cid, campaign = conn.execute("SELECT id,campaign_id FROM candidates WHERE candidate_id='cand_approved'").fetchone()
        conn.execute("DELETE FROM candidate_backtests WHERE candidate_id=? AND stage='winner-revalidation'", (cid,))
        receipt = json.loads(conn.execute("SELECT receipt_json FROM professional_stage_attempts WHERE stage='winner-revalidation'").fetchone()[0])
        receipt["report_sha256"] = digest
        encoded = json.dumps(receipt)
        outcome = json.dumps({"accepted": True, "status": "completed", "report_sha256": digest,
                              "net_profit": report.metrics.total_net_profit,
                              "total_trades": report.metrics.total_trades,
                              "max_drawdown": report.metrics.max_drawdown})
        conn.execute("UPDATE professional_stage_attempts SET receipt_json=?,receipt_sha256=?,outcome_json=? WHERE stage='winner-revalidation'", (encoded, hashlib.sha256(encoded.encode()).hexdigest(), outcome))
        # Like the existing legacy-catalog fixtures, seed only disposable SQL state;
        # production reader/authentication/archive functions are never patched here.
        for trigger in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='strategy_designs'").fetchall():
            conn.execute(f'DROP TRIGGER "{trigger[0]}"')
        conn.execute("INSERT INTO strategy_designs (design_id,campaign_id,design_json,status,candidate_id,code_sha256,created_at_utc) VALUES ('parity-design',?,?,'GENERATED',?,?,'2024-01-01T00:00:00Z')", (campaign, '{"market":{"symbol":"EURUSD"}}', cid, "d" * 64))
        if verdict == "rejected":
            conn.execute("UPDATE oos_results SET passed=0 WHERE candidate_id=?", (cid,))
            conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=?", (cid,))
    # sqlite context managers commit but do not close: finish fixture WAL writes
    # before byte-level GET purity assertions, not during later garbage collection.
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"schema_version": 1, "sources": [{"id": "operational", "label": "Operational", "database": "api", "artifact_root": "artifacts"}]}), encoding="utf-8")
    monkeypatch.setattr(routes, "_REPO_ROOT", tmp_path)
    client = TestClient(create_app(ApiSettings(db_path=database, registry_path=tmp_path / "terminals.yaml", final_results_sources_path=registry)), base_url="http://127.0.0.1")
    return client, database, target


@pytest.mark.parametrize("verdict", ["approved", "rejected"])
def test_api_archive_is_exposes_all_own_supporting_values_without_snapshot(
    tmp_path: Path, monkeypatch, verdict: str,
) -> None:
    client, database, target = _parity_archive_client(tmp_path, monkeypatch, verdict)
    before, archive_before = database.read_bytes(), target.read_bytes()
    url = "/final-results-report/sources/operational/cand_approved"
    first = client.get(url)
    assert first.status_code == 200
    payload = first.json()
    assert payload["verdict"] == verdict
    run = payload["selected_is"]
    assert run["backtest_id"] is None and run["snapshot"]["available"] is False
    assert run["curve_authentication"]["status"] == "authenticated"
    detail = run["archive_detail"]
    values = {item["field"]: item for item in detail["summary"]["values"]}
    values.update({m["identifier"]: m for g in detail["groups"] for m in g["metrics"]})
    assert set(_PARITY_FIELDS) <= values.keys()
    for field, expected in _PARITY_FIELDS.items():
        assert values[field]["status"] == "available", field
        assert values[field]["value"] == pytest.approx(expected), field
    assert values["average_win"]["count_basis"] == "winning_closing_deal_rows"
    assert values["extremes.average_net_win"]["count_basis"] == "winning_paired_net_slices"
    second = client.get(url)
    assert second.status_code == 200 and second.json() == payload
    assert second.json()["final_oos"] == payload["final_oos"]
    assert second.json()["historical_reported_oos"] == payload["historical_reported_oos"]
    assert database.read_bytes() == before and target.read_bytes() == archive_before


@pytest.mark.parametrize("tamper", ["hash", "attempt", "window", "parameters", "missing", "malformed"])
def test_api_archive_rich_detail_requires_its_own_admitted_bytes(tmp_path: Path, monkeypatch, tamper: str) -> None:
    client, database, target = _parity_archive_client(tmp_path, monkeypatch, tamper=tamper)
    before = database.read_bytes()
    archive_before = target.read_bytes() if target.exists() else None
    response = client.get("/final-results-report/sources/operational/cand_approved")
    assert response.status_code == 200
    payload = response.json()
    run = payload["selected_model4_is"]
    assert run["available"] is False
    assert not run.get("archive_detail")
    assert run.get("curve_authentication", {}).get("status") != "authenticated"
    assert run["snapshot"]["available"] is False
    assert payload["final_oos"]["available"] is True
    assert database.read_bytes() == before
    assert (target.read_bytes() if target.exists() else None) == archive_before


def test_api_ambiguous_archive_keeps_gross_summary_but_withholds_paired_values(tmp_path: Path, monkeypatch) -> None:
    client, database, _ = _parity_archive_client(tmp_path, monkeypatch, tamper="ambiguous")
    before = database.read_bytes()
    response = client.get("/final-results-report/sources/operational/cand_approved")
    assert response.status_code == 200
    run = response.json()["selected_is"]
    assert run["available"] is True
    detail = run["archive_detail"]
    assert detail["integrity"]["pairing_ok"] is False
    for metric in detail["groups"][0]["metrics"]:
        assert metric["status"] == "unavailable" and metric["value"] is None
        assert metric["reason"] == "ambiguous_pairing_attribution"
    summary = {m["field"]: m for m in detail["summary"]["values"]}
    assert summary["average_win"]["value"] == 30.0
    assert summary["average_win"]["count_basis"] == "winning_closing_deal_rows"
    assert run["snapshot"]["available"] is False and database.read_bytes() == before



def _parity_file_hashes(database: Path, archive: Path) -> tuple[str | None, ...]:
    import hashlib

    return tuple(hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
                 for p in (database, archive))


def _parity_values(run: dict) -> dict[str, dict]:
    detail = run["archive_detail"]
    return {
        **{m["field"]: m for m in detail["summary"]["values"]},
        **{m["identifier"]: m for g in detail["groups"] for m in g["metrics"]},
    }


@pytest.mark.parametrize("verdict", ["approved", "rejected"])
def test_api_archive_keeps_gross_and_net_winning_populations_distinct(
    tmp_path: Path, monkeypatch, verdict: str,
) -> None:
    """Preserve the independent probe where one gross win loses after costs."""
    client, database, target = _parity_archive_client(
        tmp_path, monkeypatch, verdict, profits=[1.0, -10.0, 0.0, 20.0],
    )
    before = _parity_file_hashes(database, target)
    response = client.get("/final-results-report/sources/operational/cand_approved")
    assert response.status_code == 200
    payload = response.json()
    assert payload["verdict"] == verdict
    run = payload["selected_is"]
    assert run["snapshot"]["available"] is False
    values = _parity_values(run)
    for field, expected in {
        "average_win": 10.5, "average_loss": -10.0,
        "extremes.average_net_win": 18.0, "extremes.average_net_loss": -5.0,
        "paired_win_count": 1, "extremes.net_win_rate_percent": 25.0,
        "win_rate_percent": 50.0, "final_balance": 10003.0,
        "trade_count": 4, "deal_count": 8,
    }.items():
        assert values[field]["status"] == "available", field
        assert values[field]["value"] == pytest.approx(expected), field
    assert values["average_win"]["count_basis"] == "winning_closing_deal_rows"
    assert values["extremes.average_net_win"]["count_basis"] == "winning_paired_net_slices"
    assert values["win_rate_percent"]["count_basis"] == "closing_deal_rows"
    assert values["extremes.net_win_rate_percent"]["count_basis"] == "paired_net_slices"
    assert _parity_file_hashes(database, target) == before


@pytest.mark.parametrize("mutation", ["symbol", "receipt_hash"])
def test_api_archive_rejects_receipt_hash_or_rehashed_foreign_symbol(
    tmp_path: Path, monkeypatch, mutation: str,
) -> None:
    import hashlib

    client, database, target = _parity_archive_client(tmp_path, monkeypatch)
    # Mutate only the disposable legacy fixture: reader and admission stay real.
    with sqlite3.connect(database) as conn:
        if mutation == "symbol":
            raw = target.read_bytes().decode("utf-16").replace("EURUSD", "GBPJPY").encode("utf-16")
            target.write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            receipt_json, outcome_json = conn.execute(
                "SELECT receipt_json,outcome_json FROM professional_stage_attempts "
                "WHERE stage='winner-revalidation'",
            ).fetchone()
            receipt, outcome = json.loads(receipt_json), json.loads(outcome_json)
            receipt["report_sha256"] = outcome["report_sha256"] = digest
            encoded = json.dumps(receipt)
            conn.execute(
                "UPDATE professional_stage_attempts SET receipt_json=?,receipt_sha256=?,"
                "outcome_json=? WHERE stage='winner-revalidation'",
                (encoded, hashlib.sha256(encoded.encode()).hexdigest(), json.dumps(outcome)),
            )
        else:
            conn.execute(
                "UPDATE professional_stage_attempts SET receipt_sha256=? "
                "WHERE stage='winner-revalidation'", ("0" * 64,),
            )
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    before = _parity_file_hashes(database, target)
    response = client.get("/final-results-report/sources/operational/cand_approved")
    assert response.status_code == 200
    run = response.json()["selected_is"]
    assert run["available"] is False
    assert not run.get("archive_detail")
    assert run["snapshot"]["available"] is False
    assert run.get("curve_authentication", {}).get("status") != "authenticated"
    assert _parity_file_hashes(database, target) == before


def test_api_archive_with_no_winning_sample_preserves_absence(tmp_path: Path, monkeypatch) -> None:
    client, database, target = _parity_archive_client(
        tmp_path, monkeypatch, profits=[-10.0, -4.0, 0.0, -2.0],
    )
    before = _parity_file_hashes(database, target)
    response = client.get("/final-results-report/sources/operational/cand_approved")
    assert response.status_code == 200
    run = response.json()["selected_is"]
    assert run["available"] is True and run["snapshot"]["available"] is False
    values = _parity_values(run)
    for field in ("average_win", "extremes.average_net_win", "extremes.largest_win"):
        assert values[field]["status"] == "unavailable" and values[field]["value"] is None
    for field in ("paired_win_count", "extremes.net_win_rate_percent"):
        assert values[field]["status"] == "available" and values[field]["value"] == 0
    assert _parity_file_hashes(database, target) == before


def test_catalogue_marks_openings_undocumented_instead_of_aliasing_mt5_counts(tmp_path: Path) -> None:
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    response = _client(database, tmp_path).get("/final-results-report")
    assert response.status_code == 200
    items = response.json()["items"]
    assert items
    for item in items:
        assert "total_trades" in item["metrics"]
        assert item["opened_operations"]["status"] == "unavailable"
        assert item["opened_operations"]["value"] is None


def _detail_with_monte_carlo(tmp_path: Path, result_json: str, pin: dict | None):
    import json
    import sqlite3

    tmp_path.mkdir(parents=True, exist_ok=True)
    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    with sqlite3.connect(database) as conn:
        candidate_id, campaign_id = conn.execute(
            "SELECT id,campaign_id FROM candidates WHERE candidate_id='cand_approved'"
        ).fetchone()
        for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name IN "
            "('monte_carlo_results','campaign_robustness_configs')"
        ):
            conn.execute(f"DROP TRIGGER {name}")
        conn.execute("DELETE FROM monte_carlo_results WHERE candidate_id=?", (candidate_id,))
        backtest_id = conn.execute(
            "SELECT backtest_id FROM oos_results WHERE candidate_id=?", (candidate_id,)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO monte_carlo_results VALUES (NULL,?,?,1,5.0,?,'2024-02-03T00:00:00Z')",
            (candidate_id, backtest_id, result_json),
        )
        if pin is not None:
            from rtb.storage.campaigns import CampaignRobustnessConfigRepository

            conn.execute("DELETE FROM campaign_robustness_configs WHERE campaign_id=?",
                         (campaign_id,))
            CampaignRobustnessConfigRepository(conn).put_once(
                campaign_id, walk_forward_json="{}", sensitivity_json="{}",
                monte_carlo_json=json.dumps(pin), optimization_json="{}",
                recorded_at_utc="2024-02-03T00:00:00Z",
            )
        detail = report_projection.get_report_detail(conn, "cand_approved")
    assert detail is not None
    return {row["key"]: row for row in detail["journey"]}["monte_carlo"]


def _recorded_result_json() -> str:
    from rtb.robustness.config import MonteCarloConfig
    from rtb.robustness.engine import run_monte_carlo
    from rtb.robustness.input import PnLSeries

    series = PnLSeries(net_pnl=tuple([-4.0, 2.5, 3.0, -1.0, 5.5] * 8), starting_balance=100.0)
    return run_monte_carlo(series, MonteCarloConfig(n_simulations=50, seed=5, min_trades=3)).to_json()


def test_detail_projects_the_stored_monte_carlo_distribution_and_frozen_policy(
    tmp_path: Path,
) -> None:
    import json

    policy = {"version": 1, "max_drawdown_pct": 35.0, "drawdown_percentile": 90,
              "min_profit_p10_pct": -30.0, "ruin_enabled": False,
              "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None}
    stored = _recorded_result_json()
    row = _detail_with_monte_carlo(tmp_path, stored, {"n_simulations": 50, "risk_policy": policy})
    assert row["distribution"] == {"status": "recorded",
                                   "value": json.loads(stored)["distribution"]}
    assert row["risk_policy"] == {"status": "declared", "value": policy}


def test_detail_keeps_an_older_result_not_recorded_and_a_corrupted_one_malformed(
    tmp_path: Path,
) -> None:
    import json

    stored = json.loads(_recorded_result_json())
    legacy = {key: value for key, value in stored.items() if key != "distribution"}
    row = _detail_with_monte_carlo(tmp_path / "legacy", json.dumps(legacy), {"n_simulations": 1})
    assert row["distribution"] == {"status": "not_recorded", "value": None}
    assert row["risk_policy"] == {"status": "not_declared", "value": None}
    stored["distribution"]["version"] = 7
    row = _detail_with_monte_carlo(tmp_path / "bad", json.dumps(stored), None)
    assert row["distribution"] == {"status": "malformed", "value": None}
def test_vendor_integrity_guard_rejects_crlf_byte_drift(tmp_path, monkeypatch) -> None:
    source, packaged = final_results_report._asset_paths(_VENDOR_NAME)
    original = source if source.is_file() else packaged
    raw = original.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == _VENDOR_SHA256
    altered = tmp_path / "frontend" / "report" / "final-results" / _VENDOR_NAME
    altered.parent.mkdir(parents=True)
    altered.write_bytes(raw.replace(b"\n", b"\r\n"))
    monkeypatch.setattr(final_results_report, "_asset_paths", lambda name: (altered, tmp_path / "missing"))
    with pytest.raises(AssertionError):
        test_vendored_lightweight_charts_matches_the_pinned_published_build()


def test_catalogue_states_the_schema_this_build_reads(tmp_path: Path) -> None:
    from rtb.storage.schema import latest_version

    database = tmp_path / "catalog.db"
    _seed_catalog(database)
    payload = _client(database, tmp_path).get("/final-results-report").json()
    assert payload["latest_schema"] == latest_version()
