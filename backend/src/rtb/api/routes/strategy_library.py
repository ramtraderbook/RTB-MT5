"""Read-only HTTP projections for the reusable strategy library (feature
`reusable-strategy-library`, work unit T3).

WHAT THIS ROUTER IS. Three GETs and nothing else: the library catalog, one
version's dossier, and a compatibility PREVIEW for a proposed reuse. None of
them writes a row, publishes a blob, creates a campaign or a research request,
dispatches a job, opens a terminal or spends an out-of-sample look. That is not
a promise in prose -- `GET` is the only method registered, the route scan in
`test_api_read.py` refuses any unsanctioned mutation method, and this module's
own tests assert the database is byte-for-byte unchanged after a preview.

WHY THE DOMAIN IMPORT IS DEFERRED, and why that is not a layering dodge. The
preview lives in `rtb.strategy_library.preview`, whose own imports are
`rtb.storage.*` and this package's pure contract types -- but importing ANY
submodule of `rtb.strategy_library` executes that package's `__init__`, which
re-exports the publication service and therefore loads `rtb.flow` and
`rtb.tester`. A module-level import here would put the tester process-launch
surface into a plain `import rtb.api.app`, which
`test_permissions.py::TestApiModuleCoveredByStructuralScan` forbids and which
this API deliberately does not do.

So the domain import happens INSIDE the handlers, and the consequence is stated
rather than hidden: `import rtb.api.app` stays free of `rtb.tester` (pinned by
that structural test), and serving a library request loads the generation graph
in the API process. The alternative -- re-implementing the compatibility rules
here -- would be a second implementation of the verdicts this feature exists to
make unambiguous, and the one a caller trusted would be whichever they happened
to open. `rtb.api.routes.requests` already defers `rtb.flow` for the same
reason; this narrows that precedent to the request that needs it.

WHY THIS ROUTER DOES NOT USE `get_conn`, and this is the difference between a
projection and every other route in this app. `rtb.api.deps.get_conn` calls
`rtb.storage.db.connect()`, which MIGRATES the database on the way in and
CREATES it when the path is missing -- correct for a surface that owns the
schema, and wrong for three GETs whose entire contract is "read what is already
published". This module therefore opens its own `mode=ro` connection with
`PRAGMA query_only=ON`, exactly the pattern `rtb.api.results_viewer` already uses
for its isolated read-only viewer, and it REFUSES a database whose schema version
is not the one this build serves rather than migrating it into that shape. The
consequence is stated rather than hidden: a library request against a database
one migration behind answers 503 until the rest of the app migrates it, because
this router will not.

WHAT IS NEVER EXPOSED. No raw EX5, no compiled artifact, no absolute path and
no arbitrary source file: every projection carries identifiers and digests, and
the only path-shaped strings are the version's own pinned kernel dependency
names (`Include/RTB/<file>`, validated by the storage contract that wrote
them). A stored `native_result_reference` is projected through the preview
module's own redaction, so a location a native writer happened to store becomes
an explicit redaction marker instead of reaching a caller. Exporting an
executable package stays where it already is -- the eligible-approved-package
workflow, which this router does not touch.

WHERE THE TWO ROOTS COME FROM. The managed artifact root and the audited kernel
root are APPLICATION state, resolved from this API's own configured generation
root and repository layout through the same defaults the research session uses
(`rtb.strategy_library.preview`'s two `default_*` helpers, pinned equal to
`rtb.mcp.session.DEFAULT_STRATEGY_LIBRARY_ROOT` and
`rtb.flow.generation.DEFAULT_KERNEL_ROOT` by a test). No request can name either
one, so no traversal is expressible; a root this surface cannot read makes the
criterion it feeds `unknown`, never a guess.

ERROR TAXONOMY. A malformed request value is 422 (nothing was looked up); an
unknown strategy or version is 404 (the projection does not exist); anything
else this module's domain raises is a generic 500 whose body carries no
diagnostic, matching the app's existing 5xx policy.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from rtb.api.deps import ApiSettings, get_settings
from rtb.api.models import (
    StrategyLibraryReusePreviewResponse,
    StrategyLibraryStrategyResponse,
    StrategyLibraryVersionDetailResponse,
)
from rtb.storage.errors import StorageError
from rtb.storage.schema import latest_version

router = APIRouter()

logger = logging.getLogger("rtb.api")

_UNAVAILABLE_DETAIL = "strategy library projection unavailable"
_READ_ONLY_UNAVAILABLE_DETAIL = (
    "strategy library projection unavailable: the configured database cannot be served "
    "read-only by this build"
)
_READ_ONLY_SCHEMA_DETAIL = (
    "strategy library projection unavailable: the configured database schema is not the one "
    "this build serves, and a read-only projection never migrates a database"
)
_MALFORMED_INPUTS_DETAIL = (
    "inputs_json must be a JSON object mapping input name to a boolean, number, string or null"
)
_MALFORMED_WINDOWS_DETAIL = (
    "evaluation_windows_json must be a JSON array of [start_utc, end_utc] pairs"
)


def get_library_conn(
    settings: ApiSettings = Depends(get_settings),
) -> Iterator[sqlite3.Connection]:
    """One READ-ONLY connection to this API's configured database, per request.

    Three properties, each of which is the difference between a projection and a
    writer:

    - `mode=ro` with `PRAGMA query_only=ON`: SQLite refuses to create a database
      file it was not given (the failure mode `get_conn` has, where a mistyped
      `--db` is silently CREATED and served as an empty install) and refuses every
      write this surface could issue, so the database file cannot be modified by
      a projection even if this module were wrong later. What that does NOT
      promise, measured on this machine: reading a WAL database read-only can
      still MATERIALIZE its `-wal`/`-shm` sidecars, because SQLite needs them to
      read a WAL at all. Those are SQLite's own read machinery and the database
      file is untouched, which is the fact the file-identity assertion in
      `test_api_strategy_library.py` pins.
    - a path that is not ALREADY a regular file is refused before SQLite is
      asked, so the residual "opening a URI can still fail" window cannot become
      a creation;
    - a schema version other than the one THIS build defines is refused instead
      of migrated, because `rtb.storage.db.connect()` is what applies migrations
      and this surface deliberately never does. A database one migration behind
      is therefore refused here rather than upgraded -- the same fail-closed
      discipline `rtb.api.results_viewer` applies with the same check.

    `check_same_thread=False` matches `get_conn`: FastAPI may run a synchronous
    generator dependency's entry, route and finalizer on different worker
    threads, and the connection is still never shared between requests.
    """
    path = Path(settings.db_path)
    if not path.is_file():
        logger.error(
            "strategy library read-only projection refused: the configured database is not an "
            "existing regular file"
        )
        raise HTTPException(status_code=503, detail=_READ_ONLY_UNAVAILABLE_DETAIL)
    try:
        conn = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False
        )
    except sqlite3.Error as exc:
        logger.error(
            "strategy library read-only connection failed: %s: %s", type(exc).__name__, exc
        )
        raise HTTPException(status_code=503, detail=_READ_ONLY_UNAVAILABLE_DETAIL) from exc
    try:
        conn.execute("PRAGMA query_only=ON")
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != latest_version():
            logger.error(
                "strategy library read-only projection refused: database schema version %s is "
                "not the version this build serves (%s); this surface never migrates",
                version,
                latest_version(),
            )
            raise HTTPException(status_code=503, detail=_READ_ONLY_SCHEMA_DETAIL)
        yield conn
    except sqlite3.Error as exc:
        logger.error(
            "strategy library read-only projection failed: %s: %s", type(exc).__name__, exc
        )
        raise HTTPException(status_code=503, detail=_READ_ONLY_UNAVAILABLE_DETAIL) from exc
    finally:
        conn.close()


def _preview_module() -> Any:
    """Import the read-only preview evaluator, deferred -- see the module docstring."""
    from rtb.strategy_library import preview as module

    return module


def _preview_service(
    settings: ApiSettings, conn: sqlite3.Connection
) -> Any:
    """The read-only preview service for this request's own settings.

    Built per request, from the SAME connection the handler already holds (so
    the projection and the request cannot disagree about the database) and from
    this API's own configured roots.
    """
    module = _preview_module()
    return module.StrategyLibraryPreviewService(
        conn,
        artifact_root=module.default_library_artifact_root(settings.generation_root),
        kernel_root=module.default_kernel_root(),
    )


def _translate(exc: Exception) -> HTTPException:
    """Map this module's typed failures onto the HTTP taxonomy.

    A 5xx response body stays generic (`_UNAVAILABLE_DETAIL`), which is the
    app's own rule for server errors -- a filesystem or database diagnostic has
    no business in an HTTP body. The DIAGNOSTIC is not lost with it: the real
    exception is logged here at error level, because the generic 5xx body is the
    only thing the caller sees and `rtb.api`'s 5xx policy is "generic body,
    full detail in the log".
    """
    module = _preview_module()
    if isinstance(exc, module.StrategyLibraryPreviewContractError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, module.StrategyLibraryPreviewNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    logger.error(
        "strategy library projection failed: %s: %s", type(exc).__name__, exc
    )
    return HTTPException(status_code=500, detail=_UNAVAILABLE_DETAIL)


def _requested_inputs(inputs_json: str | None) -> dict[str, object] | None:
    """Decode the optional inputs document, refusing anything but an object.

    A query string is the only body-free way to declare an input map on a GET,
    and the alternative -- a POST -- would need a new entry in the API's
    sanctioned read-only-POST policy for a projection that changes nothing.
    Refused BEFORE any lookup, so a malformed document cannot become a
    lookup miss.
    """
    if inputs_json is None:
        return None
    try:
        decoded = json.loads(inputs_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail=_MALFORMED_INPUTS_DETAIL) from exc
    if not isinstance(decoded, dict):
        raise HTTPException(status_code=422, detail=_MALFORMED_INPUTS_DETAIL)
    return dict(decoded)


def _requested_windows(
    windows_json: str | None,
) -> list[list[str]] | None:
    """Decode the optional evaluation-window document, refusing anything but pairs.

    A GET is the only shape this router offers, so the window SET a reuse
    evaluation requires -- `[[start, end], ...]`, exactly the input the campaign
    admission authority consumes -- travels as one JSON document rather than as
    repeated query keys that could be paired up wrongly. Refused BEFORE any
    lookup, so a malformed document cannot become a lookup miss. The PAIR and
    TIMESTAMP rules live in the typed request, which is what makes an off-shape
    pair a 422 rather than a second implementation of those rules here.
    """
    if windows_json is None:
        return None
    try:
        decoded = json.loads(windows_json)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail=_MALFORMED_WINDOWS_DETAIL) from exc
    if not isinstance(decoded, list) or not decoded:
        raise HTTPException(status_code=422, detail=_MALFORMED_WINDOWS_DETAIL)
    return decoded


@router.get("/strategy-library", response_model=list[StrategyLibraryStrategyResponse])
def list_strategy_library(
    settings: ApiSettings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_library_conn),
) -> list[StrategyLibraryStrategyResponse]:
    """Every library strategy, with its versions and pending registrations.

    A strategy that exists only as a pending registration is reported with
    `name`/`description`/`created_at_utc` as `null`, because inventing a name
    for it is exactly the guessed metadata the feature forbids.
    """
    service = _preview_service(settings, conn)
    try:
        views = service.list_library()
    except StorageError as exc:
        raise _translate(exc) from exc
    return [
        StrategyLibraryStrategyResponse.model_validate(view.to_document())
        for view in views
    ]


@router.get(
    "/strategy-library/{library_strategy_id}/versions/{version_id}",
    response_model=StrategyLibraryVersionDetailResponse,
)
def get_strategy_library_version(
    library_strategy_id: str,
    version_id: str,
    settings: ApiSettings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_library_conn),
) -> StrategyLibraryVersionDetailResponse:
    """One version's dossier: contract, dependency set, checks and evaluations."""
    service = _preview_service(settings, conn)
    try:
        detail = service.get_version(version_id, library_strategy_id=library_strategy_id)
    except StorageError as exc:
        raise _translate(exc) from exc
    return StrategyLibraryVersionDetailResponse.model_validate(detail.to_document())


