# Design: Close P0-P2 Audit Backlog

## Technical Approach

Close each gap fail-closed while preserving schema 29 and the structural no-trade invariant: authoritative mint usage, honest time provenance, ambiguity/exit enforcement, owned-PID MT5 preflight, and reproducible migration/validation.

## Architecture Decisions

| Decision | Choice | Alternatives / rationale |
|---|---|---|
| Authoritative generation | `1 + COUNT(strategy_designs in the campaign with id < current row id)`. The registered row consumes its ordinal even if generation fails. Remove generation from the mint schema; ignore legacy extras. | Candidate count omits failures. Immutable row ids are concurrency-stable. |
| Complexity formula | Integer-valued float: `parameters + capabilities + examples + condition keys + non-null expected long/short/exit fields + tolerance keys + scale keys`. Ignore prose/numeric magnitudes and remove the caller score. Example: `2+3+2+3+2+1+1=14.0`. | Structural unit counts are auditable; weights/source scoring are subjective. |
| Concurrency | Usage receives the persisted `StrategyDesignRecord`; complexity uses write-once `design_json`. Mint persists usage values. Existing `BEGIN IMMEDIATE`, binding read, triggers, and CAS remain authoritative. | Avoid a race-prone counter/schema write. |
| Timestamp provenance | Add `TimestampBasis.UTC` and `.BROKER_SERVER_NAIVE_UNKNOWN_OFFSET`. Rename domain/output `time_utc` to `time_value`; tester/repository deals use unknown offset, live audit uses UTC. Keep the legacy SQL name internally. | Never infer offsets. Migration 030 is unnecessary: schema 29 preserves raw values and the sole tester writer fixes provenance; avoiding rebuild preserves 26->29 compatibility. |
| Pairing ambiguity | When a no-`position_id` same-symbol/same-side entry arrives while another positive leg is open, mark that entry ambiguous and `pairing_ok=False`; identified overlaps and identity-less non-overlap continue normally. | FIFO silently invents attribution; rejecting all identity-less reports would discard safe simple sequences. |
| Exit eligibility | One semantics predicate returns declared examples at `EXIT_UNOBSERVED`; generation and mint call it before the evidence floor and expose ids. | Prevent gate drift; no-exit designs are unchanged. |
| Research preflight | Extend guarded `rtb.tester.process` with an owned-process context: refuse an exact-path incumbent, spawn/register the approved PID with `/portable`, connect, then disconnect and stop only that PID. Cleanup failure aborts; serving receives a fresh lazy connection. | C-extension launch is unattributable; name-based termination violates isolation. |
| Frontend stability | Set Vitest `test.maxWorkers = 1` in `frontend/vite.config.ts`. | The unbounded default reproduces OOM; the measured one-worker command passes all 330 tests. |

## Data Flow

`stored design row -> authoritative usage -> limits -> atomic candidate mint`

`tester raw local time -> time_value + UNKNOWN_OFFSET -> analytics/report`

`approved terminal -> owned PID -> initialize proof -> disconnect/PID cleanup -> lazy MCP serve`

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/campaign/{limits,usage}.py` | Modify | Inputs and formulas. |
| `backend/src/rtb/flow/{semantics,generation,verification,minting}.py` | Modify | Shared exit rule and authoritative mint values. |
| `backend/src/rtb/mcp/{verification,__main__}.py` | Modify | Remove authoritative caller fields; owned preflight. |
| `backend/src/rtb/{clock.py,storage/repositories.py,storage/ingest.py,analytics/pairing.py,analytics/deals.py,audit/adapter.py,reporting/trades.py}` | Create/modify | Time basis and overlap behavior. |
| `backend/src/rtb/storage/migration_cli.py` | Create | Safe migrate/verify/restore CLI. |
| `backend/src/rtb/tester/process.py`, `frontend/vite.config.ts` | Modify | Owned process lifecycle; worker bound. |
| `backend/tests/test_{campaign_usage,flow_verification,flow_generation,mcp_verification,mcp_launcher,tester_process,storage_migration_cli,analytics_pairing,storage_ingest}.py` | Modify/create | Regression and failure injection. |

## Interfaces / Contracts

`CampaignUsageInputs(now_utc)` remains internal; MCP `freeze_and_mint` requires design, campaign, and candidate ids. `migration_cli`: `migrate --db`, `verify --db`, `restore --db --backup`.

## Testing Strategy

| Layer | Coverage |
|---|---|
| Unit | Formula 14.0; ignored extras; overlap/no-overlap; exit predicate; time round-trip; worker config. |
| Integration | Concurrent ordinals/mints; owned-PID lifecycle; migration fault injection and byte-equal restore. |
| E2E | Default suites, Ruff/build/lint, safety scans, then exactly 8 `mt5live or real_terminal` tests with documented `RTB_*` opt-ins. |

Real gate: collect then run `pytest -m "mt5live or real_terminal"`; collection MUST report 8. Set the documented `RTB_E2E_*`, `RTB_FLOW_E2E_OPT_IN`, `RTB_LIVE_E2E_MQ5_PATH`, `RTB_FRONT_LIVE_MQ5_PATH`, and `RTB_LIVE_OPTIMIZATION_EX5_PATH` values.

## Threat Matrix

| Boundary | Applicability | Response / RED tests |
|---|---|---|
| Documentation-like paths | N/A | No executable classification. |
| Git repository selection | N/A | No VCS commands. |
| Commit state | N/A | No index automation. |
| Push state | N/A | No push automation. |
| PR commands | N/A | No PR composition. |

Process RED tests prove exact-path foreign refusal, spawn/initialize/disconnect failures, owned-PID cleanup, and no signal to unrelated PIDs.

## Migration / Rollout

With consumers stopped, require a regular non-symlink DB and no `-wal`/`-shm`; create ignored same-filesystem `.db` siblings. SHA-256 verify a byte copy, migrate its working copy 26->29, and require version 29, attestation, `integrity_check=ok`, and clean rowid audit before atomic replacement. Post-swap failure retains the failed DB and atomically restores a verified backup copy. Never down-migrate or stage DBs.

## Open Questions

None.
