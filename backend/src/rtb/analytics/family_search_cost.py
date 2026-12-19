"""Family-level search cost: read-only trial aggregation across isolated missions.

Informational only. Nothing computed here is a gate and no caller may use it to
change a verdict, candidate state, out-of-sample decision or the promotion
``search_cost`` input (feature ``family-search-cost``, spec S2).

The campaign-only figure answers "how many times did THIS campaign's search
look?". A strategy family spans authored revisions published under one
``library_strategy_id`` and evaluated on the same symbol, timeframe and
in-sample window across isolated mission databases. This module sums the
funnel trial counts of every campaign in that family so the reporting layer can
show the deflated Sharpe computed with the family total next to the
campaign-only figure (S1, S4, S5).

Every database other than the caller's own is read through the existing
read-only final-results/prior-sources registry (``config/final-results-sources.json``
via ``rtb.final_results_sources``). Each campaign is counted once even when two
sources hold copies with the same public campaign id. An unreadable or
unverified source makes the figure ``partial`` (or ``unavailable`` when nothing
is measurable); it is never silently counted as zero.

The deflated figure is computed with the SAME ``deflated_sharpe_ratio`` the
existing ``search_cost`` / ``funnel_search_cost`` surfaces use and is
approximate search-cost evidence, never a gate. No SQLite state is written:
connections are opened ``mode=ro`` with ``PRAGMA query_only=ON`` and only
SELECT statements are issued.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from rtb.analytics.sharpe import SharpeAssessment, deflated_sharpe_ratio
from rtb.final_results_sources import (
    FinalResultsSource,
    load_family_registry_sources,
    unresolved_operational_sources,
    unverified_discovery_roots,
)

__all__ = [
    "CampaignTrialTotal",
    "FamilyCampaign",
    "FamilyKey",
    "FamilyTrialSummary",
    "campaign_family_key_from_path",
    "campaign_trial_total_from_path",
    "family_search_cost_payload",
    "load_family_sources",
    "parse_family_search_cost",
    "read_family_search_cost_sidecar",
    "resolve_campaign_family_key",
    "resolve_campaign_trial_total",
    "summarize_family_trials",
    "unavailable_family_search_cost_payload",
]

_STATUSES = frozenset({"complete", "partial", "unavailable"})
_SQLITE_HEADER = b"SQLite format 3\x00"
_UNREADABLE_CANDIDATES = "\x00unreadable-candidates"


class _UnsetFamilyKey:
    __slots__ = ()


_UNSET_FAMILY_KEY = _UnsetFamilyKey()


@dataclass(frozen=True, slots=True)
class FamilyKey:
    """The identity a strategy family shares across isolated campaign databases."""

    library_strategy_id: str
    symbol: str
    timeframe: str
    train_start_utc: str
    train_end_utc: str
    validation_start_utc: str
    validation_end_utc: str


@dataclass(frozen=True, slots=True)
class FamilyCampaign:
    """One observed campaign in a family and its measured funnel trial count."""

    campaign_id: str
    source_id: str
    trial_count: int | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class CampaignTrialTotal:
    """Verified funnel trial total across every candidate of one campaign."""

    trial_count: int | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class _CandidateTrial:
    trial_count: int | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class FamilyTrialSummary:
    """The summed family trial evidence before any Sharpe arithmetic."""

    status: str
    reason: str | None
    key: FamilyKey | None
    family_trial_count: int | None
    campaign_trial_count: int | None
    measured_campaigns: int
    unmeasured_campaigns: int
    campaigns: tuple[FamilyCampaign, ...]
    unverified_sources: tuple[dict[str, str], ...]


def _unverified(source_path: str, source_id: str | None, reason: str) -> dict[str, str]:
    entry = {"path": source_path, "reason": reason}
    if source_id is not None:
        entry["source_id"] = source_id
    return entry


def _merge_unverified(
    *groups: Sequence[dict[str, str]] | tuple[dict[str, str], ...]
) -> tuple[dict[str, str], ...]:
    seen: set[tuple[str, str]] = set()
    result: list[dict[str, str]] = []
    for group in groups:
        for entry in group:
            key = (str(entry.get("path", "")), str(entry.get("reason", "")))
            if key in seen:
                continue
            seen.add(key)
            result.append(dict(entry))
    result.sort(key=lambda item: (item.get("path", ""), item.get("reason", "")))
    return tuple(result)


def load_family_sources(
    registry_path: str | Path,
    *,
    repo_root: Path,
    api_db_path: str | Path | None = None,
) -> tuple[tuple[FinalResultsSource, ...], tuple[dict[str, str], ...]]:
    """Load the existing read-only registry, reporting unreadable roots.

    A missing or invalid registry is an unverified source, never an empty
    successful read: callers turn that into ``partial`` / ``unavailable`` and
    never count it as zero. An operational ``api`` entry is skipped as a source
    when the caller supplied no operational database path (the file-writing
    report sink), but it is reported as unverified so incomplete coverage is
    never labelled complete; callers that know the path (the API) pass
    ``api_db_path`` and read the complete declared set.
    """
    registry = Path(registry_path)
    try:
        sources = load_family_registry_sources(
            registry, api_db_path=api_db_path, repo_root=repo_root
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        detail = f"{type(exc).__name__}: {exc}"
        return (), (
            _unverified(str(registry), None, f"registry is unavailable: {detail}"),
        )
    try:
        missing_roots = unverified_discovery_roots(registry, repo_root=repo_root)
        missing_operational = unresolved_operational_sources(
            registry, api_db_path=api_db_path
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        return sources, (
            _unverified(str(registry), None, f"discovery roots are unreadable: {exc}"),
        )
    return sources, missing_roots + missing_operational


def _connect_readonly(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise OSError("source database is missing")
    with path.open("rb") as handle:
        if handle.read(16) != _SQLITE_HEADER:
            raise sqlite3.DatabaseError("source is not a SQLite database")
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        present = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaigns'"
        ).fetchone()
        if present is None:
            raise sqlite3.DatabaseError("source has no campaigns table")
    except Exception:
        connection.close()
        raise
    return connection


def _library_ids(
    conn: sqlite3.Connection, campaign_db_id: object, campaign_public_id: object
) -> set[str]:
    identifiers: set[str] = set()
    queries = (
        (
            "SELECT library_strategy_id FROM authored_revision_bindings WHERE campaign_id=?",
            (campaign_db_id,),
        ),
        (
            "SELECT v.library_strategy_id FROM strategy_library_evaluation_links l "
            "JOIN strategy_library_versions v ON v.version_id=l.version_id "
            "WHERE l.campaign_id=?",
            (campaign_db_id,),
        ),
        (
            "SELECT v.library_strategy_id FROM strategy_library_technical_evidence e "
            "JOIN strategy_library_versions v ON v.version_id=e.version_id "
            "JOIN strategy_designs d ON d.design_id=e.design_id AND d.campaign_id=? "
            "WHERE e.campaign_id=?",
            (campaign_db_id, campaign_public_id),
        ),
        (
            "SELECT library_strategy_id FROM strategy_library_registration_pending "
            "WHERE campaign_id=?",
            (campaign_public_id,),
        ),
    )
    for sql, parameters in queries:
        try:
            rows = conn.execute(sql, parameters).fetchall()
        except sqlite3.Error:
            continue
        for row in rows:
            value = row[0] if row else None
            if isinstance(value, str) and value:
                identifiers.add(value)
    return identifiers


def _row_key(conn: sqlite3.Connection, row: Sequence[object]) -> FamilyKey | None:
    (
        campaign_db_id, campaign_public, train_start, train_end,
        validation_start, validation_end, spec_json,
    ) = row
    if not isinstance(campaign_public, str) or not campaign_public:
        return None
    for value in (train_start, train_end, validation_start, validation_end):
        if not isinstance(value, str) or not value:
            return None
    try:
        spec = json.loads(str(spec_json))
    except (TypeError, ValueError):
        return None
    if not isinstance(spec, dict):
        return None
    symbol, timeframe = spec.get("symbol"), spec.get("timeframe")
    if not (isinstance(symbol, str) and symbol and isinstance(timeframe, str) and timeframe):
        return None
    identifiers = _library_ids(conn, campaign_db_id, campaign_public)
    if len(identifiers) != 1:
        return None
    return FamilyKey(
        library_strategy_id=next(iter(identifiers)),
        symbol=symbol,
        timeframe=timeframe,
        train_start_utc=train_start,
        train_end_utc=train_end,
        validation_start_utc=validation_start,
        validation_end_utc=validation_end,
    )


def _row_components(row: Sequence[object]) -> tuple[str, str, str, str, str, str] | None:
    (
        _campaign_db_id, _campaign_public, train_start, train_end,
        validation_start, validation_end, spec_json,
    ) = row
    for value in (train_start, train_end, validation_start, validation_end):
        if not isinstance(value, str) or not value:
            return None
    try:
        spec = json.loads(str(spec_json))
    except (TypeError, ValueError):
        return None
    if not isinstance(spec, dict):
        return None
    symbol, timeframe = spec.get("symbol"), spec.get("timeframe")
    if not (isinstance(symbol, str) and symbol and isinstance(timeframe, str) and timeframe):
        return None
    return symbol, timeframe, train_start, train_end, validation_start, validation_end


def resolve_campaign_family_key(
    conn: sqlite3.Connection, campaign_public_id: str
) -> FamilyKey | None:
    """Resolve a campaign's family key from its own persisted evidence."""
    try:
        row = conn.execute(
            "SELECT id,campaign_id,train_start_utc,train_end_utc,validation_start_utc,"
            "validation_end_utc,spec_json FROM campaigns WHERE campaign_id=?",
            (campaign_public_id,),
        ).fetchone()
    except sqlite3.Error:
        return None
    if row is None:
        return None
    return _row_key(conn, row)


