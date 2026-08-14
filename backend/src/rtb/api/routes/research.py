"""Which campaign the research MCP server binds to next.

Two routes over one small file, and the whole reason they exist is that
the alternative was a command line.

## The problem

An MCP stdio server is spawned by its CLIENT, which reads `.mcp.json`
once when the agent session opens and holds that argument vector for the
session's life. So editing `.mcp.json` does nothing to an open session,
and killing the server brings it back from the cached spec, still on the
old campaign -- both measured. Switching campaigns meant editing JSON
and restarting every agent session.

`rtb.research_binding` moved that decision into
`config/active-research.json`, which the server reads at process start.
These routes let the operator make it from the shell they are already
in, on the campaign they are already looking at, instead of composing a
command with a symbol and a timeframe the campaign row already carries.

## Why the API may touch it

`rtb.research_binding` is a LEAF -- it imports nothing from `rtb` --
exactly like `rtb.reports_root`, which this package already takes the
reports path from for the same reason. `rtb.api` never imports
`rtb.mcp`; both import the leaf.

## Read-only, and that is a decision

There is no route here that SETS the binding, and an earlier draft had
one. `backend/tests/test_api_read.py` pins that this API exposes exactly
two mutation routes, and the pin was right to refuse a third: activation
already happens where it belongs, at `POST /campaigns`, because nobody
creates a campaign they do not intend to work on. A second way to do the
same thing would be a second thing to keep right.

Re-activating an OLDER campaign is `scripts/dev.py --bind-campaign <id>`,
which is the rarer act and the one worth being explicit about.

## What this does NOT do

It starts, stops and signals nothing. A server already running keeps its
binding until its client respawns it, and this says so in the response
rather than implying the change took effect -- an operator who presses a
button and is told "done" while the server carries on unchanged is worse
off than one who was never offered the button.

It also grants nothing. The binding is a set of DEFAULTS the launcher
may use for flags an invocation omits; every refusal `python -m rtb.mcp`
performs is unchanged, including the mode rule that refuses research
flags to an `audit_readonly` terminal no matter where they came from.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError

from rtb.api.deps import get_conn, get_settings
from rtb.api.models import ResearchBindingResponse
from rtb.research_binding import (
    ActiveBindingError,
    CampaignBindingError,
    binding_for_campaign,
    load_active_binding,
    write_binding,
)
from rtb.storage.campaigns import CampaignRepository

router = APIRouter()


def _binding_path(settings: object) -> Path:
    return Path(str(settings.research_binding_path))  # type: ignore[attr-defined]


@router.get("/research/binding", response_model=ResearchBindingResponse)
def read_binding(settings: object = Depends(get_settings)) -> ResearchBindingResponse:
    """What the next research server start will bind to.

    An ABSENT file is a 200 with `campaign_id: null`, not a 404: "no
    campaign is active" is a legitimate state of a fresh checkout, and a
    404 would make the shell render an error where it should render an
    empty selector.
    """
    path = _binding_path(settings)
    try:
        binding = load_active_binding(path)
    except ActiveBindingError as error:
        # 409 rather than 500: the file is the operator's, this route did
        # not write it, and the fix is to correct or replace it. Naming
        # the reason matters more than the code -- a shell showing "the
        # binding file is invalid: <why>" is actionable.
        raise HTTPException(status_code=409, detail=str(error)) from error
    try:
        return ResearchBindingResponse(path=str(path), **_as_response(binding.values))
    except ValidationError as error:
        # `load_active_binding` checks keys and nulls, never VALUES, so a
        # hand-edited `min_trades: "thirty"` reaches here and would fail
        # response serialization as a 500. The file is the operator's and
        # the fix is theirs; 409 with the reason is the answer this route
        # already gives for every other way it can be unusable.
        raise HTTPException(
            status_code=409, detail=f"{path} holds a value of the wrong type: {error}"
        ) from error


@router.post("/campaigns/{campaign_id}/bind")
def bind_campaign_for_next_start(
    campaign_id: str,
    conn: sqlite3.Connection = Depends(get_conn),
    settings: object = Depends(get_settings),
) -> dict[str, object]:
    """Atomically prepare a campaign for the next MCP start only."""
    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as error:
        raise HTTPException(
            status_code=404, detail=f"campaign {campaign_id!r} not found"
        ) from error
    try:
        values = binding_for_campaign(
            campaign_id=campaign.campaign_id,
            spec_json=campaign.spec_json,
            train_start_utc=campaign.train_start_utc,
            train_end_utc=campaign.train_end_utc,
            oos_start_utc=campaign.oos_start_utc,
            staging_root=str(settings.staging_root),  # type: ignore[attr-defined]
        )
        write_binding(_binding_path(settings), values)
    except (CampaignBindingError, ActiveBindingError, OSError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {
        "file_campaign_id": campaign.campaign_id,
        "binding_path": str(_binding_path(settings)),
        "ready_for_next_start": True,
        "open_session_cannot_be_updated": True,
    }


def _as_response(values: dict[str, object]) -> dict[str, object]:
    """Every field, present or null.

    Spelled out rather than splatted so a field added to the binding does
    not silently start flowing to the shell without anyone deciding it
    should.
    """
    return {
        "campaign_id": values.get("campaign_id"),
        "symbol": values.get("symbol"),
        "period": values.get("period"),
        "from_date": values.get("from_date"),
        "to_date": values.get("to_date"),
        "min_trades": values.get("min_trades"),
        "staging_root": values.get("staging_root"),
    }
