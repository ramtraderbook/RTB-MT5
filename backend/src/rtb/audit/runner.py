"""`run_audit()`: the end-to-end, fail-closed on-demand demo/real audit
entry point (change `phase-7-audit-tooling`, PR3, spec `audit-verdict`,
requirement "run_audit() Wires the Vertical Fail-Closed End-to-End").

Wires: `ApprovedPackageRepository.get()` (resolve the frozen package +
its strategy identity) -> `mt5client.account.get_account_info()` +
`mt5client.history.get_deals()` (live reads) -> `adapter.
adapt_live_deals()` (running-balance reconstruction) ->
`compute_deal_analytics()` -> `compare_run_to_active_baseline()` ->
`evaluate_audit()` -> `AuditResultRepository.record()` (write-once,
idempotent persistence).

Fail-closed contract: ANY typed failure from the point the candidate's
`approved_packages` row and its account provenance (`account_login`/
`account_kind`, both `NOT NULL` audit_results columns) are resolved
onward -- an invalid/unparseable window bound (`blocked_stage=
"invalid_window_bounds"`, fix `jd-fix-round-1`, FIX-3), an inverted
window (`window_start_utc` after `window_end_utc`, `blocked_stage=
"inverted_window_bounds"`, fix `jd-fix-round-9`, G4), history
unavailable (`HistoryUnavailableError` from
`mt5client.history.get_deals()`, fix `jd-fix-round-5`, FIX-1), account
info unavailable at the balance-crosscheck read (`AccountInfoUnavailableError`
from the SECOND `mt5client.account.get_account_info()` call, fix
`jd-fix-round-6`, R2-2 -- NOT the first, pre-provenance read; see below),
the connected account's identity changing BETWEEN those two
`get_account_info()` reads (`login`/`trade_mode` mismatch, fix
`jd-fix-round-8`), the adapter's own fail-closed error
(`blocked_stage="adapter_failure"`), the cash-flow-excluded window
rebase overflowing to a non-finite balance even when the adapter's
full-history reconstruction stayed finite (`blocked_stage=
"window_rebase_overflow"`, `_exclude_cash_flow_deals()`, fix
`jd-fix-round-9`, C1), a comparison payload carrying a non-finite
(NaN/inf) `baseline`/`current`/`delta_raw`/`delta_pct` on ANY metric --
gated or not -- that cannot be soundly serialized into
`comparison_json` (`blocked_stage="non_finite_comparison"`, fix
`jd-fix-round-10`, checked immediately after `evaluate_audit()` and
forcing BLOCKED even over an otherwise PASS/FAIL verdict; see
`_non_finite_metric_names()`'s own docstring), no active baseline, or
zero window deals (both handled inside `run_audit()` itself, before
`evaluate_audit()` is ever called), or a below-floor `trade_count`
(handled inside `evaluate_audit()` itself) -- yields a PERSISTED
`BLOCKED` row, never a partial write and never `PASS`.

The ONE exception (design constraint, not a choice): `candidate_id` not
resolving to any `approved_packages` row, or the connected account's
`AccountInfo` not being readable/mappable at all on the FIRST,
pre-provenance `get_account_info()` read, raises BEFORE any persistence
is attempted -- `audit_results.approved_package_id`/`account_login`/
`account_kind` are `NOT NULL` schema columns with no "unknown" sentinel;
there is no valid row to write in either case (see
`ApprovedPackageNotFoundError`'s own docstring). The SECOND
`get_account_info()` read (the balance crosscheck, taken right after the
full-history fetch) is past that point and is guarded instead -- see
`jd-fix-round-6`, R2-2 above."""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime

from rtb.analytics.baseline import BaselineComparison, compare_run_to_active_baseline
from rtb.analytics.deals import compute_deal_analytics
from rtb.audit.adapter import adapt_live_deals
from rtb.audit.config import AuditThresholdConfig
from rtb.audit.criterion import VERDICT_BLOCKED, evaluate_audit
from rtb.audit.errors import ApprovedPackageNotFoundError, BalanceReconstructionError
from rtb.audit.identity import AUDIT_HASH_SCHEMA_VERSION, compute_audit_hash, compute_deals_sha256
from rtb.audit.window import CANONICAL_UTC_FORMAT as _CANONICAL_UTC_FORMAT
from rtb.audit.window import InvalidWindowBoundError as _InvalidWindowBoundError
from rtb.audit.window import parse_canonical_utc as _parse_canonical_utc
from rtb.mt5client import account as mt5_account
from rtb.mt5client import history as mt5_history
from rtb.mt5client.account import AccountInfoUnavailableError
from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.history import HistoryUnavailableError
from rtb.storage.audits import AuditResult, AuditResultRepository
from rtb.storage.campaigns import ApprovedPackageRepository
from rtb.storage.repositories import BaselineRepository, Deal, DealRepository

