"""Read-only approved-package/audit-result endpoints (PR2, spec
`web-api`, requirement "Read Endpoints Are Projection-Oriented With One
Reconciliation Exception").

Every handler here calls only SELECT-backed repository methods
(`list_approved_packages`, `list_for_package`, `list_audit_results`,
`exists`) -- no `insert`/`record`/`approve` call anywhere in this
module."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from rtb.api.deps import get_conn
from rtb.api.models import ApprovedPackageResponse, AuditResultResponse
from rtb.storage.audits import AuditResultRepository
from rtb.storage.campaigns import ApprovedPackageRepository

router = APIRouter()


@router.get("/approved-packages", response_model=list[ApprovedPackageResponse])
def list_approved_packages(
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[ApprovedPackageResponse]:
    packages = ApprovedPackageRepository(conn).list_approved_packages()
    return [ApprovedPackageResponse.from_record(package) for package in packages]


@router.get(
    "/approved-packages/{approved_package_id}/audits",
    response_model=list[AuditResultResponse],
)
def list_audits_for_package(
    approved_package_id: int, conn: sqlite3.Connection = Depends(get_conn)
) -> list[AuditResultResponse]:
    # Bugfix, `jd-fix-round-1` FIX-5: an unknown `approved_package_id`
    # must 404, matching `GET /campaigns/{id}/candidates` -- without this
    # check, `list_for_package()` on an unknown id returns 200 `[]`,
    # indistinguishable from a real package with zero audits.
    if not ApprovedPackageRepository(conn).exists(approved_package_id):
        raise HTTPException(
            status_code=404,
            detail=f"approved_package_id {approved_package_id!r} not found",
        )
    results = AuditResultRepository(conn).list_for_package(approved_package_id)
    return [AuditResultResponse.from_audit_result(result) for result in results]


@router.get("/audit-results", response_model=list[AuditResultResponse])
def list_audit_results(
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[AuditResultResponse]:
    results = AuditResultRepository(conn).list_audit_results()
    return [AuditResultResponse.from_audit_result(result) for result in results]
