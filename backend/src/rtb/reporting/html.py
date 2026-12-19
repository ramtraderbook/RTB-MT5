"""The self-contained HTML report for ONE backtest.

`render_backtest_page()` is a PURE function of `(analysis, generated_at)`.
It reads no clock, touches no filesystem beyond loading the static
presentation assets, and returns a string. That is what makes a
golden-file test meaningful: the same analysis and the same stamp produce
byte-identical output, so a diff in the golden file is a real change in
the report rather than a timestamp moving.

## Self-contained is a hard requirement, not a preference

The page is opened from `file://` and may later be published as an
Artifact, where a strict CSP blocks every external stylesheet, script,
font, image and network call -- and blocks them SILENTLY. A page that
linked a stylesheet would render, contain every number, and be
unreadable, with nothing in it explaining why. So the CSS and the JS are
inlined from `frontend/report/` (see `rtb.reporting.assets`), the fonts
are system stacks, and the data is embedded rather than fetched.

## The embedded payload cannot break out of its own tag

Data travels in `<script type="application/json">`. An HTML parser ends
that element at the first literal `</script` in the text, WHATEVER the
surrounding JSON quoting says -- so a deal comment or a rejection reason
containing that sequence would terminate the block early and dump the
rest of the payload into the document as markup. `rtb.reporting.document.embed_json()`
escapes `<`, `>` and `&` into their `\\uXXXX` forms, which JSON treats as
identical to the literal characters while HTML cannot see them at all.
The sequence is therefore unrepresentable rather than merely unlikely.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from rtb.reporting.assets import load_page_assets
from rtb.reporting.copy_es import COPY
from rtb.reporting.costs import CostModel, adjust_for_costs
from rtb.reporting.document import embed_json, escape_html, inject_assets
from rtb.reporting.models import BacktestAnalysis, RunIdentity
from rtb.reporting.payloads import (
    adjustment_payload,
    search_cost_payload,
    significance_payload,
)
from rtb.reporting.search_cost import SearchCostReport, search_cost_of
from rtb.reporting.significance import significance_of

__all__ = [
    "ROLE_FOR_STAGE",
    "RoleSnapshotScopeError",
    "build_payload",
    "family_search_cost_text",
    "render_backtest_page",
    "role_snapshot_payload",
]

_PAGE = "backtest"


def _label(key: str) -> str:
    value = COPY.get(key)
    return value if isinstance(value, str) else f"?{key}"


def _optional(value: object) -> object:
    """`None` passes through; everything else is left alone.

    Exists to make the intent explicit at every call site that could
    otherwise be tempted to substitute a zero. `None` reaches the page as
    JSON `null`, and the JavaScript formatters render it as an em dash --
    the contract stated in `rtb.reporting.models`.
    """
    return value


def _summary_payload(analysis: BacktestAnalysis) -> dict[str, object]:
    summary = analysis.summary
    return {
        "net_profit": summary.net_profit,
        "gross_profit": summary.gross_profit,
        "gross_loss": summary.gross_loss,
        "profit_factor": _optional(summary.profit_factor),
        "return_to_max_drawdown": _optional(summary.return_to_max_drawdown),
        "trade_count": summary.trade_count,
        "deal_count": _optional(summary.deal_count),
        "max_drawdown": summary.max_drawdown,
        "max_drawdown_percent": _optional(summary.max_drawdown_percent),
        "max_stagnation_days": _optional(summary.max_stagnation_days),
        "expected_payoff": summary.expected_payoff,
        "win_rate_percent": _optional(summary.win_rate_percent),
        "average_win": _optional(summary.average_win),
        "average_loss": _optional(summary.average_loss),
        "final_balance": _optional(summary.final_balance),
        "first_trade_at": summary.first_trade_at.isoformat() if summary.first_trade_at else None,
        "last_trade_at": summary.last_trade_at.isoformat() if summary.last_trade_at else None,
        "balance_series_starts_at": (
            summary.balance_series_starts_at.isoformat()
            if summary.balance_series_starts_at
            else None
        ),
        "balance_series_ends_at": (
            summary.balance_series_ends_at.isoformat()
            if summary.balance_series_ends_at
            else None
        ),
    }


def _integrity_payload(analysis: BacktestAnalysis) -> dict[str, object]:
    integrity = analysis.integrity
    reconciliation = integrity.reconciliation
    return {
        "orphans": [
            {
                "trade_number": span.trade_number,
                "entry_time": span.entry_time.isoformat(),
                "exit_time": span.exit_time.isoformat(),
                "hold_days": span.hold_days,
                "net": span.net,
            }
            for span in integrity.orphans
        ],
        "orphan_threshold_days": _optional(integrity.orphan_threshold_days),
        "orphan_threshold_kind": integrity.orphan_threshold_kind,
        "orphan_threshold_median_days": _optional(integrity.orphan_threshold_median_days),
        "orphan_unavailable_kind": _optional(integrity.orphan_unavailable_kind),
        "orphan_robust_multiple": integrity.orphan_robust_multiple,
        "orphan_minimum_trades": integrity.orphan_minimum_trades,
        "orphan_days": integrity.orphan_days,
        "window_days": _optional(integrity.window_days),
        "window_is_declared": integrity.window_is_declared,
        "net_attributed_to_orphans": integrity.net_attributed_to_orphans,
        "net_excluding_orphans": integrity.net_excluding_orphans,
        "trades_excluding_orphans": integrity.trades_excluding_orphans,
        "real_exposure_percent": _optional(integrity.real_exposure_percent),
        "nominal_exposure_percent": _optional(integrity.nominal_exposure_percent),
        "orphan_share_of_window_percent": _optional(integrity.orphan_share_of_window_percent),
        "orphan_share_of_net_percent": _optional(integrity.orphan_share_of_net_percent),
        "reconciliation": (
            None
            if reconciliation is None
            else {
                "entry_decisions": reconciliation.entry_decisions,
                "reported_trades": reconciliation.reported_trades,
                "missing": reconciliation.missing,
                "reconciled": reconciliation.reconciled,
            }
        ),
        "rejected_orders": [
            {
                "when": order.when.isoformat(),
                "operation": order.operation,
                "volume": order.volume,
                "is_exit": order.is_exit,
                "reason": order.reason,
            }
            for order in integrity.rejected_orders
        ],
        "journal_available": integrity.journal_available,
        "fully_analysed": integrity.fully_analysed,
        "pairing_ok": integrity.pairing_ok,
        "ambiguous_deal_count": integrity.ambiguous_deal_count,
        "concurrent_same_side_closes": integrity.concurrent_same_side_closes,
    }


def _buckets(buckets) -> list[dict[str, object]]:
    return [
        {
            "key": bucket.key,
            "label": bucket.label,
            "net": bucket.net,
            "n": bucket.trade_count,
            "wins": bucket.win_count,
            "empty": bucket.is_empty,
        }
        for bucket in buckets
    ]


ROLE_FOR_STAGE: dict[str, str] = {
    "in-sample": "initial_is",
    "winner-revalidation": "selected_is",
    "out-of-sample": "final_oos",
}
"""Which retained-extension ROLE each report stage is allowed to carry.

