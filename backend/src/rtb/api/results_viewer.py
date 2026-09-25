"""Read-only isolated results viewer composition.

It deliberately does not call ``create_app`` or ``storage.db.connect``: those
paths migrate databases and supervise operator jobs. Only an explicit GET route
allowlist is exposed, backed by ``mode=ro`` SQLite connections with
``query_only`` enabled.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles

from rtb.api import deps
from rtb.api.routes.campaigns import router as campaigns_router
from rtb.api.routes.final_results import router as final_results_router
from rtb.api.routes.pipeline_map import router as pipeline_map_router
from rtb.api.routes.reports import router as reports_router
from rtb.storage.schema import latest_version

_SQLITE_HEADER = b"SQLite format 3\x00"
_ALLOWED_PATHS = frozenset(
    {
        "/campaigns",
        "/campaigns/{campaign_id}",
        "/campaigns/{campaign_id}/candidates",
        "/campaigns/{campaign_id}/comparison",
        "/candidates/{candidate_id}",
        "/candidates/{candidate_id}/dossier",
        "/candidates/{candidate_id}/monte-carlo-visualization",
        "/designs/{design_id}/dossier",
        "/final-results",
        "/final-results/sources/{source_id}/{candidate_id}",
        "/final-results/{candidate_id}",
        "/final-results-report",
        "/final-results-report/{candidate_id}",
        "/final-results-report/sources/{source_id}/{candidate_id}",
        "/pipeline-map/{name}",
        "/reports",
        "/reports/final-results.html",
        "/reports/final-results/{asset}",
        "/reports/{name}",
        "/reports/{slug}/{name}",
    }
)


@dataclass(frozen=True, slots=True)
class ResultsViewerSettings:
    db_path: Path
    reports_root: Path
    source_id: str
    campaign_id: str | None
    schema_version: int = 0


def _readonly_connection(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise ValueError(f"--db '{path}' is not an existing regular file")
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.execute("PRAGMA query_only=ON")
    return conn


def _validated_settings(settings: ResultsViewerSettings) -> ResultsViewerSettings:
    db_path = Path(settings.db_path).resolve()
    reports_root = Path(settings.reports_root).resolve()
    if not reports_root.is_dir():
        raise ValueError(f"--reports-root '{reports_root}' is not an existing directory")
    if not db_path.is_file():
        raise ValueError(f"--db '{db_path}' is not an existing RTB SQLite database")
    with db_path.open("rb") as handle:
        header = handle.read(len(_SQLITE_HEADER))
    if header != _SQLITE_HEADER:
        raise ValueError(f"--db '{db_path}' is not an existing RTB SQLite database")
    conn = _readonly_connection(db_path)
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        campaigns = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='campaigns'"
        ).fetchone()
        selected = None
        if settings.campaign_id is not None:
            selected = conn.execute(
                "SELECT 1 FROM campaigns WHERE campaign_id=?", (settings.campaign_id,)
            ).fetchone()
    except sqlite3.DatabaseError as exc:
        raise ValueError("--db is not a readable RTB results database") from exc
    finally:
        conn.close()
    if version <= 0 or campaigns is None:
        raise ValueError("--db has no RTB schema")
    if version != latest_version():
        raise ValueError(
            f"--db schema version {version} is incompatible with this checkout "
            f"(requires {latest_version()}); the viewer never migrates databases"
        )
    if settings.campaign_id is not None and selected is None:
        raise ValueError(f"campaign '{settings.campaign_id}' does not exist in --db")
    return ResultsViewerSettings(
        db_path=db_path,
        reports_root=reports_root,
        source_id=settings.source_id,
        campaign_id=settings.campaign_id,
        schema_version=version,
    )


def _get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    settings: ResultsViewerSettings = request.app.state.results_settings
    conn = _readonly_connection(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def _get_settings(request: Request) -> object:
    return request.app.state.results_settings


def _copy_get_allowlist(target: APIRouter, source: APIRouter) -> None:
    for route in source.routes:
        is_allowed = isinstance(route, APIRoute) and route.path in _ALLOWED_PATHS
        if not is_allowed or route.methods != {"GET"}:
            continue
        target.add_api_route(
            route.path,
            route.endpoint,
            methods=["GET"],
            response_model=route.response_model,
            include_in_schema=route.include_in_schema,
            name=route.name,
        )


def create_results_viewer(
    settings: ResultsViewerSettings, *, frontend_dist: Path | None = None
) -> FastAPI:
    """Build an isolated viewer with no registry, worker, mutex, or lifecycle."""
    settings = _validated_settings(settings)
    app = FastAPI(title="RTB-MT5 isolated results viewer")
    app.state.results_settings = settings
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost"],
        www_redirect=False,
    )
    app.dependency_overrides[deps.get_conn] = _get_conn
    app.dependency_overrides[deps.get_settings] = _get_settings

    api = APIRouter(prefix="/api")
    _copy_get_allowlist(api, campaigns_router)
    _copy_get_allowlist(api, final_results_router)
    _copy_get_allowlist(api, pipeline_map_router)
    _copy_get_allowlist(api, reports_router)

    @api.get("/results-source")
    def results_source() -> dict[str, object]:
        return {
            "mode": "read_only",
            "source_id": settings.source_id,
            "campaign_id": settings.campaign_id,
            "database_path": str(settings.db_path),
            "reports_root": str(settings.reports_root),
            "schema_version": settings.schema_version,
        }

    @api.get("/mission-results")
    def mission_results(
        conn: Annotated[sqlite3.Connection, Depends(deps.get_conn)],
    ) -> dict[str, object]:
        return {
            "scope": "database_wide",
            "campaign_association": (
                "bound campaign public IDs are projected; historical unbound missions are null"
            ),
            "missions": [
                {
                    "mission_id": row[0],
                    "campaign_id": row[1],
                    "state": row[2],
                    "readiness": row[3],
                    "measured_outcome": row[4],
                }
                for row in conn.execute(
                    "SELECT m.mission_id,c.campaign_id,"
                    " COALESCE((SELECT t.to_state FROM unattended_mission_transitions t"
                    "   WHERE t.mission_id=m.mission_id ORDER BY t.ordinal DESC LIMIT 1), m.state),"
                    " COALESCE((SELECT t.readiness FROM unattended_mission_transitions t"
                    "   WHERE t.mission_id=m.mission_id ORDER BY t.ordinal DESC "
                    "LIMIT 1), m.readiness),"
                    " COALESCE((SELECT t.measured_outcome FROM unattended_mission_transitions t"
                    "   WHERE t.mission_id=m.mission_id ORDER BY t.ordinal DESC "
                    "LIMIT 1), m.measured_outcome)"
                    " FROM unattended_missions m"
                    " LEFT JOIN unattended_mission_campaign_bindings b ON b.mission_id=m.mission_id"
                    " LEFT JOIN campaigns c ON c.id=b.campaign_id"
                    " ORDER BY m.mission_id"
                ).fetchall()
            ],
        }

    app.include_router(api)
    if frontend_dist is not None:
        dist = Path(frontend_dist)
        if not dist.is_dir() or not (dist / "index.html").is_file():
            raise ValueError(
                f"frontend build is absent at '{dist}'; run `cd frontend && npm run build`"
            )
        assets = dist / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse(status_code=404, content={"detail": "not found"})
            return FileResponse(dist / "index.html", media_type="text/html")

    return app


__all__ = ["ResultsViewerSettings", "create_results_viewer"]
