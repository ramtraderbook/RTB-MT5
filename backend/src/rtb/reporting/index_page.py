"""The index page: every generated report, in one place.

`rtb.api` serves this file but cannot BUILD it -- `CLAUDE.md` forbids the
API from loading `rtb.tester`, and this package reaches it. So the index
is written by `rtb.reporting.sink.ReportWriter` alongside every report it
emits, and the API serves the resulting file as static bytes.

That leaves a staleness question, answered explicitly rather than
ignored: a directory listing that cannot refresh is wrong the moment the
next report lands. The page therefore embeds the snapshot taken when it
was written AND, when served over HTTP, refreshes itself from
`GET /reports`, which the API answers by scanning the directory live.
Opened from `file://` it skips the request entirely -- the protocol is
known up front, so there is nothing to be gained by letting a
cross-origin fetch fail noisily -- and the snapshot stands, labelled as
one.

This is the only page in the reporting surface allowed to reach the
network, and the distinction is the point: a REPORT is an archival
artefact that must show the same numbers in a year with no server
anywhere, so it embeds everything and fetches nothing. An INDEX is a
view of a directory, and a view that cannot be refreshed is not a view.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from rtb.reporting.assets import load_page_assets
from rtb.reporting.copy_es import COPY, MONTE_CARLO_COST_COPY, MONTE_CARLO_DISTRIBUTION_COPY
from rtb.reporting.document import embed_json, escape_html, inject_assets
from rtb.reports_root import (
    METRIC_FIELDS,
    PROVENANCE_EXPLORATORY,
    SEARCH_COST_FIELDS,
    describe_slug,
    split_stage,
)

__all__ = ["ReportEntry", "render_index_page"]

_PAGE = "index"

# Resolves to the listing endpoint both when the API serves this page at
# `/reports/index.html` and when Vite proxies it at `/api/reports/index.html`.
DEFAULT_API_PATH = "../reports"
"""The route `rtb.api.routes.reports` answers with the live listing.