@router.get(
    "/strategy-library/{library_strategy_id}/versions/{version_id}/reuse-preview",
    response_model=StrategyLibraryReusePreviewResponse,
)
def preview_strategy_library_reuse(
    library_strategy_id: str,
    version_id: str,
    settings: ApiSettings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_library_conn),
    expected_manifest_sha256: str | None = Query(default=None),
    symbol: str | None = Query(default=None),
    timeframe: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    profile_id: int | None = Query(default=None),
    requested_capital: float | None = Query(default=None),
    inputs_json: str | None = Query(default=None),
    evaluation_windows_json: str | None = Query(default=None),
) -> StrategyLibraryReusePreviewResponse:
    """Measure a proposed evaluation against one immutable version -- read-only.

    Every criterion reports `compatible`, `incompatible` or `unknown`, and
    `executable` is true only for a `compatible` set on a technically
    qualified version. The proposed evaluation's MARKET (symbol and timeframe)
    and its required evaluation-window SET are inputs rather than filters: an
    evaluation is run on a named market over a named window set, so a request
    that declares neither cannot be authorized and its profile criterion is
    `unknown`, never an unconsulted agreement. This route creates nothing: it is
    preparation evidence for a human decision, never authorization to run
    anything.
    """
    module = _preview_module()
    requested_inputs = _requested_inputs(inputs_json)
    evaluation_windows = _requested_windows(evaluation_windows_json)
    try:
        request = module.StrategyReuseRequest(
            version_id=version_id,
            library_strategy_id=library_strategy_id,
            expected_manifest_sha256=expected_manifest_sha256,
            symbol=symbol,
            timeframe=timeframe,
            direction=direction,
            profile_id=profile_id,
            requested_capital=requested_capital,
            requested_inputs=requested_inputs,
            evaluation_windows=evaluation_windows,
        )
        preview = _preview_service(settings, conn).preview_reuse(request)
    except StorageError as exc:
        raise _translate(exc) from exc
    return StrategyLibraryReusePreviewResponse.model_validate(preview.to_document())
