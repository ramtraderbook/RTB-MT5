# Run USDJPY Turtle/Donchian Unattended Campaign

## Objective

Run one fresh isolated unattended USDJPY H1 campaign using the established long-only Turtle/Donchian logic with USD 50 planned maximum price-loss risk per trade. Use `[2022-01-01T00:00:00Z, 2026-01-01T00:00:00Z)` as training and reserve `[2026-01-01T00:00:00Z, 2026-09-01T00:00:00Z)` as the untouched Model4 final out-of-sample window, subject to measured professional real-tick coverage.

## Operator authority

- Symbol: USDJPY; exact broker spelling must be verified before creation.
- Period: H1, inherited from the authoritative XAUUSD pilot 006.
- Training window: `[2022-01-01T00:00:00Z, 2026-01-01T00:00:00Z)`.
- OOS window: `[2026-01-01T00:00:00Z, 2026-09-01T00:00:00Z)`.
- Planned maximum price-loss risk: USD 50 per trade; gaps and slippage can exceed it.
- Operating mode: unattended, with the single OOS spend authorized at creation if all prior controls pass.
- Strategy: exact established long-only Turtle/Donchian H1 behavior from XAUUSD pilot 006; no asset-specific production changes.
- Continue through non-blocking findings. Stop at the first blocking technical error and report it with preserved evidence.
- An operations session must not edit program source. Any blocking program defect requires a separate correction work unit before a fresh explicitly authorized campaign; economic gates must never be weakened.
- Preserve the current global active binding and unrelated running services.
- No commit, push, or publication is authorized.

## Work units

### 1. Verify symbol, coverage, prior attempts, and baseline

- [x] Verify exact USDJPY broker symbol and local terminal evidence. `C:/MT5/Research-01/Bases/Darwinex-Demo/ticks/USDJPY/` exists with monthly files from 2017-10 through 2026-09; this proves spelling and presence only.
- [x] Record the current Git/worktree, process, global-binding, and database baseline without mutating them. HEAD is `be6dcc79159a305073c4d55c40daa85e434412ca` on `feat/auto-register-final-results`; its committed delta from `main` is report-catalogue-only. No MT5/orchestrator/MCP/operator-job process is running. Global binding SHA-256 is `83bdac2df6911bd70bb36e233b182b69285021bc548734e2cec27daa43f54751`.
- [x] Query prior structural-family memory before authoring; fingerprint `699d232069fe3369c6ae38ee695bd7526675d475cb9572c83b13fefa4b698eef` has `measured_count=0`, `prior_trial_count=0`, and no attempts in read-only root `research.db`.
- [x] Confirm the requested train/OOS geometry is feasible through professional real-tick capture. Profile 1 / schema 2 / Model4 measured every required window with zero missing ranges; no date adjustment was needed.

### 2. Prepare and validate an isolated declaration

- [x] Create a fresh date-first pilot identity and isolated empty database: `20260922-usdjpy-h1-turtle-donchian-001`, schema 85, integrity clean, no FK violations, and zero campaign/profile/mission/request/design/candidate/job rows.
- [x] Reuse the authoritative Turtle/Donchian design and MQL5 source while replacing only identity, symbol-scoped declarations, and magic. The `.mq5` differs from XAUUSD pilot 006 only in its header and magic number.
- [x] Declare exact windows, USD 50 planned risk, zero automatic technical retries, canonical `funnel-v1`, professional promotion, and bounded budgets. Derived limits are Model1 16, Model4 revalidation 1, final OOS 1, drive 1, retries 0.
- [x] Independently verify source/config coherence and the empty-database invariant before profile capture. Both static-check modes pass with zero findings; public loaders accept the declarations. Full profile validation correctly remains deferred until Doctor observes native terminal/dataset facts.

### 3. Capture professional Model4 coverage

- [x] Run the supported profile-only Doctor capture for the exact USDJPY windows. It completed in 646 seconds and persisted profile id 1 only.
- [x] Preserve the output and confirm Model4 eligibility, complete real-tick coverage, profile/dataset identity, and no campaign creation. Profile SHA is `609fa0d47ec15beceafbbca0bbf1abecf6e9acd79055fb1476d900b5d4304037`; dataset SHA is `a48583dad2c97065810901b82b92068dfeac3e65442208cd15ed10a429d2344f`; final OOS has 245,600/245,600 covered tradable minutes.
- [x] Stop if the requested geometry is impossible; never shorten or move OOS silently. The exact requested geometry is complete, so no stop or adjustment was required.

### 4. Authorize and run one unattended mission