RELATIVE on purpose. The generator does not know -- and must not have to
know -- which host or port the API will be served on, and a page that
baked in `http://127.0.0.1:8010` would break the moment an operator
served it anywhere else.
"""


@dataclass(frozen=True, slots=True)
class ReportEntry:
    """One generated report, as the index lists it.

    `url` is what an operator clicks. It is RELATIVE (`<slug>/<name>`)
    so the same file works both from the API route and from the
    directory on disk -- an absolute URL would resolve only under
    whichever of the two it was written for.

    `metrics` is the `.metrics.json` sidecar's contents, or `None` when
    there is no readable sidecar -- a report written before the sidecar
    existed, or a grid page, which has no single profit factor to state.

    THE PAGE DOES NOT SEE THAT DISTINCTION, and a draft of this docstring
    claimed it did. `_row()` collapses `None` and an empty mapping alike
    to four nulls, and the page decides per CANDIDATE: it draws the
    metric columns when any row in the group carries any metric, and a
    row without one then renders four dashes beside its siblings' real
    numbers. Only a candidate where nothing carries a metric loses the
    columns.
    """

    slug: str
    name: str
    stage: str | None
    generated_at: str | None
    size_bytes: int
    url: str
    metrics: Mapping[str, float | int] | None = None
    search_cost: Mapping[str, object] | None = None
    funnel_search_cost: Mapping[str, object] | None = None
    family_search_cost: Mapping[str, object] | None = None
    monte_carlo: Mapping[str, object] | None = None
    """The `.monte-carlo.json` sidecar as `rtb.reports_root.read_report_monte_carlo`
    reads it (`status` recorded or malformed), or `None` when there is none."""

    kind: str = PROVENANCE_EXPLORATORY
    """`pipeline` or `exploratory` -- see `rtb.reports_root.classify_report`.

    The page draws the two in SEPARATE BLOCKS, because they are different
    kinds of claim and one candidate here accumulated 66 reports of which
    exactly one was a pipeline stage. Defaulting to `exploratory` is the
    fail-safe direction: an entry built without this is understated
    rather than lent authority it did not earn.
    """


def _label(key: str) -> str:
    value = COPY.get(key)
    return value if isinstance(value, str) else f"?{key}"


def _row(entry: ReportEntry) -> dict[str, object]:
    """One embedded row, in the SAME SHAPE `GET /reports` answers with.

    FLAT, and the four metrics sit alongside the rest rather than nested
    under a `metrics` object, because this payload and
    `rtb.api.models.ReportResponse` are consumed by the ONE renderer in
    `frontend/report/index/page.js` -- it draws the embedded snapshot
    first and then redraws from the live listing. Two shapes there would
    mean a table that changes columns the instant the fetch lands, and
    the flat form is the one a Pydantic response model can state
    directly. `parse_report_stem` earned this lesson already: two sides
    reading one contract each their own way disagreed within a day.

    A missing sidecar and a missing key both render as `null`, and the
    page deliberately does not try to tell them apart: it draws the
    metric columns when ANY of the four is present and omits them when
    none is. Nominating one field as the signal reads correctly for a
    whole sidecar and wrongly for a partial one.
    """
    metrics = entry.metrics or {}
    # SPLIT HERE, NEVER RE-CLASSIFIED HERE. `entry.kind` was decided by
    # the scanner from the FULL recorded stage, which is the only reading
    # that keeps `in-sample-ec50` exploratory -- it is exploratory
    # BECAUSE it is not the reserved name. Splitting after the fact is
    # safe; splitting before classification promotes a hand-driven
    # tanteo to a gated stage, and on this operator's tree that is 12
    # reports.
    base_stage, variant = split_stage(entry.stage)
    title, phase = describe_slug(entry.slug)
    row: dict[str, object] = {
        "slug": entry.slug,
        "name": entry.name,
        "stage": entry.stage,
        "stage_base": base_stage,
        "variant": variant,
        "title": title,
        "phase": phase,
        "kind": entry.kind,
        "generated_at": entry.generated_at,
        "size_bytes": entry.size_bytes,
        "url": entry.url,
    }
    # DERIVED FROM `METRIC_FIELDS`, never re-listed. Spelling the four --
    # now five -- names again here made adding one a three-file edit with
    # nothing failing if a file was missed: the row would simply stop
    # carrying it and the column would render empty. The reader, this
    # payload and `ReportResponse` now all trace to one tuple.
    row.update({field: metrics.get(field) for field in METRIC_FIELDS})
    row["search_cost"] = (
        {field: entry.search_cost.get(field) for field in SEARCH_COST_FIELDS}
        if entry.search_cost is not None
        else None
    )
    if entry.funnel_search_cost is not None:
        row["funnel_search_cost"] = dict(entry.funnel_search_cost)
    if entry.family_search_cost is not None:
        row["family_search_cost"] = dict(entry.family_search_cost)
    # ADDITIVE ONLY WHEN PRESENT: every other row keeps its exact old shape,
    # and `GET /reports` omits the same key under the same condition.
    if entry.monte_carlo is not None:
        row["monte_carlo"] = dict(entry.monte_carlo)
    return row


def render_index_page(
    entries: Sequence[ReportEntry],
    *,
    generated_at: datetime,
    root_label: str,
    api_path: str = DEFAULT_API_PATH,
) -> str:
    """The whole index page, as a string.

    PURE, and `generated_at` is injected for the same reason every other
    renderer in this package takes one: a clock read inside would make
    the output non-reproducible and defeat any golden-file comparison.

    `root_label` identifies the tree without disclosing where it is. The
    caller passes the directory NAME, not the absolute path: this page is
    served over HTTP, and an absolute path in the body would make it the
    only response on that surface carrying the server's install layout.
    """
    assets = load_page_assets(_PAGE)
    payload = embed_json(
        {
            "copy": {
                **COPY,
                **MONTE_CARLO_DISTRIBUTION_COPY,
                **MONTE_CARLO_COST_COPY,
                **_INDEX_ACCESSIBILITY_COPY,
            },
            "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
            "root": root_label,
            "api_path": api_path,
            "reports": [_row(entry) for entry in entries],
        }
    )
    document = _SKELETON.format(
        title=escape_html(_label("index_title")),
        foot_generated=escape_html(_label("foot_generated")),
        index_root=escape_html(_label("index_root")),
        foot_note=escape_html(_label("index_foot_note")),
    )
    return inject_assets(document, css=assets.css, js=assets.js, payload=payload)


# Visible column key and stage/origin filter. The legend replaces the
# hover-only wording of `copy_es` and keeps its disclosure about optimization
# rows verbatim.
_INDEX_ACCESSIBILITY_COPY = {
    "index_metric_legend": (
        "Las columnas de métricas van abreviadas para que la tabla entre en "
        "pantalla. Cada cabecera se explica en «Qué mide cada columna», aquí "
        "debajo, y también al pasar el cursor por encima. "
        "En una fila de optimización las métricas son las del PUNTO ELEGIDO —el "
        "que pasa a las etapas siguientes—, no las de la grilla entera; una guión "
        "quiere decir que esa corrida no conservó esa medición."
    ),
    "index_defs_title": "Qué mide cada columna",
    "index_filter_label": "Filtrar",
    "index_filter_stage": "Etapa",
    "index_filter_kind": "Origen",
    "index_filter_all": "Todas",
    "index_filter_summary": "Mostrando {shown} de {total} informes.",
    "index_filter_empty": (
        "Ningún informe coincide con el filtro actual. No faltan informes: hay "
        "{total} en total, ocultos por este filtro."
    ),
    "index_filter_clear": "Limpiar filtros",
    "index_kpi_candidates": "Candidatos",
    # Byte-identical to the sentence in `final-results/presentation.mjs`.
    "index_mc_ladder_note": (
        "La posición usa el rango propio de cada fila y solo es dibujo: los valores "
        "impresos son los registrados."
    ),
}


_SKELETON = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#eef0f2" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0e1013" media="(prefers-color-scheme: dark)">
<title>{title}</title>
<style>
@@RTB_CSS@@
</style>
</head>
<body>
<div class="wrap">

  <header class="masthead">
    <div class="eyebrow" id="page-eyebrow"></div>
    <h1 id="page-title"></h1>
    <p class="deck" id="page-deck"></p>
    <div class="idstrip">
      <div id="index-count"></div>
      <div id="freshness" hidden></div>
    </div>
    <p class="note tight" id="metric-legend" hidden></p>
  </header>

  <main id="index-body"></main>

  <footer class="foot">
    {index_root} <code id="f-root"></code> ·
    {foot_generated} <code id="f-generated"></code>. {foot_note}
  </footer>

</div>

<script id="report-data" type="application/json">@@RTB_PAYLOAD@@</script>
<script>
@@RTB_JS@@
</script>
</body>
</html>
"""
