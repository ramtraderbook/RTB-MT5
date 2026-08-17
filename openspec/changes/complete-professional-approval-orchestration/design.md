# Design: Complete Professional Approval Orchestration

## Technical Approach

Keep `run_candidate_pipeline()` as the only state driver and the existing freeze gate as approval authority. A new `ProfessionalEvidenceCoordinator`, injected at the orchestrator composition root, adds a profile-bound pre-OOS phase (attested trials, causal PASS, true WFO, statistical inputs), then assembles one write-once summary after the existing robustness gates. Legacy campaigns bypass it unchanged; API/React only project persisted truth.

## Architecture Decisions

| Decision | Choice and rationale |
|---|---|
| Boundaries/direction | `driver -> professional coordinator -> causality/statistics/WFO ports -> tester adapters -> repositories`; domain calculators and storage never import API, React, MCP, or tester launch code. This prevents a second driver and keeps process ownership below orchestration. |
| Profile capture | `python -m rtb.doctor` creates an exclusive operator job, then uses `OwnedProcessLauncher` to start a probe helper suspended in a named kill-on-close Job Object. The child performs read-only MT5 calls, writes canonical JSON, shuts down, and the parent accepts output only after owned-tree termination. An existing/unverifiable matching terminal, concurrent drive/capture, timeout, or ownership gap is a blocker; no discovered PID is killed. |
| Provenance/identity | Canonical profile v2 hashes ordered `{field:{value,source_kind,source_identity,captured_at,verification}}`; observed and declared values are never conflated. Corrections append a new identity and supersession row; bindings remain immutable. |
| Causality | `flow/causal_observer.py` is the sole producer: the generated diagnostic kernel extends `SIGNAL_EVAL` with indicator/timeframe warm-up and source-close/availability/decision timestamps, which the observer binds to compiled-code and run digests. Prose is ignored; missing runtime coverage is inconclusive. |
| Statistics | From attested paired closed-trade net P&Ls `p`: trades=`n`; expectancy=`mean(p)`; stressed expectancy=`mean(p_stress)` from a separate profile-attested cost-stress run; drawdown=`max peak-to-trough equity/peak`; concentration=`max(max(p,0))/sum(max(p,0))`; stability=`profitable fixed chronological quartiles/nonempty quartiles`; IS degradation=`max(0,(E_IS-E_OOS)/max(abs(E_IS),epsilon))`; deflated confidence uses existing `deflated_sharpe_ratio(p, all prior dispatched-trial Sharpes)`. Undefined units, pairing, empty denominators, incomplete trials, or unattested stress are inconclusive. |
| Ordering/crashes | Decisive identity is explicitly two-stage. A canonical `ReservationIdentity` contains only pre-spawn facts (candidate/code/profile, known terminal/build, pinned dataset/model, requested period/parameters/window) plus a stable random attempt nonce minted before dispatch; its digest is charged in the durable `DISPATCHED` attempt before spawn. Reservation resolves the numeric candidate foreign-key row transactionally and requires its domain `candidate_id` to match the canonical identity. Receipt v3 adds typed `PostRunEvidence` containing that reservation digest plus observed terminal/build, consumed dataset/model, actual period/effective parameters/window, and report digest. Atomic commit verifies the canonical reservation and digest, then requires every observed fact to match both the reservation and receipt attestations; missing or mismatched evidence refuses before mutation. A structural global receipt-digest uniqueness rule permits one claim only, while exact replay by its owning attempt reuses the committed row. Every dispatched trial is charged before selection/statistics. OOS runs last, after causal/statistical-plan/WFO prerequisites. |
| True WFO resume | Persist plan, each dispatched training trial (including failures), frozen selection, and following validation separately. Unique attempt identities make committed steps verification-idempotent; a frozen selection cannot change. Resume reads the earliest incomplete fold and stitched metrics use validation receipts only. |
| Authoring/UI | Any external terminal/TUI LLM continues authoring via MCP request tools; no provider enters the app. Doctor prints a short readiness result, blocker/remedy list, created profile ID, and JSON mode. FastAPI supplies compatible-profile, provenance, readiness, lineage, and dossier projections; React replaces raw JSON with selection/confirmation. |

## Data Flow

`TUI LLM -> MCP mint -> driver -> coordinator -> owned MT5 -> append-only evidence -> unchanged freeze -> API -> React`

## File Changes

| Area | Action |
|---|---|
| `orchestrator/professional.py`, `tester/profile_probe.py`, `flow/causal_observer.py`, `analytics/professional.py`, `doctor/{__main__,service}.py` | Create coordinator, owned probe, authoritative producer, calculators, CLI. |
| `flow/{generation,diagnostics,semantics}.py` | Extend and parse runtime causal telemetry. |
| `orchestrator/driver.py`, `tester/{profile,backtest,receipt}.py`, `walkforward/professional.py`, `storage/{evidence,campaigns,schema}.py` | Modify adapters, identities, atomic resume, migration 037. |
| `api/{models,projections,routes/campaigns.py}`, `frontend/src/pages/CampaignCreatePage.tsx`, dossier components | Read-only selection/provenance/blocker projections. |
| `backend/tests`, `frontend/e2e`, `scripts/real_mt5_professional_fixture.py`, docs | Chained RED tests, pinned proof, guidance. |

## Interfaces / Schema / Rollout

Migration 037 adds profile field provenance and supersessions, terminal-operation exclusivity, stage attempts, WFO plans/folds/trials/freezes/validations, and summary blockers/search cost/reproducibility. All are additive with no backfill: v1 rows project `LEGACY`; rollback disables profile-bound coordination but preserves evidence. Five chained work units follow proposal order; each is independently reversible.

## Failure and Proof

All drift, ambiguity, malformed lineage, missing attestation, partial dispatch, or calculator failure returns `INCONCLUSIVE`; causal violations and measured policy failures reject. The real-MT5 fixture pins EA bytes, profile, terminal build, dataset digest, dates/config and expected lineage; drift skips approval as inconclusive. Integration verifies restart at every commit boundary, real API/database Playwright, MCP stdio trace, and structural no-order-mutation scan.

## Threat Matrix and Mapped RED Tests

| Boundary | Applicability / safe-failure behavior / RED test |
|---|---|
| Documentation-like paths | N/A: no executable classification. |
| Git repository selection | N/A: no VCS routing. |
| Commit state | N/A: no VCS automation. |
| Push state | N/A: no push automation. |
| PR commands | N/A: no PR automation. |
| Process integration | Applicable: only registered research executable in the owned Job may run; foreign PID, concurrent lease, spawn/timeout/crash/ownership gap blocks without killing it. RED tests map one-to-one to those six cases plus OOS crash non-replay. |

## Open Questions

None.
