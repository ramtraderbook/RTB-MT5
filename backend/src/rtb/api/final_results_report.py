"""API-safe standalone report asset loading; never imports rtb.reporting."""
from __future__ import annotations

from pathlib import Path


def _asset_paths(name: str) -> tuple[Path, Path]:
    source = (
        Path(__file__).resolve().parents[4] / "frontend" / "report" / "final-results" / name
    )
    packaged = (
        Path(__file__).resolve().parents[1] / "reporting" / "_assets" / "final-results" / name
    )
    return source, packaged


def report_asset(name: str) -> str:
    if Path(name).name != name or not name.endswith((".css", ".js", ".html", ".mjs")):
        raise ValueError("unsafe report asset name")
    for path in _asset_paths(name):
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise FileNotFoundError(name)


FINAL_RESULTS_ASSETS = frozenset(
    {
        "page.css",
        "polish.css",
        "page.js",
        "edge-reference.mjs",
        "edge-reference.css",
        "optimization-grid.mjs",
        "optimization-grid.css",
        "sensitivity-matrix.css",
        "helpers.mjs",
        "charts.mjs",
        "catalogue.mjs",
        "format.mjs",
        "presentation.mjs",
        "summary.mjs",
        "trade-ledger.mjs",
        "equity-chart.mjs",
        "trade-breakdowns.mjs",
        "breakdowns-panel.mjs",
        "trades-table.mjs",
        "theme.js",
        "narrative.mjs",
        "comparability.mjs",
        "vendor-lightweight-charts.mjs",
    }
)


def final_results_html() -> str:
    return report_asset("index.html")
