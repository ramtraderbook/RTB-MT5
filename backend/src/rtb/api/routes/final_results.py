"""Read-only catalogue of persisted, completed final evaluations."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from rtb.api.deps import _REPO_ROOT, get_conn, get_settings
from rtb.api.family_search_cost import attach_family_search_cost
from rtb.api.models import (
    FinalResultArtifactResponse,
    FinalResultAssetCountResponse,
    FinalResultDemoPackageResponse,
    FinalResultDetailResponse,
    FinalResultListResponse,
    FinalResultResponse,
    TradeMetricRunsResponse,
)
from rtb.final_results_sources import (
    FinalResultsSource,
    FinalResultsSourceError,
    load_final_results_sources,
)
from rtb.storage.evaluation_read_model import (
    FinalEvaluation,
    get_final_evaluation,
    list_final_evaluations,
)
from rtb.storage.final_results_report import (
    _detail,
    get_multi_source_report_detail,
    get_source_final_evaluation,
    list_multi_source_report_catalogue,
)
from rtb.storage.trade_metrics import read_trade_metrics

router = APIRouter()


def _report_sources(settings: object) -> tuple[FinalResultsSource, ...]:
    """Resolve the same closed source set for catalogue and detail links."""
    registry_path = getattr(settings, "final_results_sources_path", None)
    if registry_path is None:
        return (
            FinalResultsSource("operational", "Operational database", Path(settings.db_path), None),
        )
    try:
        return load_final_results_sources(
            registry_path, api_db_path=settings.db_path, repo_root=_REPO_ROOT
        )
    except FinalResultsSourceError as exc:
        raise HTTPException(
            status_code=503, detail=f"final-results source registry is invalid: {exc}"
        ) from exc


def _summary(item: FinalEvaluation) -> FinalResultResponse:
    return FinalResultResponse(
        candidate_id=item.candidate_id,
        campaign_id=item.campaign_id,
        oos_outcome=item.oos_outcome,
        oos_sample_advisory=item.oos_sample_advisory,
        verdict=item.verdict,
        completion=item.completion,
        evidence_integrity=item.evidence_integrity,
        final_oos_recorded_at_utc=item.final_oos_recorded_at_utc,
        strategy_id=item.strategy_id,
        strategy_version=item.strategy_version,
        symbol=item.symbol,
        timeframe=item.timeframe,
        total_net_profit=item.total_net_profit,
        profit_factor=item.profit_factor,
        return_to_max_drawdown=item.return_to_max_drawdown,
        max_drawdown=item.max_drawdown,
        max_drawdown_percent=item.max_drawdown_percent,
        total_trades=item.total_trades,
    )


def _demo_package(
    item: FinalEvaluation, source_db: Path
) -> FinalResultDemoPackageResponse | None:
    """Where an APPROVED result's demo package lives; None for any other verdict."""
    if item.verdict != "approved":
        return None
    from rtb.approved_location import demo_package

    package = demo_package(_REPO_ROOT, item.candidate_id, source_db=source_db)
    return None if package is None else FinalResultDemoPackageResponse(**package)


def _detail_response(
    item: FinalEvaluation, source_db: Path | None = None, detail: dict | None = None
) -> FinalResultDetailResponse:
    """One typed detail projection, shared by the operational and source routes."""
    return FinalResultDetailResponse(
        **_summary(item).model_dump(),
        demo_package=None if source_db is None else _demo_package(item, source_db),
        final_oos_metrics=item.final_oos_metrics,
        trade_metrics=None if detail is None else TradeMetricRunsResponse(
            selected_is=detail["selected_is"]["trade_metrics"],
            final_oos=detail["final_oos"]["trade_metrics"],
        ),
        artifacts={
            "approved_package": FinalResultArtifactResponse(
                available=item.approved_package_available
            ),
            "final_oos_metrics": FinalResultArtifactResponse(
                available=item.final_oos_metrics is not None
            ),
        },
    )


@router.get("/backtests/{backtest_id}/trade-metrics")
def get_backtest_trade_metrics(
    backtest_id: int, conn: Annotated[sqlite3.Connection, Depends(get_conn)]
) -> dict:
    try:
        return read_trade_metrics(conn, backtest_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="backtest not found") from exc