def campaign_family_key_from_path(
    database_path: str | Path, campaign_public_id: str
) -> FamilyKey | None:
    """Read one campaign's family key from a confined source, read-only."""
    try:
        conn = _connect_readonly(Path(database_path))
    except Exception:
        return None
    try:
        return resolve_campaign_family_key(conn, campaign_public_id)
    finally:
        conn.close()


def _candidate_trial_map(
    conn: sqlite3.Connection, campaign_db_id: object
) -> tuple[dict[str, _CandidateTrial] | None, str | None]:
    """Per-candidate verified funnel evidence for one campaign copy."""
    try:
        candidates = conn.execute(
            "SELECT id, candidate_id FROM candidates WHERE campaign_id=? ORDER BY id",
            (campaign_db_id,),
        ).fetchall()
    except sqlite3.Error:
        return None, "campaign candidates could not be read"
    # Local import keeps the module's import graph pure and avoids a storage
    # dependency at import time for the analytics package's other consumers.
    from rtb.storage.evidence import StagedOptimizationRepository

    repository = StagedOptimizationRepository(conn)
    evidence_by_candidate: dict[str, _CandidateTrial] = {}
    for candidate_db_id, candidate_public in candidates:
        candidate_key = (
            candidate_public
            if isinstance(candidate_public, str) and candidate_public
            else f"#{candidate_db_id}"
        )
        try:
            evidence = repository.funnel_search_cost(candidate_db_id)
        except Exception as exc:  # fail closed: never count an unreadable trial set as zero
            evidence_by_candidate[candidate_key] = _CandidateTrial(
                None, f"funnel trial count is unavailable: {type(exc).__name__}"
            )
            continue
        count = evidence.get("trial_count")
        if evidence.get("status") != "complete" or type(count) is not int or count < 1:
            reason = evidence.get("reason")
            evidence_by_candidate[candidate_key] = _CandidateTrial(
                None,
                reason if isinstance(reason, str) and reason
                else "funnel search evidence is unavailable",
            )
            continue
        evidence_by_candidate[candidate_key] = _CandidateTrial(count, None)
    return evidence_by_candidate, None


