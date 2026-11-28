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

THE CATALOGUE IS FEDERATED AND THE DEFAULT SHAPE IS UNCHANGED.
`GET /strategy-library` answers the served database PLUS every origin the shared
artifact root names (`rtb.strategy_library.catalogue`, deferred for that same
reason). The default body stays the array it always was, with one ADDITIVE
`origin_key` per group; `include_sources=true` opts into the source-health
envelope, where an unreadable origin is a partial answer and never a 500.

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

WHAT IS NEVER EXPOSED. No raw EX5, compiled artifact or source contents.
An optional `workspace_directory` is the explicitly authorized original folder,
validated through its own origin/workspace binding; it is not a file-serving or
OS-opening operation. Other path-shaped strings remain the version's pinned
kernel dependency names (`Include/RTB/<file>`, validated by storage).
A stored `native_result_reference` is projected through the preview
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
    StrategyLibraryCatalogueResponse,
    StrategyLibraryCatalogueSummaryResponse,
    StrategyLibraryReusePreviewResponse,
    StrategyLibraryStrategyResponse,
    StrategyLibraryVersionDetailResponse,
    StrategyLibraryVersionQualificationResponse,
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
_ORIGIN_VERSION_NOT_FOUND_DETAIL = (
    "strategy library version is not registered in the selected catalogue source"
)
_ORIGIN_REUSE_UNSUPPORTED_DETAIL = (
    "Cross-origin strategy reuse is not supported; this catalogue source is read-only."
)
_ORIGIN_KEY_PATTERN = r"^[0-9a-f]{64}$"
_DURABLE_SOURCE_REFUSED_DETAIL = (
    "This library version's durable source cannot be admitted: its durable proof is "
    "pending, missing or unverifiable."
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


def _catalogue_module() -> Any:
    """Import the federated catalogue reader, deferred like the preview above."""
    from rtb.strategy_library import catalogue as module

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
    artifact_root = module.default_library_artifact_root(settings.generation_root)
    from rtb.strategy_library.authority import DurableVersionAuthority

    return module.StrategyLibraryPreviewService(
        conn,
        artifact_root=artifact_root,
        kernel_root=module.default_kernel_root(),
        # T4b2a: a version this database never authored previews from the program's
        # durable authority on the SAME configured library root, read through the
        # configured evidence-authority policy (a read never creates a signer).
        durable_authority=DurableVersionAuthority(artifact_root),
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
    if isinstance(exc, module.StrategyLibraryPreviewRefusedError):
        return HTTPException(status_code=409, detail=_DURABLE_SOURCE_REFUSED_DETAIL)
    logger.error(
        "strategy library projection failed: %s: %s", type(exc).__name__, exc
    )
    return HTTPException(status_code=500, detail=_UNAVAILABLE_DETAIL)


def _origin_unavailable(exc: Exception) -> HTTPException:
    """Map an unreadable SELECTED origin onto one generic 503.

    The source's own diagnostic stays in the local log, because it may name the
    file it could not read and this app's 5xx bodies never carry a filesystem or
    database diagnostic. The body is `_UNAVAILABLE_DETAIL` -- path-free and
    identity-free. There is deliberately NO fallback to the primary: an origin
    selector names a source, so answering from another one is a substitution.
    """
    logger.error(
        "strategy library origin projection failed: %s: %s", type(exc).__name__, exc
    )
    return HTTPException(status_code=503, detail=_UNAVAILABLE_DETAIL)


def _origin_lookup_failure(exc: StorageError) -> HTTPException:
    """`_translate`, with only the 404 body made generic enough to cross a source.

    The taxonomy is the primary route's own and unchanged: a malformed value is
    422, an absent identity is 404, anything else is a generic 500. What changes
    is the 404 DETAIL, because `_translate` renders it from the message of the
    database that answered, and a lookup miss under an opaque selector must name
    no identity at all.
    """
    translated = _translate(exc)
    if translated.status_code != 404:
        return translated
    return HTTPException(status_code=404, detail=_ORIGIN_VERSION_NOT_FOUND_DETAIL)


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


def _final_results_sources(settings: ApiSettings):
    """The same closed source set the final-results report reads, or None.

    An unreadable registry yields no links rather than failing the catalogue.
    """
    from rtb.api.deps import _REPO_ROOT
    from rtb.final_results_sources import (
        FinalResultsSource,
        FinalResultsSourceError,
        load_final_results_sources,
    )

    registry_path = getattr(settings, "final_results_sources_path", None)
    if registry_path is None:
        return (FinalResultsSource("operational", "Operational database",
                                   Path(settings.db_path), None),)
    try:
        return load_final_results_sources(
            registry_path, api_db_path=settings.db_path, repo_root=_REPO_ROOT
        )
    except FinalResultsSourceError:
        return None


def _final_results_source_resolver(sources):
    """Map a database file identity to the final-results source that reads it."""
    import os

    if sources is None:
        return None
    by_identity: dict[tuple[int, int], str] = {}
    for source in sources:
        try:
            stat = os.stat(source.path)
        except OSError:
            continue
        by_identity.setdefault((stat.st_dev, stat.st_ino), source.source_id)
    return by_identity.get


def _keep_servable_report_links(document: dict[str, object], sources) -> None:
    """Drop a report link the final-results report itself cannot serve.

    The report refuses schema-incompatible or out-of-scope sources that the
    catalogue can still read, so each link is checked through the report's own
    typed lookup; the verdict stays visible as text without a dead link.
    """
    if sources is None:
        return
    from rtb.storage.final_results_report import get_source_final_evaluation

    for group in document["strategies"]:
        for run in group.get("runs") or []:
            source_id, candidate_id = run.get("final_results_source"), run.get("candidate_id")
            if source_id is None:
                continue
            if candidate_id is None or get_source_final_evaluation(
                sources, source_id, candidate_id
            ) is None:
                run["final_results_source"] = None


@router.get(
    "/strategy-library",
    response_model=list[StrategyLibraryStrategyResponse] | StrategyLibraryCatalogueResponse,
)
def list_strategy_library(
    settings: ApiSettings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_library_conn),
    include_sources: bool = Query(default=False),
    name: str | None = Query(default=None),
) -> list[StrategyLibraryStrategyResponse] | StrategyLibraryCatalogueResponse:
    """Every library strategy: the database this process serves PLUS its origins.

    THE DEFAULT ANSWER KEEPS ITS ARRAY SHAPE, now federated, with one additive
    `origin_key` per group (`null` for this database), so two sources listing the
    same identity stay two entries. `include_sources` opts into the source-health
    envelope `{strategies, unavailable_origins, partial}`; an unreadable source is
    reported against its opaque key, and a pending-only strategy still reports
    `name`/`description`/`created_at_utc` as `null` rather than a guessed name.

    The primary program catalogue (`origin_key` null) also lists the versions the
    program's durable authority retains (T3b), so a version stays discoverable
    after its origin database is gone. `name` is an EXACT, case-sensitive filter
    returning every matching strategy as a candidate; nothing is selected.
    """
    document = _library_document(settings, conn)
    if name is not None:
        document["strategies"] = [
            group for group in document["strategies"] if group["name"] == name
        ]
    if include_sources:
        return StrategyLibraryCatalogueResponse.model_validate(document)
    return [
        StrategyLibraryStrategyResponse.model_validate(group)
        for group in document["strategies"]
    ]


def _library_document(settings: ApiSettings, conn: sqlite3.Connection, *, summary=False):
    module = _preview_module()
    catalogue = _catalogue_module()
    artifact_root = module.default_library_artifact_root(settings.generation_root)
    from rtb.strategy_library.authority import DurableVersionAuthority

    report_sources = _final_results_sources(settings)
    try:
        projection = catalogue.project_catalogue(
            conn,
            artifact_root=artifact_root,
            kernel_root=module.default_kernel_root(),
            durable_authority=DurableVersionAuthority(artifact_root),
            final_results_source_for=_final_results_source_resolver(report_sources),
            summary=summary,
        )
    except StorageError as exc:
        # A PRIMARY failure is this surface's own failure; origin faults are
        # already inside the projection as `unavailable_origins`/`partial`.
        raise _translate(exc) from exc
    document = projection.to_document()
    _keep_servable_report_links(document, report_sources)
    return document


@router.get("/strategy-library/summary", response_model=StrategyLibraryCatalogueSummaryResponse)
def list_strategy_library_summary(
    settings: ApiSettings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_library_conn),
) -> StrategyLibraryCatalogueSummaryResponse:
    """Catalogue identities, source coverage and RUN verdicts without technical qualification."""
    return StrategyLibraryCatalogueSummaryResponse.model_validate(
        _library_document(settings, conn, summary=True)
    )


