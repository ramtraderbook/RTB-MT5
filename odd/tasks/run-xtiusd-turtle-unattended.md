# Run XTIUSD Turtle/Donchian Unattended Campaign

## Objective

Run one fresh isolated unattended XTIUSD H1 campaign using the established long-only Turtle/Donchian logic with USD 50 planned maximum price-loss risk per trade. Reserve the complete 2025 calendar year as the untouched Model4 final out-of-sample window and use 2020-2024 as training, subject to measured professional real-tick coverage.

## Operator authority

- Symbol intent: WTI crude oil; machine-local broker symbol must be verified before creation.
- Period: H1.
- Proposed training window: `[2020-01-01T00:00:00Z, 2025-01-01T00:00:00Z)`.
- Proposed OOS window: `[2025-01-01T00:00:00Z, 2026-01-01T00:00:00Z)`.
- Planned maximum price-loss risk: USD 50 per trade; gaps and slippage can exceed it.
- Operating mode: unattended, with OOS spend authorized at creation.
- Strategy: the same established long-only Turtle/Donchian logic used for the XAUUSD and EURUSD pilots.
- Any program correction must be general across assets, strategies, terminals, and campaigns. No XTIUSD-specific production behavior.
- On a technical blocker: stop, explain it in non-technical terms, propose a general correction, verify it, then apply it only within the operator's standing authority. Never weaken economic gates.

## Work units

### 1. Verify symbol, coverage, and prior attempts

- [x] Verify the exact Darwinex broker symbol from local terminal evidence: `XTIUSD` under the `Darwinex-Demo` tick store.
- [x] Inspect current documented coverage and historical XTIUSD evidence without treating file presence as complete coverage. Monthly files exist for 2018-2026, but no published XTIUSD coverage audit exists.
- [x] Query prior structural-family memory before authoring and preserve the result. Root `research.db` read-only result: fingerprint `c48fd1e74ee6239a4dd15345f308649abab1f0ae3416fad9df75cfd0d77489ab`, `prior_trial_count=0`, `measured_count=0`.

### 2. Prepare an isolated campaign declaration

- [x] Create a fresh date-first pilot identity and isolated empty database. `20260922-xtiusd-h1-turtle-donchian-001` was initialized at schema 85 with zero campaigns, profiles, missions, requests, designs, candidates, and jobs; integrity/FKs are clean.
- [x] Reuse the authoritative Turtle/Donchian logic without asset-specific production changes.
- [x] Declare exact windows, USD 50 planned risk, zero automatic technical retries, and bounded execution budgets.
- [x] Independently verify configuration coherence before any professional capture. Initial verification caught legacy blocker-only telemetry; the EA was upgraded mechanically to the kernel-1.11 reason-aware APIs, source normalization and static checks passed, and the current public runner loader accepted the compact configuration.

### 3. Capture professional Model4 coverage

- [x] Run one profile-only Doctor capture for the exact XTIUSD train/OOS windows. The first authorized capture was preserved as a refusal; after explicit approval of the measured viable start, the second capture succeeded.
- [x] Preserve the output and confirm complete real-tick coverage, Model4 eligibility, dataset identity, and clean isolated database state. Profile id 1 / schema 2 / Model4 is persisted with profile SHA `e66390ccd5968f4587f4a24eaf80c6c24b005bc18df8fe2354e880b3389d869c` and dataset SHA `a09134ca0632849224f638c5248801854504da3b5238ea8b3960efcb55757901`; train, validation, and OOS have zero missing ranges.
- [x] Stop if the requested geometry is impossible; do not silently shorten or move the OOS window. The requested 2020-01-01 start crosses missing real-tick ranges; the last gap ends `2020-02-05T12:38:00Z`, so the measured viable full-day start is `2020-02-06T00:00:00Z`.

### 4. Authorize and run the unattended mission

- [x] Preview and authorize exactly one campaign/mission against the captured profile.
- [x] Bind, author, compile, statically verify, smoke, semantically verify, and mint through the shared unattended client.
- [x] Drive the native funnel under frozen budgets and policy; no technical retries.
- [x] Stop honestly on native rejection, insufficient evidence, required decision, or approval.

### 5. Audit and report

- [x] Preserve campaign, candidate, job, budget, Model4, and OOS evidence.
- [x] Report every measurement table produced by true performance stages, never semantic diagnostics as profitability.
- [x] Verify database integrity, foreign keys, process cleanup, and unchanged global research binding.
- [x] Record the terminal outcome and next recommendation.

## Current evidence

- Local tick-store path `C:/MT5/Research-01/Bases/Darwinex-Demo/ticks/XTIUSD/` exists.
- It contains monthly `.tkc` files from 2018 through 2026, including every month requested for 2020-2025.
- This proves the broker symbol spelling and local file presence only. It does not prove complete or coherent real-tick coverage.
- `docs/DATA-COVERAGE.md` had no XTIUSD measurement; the first professional capture measured early-2020 gaps and complete 2025 OOS coverage.

## First XTIUSD profile-capture stop

- One profile-only capture ran for 286 seconds and exited 1 at the real-tick admission gate.
- Requested training `[2020-01-01, 2025-01-01)` is incomplete because tradable-minute gaps occur on 2020-02-04/05; the final missing range ends `2020-02-05T12:38:00Z`.
- The next viable complete UTC day is `2020-02-06T00:00:00Z`.
- Requested OOS `[2025-01-01, 2026-01-01)` is complete: 336,173 covered of 336,173 tradable minutes and no missing ranges.
- No profile, campaign, mission, request, design, candidate, or job was created. One failed terminal-profile operation audit row is preserved.
- Database integrity/FKs are clean, `research_01` exited, and global binding SHA-256 remains `83bdac2df6911bd70bb36e233b182b69285021bc548734e2cec27daa43f54751`.
- The operator explicitly authorized the shifted training start and one second capture. It succeeded in 264 seconds, created profile id 1, and still created no campaign/mission/request/design/candidate/job.
- Independent readiness checks passed every logical/configuration/profile requirement. Its overall procedural FAIL was only an updated `pilot.db-shm` mtime caused by a SQLite WAL read-only inspection; the database hash remained byte-identical and WAL remained empty, so no durable evidence or authority changed.

## Terminal outcome

- Technical execution completed without a source/program correction or retry; no technical failure occurred.
- Candidate `20260922-xtiusd-h1-turtle-donchian-candidate-001` reached `CANDIDATE_REJECTED`; campaign `20260922-xtiusd-h1-turtle-donchian-001` reached `CAMPAIGN_REJECTED`; the exact final gate reason is `oos:failed` / `significance_crosses_breakeven`.
- Model4 final OOS measured net 903.73, PF 1.59, 63 trades, 3.04% maximum drawdown, and a 33.333333333333336% net hit rate against 23.861910675826508% breakeven. Its 95% interval [21.692835364182258%, 44.97383130248441%] crosses breakeven, so positive point estimates did not clear the economic gate.
- The operator job ended `failed` with exit code 3 / `REJECTED_BY_GATE`; this is an economic rejection after native completion, not a technical failure. Full evidence is `backend/var/pilots/20260922-xtiusd-h1-turtle-donchian-001/evidence/11-post-run-audit.json`.