def _aggregate_candidate_trials(
    candidates: Mapping[str, _CandidateTrial]
) -> CampaignTrialTotal:
    if not candidates:
        return CampaignTrialTotal(None, "campaign has no candidate")
    total = 0
    for candidate_key in sorted(candidates):
        trial = candidates[candidate_key]
        if trial.trial_count is None:
            return CampaignTrialTotal(
                None, trial.reason or "funnel search evidence is unavailable"
            )
        total += trial.trial_count
    if total < 1:
        return CampaignTrialTotal(None, "funnel trial count is unavailable")
    return CampaignTrialTotal(total, None)


def _preferred_candidate_trial(
    first: _CandidateTrial, second: _CandidateTrial
) -> _CandidateTrial:
    """Prefer verified evidence, and the larger count when both are verified."""
    if first.trial_count is None:
        return second if second.trial_count is not None else first
    if second.trial_count is None:
        return first
    return second if second.trial_count > first.trial_count else first


def _merge_candidate_maps(
    current: Mapping[str, _CandidateTrial],
    incoming: Mapping[str, _CandidateTrial],
) -> tuple[dict[str, _CandidateTrial], bool]:
    merged = dict(current)
    changed = False
    for candidate_key, incoming_trial in incoming.items():
        existing = merged.get(candidate_key)
        if existing is None:
            merged[candidate_key] = incoming_trial
            changed = True
            continue
        preferred = _preferred_candidate_trial(existing, incoming_trial)
        if preferred != existing:
            merged[candidate_key] = preferred
            changed = True
    return merged, changed