@router.get(
    "/strategy-library/{library_strategy_id}/versions/{version_id}/qualification",
    response_model=StrategyLibraryVersionQualificationResponse,
)
def get_strategy_library_version_qualification(
    library_strategy_id: str,
    version_id: str,
    settings: ApiSettings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_library_conn),
    origin_key: str | None = Query(default=None, pattern=_ORIGIN_KEY_PATTERN),
) -> StrategyLibraryVersionQualificationResponse:
    """Read the current technical qualification of exactly one version in its named source."""
    if origin_key is None:
        try:
            qualified = _preview_service(settings, conn).version_qualified(
                version_id, library_strategy_id=library_strategy_id,
            )
        except StorageError as exc:
            raise _translate(exc) from exc
    else:
        catalogue = _catalogue_module()
        module = _preview_module()
        try:
            with catalogue.open_origin(
                artifact_root=module.default_library_artifact_root(settings.generation_root),
                kernel_root=module.default_kernel_root(), origin_key=origin_key,
            ) as session:
                qualified = session.preview().version_qualified(
                    version_id, library_strategy_id=library_strategy_id,
                )
        except catalogue.CatalogueOriginError as exc:
            raise _origin_unavailable(exc) from exc
        except StorageError as exc:
            raise _origin_lookup_failure(exc) from exc
    return StrategyLibraryVersionQualificationResponse(version_id=version_id, qualified=qualified)