__all__ = ["run_audit"]

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

# MT5 `ACCOUNT_TRADE_MODE_*` constants this runner recognizes --
# ACCOUNT_TRADE_MODE_DEMO=0, ACCOUNT_TRADE_MODE_REAL=2. Anything else
# (e.g. ACCOUNT_TRADE_MODE_CONTEST=1) is refused, never guessed.
_TRADE_MODE_TO_ACCOUNT_KIND: dict[int, str] = {0: "demo", 2: "real"}


def _render_canonical_utc(instant: datetime) -> str:
    return instant.strftime(_CANONICAL_UTC_FORMAT)


def _non_finite_metric_names(comparison: BaselineComparison) -> tuple[str, ...]:
    """Names of every `comparison.deviations` entry whose `baseline`,
    `current`, `delta_raw`, or `delta_pct` is non-finite (NaN/inf) --
    `jd-fix-round-10`. Each offending metric name is reported at most
    once, in `comparison.deviations` order.

    `evaluate_audit()` (`rtb.audit.criterion`) only inspects GATED
    metrics -- those named in `config.tolerances`. A non-finite
    deviation on a NON-gated metric never reaches ITS BLOCKED gate and
    used to slip through to a persisted PASS/FAIL, serialized via
    `json.dumps`'s default `allow_nan=True` into a non-standard
    `NaN`/`Infinity` token that then 500s on every subsequent HTTP read
    (`Starlette`'s `JSONResponse` renders with `allow_nan=False`) -- a
    permanently poisoned row. The GATED case is affected too: even when
    `evaluate_audit()` correctly returns BLOCKED for a non-finite gated
    metric, the SAME unserializable payload was still being passed to
    `comparison_json`, poisoning that BLOCKED row as well. This helper
    walks EVERY deviation, gated or not, so `run_audit()` can force
    BLOCKED with `comparison_json=None` in both cases -- see the call
    site below for why this guard lives HERE, in the caller, rather
    than in `BaselineComparison.to_json()` itself.

    CORRECTNESS DETAIL: `baseline`/`current`/`delta_raw`/`delta_pct` are
    typed `float | int | None`, and `None` is a LEGITIMATE, documented
    value (see `MetricDeviation`'s own docstring: a `None`
    baseline/current, or a zero baseline, yields `None` deltas) -- it
    must NOT be treated as non-finite. `math.isfinite(None)` raises
    `TypeError`, so every check below is explicitly
    `value is not None and not math.isfinite(value)`."""
    names: list[str] = []
    for deviation in comparison.deviations:
        candidates = (
            deviation.baseline,
            deviation.current,
            deviation.delta_raw,
            deviation.delta_pct,
        )
        if any(value is not None and not math.isfinite(value) for value in candidates):
            names.append(deviation.name)
    return tuple(names)


