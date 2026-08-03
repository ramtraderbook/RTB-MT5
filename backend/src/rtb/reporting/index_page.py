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

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from rtb.reporting.assets import DEFAULT_THEME, load_page_assets
from rtb.reporting.copy_es import COPY
from rtb.reporting.document import embed_json, escape_html, inject_assets

__all__ = ["ReportEntry", "render_index_page"]

_PAGE = "index"

DEFAULT_API_PATH = "/reports"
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
    """

    slug: str
    name: str
    stage: str | None
    generated_at: str | None
    size_bytes: int
    url: str


def _label(key: str) -> str:
    value = COPY.get(key)
    return value if isinstance(value, str) else f"?{key}"


def render_index_page(
    entries: Sequence[ReportEntry],
    *,
    generated_at: datetime,
    root_label: str,
    api_path: str = DEFAULT_API_PATH,
    theme: str = DEFAULT_THEME,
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
    assets = load_page_assets(_PAGE, theme)
    payload = embed_json(
        {
            "copy": COPY,
            "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
            "root": root_label,
            "api_path": api_path,
            "reports": [
                {
                    "slug": entry.slug,
                    "name": entry.name,
                    "stage": entry.stage,
                    "generated_at": entry.generated_at,
                    "size_bytes": entry.size_bytes,
                    "url": entry.url,
                }
                for entry in entries
            ],
        }
    )
    document = _SKELETON.format(
        title=escape_html(_label("index_title")),
        foot_generated=escape_html(_label("foot_generated")),
        index_root=escape_html(_label("index_root")),
        foot_note=escape_html(_label("index_foot_note")),
    )
    return inject_assets(document, css=assets.css, js=assets.js, payload=payload)


_SKELETON = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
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
  </header>

  <div id="index-body"></div>

  <p class="foot">
    {index_root} <code id="f-root"></code> ·
    {foot_generated} <code id="f-generated"></code>. {foot_note}
  </p>

</div>

<script id="report-data" type="application/json">@@RTB_PAYLOAD@@</script>
<script>
@@RTB_JS@@
</script>
</body>
</html>
"""