def _campaign_trial_count(
    conn: sqlite3.Connection, campaign_db_id: object
) -> CampaignTrialTotal:
    candidates, failure = _candidate_trial_map(conn, campaign_db_id)
    if failure is not None or candidates is None:
        return CampaignTrialTotal(None, failure or "campaign candidates could not be read")
    return _aggregate_candidate_trials(candidates)


def resolve_campaign_trial_total(
    conn: sqlite3.Connection, campaign_public_id: str
) -> CampaignTrialTotal:
    """Sum verified funnel trial counts over every candidate of one campaign."""
    try:
        row = conn.execute(
            "SELECT id FROM campaigns WHERE campaign_id=?", (campaign_public_id,)
        ).fetchone()
    except sqlite3.Error:
        return CampaignTrialTotal(None, "campaign candidates could not be read")
    if row is None:
        return CampaignTrialTotal(None, "campaign is unavailable")
    return _campaign_trial_count(conn, row[0])


def campaign_trial_total_from_path(
    database_path: str | Path, campaign_public_id: str
) -> CampaignTrialTotal:
    """Read one campaign's cross-candidate trial total read-only."""
    try:
        conn = _connect_readonly(Path(database_path))
    except Exception as exc:
        return CampaignTrialTotal(
            None, f"current campaign database is unreadable: {type(exc).__name__}"
        )
    try:
        return resolve_campaign_trial_total(conn, campaign_public_id)
    finally:
        conn.close()


def _probe_current_key(
    sources: Sequence[FinalResultsSource], current_campaign_id: str
) -> tuple[FamilyKey | None, list[dict[str, str]]]:
    failures: list[dict[str, str]] = []
    for source in sources:
        try:
            conn = _connect_readonly(Path(source.path))
        except Exception as exc:
            failures.append(_unverified(
                str(source.path), source.source_id, f"unreadable source: {type(exc).__name__}"
            ))
            continue
        try:
            row = conn.execute(
                "SELECT id,campaign_id,train_start_utc,train_end_utc,validation_start_utc,"
                "validation_end_utc,spec_json FROM campaigns WHERE campaign_id=?",
                (current_campaign_id,),
            ).fetchone()
            if row is not None:
                return _row_key(conn, row), failures
        except sqlite3.Error:
            pass
        finally:
            conn.close()
    return None, failures


