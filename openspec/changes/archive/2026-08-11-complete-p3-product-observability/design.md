# Design: Complete P3 Product and Observability

## Technical Approach

Add a provider-neutral service above RTB-Flow and the candidate driver, and extend the existing report sidecar as the sole aggregate-data source. Preserve the candidate-only driver and every guarded tester adapter.

## Architecture Decisions

| Decision | Choice | Rejected / rationale |
|---|---|---|
| Service boundary | `run_autonomous_design_pipeline(conn, request, deps) -> AutonomousOutcome`; `AutonomousRequest` carries design/campaign/candidate IDs, generation/mint inputs, and `CandidateDriveInput`. `AutonomousDeps` carries `GenerationDeps`, `VerificationDeps`, clock, and handoff claimant. | No provider/model config: `GenerationDeps.generate_mq5_fn` remains caller-owned. No campaign sweep. |
| Launcher reuse | Extract `_drive_candidate(conn, CandidateDriveInput)` from `orchestrator/__main__.py` into `orchestrator/service.py`. It retains artifact/usage preflight, staging `ExitStack`, identity write ordering, driver call, and outcome-preserving cleanup. CLI resolves files/terminal then calls it; autonomous flow calls it after mint. | Copying `_drive()` would let refusal-before-write and staging lifetime drift. `run_candidate_pipeline()` remains unchanged. |
| Resume | Freshly load `StrategyDesignRepository` each run. Absent registers; DRAFTED runs bounded generation then `record_generation_failure()` or sanctioned `freeze_and_mint()`; GENERATED resolves its bound candidate; terminal candidate maps persisted state to an outcome; resumable candidate enters shared drive service. | Workspace files never imply success. Infrastructure exceptions leave DRAFTED. |
| Concurrency | Acquire a per-database/candidate cross-process claim before generation/mint/dispatch: a contained, hash-named claim file plus an OS-owned exclusive byte lock. Persist owner metadata while held; OS releases on crash. Losers re-read and return durable result or `CONFLICT`. | No schema migration/backfill; in-process locks do not cover two launchers. Durable effects are exactly-once through existing CAS/write-once gates; process calls may re-enter after ambiguous crash. |
| Outcome/failure | `AutonomousOutcomeKind`: `APPROVED`, `REJECTED_BY_GATE`, `INCONCLUSIVE`, `GENERATION_FAILED`, `CONFLICT`; include IDs, generation attempts, final state, and optional `PipelineOutcome`. Expected refusals stay typed exceptions and launcher-mapped `REFUSED`; unexpected infrastructure stays `FAILED`. | Do not collapse generation exhaustion, contention, and infrastructure into one failure. Claim/staging cleanup is best-effort and never masks a durable outcome. |
| Sidecar contract | `ReportWriter.emit_backtest()` computes one `SearchCostReport`; `_write_metric_payload` adds its existing `search_cost_payload()` under `search_cost`. `reports_root.py` adds `read_report_search_cost()` and constants separate from `METRIC_FIELDS`. | Flattening mixes booleans/text with `PerformanceSummary`; live attempt lookup makes old reports change. |
| Validation/rendering | Admit exact booleans, allowed verdicts, integer/null counts, and finite-number/null metrics independently. Suppress deflated confidence unless count, undeflated confidence, and `approximate=true` coexist. Both `index_page._row()` and `/reports` use this parser; Pydantic/TypeScript use one nullable nested shape. `frontend/report/index/page.js` renders count + paired confidences + caveat, while its profit-factor exploratory summary remains separate. | Whole-sidecar rejection hides valid reports; client recomputation permits snapshot/API drift and overclaim. |

## Data Flow

    design -> register/read -> generate -> failure OR freeze_and_mint
                                              -> claim -> shared preparation -> candidate driver
    report analysis -> SearchCostReport -> HTML + .metrics.json
                                             -> shared parser -> snapshot / API -> one index renderer

## File Changes

| Path | Action |
|---|---|
| `backend/src/rtb/orchestrator/{autonomous,handoff,service}.py`, `__init__.py`, `__main__.py`, `models.py`, `errors.py` | Create/extract service, claim, contracts, CLI reuse |
| `backend/src/rtb/reporting/{sink,html,cli}.py`, `rtb/reports_root.py` | Stamp one search-cost value and parse fail-soft |
| `backend/src/rtb/reporting/index_page.py`, `rtb/api/{models.py,routes/reports.py}` | Propagate identical nested contract |
| `frontend/src/api/{types,guards}.ts`, `frontend/report/index/page.js` | Validate and render paired evidence |
| Corresponding `backend/tests/test_*` and frontend tests | Add lifecycle, race, corruption, parity, and UI proof |

## Testing and Metric Verification

- Unit: fresh/failure/resume/terminal/provider substitution; claim race and crash release; refusal-before-write and cleanup preservation.
- Integration: real SQLite mint-to-driver fakes, no duplicate candidate/durable stage effects, candidate-only driver call, source scan still forbids trading construction.
- Reporting/API/frontend: typed fields, each corrupt type, invalid UTF-8/JSON/legacy sidecars, snapshot/API deep equality, partial-pair suppression, caveat rendering.
- Independent numeric proof: fixed returns and trial count use the hand-calculated/independently pinned values in `test_analytics_sharpe.py`; assert individual payload, sidecar, snapshot, and API match without recomputation.

## Threat Matrix

| Boundary | Applicability | Response / RED test |
|---|---|---|
| Documentation-like paths | N/A | No executable classification changes |
| Git repository selection | N/A | No VCS operations |
| Commit state | N/A | No VCS operations |
| Push state | N/A | No VCS operations |
| PR commands | N/A | No PR composition |

Process integration remains behind existing injected generation and guarded tester adapters; no new command construction occurs.

## Work Units / Rollback

1. Autonomous contracts, claim, shared launcher extraction, tests; rollback restores CLI-private composition with no persisted-data conversion.
2. Sidecar/parser/API parity and tests; additive keys are ignored by old readers and legacy files need no rewrite.
3. Frontend rendering/tests; rollback removes presentation only.

## Open Questions

None.
