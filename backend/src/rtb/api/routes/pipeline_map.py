"""Read-only access to the checked-in pipeline atlas HTML pages."""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from rtb.api.deps import _REPO_ROOT

router = APIRouter()
_DIAGRAM_ROOT = _REPO_ROOT / "docs" / "diagrams"
_HTML_NAME = re.compile(r"[a-z0-9][a-z0-9-]*\.html\Z")
_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "img-src data: blob:; font-src data:; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


@router.get("/pipeline-map/{name}", include_in_schema=False)
def pipeline_map_html(name: str) -> FileResponse:
    """Serve only HTML pages directly inside the diagram directory."""
    if not _HTML_NAME.fullmatch(name):
        raise HTTPException(status_code=404)

    root = _DIAGRAM_ROOT.resolve()
    page = (_DIAGRAM_ROOT / name).resolve()
    if page.parent != root or not page.is_file():
        raise HTTPException(status_code=404)

    return FileResponse(page, media_type="text/html; charset=utf-8", headers=_HEADERS)