The map IS the scope rule at this boundary. A report names one stage of
one candidate and a role entry names one role, so only these three pairs
describe the same execution; everything else -- a smoke, diagnostic,
optimization or hand-driven `--stage` run -- has no role here at all.
"""

ROLE_SNAPSHOT_NOT_SUPPLIED = "role_snapshot_not_supplied"
ROLE_SNAPSHOT_STAGE_UNBOUND = "report_stage_has_no_role_binding"
ROLE_SNAPSHOT_NO_CANDIDATE = "report_declares_no_candidate"


class RoleSnapshotScopeError(ValueError):
    """Supplied role data that cannot be the evidence of THIS run.

    Raised rather than degraded into an "unavailable" record, because the
    two are different facts. `unavailable` says nobody retained an
    extension for this execution; this says somebody supplied one that
    contradicts the report's own identity. Rendering the second as the
    first would hide a wiring defect behind an honest-looking absence,
    and rendering either as data would attribute a foreign measurement
    to this run.

    `reason` is a stable token, so a caller -- and a test -- can branch on
    it without parsing prose.
    """

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def _role_snapshot_absent(reason: str) -> dict[str, object]:
    """The honest shape of "this report carries no verified role".

    The report's own `identity` block already publishes the scope a reader
    needs (stage, candidate, windows); repeating it here would create a
    second, independently editable authority for one fact.
    """
    return {
        "available": False,
        "unavailable_reason": reason,
        "unavailable_detail": None,
        "entry": None,
    }


_RETAINED_IDENTITY_KEYS = ("stage", "run_identity", "attempt_identity")
"""The nested `snapshot.identity` fields the entry RESTATES on itself.

`candidate_id` and `role` are compared on their own below; these three are
compared here instead, each against the entry's OWN top-level field of the
same name. The entry-level `scoped_*` fields are deliberately NOT in this
tuple: they are the authentication binding this reader resolved and matched
against, which is a DIFFERENT fact from the identity the retained payload
carries, and the two legitimately disagree -- a role with an authenticated
attempt and no retained extension is exactly that case.
"""

_ATTEMPTLESS_ROLE = ROLE_FOR_STAGE["in-sample"]
"""The one role whose own execution documents no professional attempt.