@router.get(
    "/strategy-library/{library_strategy_id}/versions/{version_id}",
    response_model=StrategyLibraryVersionDetailResponse,
)
def get_strategy_library_version(
    library_strategy_id: str,
    version_id: str,
    settings: ApiSettings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(get_library_conn),
    origin_key: str | None = Query(default=None, pattern=_ORIGIN_KEY_PATTERN),
) -> StrategyLibraryVersionDetailResponse:
    """One version's dossier: contract, dependency set, checks and evaluations.

    `origin_key` selects WHICH source answers: without it, the database this
    process serves; with it, exactly that registered origin and never a fallback
    -- a selector names a source, so a dossier from a different one under that
    key would be a substitution. The nested strategy retains that origin key so
    the dossier and the catalogue describe the same source.
    """
    if origin_key is not None:
        catalogue = _catalogue_module()
        module = _preview_module()
        try:
            with catalogue.open_origin(
                artifact_root=module.default_library_artifact_root(settings.generation_root),
                kernel_root=module.default_kernel_root(),
                origin_key=origin_key,
                detail=True,
            ) as session:
                detail = session.preview().get_version(
                    version_id, library_strategy_id=library_strategy_id
                )
                source_reference = catalogue.strategy_source_reference(
                    session.connection,
                    artifact_root=module.default_library_artifact_root(settings.generation_root),
                    origin_key=origin_key, strategy_document=detail.to_document()["strategy"],
                )
        except catalogue.CatalogueOriginError as exc:
            raise _origin_unavailable(exc) from exc
        except StorageError as exc:
            raise _origin_lookup_failure(exc) from exc
        document = detail.to_document()
        document["strategy"]["origin_key"] = origin_key
        document["strategy"].update(source_reference)
        return StrategyLibraryVersionDetailResponse.model_validate(document)
    service = _preview_service(settings, conn)
    try:
        detail = service.get_version(version_id, library_strategy_id=library_strategy_id)
    except StorageError as exc:
        raise _translate(exc) from exc
    document = detail.to_document()
    module = _preview_module()
    document["strategy"].update(_catalogue_module().strategy_source_reference(
        conn, artifact_root=module.default_library_artifact_root(settings.generation_root),
        origin_key=None, strategy_document=document["strategy"],
    ))
    return StrategyLibraryVersionDetailResponse.model_validate(document)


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
    origin_key: str | None = Query(default=None, pattern=_ORIGIN_KEY_PATTERN),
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

    An external `origin_key` is refused 409 BEFORE anything else runs: a reuse
    evaluation names a profile, a capital figure and an evaluation-window set
    whose compatibility is measured against this database, and cross-origin
    measuring is not authorized. Refusing here means no evaluator, no profile
    lookup and no decoding of the inputs that could never be honoured -- the
    mode is unsupported, so the arguments are moot.
    """
    if origin_key is not None:
        raise HTTPException(status_code=409, detail=_ORIGIN_REUSE_UNSUPPORTED_DETAIL)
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
