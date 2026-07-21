# Design: Phase 7 — On-Demand Demo/Real Audit Tooling

## Technical Approach

New pure-compute package `rtb.audit` wires: widened `mt5client` reads → adapter (running-balance reconstruction) → `compute_deal_analytics()` → `compare_run_to_active_baseline()` → `evaluate_audit()` verdict → write-once `audit_results` row (migration 009). Mirrors `MonteCarloConfig`/`MonteCarloCriterion` (config/criterion) and `approved_packages` (write-once triggers). Zero safety-surface change: no `Capability`, `MODE_CAPABILITIES`, factory, or MCP edits.

## Architecture Decisions

### Decision: Balance reconstruction (anchor + preconditions)

**Choice**: `run_audit` reads FULL account history (epoch → window end) via `get_deals`, orders by `(time, ticket)` ascending (`seq` = position in this order), and computes running balance as the cumulative sum of `profit + commission + swap + fee` over ALL deals. Anchor = the first ordered deal MUST be a balance-type deal (initial deposit, `profit > 0`); reconstruction starts at 0 before it. Cross-check: final reconstructed balance must equal live `AccountInfo.balance` within `config.balance_tolerance` (default `0.01`, account currency). The audit window's `Deal` rows carry their absolute reconstructed balances.
**Preconditions — any unmet → BLOCKED** (typed `BalanceReconstructionError`):
1. full history non-empty; 2. anchor deal exists as above; 3. no duplicate tickets; 4. every deal `type` maps to `buy|sell|balance` and every trading-deal `entry` maps to `in|out` (unknown MT5 codes — credit/correction/INOUT/OUT_BY — refuse); 5. terminal cross-check within tolerance.
**Alternatives considered**: account-snapshot back-walk anchor (needs unavailable per-deal balance); reduced-metric fallback in MVP.
**Rationale**: anchor + terminal cross-check make gaps/imported history deterministically detectable, so reconstruction is sound; the reduced-metric subset (dropping only `max_drawdown`/`max_drawdown_percent`, the balance-dependent metrics) is DEFERRED — documented trigger: adopt it only if real-broker histories persistently fail precondition 5 due to unmapped operation types.

### Decision: `audit_results` schema (migration 009)

**Choice**: strictly additive `(9, _MIGRATION_009_AUDIT_RESULTS)`; 001–008 stay byte-identical (golden hashes unchanged; new pin for 009).

```sql
CREATE TABLE audit_results (
    id INTEGER PRIMARY KEY,
    approved_package_id INTEGER NOT NULL REFERENCES approved_packages (id),
    audit_hash TEXT NOT NULL UNIQUE,          -- idempotency (see below)
    deals_sha256 TEXT NOT NULL,               -- canonical JSON of adapted window deals
    terminal_id TEXT NOT NULL,
    account_login INTEGER NOT NULL,
    account_kind TEXT NOT NULL CHECK (account_kind IN ('demo','real')),
    window_start_utc TEXT NOT NULL,
    window_end_utc TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('PASS','FAIL','BLOCKED')),
    blocked_reason TEXT CHECK ((verdict = 'BLOCKED') = (blocked_reason IS NOT NULL)),
    comparison_json TEXT CHECK ((comparison_json IS NULL) = (verdict = 'BLOCKED' AND comparison_json IS NULL) OR verdict <> 'BLOCKED'),
    threshold_config_json TEXT NOT NULL,      -- AuditThresholdConfig.to_json()
    deal_count INTEGER NOT NULL,
    recorded_at_utc TEXT NOT NULL
) STRICT;
CREATE TRIGGER audit_results_no_update BEFORE UPDATE ON audit_results
BEGIN SELECT RAISE(ABORT, 'audit_results is write-once: UPDATE forbidden'); END;
CREATE TRIGGER audit_results_no_delete BEFORE DELETE ON audit_results
BEGIN SELECT RAISE(ABORT, 'audit_results is write-once: DELETE forbidden'); END;
```

(`comparison_json` is NOT NULL for PASS/FAIL; nullable for BLOCKED — final CHECK wording refined in tasks, semantics fixed here.) Multiple audits per package allowed — no one-per-package trigger.
**Idempotency**: `audit_hash = sha256(canonical JSON of {package_sha256, terminal_id, account_login, account_kind, window_start_utc, window_end_utc, threshold_config_json, deals_sha256, audit_schema_version})`. Repository `record()` looks up `get_by_hash()` first and returns the existing row (mirrors Phase 3 `run_hash` identity); identical re-audit is a no-op, changed history yields a new row.
**Rationale**: FAIL is informational (user decision 2) — no candidate/package mutation path exists; provenance columns close the demo-vs-real gap.

### Decision: Verdict taxonomy

| Verdict | Meaning | Conditions |
|---|---|---|
| BLOCKED | fail-closed: comparison could not soundly run | approved package not found; `NoActiveBaselineError` (missing/stale baseline for exact strategy version); any reconstruction precondition; zero window deals; `current trade_count < config.min_trades`; any GATED metric deviation with `delta_raw`/`delta_pct = None` (incl. zero baseline) |
| FAIL | comparison ran; ≥1 gated metric breached its tolerance | informational only — nothing mutated |
| PASS | comparison ran; all gated metrics within tolerance | — |

