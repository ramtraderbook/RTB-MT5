"""The account a library version's own evaluation was validated under (T4b2c).

A version's risk and lot bounds are account-currency quantities. The only record
in this codebase that binds them to a verified account currency is the stored
execution profile of the NATIVE campaign that evaluated the version. This module
holds the ONE read-only rule that finds it, used by both of its consumers:

- the local reuse preview (`rtb.strategy_library.preview`), on the database
  that holds the version's own native history;
- the durable version authority (`rtb.strategy_library.authority`), which runs
  it on the ORIGIN connection at retain time and attests the result, so a
  target RUN that never sees the origin can still compare currencies.

The rule: the campaign the newest evidence context names (by its immutable
public id), the profile that campaign is bound to (`campaign_execution_profiles`
is write-once: one binding per campaign, never updated or deleted), and that
profile only when it is a READY schema-v2 Model-4 record whose decoded runtime
values name a currency. Every failure returns `(None, reason)` with the actual
reason; nothing falls back to another profile, a ticker, a default currency or
the current account. Nothing here writes.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from rtb.storage.campaigns import CampaignRepository, ExecutionProfileRepository
from rtb.storage.profile_authority import validate_v2_profile_identity

__all__ = ["AuthoredAccount", "derive_authored_account"]

REQUIRED_SCHEMA_VERSION = 2
REQUIRED_MODEL = 4


@dataclass(frozen=True, slots=True)
class AuthoredAccount:
    """The minimal fact: which campaign, which bound profile, which currency."""

    campaign_id: str
    campaign_row_id: int
    profile_id: int
    profile_sha256: str
    schema_version: int
    model: int
    currency: str


def derive_authored_account(
    conn: sqlite3.Connection, context: Mapping[str, object] | None
) -> tuple[AuthoredAccount | None, str]:
    """The account the version's OWN evaluation was validated under, or `(None, reason)`.

    `context` is the newest native evidence context of the version. Read-only:
    only SELECTs through the existing repositories.
    """
    if context is None:
        return None, "no native evidence context is recorded for this version"
    campaign_key = text_or_none(context.get("campaign_id"))
    if campaign_key is None:
        return None, "the version's evidence context names no campaign"
    try:
        campaign = CampaignRepository(conn).get(campaign_key)
    except KeyError:
        return None, f"the native campaign {campaign_key!r} is no longer registered"
    profiles = ExecutionProfileRepository(conn)
    binding = profiles.project_for_campaign(campaign.id)
    if binding.profile_id is None:
        return None, (
            f"native campaign {campaign_key!r} has no bound execution profile, so the "
            "account it was validated under is not recorded"
        )
    for projection in profiles.list_stored():
        if projection.record.id != binding.profile_id:
            continue
        if projection.readiness != "READY":
            blockers = "; ".join(projection.blockers)
            return None, (
                f"the profile bound to native campaign {campaign_key!r} is not a READY "
                f"schema-v2 Model-4 record ({blockers or 'no reason recorded'})"
            )
        values = profile_values(projection.record.profile_json, projection.record.model)
        if values is None:
            return None, (
                f"the profile bound to native campaign {campaign_key!r} records no "
                "decodable runtime values"
            )
        currency = text_or_none(values.get("currency"))
        if currency is None:
            return None, (
                f"the profile bound to native campaign {campaign_key!r} records no account "
                "currency"
            )
        return AuthoredAccount(
            campaign_id=campaign_key,
            campaign_row_id=campaign.id,
            profile_id=projection.record.id,
            profile_sha256=projection.record.profile_sha256,
            schema_version=projection.record.schema_version,
            model=projection.record.model,
            currency=currency,
        ), ""
    return None, (
        f"the execution profile row bound to native campaign {campaign_key!r} is missing"
    )


def profile_values(profile_json: object, model: object) -> Mapping[str, object] | None:
    """The plain runtime values of a stored schema-v2 profile, or `None`.

    `validate_v2_profile_identity()` is the storage-safe authority the tester
    profile and the API both derive from: it checks the per-field provenance
    envelope and returns the VALUES. A profile that does not satisfy it -- a
    legacy schema-v1 row, a malformed payload -- yields `None`, which every
    caller reports as `unknown`.
    """
    if not isinstance(profile_json, str):
        return None
    try:
        payload = json.loads(profile_json)
        return validate_v2_profile_identity(model, payload)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None
