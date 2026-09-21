# Final Results Report Correction

## Objective

Correct the existing standalone final-results report so the normal backend can present the explicitly registered operational and pilot result sources, including the verified XAUUSD Turtle Donchian campaign 006, while preserving native verdicts, provenance limits, existing operator endpoints, and the approved v2 visual hierarchy.

## Safety boundary

- Work in an isolated worktree because the active API reads `frontend/report/final-results/` directly from the primary checkout.
- Do not edit the primary report assets, restart services, publish, migrate databases, run campaigns/backtests/MT5, change economic criteria, or modify historical evidence.
- Read source databases only with SQLite `mode=ro` and `PRAGMA query_only=ON`; preserve WAL visibility.
- Preserve unrelated dirty work and keep one implementation writer.
- Do not modify `config/active-research.json`, `frontend/dist`, Vite, the historical viewer, or global tooling.
- Publication requires a separate, concrete authorization after isolated verification.

## Tasks

- [x] **FRC-01 — Establish isolated correction workspace and real-data fixtures.** Created and registered detached worktree `C:/Users/Administrator/Desktop/RTB-MT5/HEAD`, copied only the current final-results baseline, confirmed the active API resolves assets from the primary checkout rather than this worktree, and reverified root/pilot schema 85 evidence with SQLite `mode=ro` plus `query_only`.
- [x] **FRC-02 — Add explicit read-only multi-source catalogue.** Added a strict versioned/labeled allowlist for the operational DB and campaign 006, read every source with SQLite `mode=ro` plus `query_only`, preserved root-only `/final-results`, added collision-safe source detail and partial-coverage diagnostics, and verified global filters/order/pagination/counters/groups. Focused suite: 20 passed; Ruff passed; independent re-verification passed after correcting tied-timestamp order to `recorded_at DESC, candidate_id ASC, source_id ASC`.
- [x] **FRC-03 — Repair evidence projection and provenance contracts.** Added canonical run metrics/final balances, truthful recorded-only fallback, consistent exploratory/selected/final aliases, complete structured design/optimization/sensitivity/walk-forward/Monte Carlo/attempt evidence, canonical `requested_*` receipt validation, latest-retry/calibration ownership, and the exact native-authority-verified final-OOS binding chain. Selected curves remain candidate-stage-only. Focused suite: 33 passed; Ruff passed; correction re-judgment passed.
- [ ] **FRC-04 — Restore approved report behavior and visual hierarchy.** Render source coverage, understandable strategy names, truthful phase cards/mini-curves, structured strategy and robustness evidence, consistent provenance labels, section navigation separate from candidate routing, aligned chart geometry, plot-aware pointer/touch/keyboard inspection, and independent IS/OOS comparison without synthetic continuity.
- [ ] **FRC-05 — Verify in isolation and prepare activation decision.** Run focused and broad backend/frontend checks, exact root/pilot read-only correspondence, negative receipt/source tests, isolated owned-browser/Axe/console/network/mobile/200% checks, explicit side-by-side prototype comparison, immutable source evidence checks, screenshots, docs/tracker/Engram updates, and report the exact publication action still requiring user authorization.

## Acceptance evidence

- XAUUSD campaign 006 appears from its registered source with correct source identity, verdict, completion date, and IS/revalidation/OOS measurements.
- Root historical approved/rejected results remain available without changing `/final-results` contracts.
- Source collisions, inaccessible/incompatible sources, and partial coverage are explicit and tested.
- Persisted evidence is shown at the strongest level actually supported; missing modern linkage never erases existing recorded metrics or curves and never becomes authenticated by assertion.
- The report matches approved v2 hierarchy and capabilities with real data.
- No primary-checkout asset publication or service restart occurs before explicit activation authorization.