def summarize_family_trials(
    sources: Sequence[FinalResultsSource],
    *,
    current_campaign_id: str | None,
    current_key: FamilyKey | None | _UnsetFamilyKey = _UNSET_FAMILY_KEY,
    current_trial_count: int | None = None,
    current_trial_reason: str | None = None,
    current_resolved: bool = False,
    unverified_sources: Sequence[dict[str, str]] = (),
) -> FamilyTrialSummary:
    """Sum funnel trial counts for every campaign in the current family.

    An explicit ``current_key=None`` (or ``current_resolved=True``) is an
    authoritative live resolution of the current campaign: it never falls back
    to an archive copy found in ``sources``. Omission keeps the legacy probe of
    the registered sources for callers that did not resolve the campaign.
    """
    identity_resolved = not isinstance(current_key, _UnsetFamilyKey)
    if isinstance(current_key, _UnsetFamilyKey):
        current_key = None
    if current_trial_count is not None and (
        type(current_trial_count) is not int or current_trial_count < 1
    ):
        current_trial_count = None
    if current_key is None:
        if current_campaign_id is None:
            merged = _merge_unverified(unverified_sources)
            return FamilyTrialSummary(
                "unavailable", "campaign family identity is unavailable", None, None, None,
                0, 0, (), merged,
            )
        if identity_resolved or current_resolved:
            merged = _merge_unverified(unverified_sources)
            return FamilyTrialSummary(
                "unavailable", "current campaign family identity is unavailable", None, None,
                None, 0, 0, (), merged,
            )
        current_key, probe_failures = _probe_current_key(sources, current_campaign_id)
        if current_key is None:
            merged = _merge_unverified(unverified_sources, probe_failures)
            return FamilyTrialSummary(
                "unavailable", "current campaign family identity is unavailable", None, None,
                None, 0, 0, (), merged,
            )
    key = current_key
    candidate_maps: dict[str, dict[str, _CandidateTrial]] = {}
    candidate_sources: dict[str, str] = {}
    source_failures: list[dict[str, str]] = []
    for source in sources:
        try:
            conn = _connect_readonly(Path(source.path))
        except Exception as exc:
            source_failures.append(_unverified(
                str(source.path), source.source_id, f"unreadable source: {type(exc).__name__}"
            ))
            continue
        try:
            try:
                rows = conn.execute(
                    "SELECT id,campaign_id,train_start_utc,train_end_utc,validation_start_utc,"
                    "validation_end_utc,spec_json FROM campaigns ORDER BY id"
                ).fetchall()
            except sqlite3.Error as exc:
                source_failures.append(_unverified(
                    str(source.path), source.source_id,
                    f"readable metadata failed: {type(exc).__name__}",
                ))
                continue
            for row in rows:
                components = _row_components(row)
                if components is None:
                    continue
                campaign_public = row[1]
                if not isinstance(campaign_public, str) or not campaign_public:
                    continue
                if components != (
                    key.symbol, key.timeframe, key.train_start_utc, key.train_end_utc,
                    key.validation_start_utc, key.validation_end_utc,
                ):
                    continue
                identifiers = _library_ids(conn, row[0], campaign_public)
                if identifiers != {key.library_strategy_id}:
                    continue
                copy_map, failure = _candidate_trial_map(conn, row[0])
                if failure is not None or copy_map is None:
                    copy_map = {
                        _UNREADABLE_CANDIDATES: _CandidateTrial(
                            None, failure or "campaign candidates could not be read"
                        )
                    }
                existing_map = candidate_maps.get(campaign_public)
                if existing_map is None:
                    candidate_maps[campaign_public] = dict(copy_map)
                    candidate_sources[campaign_public] = source.source_id
                    continue
                merged_map, changed = _merge_candidate_maps(existing_map, copy_map)
                candidate_maps[campaign_public] = merged_map
                if changed:
                    candidate_sources[campaign_public] = source.source_id
        finally:
            conn.close()
    records: dict[str, FamilyCampaign] = {}
    for campaign_public, candidate_map in candidate_maps.items():
        total = _aggregate_candidate_trials(candidate_map)
        records[campaign_public] = FamilyCampaign(
            campaign_public,
            candidate_sources[campaign_public],
            total.trial_count,
            total.reason,
        )
    if current_campaign_id:
        existing = records.get(current_campaign_id)
        explicit_trials = current_resolved or current_trial_reason is not None
        if explicit_trials:
            count = current_trial_count
        else:
            count = current_trial_count if current_trial_count is not None else (
                existing.trial_count if existing is not None else None
            )
        if count is not None:
            reason = None
        elif current_trial_reason is not None:
            reason = current_trial_reason
        elif current_resolved:
            reason = "current campaign trial count is unavailable"
        else:
            reason = (
                (existing.reason if existing is not None else None)
                or "current campaign trial count is unavailable"
            )
        records[current_campaign_id] = FamilyCampaign(
            current_campaign_id,
            existing.source_id if existing is not None else "current",
            count,
            reason,
        )
    campaigns = tuple(sorted(records.values(), key=lambda item: item.campaign_id))
    measured = [item for item in campaigns if item.trial_count is not None]
    unmeasured = [item for item in campaigns if item.trial_count is None]
    family_trial_count = (
        sum(int(item.trial_count) for item in measured) if measured else None
    )
    unverified = _merge_unverified(unverified_sources, source_failures)
    current_record = records.get(current_campaign_id) if current_campaign_id else None
    campaign_trial_count = current_record.trial_count if current_record is not None else None
    if family_trial_count is None:
        status = "unavailable"
        reason = "no verified family funnel trial count is available"
    elif unmeasured or unverified:
        status = "partial"
        parts: list[str] = []
        if unverified:
            parts.append(f"{len(unverified)} source(s) unverified")
        if unmeasured:
            parts.append(
                f"{len(unmeasured)} family campaign(s) without a verified funnel trial count"
            )
        reason = "; ".join(parts)
    else:
        status = "complete"
        reason = None
    return FamilyTrialSummary(
        status=status,
        reason=reason,
        key=key,
        family_trial_count=family_trial_count,
        campaign_trial_count=campaign_trial_count,
        measured_campaigns=len(measured),
        unmeasured_campaigns=len(unmeasured),
        campaigns=campaigns,
        unverified_sources=unverified,
    )


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _assessment(nets: Sequence[float], trial_count: int | None) -> SharpeAssessment:
    count = trial_count if type(trial_count) is int and trial_count >= 1 else 0
    return deflated_sharpe_ratio(list(nets), trial_count=count)