BLOCKED audits ARE persisted (with `blocked_reason`), so every attempt leaves an immutable record.

### Decision: `AuditThresholdConfig` + criterion

**Choice**: frozen/slotted, `__post_init__` fail-closed via `_validate()` raising `AuditError` (mirrors `MonteCarloConfig`), deterministic `to_dict()/to_json()`.

```python
@dataclass(frozen=True, slots=True)
class MetricTolerance:
    metric: str            # must be in baseline._METRIC_NAMES
    adverse: str           # "above" | "below" — bad deviation direction
    max_adverse_pct: float # cap on adverse |delta_pct|; > 0

@dataclass(frozen=True, slots=True)
class AuditThresholdConfig:
    tolerances: tuple[MetricTolerance, ...] = (
        MetricTolerance("net_profit", "below", 50.0),
        MetricTolerance("profit_factor", "below", 30.0),
        MetricTolerance("win_rate", "below", 30.0),
        MetricTolerance("max_drawdown_percent", "above", 50.0),
    )
    min_trades: int = 30            # mirrors MonteCarloConfig default
    balance_tolerance: float = 0.01 # reconstruction cross-check, currency units
```

Validation: tolerances non-empty, unique known metrics, adverse ∈ {above, below}, `max_adverse_pct > 0`, `min_trades >= 1`, `balance_tolerance >= 0`. Same policy for demo and real (user decision 4).
`evaluate_audit(comparison: BaselineComparison, config: AuditThresholdConfig) -> AuditEvaluation` is pure (no DB/clock/random, mirroring `MonteCarloCriterion`); `AuditEvaluation(verdict, blocked_reason, breaches: tuple[str, ...])`. Non-gated metrics are persisted in `comparison_json` but never gate.

### Decision: Module layout

| Path | Contents |
|---|---|
| `backend/src/rtb/audit/__init__.py` | public exports |
| `backend/src/rtb/audit/errors.py` | `AuditError`, `BalanceReconstructionError` |
| `backend/src/rtb/audit/adapter.py` | type/entry code maps, ordering, reconstruction, `adapt_live_deals() -> list[storage.Deal]` (in-memory only — NEVER inserted into `deals`; sentinel `id=seq`, `backtest_id=-1`; `fee` folded into `commission`; `time_utc` in storage ISO-UTC format) |
| `backend/src/rtb/audit/config.py` | `MetricTolerance`, `AuditThresholdConfig` |
| `backend/src/rtb/audit/criterion.py` | `evaluate_audit`, `AuditEvaluation`, verdict constants |
| `backend/src/rtb/audit/identity.py` | `compute_audit_hash`, `compute_deals_sha256` |
| `backend/src/rtb/audit/runner.py` | `run_audit(...)` end-to-end; strategy id/version resolved from package `manifest_json.strategy`; typed failures → persisted BLOCKED row |
| `backend/src/rtb/storage/audits.py` | `AuditResult` dataclass + `AuditResultRepository` (idempotent `record`, `get_by_hash`, `list_for_package`) — keeps "audit never issues SQL" boundary |

Depends only on `rtb.mt5client` (reads), `rtb.analytics`, `rtb.storage`. Never imports `rtb.permissions`, `rtb.mcp`, `rtb.campaign`.

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/mt5client/types.py` | Modify | `DealRecord` += `entry, commission, swap, fee, position_id` (no defaults — fail-closed construction); `AccountInfo` += `trade_mode` (maps 0→demo, 2→real; anything else → BLOCKED) |
| `backend/src/rtb/mt5client/history.py`, `account.py` | Modify | map the new raw-payload fields (no new API calls) |
| `backend/src/rtb/audit/*` (7 files) | Create | per layout above |
| `backend/src/rtb/storage/audits.py` | Create | repository |
| `backend/src/rtb/storage/schema.py` | Modify | append migration 009 only |
| `backend/tests/...` | Create/Modify | see below |

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit | adapter maps, reconstruction anchor/preconditions/cross-check; config validation; `evaluate_audit` full taxonomy incl. None-metric BLOCKED | pure-function tests, double-run determinism |
| Unit | migration 009: 001–008 golden hashes unchanged + new 009 pin; write-once triggers refuse UPDATE/DELETE; hash idempotency | in-memory SQLite |
| Integration | `run_audit` end-to-end with fake connection: PASS, FAIL, each BLOCKED path, idempotent re-run | fixture history incl. deposit anchor |
| Safety | `TestNoTradeCapabilityExists` + forbidden-symbol source scan pass unmodified | existing tests |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. Pure Python library + additive SQLite migration.

## Safety Invariant

Zero trade surface: no new `Capability` member, `MODE_CAPABILITIES`/factory/MCP untouched, `rtb.audit` imports only read/compute surfaces, no forbidden MT5 symbol introduced. `run_audit()` is library-only (user decision 5); MCP exposure deferred.

## Migration / Rollout

Migration 009 additive; DBs at user_version 9 are harmless to older readers. Rollback = revert PR3→PR1.

## Open Questions

None blocking. Deferred by decision: reduced-metric fallback, manifest-evidence reconciliation, MCP tool.