Its retained identity legitimately states `attempt_identity` as absent, and
a persisted record spells that absence either as SQL NULL or as the empty
string. Those are ONE absence and are compared as such -- HERE only. Every
other role, and every other field, is compared exactly, and no missing
value is ever defaulted to a zero, a token or an assumed identity.
"""


def _retained_identity_agrees(
    key: str, role: str, declared: dict[str, Any], entry: dict[str, Any]
) -> bool:
    """Whether the entry's own restatement of `key` matches its nested one.

    `declared` is the entry's `snapshot.identity`; `entry` is the entry that
    carries it. The comparison is INTERNAL to the record -- it says the two
    spellings of one identity agree, never that either was captured from
    this run's native artifact.
    """
    nested = declared.get(key)
    outer = entry.get(key)
    if key == "attempt_identity" and role == _ATTEMPTLESS_ROLE:
        nested = None if nested == "" else nested
        outer = None if outer == "" else outer
    return nested == outer


def _require_role_snapshot_scope(
    identity: RunIdentity, expected_role: str, entry: dict[str, Any]
) -> None:
    """Refuse any entry that is not THIS run's own role, checked exactly.

    Two PUBLIC candidate identifiers are compared as strings. The entry's
    `scoped_candidate_db_id` is a different TYPE for a different thing and
    is deliberately never consulted: no numeric identifier is guessed into
    a public one, and no public one is guessed back.

    The entry is also required to agree with ITSELF, field by field: the role
    it claims, the stage it carries, the retained `run_identity` and
    `attempt_identity` it restates on its own top level, and the
    `snapshot.identity` INSIDE the extension it is carrying -- because an
    internally inconsistent record leaves the reader unable to tell which of
    its fields is the wrong one, and picking the convenient one is how a
    foreign value ends up inside a verified block.

    What this proves is INTERNAL CONSISTENCY ONLY, and it must never be
    described as native capture verification: it cannot show that the
    retained extension was measured from the tester report this page
    describes. It reads neither that report nor the database nor the
    snapshot's source. Binding a run to its own native artifact is the
    CALLER's proof, taken before the entry reaches this boundary; this check
    only refuses an entry that contradicts itself.
    """
    role = entry.get("role")
    if role != expected_role:
        raise RoleSnapshotScopeError(
            "role_snapshot_role_mismatch",
            f"stage {identity.stage!r} carries role {expected_role!r}, entry declares {role!r}",
        )
    scoped = entry.get("scoped_candidate_id")
    if not isinstance(scoped, str) or scoped != identity.candidate_id:
        raise RoleSnapshotScopeError(
            "role_snapshot_candidate_mismatch",
            f"report is {identity.candidate_id!r}, entry is scoped to {scoped!r}",
        )
    declared_stage = entry.get("stage")
    if declared_stage is not None and ROLE_FOR_STAGE.get(declared_stage) != role:
        raise RoleSnapshotScopeError(
            "role_snapshot_stage_role_disagreement",
            f"entry declares stage {declared_stage!r}, which is not role {role!r}",
        )
    snapshot = entry.get("snapshot")
    if not isinstance(snapshot, dict):
        return
    declared = snapshot.get("identity")
    if declared is None:
        # A role whose extension could not be retained still states its own
        # absence, and `snapshot.identity` is null exactly there.
        return
    if not isinstance(declared, dict):
        raise RoleSnapshotScopeError(
            "role_snapshot_identity_inconsistent",
            "snapshot.identity is neither null nor an object",
        )
    if declared.get("candidate_id") != scoped or declared.get("role") != role:
        raise RoleSnapshotScopeError(
            "role_snapshot_identity_inconsistent",
            "snapshot.identity disagrees with the entry that carries it",
        )
    for key in _RETAINED_IDENTITY_KEYS:
        if not _retained_identity_agrees(key, role, declared, entry):
            raise RoleSnapshotScopeError(
                "role_snapshot_identity_inconsistent",
                f"snapshot.identity.{key} disagrees with the entry that carries it",
            )


def role_snapshot_payload(
    identity: RunIdentity, role_snapshot: dict[str, Any] | None
) -> dict[str, object]:
    """The page's `role_snapshot` block: the entry verbatim, or an absence.

    The work performed here is SCOPE VERIFICATION AND NOTHING ELSE. The
    entry arrives as data -- copied from the public
    `storage.role_snapshots(...)` projection by a caller that already
    authenticated it -- and this package neither imports nor queries that
    storage, regenerates the extension, nor recalculates any of it. Every
    nested key, every zero, every null, every status/basis/unit/currency
    token and every hash is carried through untouched, because a
    round-trip through a model of our own would silently drop whatever
    field the model does not know about, and a dropped measurement reads
    exactly like one that was never taken.

    `None` is a real state rather than an error: the ordinary backtest,
    smoke, diagnostic and `python -m rtb.reporting` callers have no role
    entry to pass, and every key they already published is unchanged, with
    the extension's absence STATED instead of silently missing. The page
    renders that absence in its own panel and shows no value from it.

    A supplied entry that CONTRADICTS the report is refused, and a report
    whose own stage or candidate cannot bind a role never embeds one. The
    verification is the entry's INTERNAL consistency plus this report's own
    stage and candidate, and NOTHING MORE: it is not a native capture check
    and cannot prove the extension came from this run's own tester report.
    See `_require_role_snapshot_scope` for the fields compared and for what
    the check deliberately does not claim.

    When an entry IS attached, `available` means AN ENTRY IS ATTACHED AND
    ITS IDENTITY VERIFIED -- never that the extension resolved. Whether the
    retained extension itself was readable stays the entry's own
    `availability` / `unavailable_reason`, copied verbatim, because that is
    the same two-level distinction the public projection already
    publishes and this boundary has no authority to collapse it.
    """
    if role_snapshot is None:
        return _role_snapshot_absent(ROLE_SNAPSHOT_NOT_SUPPLIED)
    if not isinstance(role_snapshot, dict):
        raise RoleSnapshotScopeError(
            "role_snapshot_is_not_one_role_entry",
            "this boundary takes exactly one role entry read from the roles list, "
            "never the list itself and never a bare value",
        )
    expected_role = ROLE_FOR_STAGE.get(identity.stage or "")
    if expected_role is None:
        # There is nothing to verify the entry against, so it is NOT
        # embedded: an unverifiable identity published as this run's
        # evidence is precisely the foreign-value failure this map exists
        # to prevent.
        return _role_snapshot_absent(ROLE_SNAPSHOT_STAGE_UNBOUND)
    if not identity.candidate_id:
        return _role_snapshot_absent(ROLE_SNAPSHOT_NO_CANDIDATE)
    _require_role_snapshot_scope(identity, expected_role, role_snapshot)
    return {
        "available": True,
        "unavailable_reason": None,
        "unavailable_detail": None,
        # A SHALLOW copy: the same nested objects, so nothing is rebuilt
        # and nothing is dropped.
        "entry": dict(role_snapshot),
    }


def build_payload(
    analysis: BacktestAnalysis,
    generated_at: datetime,
    *,
    cost_model: CostModel | None = None,
    trial_count: int | None = None,
    search_cost: SearchCostReport | None = None,
    funnel_search_cost: dict[str, object] | None = None,
    family_search_cost: dict[str, object] | None = None,
    role_snapshot: dict[str, Any] | None = None,
    oos_outcome: dict[str, object] | None = None,
) -> dict[str, object]:
    """The complete data block the page script reads.

    Exposed (rather than private) so a test can assert against the DATA
    without parsing HTML. A payload assertion that fails tells you which
    number is wrong; an HTML assertion that fails tells you the string
    changed.

    `cost_model` is the operator's DECLARED trading cost, and it is
    optional because it is an assumption rather than a measurement: with
    none supplied -- or with one declaring no cost at all -- the `costs`
    block is `null` and the panel is absent, which is the honest
    rendering of "nobody declared one".

    The MODEL ITSELF IS NOT EMITTED SEPARATELY. An earlier revision put
    it in its own payload key that no page script ever read, which is the
    same defect `GridSummary`'s removed `unselectable_detail` field was:
    a field nothing consumes reads as data and is not. The declared
    assumption travels inside the `costs` block, where it is rendered.

    The SIGNIFICANCE block has no such switch -- every number it needs is
    already in the analysis, so a report that omitted it would be
    presenting an estimate as a measurement.

    The `role_snapshot` block is DATA pass-through: one role entry of the
    retained-extension projection, already authenticated by the read
    service that produced it, carried into the page exactly as persisted
    once its identity is checked against this report. Absent, the block
    states its own absence; contradictory, it is refused. See
    `role_snapshot_payload`.

    The page's retained-extension PANEL is not built here at all: it is an
    empty anchor in `_SKELETON` that
    `frontend/report/shared/snapshot-renderer.js` fills, so the entry above
    is the only thing this package contributes to it.
    """
    identity = analysis.identity
    return {
        "copy": COPY,
        **({"oos_outcome": oos_outcome} if oos_outcome is not None else {}),
        "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
        "significance": significance_payload(significance_of(analysis)),
        "search_cost": search_cost_payload(
            search_cost or search_cost_of(analysis, trial_count=trial_count)
        ),
        **({"funnel_search_cost": funnel_search_cost} if funnel_search_cost is not None else {}),
        **({"family_search_cost": family_search_cost} if family_search_cost is not None else {}),
        "costs": (
            adjustment_payload(adjust_for_costs(analysis.trades, cost_model))
            if cost_model is not None and not cost_model.is_free
            else None
        ),
        "identity": {
            "symbol": identity.symbol,
            "period": identity.period,
            "campaign_id": identity.campaign_id,
            "candidate_id": identity.candidate_id,
            "design_id": identity.design_id,
            "code_sha256": identity.code_sha256,
            "stage": identity.stage,
            "window_from": identity.window_from,
            "window_to": identity.window_to,
            "in_sample_from": identity.in_sample_from,
            "in_sample_to": identity.in_sample_to,
            "out_of_sample_from": identity.out_of_sample_from,
            "out_of_sample_to": identity.out_of_sample_to,
            "tick_model": identity.tick_model,
            "history_quality": identity.history_quality,
            "deposit": _optional(identity.deposit),
            "currency": identity.currency,
            "leverage": _optional(identity.leverage),
        },
        "role_snapshot": role_snapshot_payload(identity, role_snapshot),
        "summary": _summary_payload(analysis),
        "integrity": _integrity_payload(analysis),
        "trades": [
            {
                "number": trade.number,
                "side": trade.side,
                "entry_time": trade.entry_time.isoformat(),
                "exit_time": trade.exit_time.isoformat(),
                "hold_days": trade.hold_days,
                "volume": trade.volume,
                "entry_price": trade.entry_price,
                "exit_price": trade.exit_price,
                "gross": trade.gross,
                "commission": trade.commission,
                "swap": trade.swap,
                "net": trade.net,
                "balance_after": _optional(trade.balance_after),
                "is_orphan": trade.is_orphan,
            }
            for trade in analysis.trades
        ],
        "curve": [
            [when.isoformat(sep=" "), balance, drawdown]
            for when, balance, drawdown in analysis.balance_curve
        ],
        "by_year": _buckets(analysis.by_year),
        "by_weekday": _buckets(analysis.by_weekday),
        "by_duration": _buckets(analysis.by_duration),
        "by_side": _buckets(analysis.by_side),
        "monthly": {
            f"{cell.year}-{cell.month:02d}": {
                "net": cell.net,
                "n": cell.trade_count,
                "wins": cell.win_count,
            }
            for cell in analysis.monthly
        },
        "years": list(analysis.years_covered),
        "histogram": [
            {"lo": item.low, "hi": item.high, "n": item.count} for item in analysis.histogram
        ],
        "extremes": {
            "largest_win": _optional(analysis.extremes.largest_win),
            "largest_loss": _optional(analysis.extremes.largest_loss),
            "max_win_streak": analysis.extremes.max_win_streak,
            "max_loss_streak": analysis.extremes.max_loss_streak,
            "median_hold_days": _optional(analysis.extremes.median_hold_days),
            "average_hold_days": _optional(analysis.extremes.average_hold_days),
            "average_net_win": _optional(analysis.extremes.average_net_win),
            "average_net_loss": _optional(analysis.extremes.average_net_loss),
            "net_win_rate_percent": _optional(analysis.extremes.net_win_rate_percent),
            "payoff_ratio": _optional(analysis.extremes.payoff_ratio),
            "breakeven_win_rate_percent": _optional(
                analysis.extremes.breakeven_win_rate_percent
            ),
        },
    }


def _document_title(analysis: BacktestAnalysis) -> str:
    identity = analysis.identity
    parts = [part for part in (identity.symbol, identity.period, identity.candidate_id) if part]
    return " · ".join(parts) if parts else _label("page_title")


def render_backtest_page(
    analysis: BacktestAnalysis,
    *,
    generated_at: datetime,
    cost_model: CostModel | None = None,
    trial_count: int | None = None,
    search_cost: SearchCostReport | None = None,
    funnel_search_cost: dict[str, object] | None = None,
    family_search_cost: dict[str, object] | None = None,
    role_snapshot: dict[str, Any] | None = None,
    oos_outcome: dict[str, object] | None = None,
) -> str:
    """The whole self-contained page, as a string.

    `generated_at` is REQUIRED and injected. There is no default and no
    internal `datetime.now()`, deliberately: a clock read inside this
    function would make the output non-reproducible and quietly defeat
    every golden-file test written against it.

    `role_snapshot` is one retained-extension role entry, or `None`. It is
    DATA in both directions: it is never looked up, regenerated or
    recalculated here, and it reaches the page's `report-data` block
    verbatim after `build_payload` checks that its identity is this run's.
    The `role_snapshot` KEY of that block is byte-identical with and
    without the argument's having been supplied -- supplied, it carries the
    entry; absent, it states which absence it is. The DOCUMENT around it is
    not, and must not be described as if it were: this function now emits
    the retained-extension panel and the renderer that fills it, so every
    page carries that panel whether or not it carries a role entry.
    """
    assets = load_page_assets(_PAGE)
    payload = embed_json(
        build_payload(
            analysis,
            generated_at,
            cost_model=cost_model,
            trial_count=trial_count,
            search_cost=search_cost,
            funnel_search_cost=funnel_search_cost,
            family_search_cost=family_search_cost,
            role_snapshot=role_snapshot,
            oos_outcome=oos_outcome,
        )
    )
    document = _SKELETON.format(
        title=escape_html(_document_title(analysis)),
        sec_metrics=escape_html(_label("sec_metrics")),
        sec_metrics_note=escape_html(_label("sec_metrics_note")),
        sec_equity=escape_html(_label("sec_equity")),
        sec_equity_note=escape_html(_label("sec_equity_note")),
        sec_dd=escape_html(_label("sec_dd")),
        sec_dd_note=escape_html(_label("sec_dd_note")),
        sec_year=escape_html(_label("sec_year")),
        sec_year_note=escape_html(_label("sec_year_note")),
        sec_weekday=escape_html(_label("sec_weekday")),
        sec_weekday_note=escape_html(_label("sec_weekday_note")),
        sec_duration=escape_html(_label("sec_duration")),
        sec_duration_note=escape_html(_label("sec_duration_note")),
        sec_hist=escape_html(_label("sec_hist")),
        sec_hist_note=escape_html(_label("sec_hist_note")),
        sec_sides=escape_html(_label("sec_sides")),
        sec_month=escape_html(_label("sec_month")),
        sec_month_note=escape_html(_label("sec_month_note")),
        sec_trades=escape_html(_label("sec_trades")),
        sec_trades_note=escape_html(_label("sec_trades_note")),
        sec_rejected=escape_html(_label("sec_rejected")),
        sec_rejected_note=escape_html(_label("sec_rejected_note")),
        legend_balance=escape_html(_label("legend_balance")),
        legend_orphan=escape_html(_label("legend_orphan")),
        legend_deposit=escape_html(_label("legend_deposit")),
        absent_curve=escape_html(_label("absent_curve")),
        foot_candidate=escape_html(_label("foot_candidate")),
        foot_design=escape_html(_label("foot_design")),
        foot_stage=escape_html(_label("foot_stage")),
        foot_generated=escape_html(_label("foot_generated")),
        foot_note=escape_html(_label("foot_note")),
        crumb_aria=escape_html(_label("crumb_all_reports")),
        crumb_all=escape_html(_label("crumb_all_reports")),
        sec_significance=escape_html(_label("sec_significance")),
        sec_significance_note=escape_html(_label("sec_significance_note")),
        sec_search_cost=escape_html(_label("sec_search_cost")),
        sec_search_cost_note=escape_html(_label("sec_search_cost_note")),
        sec_costs=escape_html(_label("sec_costs")),
        sec_costs_note=escape_html(_label("sec_costs_note")),
        crumb_here=escape_html(_label("crumb_backtest")),
    )
    if funnel_search_cost is not None:
        count = funnel_search_cost.get("trial_count")
        undeflated = funnel_search_cost.get("undeflated_confidence")
        deflated = funnel_search_cost.get("deflated_confidence")
        if count is not None and undeflated is not None and deflated is not None:
            text = (
                f"funnel-grid: {count} selection attempts; undeflated confidence "
                f"{undeflated:.4f}; deflated confidence {deflated:.4f}. "
                "Approximate search-cost evidence; not a gate."
            )
        else:
            text = "funnel-grid: unavailable — " + str(
                funnel_search_cost.get("reason") or "insufficient significance evidence"
            )
        document = document.replace(
            '<div class="verdict" id="sc-verdict">',
            '<p id="funnel-search-cost">' + escape_html(text) + '</p>'
            '<div class="verdict" id="sc-verdict">',
            1,
        )
    if family_search_cost is not None:
        document = document.replace(
            '<div class="verdict" id="sc-verdict">',
            '<p id="family-search-cost">'
            + escape_html(family_search_cost_text(family_search_cost))
            + '</p><div class="verdict" id="sc-verdict">',
            1,
        )
    return inject_assets(document, css=assets.css, js=assets.js, payload=payload)


def family_search_cost_text(payload: dict[str, object]) -> str:
    """One informational paragraph beside the campaign-only search-cost block."""
    library = payload.get("library_strategy_id")
    family_count = payload.get("trial_count")
    campaign_count = payload.get("campaign_trial_count")
    measured = payload.get("measured_campaigns")
    deflated = payload.get("deflated_confidence")
    undeflated = payload.get("undeflated_confidence")
    status = payload.get("status")
    parts = [f"strategy-family ({library or 'unknown library'})"]
    if isinstance(family_count, int) and family_count > 0:
        parts.append(
            f"{family_count} family trials across {measured if isinstance(measured, int) else 0} "
            "campaign(s)"
        )
        if isinstance(deflated, (int, float)) and isinstance(undeflated, (int, float)):
            parts.append(
                f"undeflated confidence {float(undeflated):.4f}; "
                f"deflated confidence {float(deflated):.4f}"
            )
        else:
            parts.append("insufficient significance evidence for a deflated figure")
    else:
        parts.append("family trials unavailable")
    if isinstance(campaign_count, int) and campaign_count > 0:
        parts.append(f"this campaign alone {campaign_count} trials")
    if status == "partial":
        parts.append("partial: " + str(payload.get("reason") or "partial family evidence"))
    elif status == "unavailable" and isinstance(payload.get("reason"), str):
        parts.append(str(payload["reason"]))
    parts.append("Approximate search-cost evidence; not a gate")
    return "; ".join(parts) + "."




# The document's structure. Every heading whose text the page can localise
# comes from `COPY` through a `{placeholder}`, and the retained-extension
# panel is the ONE deliberate exception: its heading and its lead sentence
# are written by `RTBSnapshot`
# (`frontend/report/shared/snapshot-renderer.js`), because that block's
# vocabulary is the retained contract's own -- shared with the candidate
# dossier and with the narrative page -- and because the block is DRAWN by
# the renderer rather than declared here. The panel starts `hidden` and the
# renderer reveals it having always drawn something: an entry, or the
# explicit absence of one.
#
# The body carries the page's ONE <main> and ONE <footer>, which is the shape
# the index page already has and what a landmark scan looks for. The panels
# keep their own indentation inside `<main class="panel-stack">` rather than
# being reindented: reindenting them would bury a two-line landmark insertion in
# a one-hundred-and-eighty-line diff, and that class is what reproduces the
# column gap the panels used to receive as direct flex children of `.wrap`.
# Each scrollable table region is a named, keyboard-focusable group labelled by
# its own panel heading, so a reader who tabs to it hears which table is about
# to scroll under them.
_SKELETON = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
@@RTB_CSS@@
</style>
</head>
<body>
<div class="wrap">

  <nav class="crumbs" aria-label="{crumb_aria}">
    <a href="../index.html">&#8592; {crumb_all}</a>
    <span class="sep">/</span>
    <span>{crumb_here}</span>
  </nav>

  <header class="masthead">
    <div class="eyebrow" id="page-eyebrow"></div>
    <h1 id="page-title"></h1>
    <p class="deck" id="page-deck"></p>
    <div class="idstrip" id="idstrip"></div>
  </header>

  <main class="panel-stack">

  <section class="panel verdict" id="integrity" aria-labelledby="integrity-headline">
    <header>
      <span class="flag"><span class="dot" id="integrity-dot" aria-hidden="true"></span
      ><span id="integrity-flag"></span></span>
      <h2 id="integrity-headline"></h2>
    </header>
    <div id="integrity-body"></div>
    <div class="facts" id="integrity-facts"></div>
  </section>

  <section class="panel" aria-labelledby="metrics-h">
    <header><h3 id="metrics-h">{sec_metrics}</h3></header>
    <div class="kpis" id="kpis"></div>
    <p class="note tight">{sec_metrics_note}</p>
  </section>

  <section class="panel" id="panel-search-cost" aria-labelledby="search-cost-h">
    <header>
      <h2 id="search-cost-h">{sec_search_cost}</h2>
      <p class="note">{sec_search_cost_note}</p>
    </header>
    <div class="verdict" id="sc-verdict">
      <header>
        <span class="flag"><span class="dot" id="sc-dot" aria-hidden="true"></span
        ><span id="sc-flag"></span></span>
        <h3 id="sc-headline"></h3>
      </header>
      <p class="note" id="sc-body"></p>
    </div>
    <div class="facts" id="sc-facts"></div>
    <p class="note tight" id="sc-caveat"></p>
  </section>

  <section class="panel" id="panel-significance" aria-labelledby="significance-h">
    <header>
      <h2 id="significance-h">{sec_significance}</h2>
      <p class="note">{sec_significance_note}</p>
    </header>
    <div class="verdict" id="sig-verdict">
      <header>
        <span class="flag"><span class="dot" id="sig-dot" aria-hidden="true"></span
        ><span id="sig-flag"></span></span>
        <h3 id="sig-headline"></h3>
      </header>
      <p class="note" id="sig-body"></p>
    </div>
    <div class="facts" id="sig-facts"></div>
    <p class="note tight" id="sig-caveat"></p>
  </section>

  <section class="panel" id="panel-costs" aria-labelledby="costs-h" hidden>
    <header>
      <h2 id="costs-h">{sec_costs}</h2>
      <p class="note">{sec_costs_note}</p>
    </header>
    <p class="note tight" id="costs-assumption"></p>
    <div class="kpis" id="costs-kpis"></div>
    <div
      class="scroll nocap"
      role="group"
      tabindex="0"
      aria-labelledby="costs-h"
    >
      <table id="tbl-costs"></table>
    </div>
  </section>

  <section class="panel" id="panel-equity" aria-labelledby="equity-h">
    <header>
      <h2 id="equity-h">{sec_equity}</h2>
      <p class="note">{sec_equity_note}</p>
    </header>
    <figure>
      <div class="chart" id="c-equity"></div>
      <div class="legend">
        <span><span class="sw" style="background:var(--blue)"></span>{legend_balance}</span>
        <span id="legend-orphan"><span class="sw hatch"></span>{legend_orphan}</span>
        <span id="legend-deposit"><span class="sw" style="background:var(--ink-3)"
        ></span>{legend_deposit}</span>
      </div>
    </figure>
  </section>

  <section class="panel" id="panel-dd" aria-labelledby="dd-h">
    <header>
      <h2 id="dd-h">{sec_dd}</h2>
      <p class="note">{sec_dd_note}</p>
    </header>
    <figure><div class="chart" id="c-dd"></div></figure>
  </section>

  <p class="absent" id="absent-curve" hidden>{absent_curve}</p>

  <div class="grid2">
    <section class="panel" aria-labelledby="year-h">
      <header>
        <h2 id="year-h">{sec_year}</h2>
        <p class="note">{sec_year_note}</p>
      </header>
      <figure><div class="chart" id="c-year"></div></figure>
    </section>

    <section class="panel" aria-labelledby="weekday-h">
      <header>
        <h2 id="weekday-h">{sec_weekday}</h2>
        <p class="note">{sec_weekday_note}</p>
      </header>
      <figure><div class="chart" id="c-weekday"></div></figure>
    </section>

    <section class="panel" aria-labelledby="duration-h">
      <header>
        <h2 id="duration-h">{sec_duration}</h2>
        <p class="note">{sec_duration_note}</p>
      </header>
      <figure><div class="chart" id="c-duration"></div></figure>
    </section>

    <section class="panel" id="panel-hist" aria-labelledby="hist-h">
      <header>
        <h2 id="hist-h">{sec_hist}</h2>
        <p class="note">{sec_hist_note}</p>
      </header>
      <figure><div class="chart" id="c-hist"></div></figure>
    </section>
  </div>

  <section class="panel" aria-labelledby="sides-h">
    <header><h2 id="sides-h">{sec_sides}</h2></header>
    <div class="kpis wide" id="sidekpis"></div>
    <p class="note" id="payoff-note"></p>
  </section>

  <section class="panel" id="panel-month" aria-labelledby="month-h">
    <header>
      <h2 id="month-h">{sec_month}</h2>
      <p class="note">{sec_month_note}</p>
    </header>
    <figure>
      <div class="chart" id="c-month"></div>
      <div class="legend" id="month-legend"></div>
    </figure>
  </section>

  <section class="panel" id="panel-trades" aria-labelledby="trades-h">
    <header>
      <h2 id="trades-h">{sec_trades}</h2>
      <p class="note">{sec_trades_note}</p>
    </header>
    <div
      class="scroll"
      role="group"
      tabindex="0"
      aria-labelledby="trades-h"
    >
      <table id="tbl-trades"></table>
    </div>
    <p class="note tight" id="trades-count"></p>
  </section>

  <section class="panel" id="panel-rejected" aria-labelledby="rejected-h">
    <header>
      <h2 id="rejected-h">{sec_rejected}</h2>
      <p class="note">{sec_rejected_note}</p>
    </header>
    <div
      class="scroll"
      role="group"
      tabindex="0"
      aria-labelledby="rejected-h"
      style="max-height:340px"
    >
      <table id="tbl-rejected"></table>
    </div>
    <p class="note tight" id="rejected-count"></p>
  </section>

  <section class="panel" id="panel-role-snapshot" aria-labelledby="role-snapshot-h" hidden>
    <header>
      <h2 id="role-snapshot-h"></h2>
      <p class="note" id="role-snapshot-note"></p>
    </header>
    <div id="role-snapshot-body"></div>
  </section>

  </main>

  <footer class="foot">
    {foot_candidate} <code id="f-candidate"></code> ·
    {foot_design} <code id="f-design"></code> ·
    {foot_stage} <code id="f-stage"></code> ·
    <code id="f-sha"></code><br>
    {foot_generated} <code id="f-generated"></code>. {foot_note}
  </footer>

</div>

<script id="report-data" type="application/json">@@RTB_PAYLOAD@@</script>
<script>
@@RTB_JS@@
</script>
</body>
</html>
"""