def _exclude_cash_flow_deals(deals: list[Deal], *, starting_balance: float) -> list[Deal]:
    """The analytics/comparison input for `compute_deal_analytics()`
    (bugfix, `jd-fix-round-1`, FIX-4; corrected `jd-fix-round-3`,
    FIX-7; seed computation clarified `jd-fix-round-4`, FIX-9): `type ==
    'balance'` (cash-flow -- deposit/withdrawal) deals excluded
    entirely, with the remaining trading deals' `balance` recomputed
    from `starting_balance` -- the caller-supplied ABSOLUTE reconstructed
    balance the full epoch->now history already had immediately BEFORE
    the window's FIRST IN-WINDOW TRADING deal (by position, per FIX-9;
    see `run_audit()`'s own inline comment) -- plus a running cumulative
    sum of their OWN `profit + commission + swap`. Consequently, an
    in-window cash-flow deal that lands BEFORE that first trading deal
    is already folded into `starting_balance` and counts as STARTING
    CAPITAL (intended -- commensurable with the cash-flow-free backtest
    baseline, exactly like a deposit made before the window even
    opened), while any in-window cash flow AFTER that first trade is
    still excluded from the running sum below, preserving the
    anti-masking property FIX-4 exists for. i.e. as if no POST-FIRST-
    TRADE in-window cash flow had ever occurred, while the window's
    balance series still carries the account's real, positive absolute
    level rather than an artificial 0.0 anchor.

    Backtest baselines carry no cash-flow deals at all, so comparing a
    live window's `max_drawdown`/`max_drawdown_percent` (which reads
    the running `balance` column, design decision "max DD from balance
    column") against one is incommensurable whenever a mid-window
    deposit/withdrawal is present: `rtb.audit.adapter.adapt_live_deals()`
    folds every cash flow into the SAME running-balance column the
    terminal cross-check uses (by design, and left untouched here --
    see that module's own docstring), so a deposit inflates every
    subsequent trading deal's absolute balance level (masking a real
    drawdown breach -> false PASS) and a withdrawal deflates it
    (manufacturing one -> false FAIL). Simply dropping the cash-flow
    deals' OWN rows is not enough -- their dollar contribution would
    still be baked into every later trading deal's `balance` field;
    excluding their OWN delta from the running sum (while still seeding
    that sum from the real pre-window absolute level) removes exactly
    their in-window contribution, restoring commensurability with the
    cash-flow-free backtest baseline.

    FIX-7 (bugfix, `jd-fix-round-3`): the prior behavior rebased this
    running sum to start at 0.0 instead of `starting_balance`. A window
    whose FIRST trading deals are a losing streak (common: the very
    first chronological trading deal is typically a zero-profit
    position-open) then drove the running peak down to (or never
    above) exactly 0.0, and `_max_drawdown()`'s peak==0 guard returned
    `max_drawdown_percent=None` for that -- otherwise perfectly
    soundly-computable -- window, which the default gated config maps
    to a fail-closed BLOCKED verdict. Seeding the running sum from the
    REAL absolute pre-window balance (always positive -- it descends
    from the verified epoch anchor deposit) keeps the running peak
    meaningfully positive and the drawdown percentage well-defined,
    without reintroducing any in-window cash-flow masking.

    FIX-9 (bugfix, `jd-fix-round-4`): the caller now computes
    `starting_balance` by POSITION in the full ordered reconstruction
    (the absolute balance of the deal immediately preceding the first
    in-window TRADING deal), not by a `time_value < window_start`
    timestamp filter -- see `run_audit()`'s own inline comment. A
    `window_start_utc` at or before the account's anchor-deposit
    timestamp satisfies no deal under the old timestamp predicate,
    which silently fell back to an artificial `0.0` seed for exactly
    the "since-inception" window a real audit most commonly needs.

    NOTE on what this function's output does and does NOT contain
    (corrected by change `audit-window-opening-balance`): the rebased
    list starts at `starting_balance + <first trading deal's result>`.
    The opening level ITSELF is not a row here and cannot be -- every
    element is a real deal. `run_audit()` therefore passes
    `starting_balance` separately to `compute_deal_analytics()` as
    `opening_balance`, which is what puts it into the drawdown series.

    That correction matters because the previous wording claimed the
    opposite. It said a windowed audit sees no peak from before the
    window "beyond the single absolute balance level the window opens
    at" -- asserting that opening level WAS visible. It was not: with
    the peak starting one deal in, a window whose first in-window
    trading deal is a losing `out` (a position opened before the window
    and closed inside it, the normal case for any "audit the last N
    days" window) reported that entire decline as zero drawdown. The
    FIX-7 rationale above assumes "the very first chronological trading
    deal is typically a zero-profit position-open", which makes
    `starting_balance + 0 == starting_balance` and hid the gap for
    since-inception windows.

    Corrected by `close-priority-backlog-1-6`: `run_audit()` also derives
    the maximum reconstructed balance preceding the first in-window
    trading deal and passes it separately as `prior_peak_balance`.
    Therefore a peak before `window_start_utc` still seeds drawdown even
    though no synthetic deal is added here. The opening level and prior
    peak affect only drawdown; deal identity, hashes, counts, and profit
    analytics remain based on real in-window trading deals."""
    # jd-fix-round-9, C1: this is a SEPARATE running-balance accumulation
    # from `rtb.audit.adapter.adapt_live_deals()`'s own guarded one --
    # it EXCLUDES the cash-flow deals the adapter's accumulation
    # INCLUDES, so its partial sums follow a DIFFERENT trajectory and
    # can overflow to a non-finite value even where the adapter's own,
    # full-history accumulation stayed finite throughout. A future
    # maintainer must NOT assume the adapter's `math.isfinite()` guard
    # (round-8/round-9) already covers this loop -- it does not; this
    # loop needs, and now has, its own.
    trading_deals = [deal for deal in deals if deal.type != "balance"]
    running_balance = starting_balance
    rebased: list[Deal] = []
    for deal in trading_deals:
        running_balance += deal.profit + deal.commission + deal.swap
        if not math.isfinite(running_balance):
            raise BalanceReconstructionError(
                f"deal ticket {deal.deal_ticket!r} drove the cash-flow-excluded "
                f"window rebase to a non-finite running balance ({running_balance!r}) "
                "-- the full-history chain stayed finite, but excluding this "
                "window's cash-flow deals produced a different, overflowing "
                "partial-sum trajectory; refusing to reconstruct a running "
                "balance over it"
            )
        rebased.append(replace(deal, balance=running_balance))
    return rebased


