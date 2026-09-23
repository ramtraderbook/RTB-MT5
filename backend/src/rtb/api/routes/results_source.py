"""The paired application's explicit operational mode.

## Why this route exists

The React shell used to ask which application it was talking to by
ABSENCE: it called `GET /results-source` and read a 404 as "normal
operator backend". The isolated results viewer answers that same path
with its own source-specific payload, so absence was the only thing that
could distinguish the two -- and the price was one expected HTTP failure
and one browser console error on EVERY normal page load, in a shell whose
whole value is that its evidence and its diagnostics can be trusted.

This route replaces the probe with a successful answer. The normal API
says what it is: `200 {"mode": "operator"}`.

## Why it is a constant

It opens no database, reads no configuration, and discloses nothing. It
deliberately has no `get_conn` dependency, so it cannot create, open or
migrate a database path -- a database path typo must not be reachable
from it, and no filesystem path may ever appear in its body. The
isolated viewer's richer body (`mode: "read_only"` plus its source
identity) is that application's contract, served by its own handler in
`rtb.api.results_viewer`; this route neither mirrors nor replaces it.

The body is exactly one key. Anything a caller needs beyond "which
application is this" belongs on the route that owns that fact.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()


@router.get("/results-source")
def results_source() -> dict[str, str]:
    """Constant: the normal API's own mode, and nothing else."""
    return {"mode": "operator"}


__all__ = ["router"]