@router.get("/final-results", response_model=FinalResultListResponse)
def list_results(
    conn: Annotated[sqlite3.Connection, Depends(get_conn)],
    verdict: Literal["approved", "rejected", "positive_inconclusive"] | None = None,
    symbol: str | None = None,
    timeframe: str | None = None,
    campaign_id: str | None = None,
    search: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FinalResultListResponse:
    items, total, counters, asset_counts = list_final_evaluations(
        conn,
        verdict=verdict,
        symbol=symbol,
        timeframe=timeframe,
        campaign_id=campaign_id,
        search=search,
        limit=limit,
        offset=offset,
    )
    return FinalResultListResponse(
        items=[_summary(item) for item in items],
        total=total,
        counters=counters,
        asset_counts=[
            FinalResultAssetCountResponse(
                symbol=item.symbol, timeframe=item.timeframe, count=item.count
            )
            for item in asset_counts
        ],
        limit=limit,
        offset=offset,
    )


@router.get("/final-results-report")
def list_visual_results(
    settings: Annotated[object, Depends(get_settings)],
    verdict: Literal["approved", "rejected", "positive_inconclusive"] | None = None,
    symbol: str | None = None,
    timeframe: str | None = None,
    campaign_id: str | None = None,
    search: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, object]:
    sources = _report_sources(settings)
    return list_multi_source_report_catalogue(
        sources,
        verdict=verdict,
        symbol=symbol,
        timeframe=timeframe,
        campaign_id=campaign_id,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/final-results-report/sources/{source_id}/{candidate_id}")
def get_source_visual_result(
    source_id: str, candidate_id: str, settings: Annotated[object, Depends(get_settings)]
) -> dict[str, object]:
    sources = _report_sources(settings)
    detail = get_multi_source_report_detail(sources, source_id, candidate_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="completed final evaluation not found")
    source = next(entry for entry in sources if entry.source_id == source_id)
    return attach_family_search_cost(
        detail,
        sources=sources,
        repo_root=_REPO_ROOT,
        source_db_path=source.path,
        registry_path=getattr(settings, "final_results_sources_path", None),
    )


@router.get("/final-results-report/{candidate_id}")
def get_visual_result(
    candidate_id: str, settings: Annotated[object, Depends(get_settings)]
) -> dict[str, object]:
    # Preserve root-only compatibility while reusing its explicit artifact binding.
    root = next(
        (
            source
            for source in _report_sources(settings)
            if source.source_id == "operational"
            and source.path.resolve() == Path(settings.db_path).resolve()
        ),
        FinalResultsSource("operational", "Operational database", Path(settings.db_path), None),
    )
    detail = get_multi_source_report_detail((root,), "operational", candidate_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="completed final evaluation not found")
    return attach_family_search_cost(
        detail,
        sources=_report_sources(settings),
        repo_root=_REPO_ROOT,
        source_db_path=root.path,
        registry_path=getattr(settings, "final_results_sources_path", None),
    )


@router.get(
    "/final-results/sources/{source_id}/{candidate_id}",
    response_model=FinalResultDetailResponse,
)
def get_source_result(
    source_id: str,
    candidate_id: str,
    settings: Annotated[object, Depends(get_settings)],
) -> FinalResultDetailResponse:
    """Typed detail from ONE confined read-only source declared for the report.

    The selected source decides the identity, so two sources holding the same
    candidate id stay two distinct results. Nothing is copied and no database
    is migrated: the source is opened ``mode=ro`` and must already carry this
    checkout's schema. An unknown source, an unavailable source, a candidate
    outside the source's declared campaign scope, and an absent candidate all
    fail closed with the same refusal.
    """
    sources = _report_sources(settings)
    item = get_source_final_evaluation(sources, source_id, candidate_id)
    if item is None:
        raise HTTPException(status_code=404, detail="completed final evaluation not found")
    source = next(entry for entry in sources if entry.source_id == source_id)
    detail = get_multi_source_report_detail(sources, source_id, candidate_id)
    return _detail_response(item, Path(source.path), detail)


@router.get("/final-results/{candidate_id}", response_model=FinalResultDetailResponse)
def get_result(
    candidate_id: str,
    conn: Annotated[sqlite3.Connection, Depends(get_conn)],
    settings: Annotated[object, Depends(get_settings)],
) -> FinalResultDetailResponse:
    item = get_final_evaluation(conn, candidate_id)
    if item is None:
        raise HTTPException(status_code=404, detail="completed final evaluation not found")
    return _detail_response(item, Path(settings.db_path), _detail(conn, item))