def family_search_cost_payload(
    summary: FamilyTrialSummary, net_results: Sequence[float]
) -> dict[str, object]:
    """Turn a family trial summary into the additive reporting payload.

    Uses the same ``deflated_sharpe_ratio`` function the existing campaign-only
    search-cost block uses. The family figure is informational and carries no
    gate verdict or affirmative predicate.
    """
    nets = [float(value) for value in net_results]
    family_count = summary.family_trial_count
    campaign_count = summary.campaign_trial_count
    family_assessment = _assessment(nets, family_count)
    campaign_assessment = (
        _assessment(nets, campaign_count) if campaign_count is not None else None
    )
    key = summary.key
    return {
        "source": "strategy-family",
        "status": summary.status,
        "reason": summary.reason,
        "library_strategy_id": key.library_strategy_id if key is not None else None,
        "symbol": key.symbol if key is not None else None,
        "timeframe": key.timeframe if key is not None else None,
        "is_window": (
            None
            if key is None
            else {
                "from_utc": key.train_start_utc,
                "to_utc": key.train_end_utc,
                "validation_from_utc": key.validation_start_utc,
                "validation_to_utc": key.validation_end_utc,
            }
        ),
        "trial_count": family_count,
        "campaign_trial_count": campaign_count,
        "measured_campaigns": summary.measured_campaigns,
        "unmeasured_campaigns": summary.unmeasured_campaigns,
        "unverified_sources": len(summary.unverified_sources),
        "campaigns": [
            {
                "campaign_id": item.campaign_id,
                "source_id": item.source_id,
                "trial_count": item.trial_count,
                "reason": item.reason,
            }
            for item in summary.campaigns
        ],
        "trade_count": family_assessment.sample_size,
        "sharpe_per_trade": _finite(family_assessment.observed),
        "undeflated_confidence": _finite(family_assessment.undeflated),
        "selection_bar": _finite(family_assessment.selection_bar),
        "deflated_confidence": _finite(family_assessment.deflated),
        "campaign_selection_bar": (
            _finite(campaign_assessment.selection_bar)
            if campaign_assessment is not None else None
        ),
        "campaign_deflated_confidence": (
            _finite(campaign_assessment.deflated) if campaign_assessment is not None else None
        ),
        "approximate": family_assessment.deflated is not None,
        "measurable": family_assessment.observed is not None,
        "charged": family_assessment.deflated is not None,
    }


