"""Read-only download of one verified strategy source bundle."""
from __future__ import annotations

import io
import sqlite3
import zipfile

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from rtb.api.deps import ApiSettings, get_settings
from rtb.api.routes import strategy_library as library
from rtb.storage.errors import StorageError

router = APIRouter()


@router.get('/strategy-library/{library_strategy_id}/versions/{version_id}/export.zip')
def export_version(
    library_strategy_id: str,
    version_id: str,
    settings: ApiSettings = Depends(get_settings),
    conn: sqlite3.Connection = Depends(library.get_library_conn),
    origin_key: str | None = Query(default=None, pattern=library._ORIGIN_KEY_PATTERN),
) -> Response:
    from rtb.strategy_library.export import ExportRefused, build_bundle

    try:
        if origin_key is None:
            service = library._preview_service(settings, conn)
            bundle = build_bundle(service, library_strategy_id, version_id)
        else:
            catalogue = library._catalogue_module()
            preview = library._preview_module()
            try:
                with catalogue.open_origin(
                    artifact_root=preview.default_library_artifact_root(settings.generation_root),
                    kernel_root=preview.default_kernel_root(), origin_key=origin_key, detail=True,
                ) as session:
                    bundle = build_bundle(session.preview(), library_strategy_id, version_id)
            except catalogue.CatalogueOriginError as exc:
                raise library._origin_unavailable(exc) from exc
    except ExportRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except StorageError as exc:
        raise library._translate(exc) from exc
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(bundle.items()):
            archive.writestr(name, data)
    return Response(output.getvalue(), media_type='application/zip', headers={
        'Content-Disposition': f'attachment; filename="{library_strategy_id}-{version_id}.zip"',
    })
