"""Read-only classic walk-forward recommendation for new campaigns."""

from dataclasses import asdict

from fastapi import APIRouter, HTTPException

from rtb.walkforward.policy import CLASSIC_WF_POLICY_VERSION, resolve_classic_walk_forward

router = APIRouter()


@router.get("/walk-forward-policy")
def walk_forward_policy(timeframe: str, train_start: str, train_end: str) -> dict:
    """Resolve using the exclusive in-sample end (the OOS boundary)."""
    try:
        config = resolve_classic_walk_forward(timeframe, train_start, train_end)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"policy_version": CLASSIC_WF_POLICY_VERSION, "walk_forward": asdict(config)}