- [x] Preview and authorize exactly one campaign/mission against the captured profile: `mission-b613a793cba541858ddebbc512484127`.
- [x] Bind, check prior attempts, author, compile, statically verify, smoke, semantically verify, and mint through the shared unattended client. All authoring/verification stages passed.
- [x] Drive the native funnel under frozen budgets and policy, with no automatic technical retries. The native pipeline completed and submitted its terminal result.
- [x] Stop honestly on a technical blocker, native rejection, insufficient evidence, undeclared decision, or approval. Native outcome is economic rejection; runner additionally hit a blocking artifact-publication error after submission.

### 5. Audit and report

- [x] Preserve campaign, candidate, job, budget, Model1, Model4, and OOS evidence. After explicit operator authorization, the validated temporary document was atomically promoted to `evidence/10-unattended-run.json` without rerunning or mutating mission state.
- [x] Report performance measurements only from true measurement stages, never semantic diagnostics. Canonical summaries: in-sample +6,155.12 / PF 1.78 / DD 6.29% / 268 trades; Model4 revalidation +5,759.09 / PF 1.72 / DD 6.67% / 269 trades; final OOS −438.54 / PF 0.78 / DD 6.72% / 54 trades.
- [x] Verify database integrity, foreign keys, process cleanup, and unchanged global research binding. Integrity/FKs are clean; no MT5/job process remains; binding hash is unchanged.
- [x] Record the terminal outcome and any remaining human-controlled next step. Campaign/candidate are rejected by `net_profit_not_positive`; no rerun/recovery is allowed. Publication-only recovery of the already-complete temporary evidence requires explicit operator authorization.

## Current evidence

- `docs/DATA-COVERAGE.md` contains no USDJPY audit; the professional capture is the authority for this campaign.
- Prepared artifacts are confined to `backend/var/pilots/20260922-usdjpy-h1-turtle-donchian-001/`; no tracked source, global binding, or prior pilot changed.
- This checkout uses the audited kernel 1.8 telemetry shape from XAUUSD pilot 006. It passes current schemas and static checks; exact blocker-reason telemetry exists only on a separate unmerged branch, so semantic verification remains a conditional risk rather than a present blocker.
- Authoritative XAUUSD pilot 006 evidence establishes H1, long-only closed-bar Turtle/Donchian behavior, fixed cash risk, channel/SMA/ATR rules, and the canonical unattended funnel settings.
- The current checkout is `feat/auto-register-final-results`, not `main`; exact HEAD is `be6dcc79159a305073c4d55c40daa85e434412ca`, and its committed delta from `main` does not touch unattended mission semantics.
- Existing API/frontend processes belong to this checkout and must not be killed or restarted for the research mission.
- Read-only process inventory found no running `terminal64.exe`, orchestrator, MCP, or operator-job owner before preparation.
- The exact USDJPY H1 Turtle structural fingerprint has no prior registered or measured attempt in root `research.db`; no structural rerun decision is needed.
- Professional capture observed Darwinex-Demo build 6182, USD account deposit 10,000, USDJPY point 0.001, contract size 100,000, volume 0.01–100 step 0.01, and complete requested Model4 coverage.
- A read-only SQLite inspection updated only `pilot.db-shm` mtime while preserving its size and all durable rows/hashes; this is the documented non-durable WAL sidecar warning and is not a blocker.

## Terminal outcome

- The research pipeline did not abort: it completed and persisted a terminal economic rejection. Campaign `20260922-usdjpy-h1-turtle-donchian-001` is `CAMPAIGN_REJECTED`; candidate `20260922-usdjpy-h1-turtle-donchian-candidate-001` is `CANDIDATE_REJECTED`; mission `mission-b613a793cba541858ddebbc512484127` projects `REJECTED/native_economic_rejection`.
- Final OOS failed `net_profit_not_positive`: −438.54 net, PF 0.78, max drawdown 6.72%, 54 trades. One Model4 revalidation and one final OOS execution are committed; the write-once OOS look is spent.
- The shell wrapper redirected stdout to the same `evidence/10-unattended-run.json` path owned by the runner's atomic publisher. Windows denied `os.replace` while the shell held that destination open, so the runner returned exit 1 after native submission.
- The operator explicitly authorized publication-only recovery. The 301,672-byte temporary JSON was identity/outcome-validated and atomically promoted to `evidence/10-unattended-run.json`; SHA-256 is `eff72a01aba5c24e0f1ca70448ebbe33f8e8040f78f8df6ec6773f1cb3191725`. Independent read-only verification passed JSON identity, DB integrity/FKs/state/reservations, binding hash, and process cleanup.
- This publication collision was an invocation error, not a strategy/program execution failure. No mission continuation, recovery, rerun, new reservation, or second OOS execution was performed. Future invocations must let the runner own its configured evidence/stderr paths and must not redirect shell streams onto them.