def unavailable_family_search_cost_payload(reason: str) -> dict[str, object]:
    """The fail-closed payload when the family computation itself cannot run."""
    summary = FamilyTrialSummary(
        status="unavailable",
        reason=reason,
        key=None,
        family_trial_count=None,
        campaign_trial_count=None,
        measured_campaigns=0,
        unmeasured_campaigns=0,
        campaigns=(),
        unverified_sources=(),
    )
    return family_search_cost_payload(summary, ())


_STRING_OR_NONE = ("library_strategy_id", "symbol", "timeframe", "reason")
_INT_OR_NONE = ("trial_count", "campaign_trial_count", "trade_count")
_REQUIRED_INTS = ("measured_campaigns", "unmeasured_campaigns", "unverified_sources")
_NUMBER_OR_NONE = (
    "sharpe_per_trade", "undeflated_confidence", "selection_bar", "deflated_confidence",
    "campaign_selection_bar", "campaign_deflated_confidence",
)
_FLAGS = ("approximate", "measurable", "charged")


def _parse_campaign(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    campaign_id = value.get("campaign_id")
    source_id = value.get("source_id")
    trial_count = value.get("trial_count")
    reason = value.get("reason")
    if not isinstance(campaign_id, str) or not campaign_id:
        return None
    if not isinstance(source_id, str) or not source_id:
        return None
    if trial_count is not None and (type(trial_count) is not int or trial_count < 1):
        return None
    if reason is not None and not isinstance(reason, str):
        return None
    return {
        "campaign_id": campaign_id, "source_id": source_id,
        "trial_count": trial_count, "reason": reason,
    }


def read_family_search_cost_sidecar(report_path: str | Path) -> dict[str, object] | None:
    """Read the additive ``family_search_cost`` key from a report metric sidecar.

    Fail-soft in both directions: a missing or malformed sidecar returns
    ``None`` rather than costing a listing or failing a report emission.
    """
    from rtb.reports_root import metrics_path_for

    try:
        raw = metrics_path_for(Path(report_path)).read_text(encoding="utf-8")
        payload = json.loads(raw)
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return parse_family_search_cost(payload.get("family_search_cost"))


def parse_family_search_cost(value: object) -> dict[str, object] | None:
    """Validate and whitelist a family payload read from a sidecar or API."""
    if not isinstance(value, dict) or value.get("source") != "strategy-family":
        return None
    status = value.get("status")
    if status not in _STATUSES:
        return None
    result: dict[str, object] = {"source": "strategy-family", "status": status}
    for field in _STRING_OR_NONE:
        item = value.get(field)
        if item is not None and not isinstance(item, str):
            return None
        result[field] = item
    for field in _INT_OR_NONE:
        item = value.get(field)
        if item is not None and (type(item) is not int or item < 0):
            return None
        result[field] = item
    for field in _REQUIRED_INTS:
        item = value.get(field)
        if type(item) is not int or item < 0:
            return None
        result[field] = item
    for field in _NUMBER_OR_NONE:
        item = value.get(field)
        if item is None:
            result[field] = None
            continue
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            return None
        number = float(item)
        if not math.isfinite(number):
            return None
        result[field] = number
    for field in _FLAGS:
        item = value.get(field)
        if type(item) is not bool:
            return None
        result[field] = item
    window = value.get("is_window")
    if window is not None:
        if not isinstance(window, dict):
            return None
        cleaned: dict[str, str] = {}
        for field in ("from_utc", "to_utc", "validation_from_utc", "validation_to_utc"):
            item = window.get(field)
            if not isinstance(item, str) or not item:
                return None
            cleaned[field] = item
        if set(window) != set(cleaned):
            return None
        result["is_window"] = cleaned
    else:
        result["is_window"] = None
    campaigns = value.get("campaigns")
    if not isinstance(campaigns, list):
        return None
    parsed_campaigns: list[dict[str, object]] = []
    for item in campaigns:
        parsed = _parse_campaign(item)
        if parsed is None:
            return None
        parsed_campaigns.append(parsed)
    result["campaigns"] = parsed_campaigns
    return result