def run_audit(
    conn: sqlite3.Connection,
    connection: MT5Connection,
    *,
    candidate_id: int,
    terminal_id: str,
    window_start_utc: str,
    window_end_utc: str,
    config: AuditThresholdConfig | None = None,
    now_utc: str,
) -> AuditResult:
    """Run one on-demand audit of the approved package frozen for
    `candidate_id` against the account connected via `connection`, over
    `[window_start_utc, window_end_utc]` -- `window_end_utc` may be
    ANY point in the past; historical/retrospective windows are fully
    supported (bugfix, `jd-fix-round-2`). Persists exactly one
    `audit_results` row (idempotent -- an identical re-audit returns the
    existing row) and returns it.

    The balance-reconstruction cross-check (`rtb.audit.adapter.
    adapt_live_deals()`) always reconstructs the FULL account history
    from epoch to `now_utc` (never just to `window_end_utc`) and
    cross-checks against the terminal's CURRENT `AccountInfo.balance`
    -- only the canonical WINDOW slice of that reconstruction is then
    handed to `compute_deal_analytics()`. Reconstructing to `now_utc`
    rather than `window_end_utc` is what makes a `window_end_utc` in
    the past auditable at all: any account activity AFTER the window
    is still part of the SAME verified chain, so it no longer defeats
    the cross-check precondition the way reconstructing only to
    `window_end_utc` did (bugfix, `jd-fix-round-2`).

    Raises `ApprovedPackageNotFoundError` if `candidate_id` has no
    `approved_packages` row, or `AccountInfoUnavailableError`/
    `AuditError` if the connected account's info cannot be read (on the
    FIRST, pre-provenance `get_account_info()` read) or its `trade_mode`
    does not map to a known account kind -- both BEFORE any persistence
    attempt (see module docstring). Every OTHER fail-closed path --
    including `HistoryUnavailableError` from the full-history fetch (fix
    `jd-fix-round-5`, FIX-1) and `AccountInfoUnavailableError` from the
    SECOND, balance-crosscheck `get_account_info()` read (fix
    `jd-fix-round-6`, R2-2) -- returns a `BLOCKED` `AuditResult`, never
    raises and never returns `PASS`. Both were previously documented-but-
    untrue gaps: an MT5 IPC failure discovered at either read AFTER
    account provenance was already resolved used to escape uncaught,
    breaking this exact contract."""
    effective_config = config if config is not None else AuditThresholdConfig()

    approved_package = ApprovedPackageRepository(conn).get(candidate_id)
    if approved_package is None:
        raise ApprovedPackageNotFoundError(
            f"candidate_id {candidate_id!r} has no approved_packages row -- nothing to audit"
        )

    manifest = json.loads(approved_package.manifest_json)
    strategy_id = manifest["identity"]["strategy_id"]
    strategy_version = manifest["identity"]["version"]

    # This EARLY read is for `account_info.login`/`.trade_mode` only --
    # every persisted row (including every BLOCKED-before-history-fetch
    # path below) needs `account_login`/`account_kind` on hand. The
    # `.balance` actually used for the reconstruction cross-check is
    # read AGAIN, separately, immediately after the full history fetch
    # below (bugfix, `jd-fix-round-2`, TOCTOU tightening) -- using this
    # early snapshot for the cross-check would widen the race between
    # "balance read" and "history fetch" by however long the window-
    # bound parsing/validation below (before the fetch) takes.
    account_info = mt5_account.get_account_info(connection)  # may raise AccountInfoUnavailableError
    account_kind = _TRADE_MODE_TO_ACCOUNT_KIND.get(account_info.trade_mode)
    if account_kind is None:
        raise AccountInfoUnavailableError(
            f"terminal {terminal_id!r} account_info().trade_mode={account_info.trade_mode!r} "
            "does not map to a known account kind (demo/real); refusing to guess"
        )

    def _persist(
        *,
        verdict: str,
        blocked_reason: str | None,
        comparison_json: str | None,
        deals_sha256: str,
        deal_count: int,
        canonical_window_start_utc: str,
        canonical_window_end_utc: str,
        active_baseline_identity: str | None = None,
        blocked_stage: str | None = None,
    ) -> AuditResult:
        audit_hash = compute_audit_hash(
            package_sha256=approved_package.package_sha256,
            terminal_id=terminal_id,
            account_login=account_info.login,
            account_kind=account_kind,
            window_start_utc=canonical_window_start_utc,
            window_end_utc=canonical_window_end_utc,
            threshold_config_json=effective_config.to_json(),
            deals_sha256=deals_sha256,
            deal_count=deal_count,
            schema_version=AUDIT_HASH_SCHEMA_VERSION,
            active_baseline_identity=active_baseline_identity,
            blocked_stage=blocked_stage,
            blocked_reason=blocked_reason,
        )
        return AuditResultRepository(conn).record(
            approved_package_id=approved_package.id,
            audit_hash=audit_hash,
            deals_sha256=deals_sha256,
            terminal_id=terminal_id,
            account_login=account_info.login,
            account_kind=account_kind,
            window_start_utc=canonical_window_start_utc,
            window_end_utc=canonical_window_end_utc,
            verdict=verdict,
            blocked_reason=blocked_reason,
            comparison_json=comparison_json,
            threshold_config_json=effective_config.to_json(),
            deal_count=deal_count,
            recorded_at_utc=now_utc,
        )

    _empty_deals_sha256 = compute_deals_sha256(())

    # FIX-3 (bugfix, `jd-fix-round-1`): parse+validate both window
    # bounds to a UTC instant ONCE, up front, fail-closed into a
    # persisted BLOCKED row on anything not exactly representable in
    # this project's canonical storage format -- every use of the
    # window bounds below (the membership filter, the persisted row,
    # and the audit_hash) uses these SAME parsed/canonical values from
    # here on, never the caller's raw strings again. `now_utc` (bugfix,
    # `jd-fix-round-2`) is parsed here too -- it is the upper bound of
    # the FULL history fetch below (epoch -> now, never epoch -> the
    # possibly-historical `window_end_utc`), so an unparseable `now_utc`
    # fails closed exactly like an unparseable window bound, never an
    # uncaught exception.
    try:
        window_start_instant = _parse_canonical_utc(window_start_utc)
        window_end_instant = _parse_canonical_utc(window_end_utc)
        now_instant = _parse_canonical_utc(now_utc)
    except _InvalidWindowBoundError as exc:
        canonical_window_start_utc = window_start_utc
        canonical_window_end_utc = window_end_utc
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=f"invalid audit window bound: {exc}",
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=0,
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            blocked_stage="invalid_window_bounds",
        )

    canonical_window_start_utc = _render_canonical_utc(window_start_instant)
    canonical_window_end_utc = _render_canonical_utc(window_end_instant)

    # `jd-fix-round-9`, G4: `rtb.api.models.AuditRunRequest` rejects an
    # inverted window (`window_start_utc > window_end_utc`) with a 422
    # BEFORE this function is ever called -- but `run_audit()` is also
    # callable directly by non-API callers that never go through that
    # pydantic validator. Left unguarded here, an inverted window passed
    # both per-bound checks above (each bound is independently valid,
    # just in the wrong order) and fell through to the membership filter
    # below, which then matches ZERO deals for every window -- landing
    # in the SAME persisted BLOCKED path as a genuinely empty window
    # (`blocked_stage="zero_window_deals"`), mislabeling the real
    # problem and polluting the table with a write-once row keyed on the
    # inverted bounds. Folded into the existing fail-closed persisted-
    # BLOCKED shape, right after both bounds are parsed and canonicalized
    # (so the persisted row still carries the canonical, not raw, bounds).
    if window_start_instant > window_end_instant:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=(
                f"window_start_utc {canonical_window_start_utc!r} is after "
                f"window_end_utc {canonical_window_end_utc!r} -- an inverted audit "
                "window is never valid"
            ),
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=0,
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            blocked_stage="inverted_window_bounds",
        )

    # bugfix, `jd-fix-round-2`: fetch the FULL account history from
    # epoch to NOW (never bounded at `window_end_instant`) -- the
    # reconstruction cross-check below validates the entire chain, so
    # any account activity AFTER `window_end_utc` is included and
    # verified rather than silently defeating the cross-check (see
    # module docstring). Read the balance snapshot used for that
    # cross-check AFTER the history fetch, as close to it as possible
    # (residual TOCTOU: a deal landing between this fetch and the
    # following read is still possible; the existing fail-closed
    # BLOCKED-on-mismatch below is retry-safe and catches it).
    # FIX-1 (bugfix, `jd-fix-round-5`): `get_deals()` raises
    # `HistoryUnavailableError` when the underlying `history_deals_get()`
    # call returns `None` (an MT5 IPC error, distinct from a genuine
    # empty-history `()`; see `mt5client.history`'s own docstring). That
    # exception used to propagate straight out of `run_audit()`
    # uncaught -- discovered AFTER account provenance (`account_login`/
    # `account_kind`) was already resolved above, which violates this
    # module's own documented contract that every path past that point
    # "returns a BLOCKED AuditResult, never raises" (see module
    # docstring). Caught here and folded into the same persisted-BLOCKED
    # shape as the adapter-failure/zero-window-deals paths below.
    try:
        full_history = mt5_history.get_deals(connection, _EPOCH, now_instant)
    except HistoryUnavailableError as exc:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=f"history unavailable: {exc}",
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=0,
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            blocked_stage="history_unavailable",
        )
    # R2-2 (bugfix, `jd-fix-round-6`): this SECOND `get_account_info()`
    # read (the crosscheck balance, taken as close to the history fetch
    # as possible -- see the comment above) is just as exposed to the
    # same degraded-MT5-link class `HistoryUnavailableError` above
    # targets -- the connection can drop between the history fetch and
    # this read. Left unguarded, it escaped `run_audit()` uncaught, AFTER
    # account provenance was already resolved, contradicting this
    # module's own documented "every OTHER path returns BLOCKED, never
    # raises" contract. Folded into the same persisted-BLOCKED shape.
    # Deliberately does NOT touch the FIRST `get_account_info()` read
    # above (`account_info = mt5_account.get_account_info(connection)`)
    # -- that one is documented and tested (`test_api_audit.py`) to
    # raise `AccountInfoUnavailableError` BEFORE any persistence is
    # attempted; only this SECOND, post-provenance read is guarded here.
    try:
        crosscheck_info = mt5_account.get_account_info(connection)
    except AccountInfoUnavailableError as exc:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=f"account info unavailable at balance crosscheck: {exc}",
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=0,
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            blocked_stage="account_info_unavailable",
        )
    crosscheck_balance = crosscheck_info.balance

    # `jd-fix-round-8` (NaN/idempotency hardening): the two `get_account_info()`
    # reads above are not atomic -- the connected terminal could, in
    # principle, be re-pointed at a DIFFERENT account (or its trade_mode
    # could flip demo<->real) between the FIRST, pre-provenance read and
    # this SECOND, balance-crosscheck read. Without this guard, the
    # persisted row's `account_login`/`account_kind` (sourced from the
    # FIRST read, per `_persist()`) would silently describe a DIFFERENT
    # account than the one the balance/deal history was actually verified
    # against, closing the two-read provenance gap fail-closed instead of
    # ever computing a verdict against a scrambled identity.
    if (
        crosscheck_info.login != account_info.login
        or crosscheck_info.trade_mode != account_info.trade_mode
    ):
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=(
                "account identity changed between reads: first login="
                f"{account_info.login!r} trade_mode={account_info.trade_mode!r}, "
                f"crosscheck login={crosscheck_info.login!r} "
                f"trade_mode={crosscheck_info.trade_mode!r}"
            ),
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=0,
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            blocked_stage="account_identity_changed",
        )
    try:
        adapted = adapt_live_deals(
            full_history,
            terminal_balance=crosscheck_balance,
            balance_tolerance=effective_config.balance_tolerance,
        )
    except BalanceReconstructionError as exc:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=f"live-deal adaptation failed: {exc}",
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=0,
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            blocked_stage="adapter_failure",
        )

    window_deals = [
        d
        for d in adapted
        if window_start_instant <= _parse_canonical_utc(d.time_value) <= window_end_instant
    ]
    if not window_deals:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=(
                f"zero deals in audit window [{canonical_window_start_utc!r}, "
                f"{canonical_window_end_utc!r}]"
            ),
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=0,
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            blocked_stage="zero_window_deals",
        )

    # FIX-4 (bugfix, `jd-fix-round-1`), FIX-7 (bugfix, `jd-fix-round-3`):
    # exclude cash-flow deals from the analytics/comparison input, and
    # anchor the window's running balance at the REAL absolute
    # reconstructed level the full epoch->now history already had
    # immediately BEFORE the window's FIRST IN-WINDOW TRADING deal (by
    # position -- FIX-9, below) -- see `_exclude_cash_flow_deals()`'s
    # own docstring. `deal_count` still reflects the full audited window
    # (all deal types); `deals_sha256`/`current` reflect only the
    # analytics input actually used.
    # FIX-9 (bugfix, `jd-fix-round-4`): seed by POSITION in the full
    # ordered `adapted` sequence, never by a `time_value < window_start`
    # filter. A `window_start_utc` at or before the timestamp of the
    # account's very first reconstructed deal (the mandatory anchor
    # deposit -- `adapter.adapt_live_deals()` guarantees `adapted[0]` is
    # always a `type=='balance'` anchor) satisfies NO deal under the old
    # strict `<` timestamp predicate, silently falling back to an
    # artificial `0.0` seed -- exactly the "since-inception" case a real
    # audit window most commonly needs. The absolute balance of the deal
    # immediately PRECEDING the first in-window TRADING deal, by
    # position, is always well-defined instead: the anchor is guaranteed
    # to exist somewhere before it (at minimum, the anchor IS that
    # predecessor), so `first_in_window_trading_index` is never `0`.
    first_in_window_trading_index = next(
        (
            i
            for i, d in enumerate(adapted)
            if d.type != "balance"
            and window_start_instant <= _parse_canonical_utc(d.time_value) <= window_end_instant
        ),
        None,
    )
    window_start_balance = (
        adapted[first_in_window_trading_index - 1].balance
        if first_in_window_trading_index is not None
        else 0.0
    )
    prior_peak_balance = (
        max(deal.balance for deal in adapted[:first_in_window_trading_index])
        if first_in_window_trading_index is not None
        else None
    )
    # jd-fix-round-9, C1: `_exclude_cash_flow_deals()` performs its OWN
    # independent running-balance recomputation over the window's
    # cash-flow-excluded deals -- a SEPARATE accumulation from
    # `adapt_live_deals()`'s above, guarded the same way but folded into
    # a DISTINCT `blocked_stage` ("window_rebase_overflow") so it can
    # never collide with `adapter_failure` in the idempotency hash and
    # an operator can tell the two failure sites apart.
    try:
        analytics_deals = _exclude_cash_flow_deals(
            window_deals, starting_balance=window_start_balance
        )
    except BalanceReconstructionError as exc:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=f"cash-flow-excluded window rebase failed: {exc}",
            comparison_json=None,
            deals_sha256=_empty_deals_sha256,
            deal_count=len(window_deals),
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            blocked_stage="window_rebase_overflow",
        )
    deals_sha256 = compute_deals_sha256(analytics_deals)
    # `opening_balance` (change `audit-window-opening-balance`): the level
    # this WINDOW opens at is not carried by any deal row -- the first
    # rebased deal's `balance` is already that level PLUS its own result.
    # Without passing it, `_max_drawdown()`'s running peak starts BELOW
    # the window's opening level and a decline from it is invisible. That
    # matters here specifically because `max_drawdown_percent` is gated
    # with `adverse="above"`, so an understated drawdown can only ever
    # read as an IMPROVEMENT -- never a breach, never BLOCKED.
    #
    # Passed ONLY here, never to the baseline's own
    # `compute_deal_analytics()` call: a backtest baseline is a full
    # history whose first deal IS its beginning, so it needs no separate
    # opening level and adding one would shift a stored figure.
    #
    # Affects the drawdown pair and nothing else -- it is not a deal, so
    # `deals_sha256` above (computed from `analytics_deals` alone) and
    # every trade count, profit sum and rate below are untouched.
    #
    # Both branches of `window_start_balance` above are finite: the
    # taken one is a balance `adapt_live_deals()` has already proven
    # finite, and the fallback is the literal `0.0`, reachable only when
    # the window holds no trading deal at all -- in which case
    # `analytics_deals` is empty and the result is the same `(0.0,
    # None)` it was before this argument existed. `_max_drawdown()`
    # refuses a non-finite value outright rather than relying on that.
    #
    # That refusal is an `AnalyticsError`, which this call does NOT
    # catch, and the shape of the change is worth naming rather than
    # leaving implicit: a non-finite level would previously have
    # produced a NaN drawdown that `_non_finite_metric_names()` folded
    # into a PERSISTED BLOCKED row, whereas now it would propagate out
    # of `run_audit()`. No catch is added because the path is
    # unreachable -- both branches above are finite by construction --
    # and wrapping an unreachable path in recovery machinery would be
    # defensive code standing in for a proof. Either way the failure is
    # fail-closed: an exception cannot be mistaken for a verdict.
    current = compute_deal_analytics(
        analytics_deals,
        opening_balance=window_start_balance,
        prior_peak_balance=prior_peak_balance,
    )

    # FIX-1 (bugfix, `jd-fix-round-1`): resolve the active baseline
    # directly, in the runner, BEFORE comparing -- both so a "no active
    # baseline" BLOCKED result never wedges an identical re-audit after
    # a baseline is later approved (its hash carries no
    # `active_baseline_identity`, so it can never collide with the
    # EVALUATED path's hash below, which always does), and so the
    # EVALUATED path has the active baseline's own STABLE identity
    # (`backtest_id`) on hand to key its hash with. FIX-8 (bugfix,
    # `jd-fix-round-3`): this ONE resolution below is now the ONLY
    # resolution -- it is threaded into `compare_run_to_active_baseline()`
    # via its `active_baseline` argument below, rather than that
    # function resolving the active baseline a second time itself, so
    # the hash identity and the actual comparison are always computed
    # against the SAME baseline object even under a concurrent
    # `BaselineRepository.approve()`.
    active_baseline = BaselineRepository(conn).get_active_for_version(
        strategy_id, strategy_version
    )
    if active_baseline is None:
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=(
                f"no active baseline: strategy_id {strategy_id!r} version "
                f"{strategy_version!r} has no active baseline"
            ),
            comparison_json=None,
            deals_sha256=deals_sha256,
            deal_count=len(window_deals),
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            blocked_stage="no_active_baseline",
        )

    # FIX-8 (bugfix, `jd-fix-round-3`): thread the SAME already-resolved
    # `active_baseline` (above) into the comparison instead of letting
    # `compare_run_to_active_baseline()` resolve it AGAIN internally --
    # closes a TOCTOU window where a concurrent
    # `BaselineRepository.approve()` between the two reads could key
    # `compute_audit_hash()`'s `active_baseline_identity` on one
    # baseline while the verdict was actually computed against another.
    comparison = compare_run_to_active_baseline(
        baseline_repo=BaselineRepository(conn),
        deal_repo=DealRepository(conn),
        strategy_id=strategy_id,
        strategy_version=strategy_version,
        current=current,
        active_baseline=active_baseline,
    )

    evaluation = evaluate_audit(comparison, effective_config)

    # jd-fix-round-10: this guard lives HERE, in the caller, and NOT in
    # `BaselineComparison.to_json()` (`rtb.analytics.baseline`) -- do
    # NOT "simplify" it back there. Passing `allow_nan=False` to that
    # serializer was tried as defense in depth in `jd-fix-round-9` (C9)
    # and REVERTED after two blind judges confirmed a CRITICAL
    # regression: `to_json()`'s only production call site is this exact
    # `_persist(...)` below, evaluated OUTSIDE every `try`/`except` in
    # this function, so raising there converted a correctly-BLOCKED
    # verdict into an UNCAUGHT `ValueError` escaping `run_audit()`
    # AFTER account provenance was already resolved -- breaking this
    # module's "every post-provenance path yields a PERSISTED BLOCKED
    # row, never raises" contract, and specifically preventing the very
    # BLOCKED row a non-finite deviation is supposed to produce (the
    # payload that triggers BLOCKED is the same payload that fails to
    # serialize; see `to_json()`'s own docstring for the full history).
    # `evaluate_audit()` also cannot close this alone: it only inspects
    # GATED metrics (`config.tolerances`), so a non-finite deviation on
    # a NON-gated metric never reaches its BLOCKED gate at all and would
    # otherwise be serialized straight into a persisted PASS/FAIL row
    # (see `_non_finite_metric_names()`'s own docstring). The runner
    # owns the fail-closed PERSISTENCE contract -- `evaluate_audit()`
    # owns audit POLICY, `BaselineComparison.to_json()` stays a pure,
    # non-raising Phase-3 analytics primitive with no Phase-7 policy
    # baked in. Fails CLOSED unconditionally: even a PASS/FAIL verdict
    # is downgraded to BLOCKED here, because if any part of the
    # comparison payload is unsound the verdict computed FROM it cannot
    # be trusted either.
    non_finite_metrics = _non_finite_metric_names(evaluation.comparison)
    if non_finite_metrics:
        non_finite_blocked_reason = (
            "comparison payload cannot be soundly serialized: non-finite "
            f"(NaN/inf) deviation on metric(s) {non_finite_metrics!r}"
        )
        if evaluation.verdict == VERDICT_BLOCKED and evaluation.blocked_reason is not None:
            non_finite_blocked_reason += (
                f"; original gated-metric diagnosis: {evaluation.blocked_reason}"
            )
        return _persist(
            verdict=VERDICT_BLOCKED,
            blocked_reason=non_finite_blocked_reason,
            comparison_json=None,
            deals_sha256=deals_sha256,
            deal_count=len(window_deals),
            canonical_window_start_utc=canonical_window_start_utc,
            canonical_window_end_utc=canonical_window_end_utc,
            active_baseline_identity=str(active_baseline.backtest_id),
            blocked_stage="non_finite_comparison",
        )

    return _persist(
        verdict=evaluation.verdict,
        blocked_reason=evaluation.blocked_reason,
        comparison_json=evaluation.comparison.to_json(),
        deals_sha256=deals_sha256,
        deal_count=len(window_deals),
        canonical_window_start_utc=canonical_window_start_utc,
        canonical_window_end_utc=canonical_window_end_utc,
        active_baseline_identity=str(active_baseline.backtest_id),
    )
