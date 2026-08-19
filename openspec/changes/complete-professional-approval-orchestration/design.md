# Design: Complete Professional Approval Orchestration

## Technical Approach

Add a generation-first trust root before PR4a evidence production or PR4b walk-forward. Each repair owns an append-only generation attempt; the selected successful attempt supplies instrumented source, plan, profiles, and executable authority. The existing driver remains coordinator and `freeze_approved_package()` remains approval authority.

## Architecture Decisions

| Topic | Choice, alternatives, rationale |
|---|---|
| Attempt authority | Allocate `generation_attempt_id` plus ordinal before authoring; append seed and code authority independently. `SUCCEEDED`/selection require exactly one authority with the same attempt, seed, and EX5 hash. Missing, duplicate, foreign, or drifted authority refuses; `FAILED`/`ABORTED` cannot be selected. A code-before-status crash rehashes EX5 and appends success without recompiling. |
| Directional binding | Derive `generation_input_sha256` from immutable design/campaign/candidate, generator/kernel versions, profiles, timezone, dependencies, warm-up, attempt ID, and ordinal. Source and plan embed that input digest, not their own hashes. The seed then binds both byte hashes; code authority references the seed and EX5 hash; the selector references terminal success. This prevents self-hash cycles. |
| Crash replay | Re-read the attempt before every step. A seeded nonterminal attempt resumes from stored bytes without re-authoring; terminal failure advances ordinal; terminal success rehashes and reuses; a pre-seed uncertain attempt refuses until ownership-safe recovery appends `ABORTED`. No ID or ordinal is reused. |
| Spawn authority | At spawn, `OwnedProcessLauncher` emits immutable `SpawnOriginIdentity` containing only then-known Job/PID-creation, executable, data directory, lease, journal path/before-snapshot, and report path. After exit, the process owner seals `PostRunArtifactEvidence(origin_digest, journal_after, report_sha256)`. |
| Evidence propagation | Canonical hashing composes origin plus sealed evidence. `IndependentRunObserver`, receipt, and atomic commit propagate and rehash that composite. Premature facts, reconstruction, origin/artifact substitution, lease drift, journal rewrite/truncation, or report drift refuses without killing foreign processes. |
| WFO ordering | Generation success -> causal PASS -> frozen rolling/anchored plan -> training -> selection freeze -> next validation -> forward stitching -> final OOS -> summary -> freeze. Legacy temporal stability remains separate. |

## Data Flow

```text
attempt input -> source/plan -> seed -> compile/code authority -> exact success -> selector
driver -> claim -> SpawnOriginIdentity -> owner-sealed artifacts -> composite -> observer/receipt/commit
       -> causal PASS -> frozen WFO -> trials -> selection -> validation -> OOS -> freeze
```

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/flow/generation.py` | Modify | Allocate/resume attempts and select terminal success. |
| `backend/src/rtb/flow/deps.py` | Modify | Add strict generation authority seams. |
| `backend/src/rtb/storage/schema.py` | Modify | Persist append-only attempt/seed/status/selector records. |
| `backend/src/rtb/storage/generation_attempts.py` | Create | Own canonical append/replay operations. |
| `backend/src/rtb/owned_process.py` | Modify | Capture Job and OS PID-creation identity at spawn. |
| `backend/src/rtb/tester/process.py` | Modify | Propagate terminal data, lease, journal, and report ownership. |
| `backend/src/rtb/tester/attestation.py` | Modify | Generate lifecycle/probes and consume owned evidence. |
| `backend/src/rtb/tester/backtest.py` | Modify | Seal artifact snapshots around the same spawn. |
| `backend/src/rtb/tester/receipt.py` | Modify | Bind spawn, generation, observer, and artifact digests. |
| `backend/src/rtb/walkforward/professional.py` | Modify | Use authenticated attempt lifecycle for folds. |
| `backend/src/rtb/orchestrator/{models.py,driver.py,__main__.py}` | Modify | Wire strict adapters and pre-OOS sequencing. |

## Interfaces / Contracts

`GenerationAttempt(id, ordinal, input_sha256)` precedes authoring. `GenerationSeed` is append-once before compile. `CodeAuthority(attempt_id, seed_sha256, ex5_sha256)` is append-once. `GenerationTerminal(SUCCEEDED)` and `SuccessfulGeneration` require exactly one matching authority; non-success forbids selection.

`SpawnOriginIdentity(job, pid, created_at, executable, data_dir, lease, journal_path, journal_before, report_path)` is launcher-originated. The owner later emits `PostRunArtifactEvidence(origin_digest, journal_after, report_sha256)`. Their canonical composite digest flows observer -> receipt -> commit.

## Testing Strategy

| Layer | Coverage |
|---|---|
| Unit | Exact authority cardinality/identity, code-status crash replay, non-success selection; origin timing and owner sealing. |
| Integration | Repair/crash points; foreign origin, premature post-run facts, truncation/rewrite, composite substitution, zero-spawn replay. |
| Real MT5 | Generate/compile one pinned repaired EA, then prove same-spawn Model 4 journal/report attribution and MQL/Python equality. |

## Threat Matrix

| Boundary | Applicability | Safe/failure behavior and planned RED test |
|---|---|---|
| Documentation-like paths | N/A | No executable classification change. |
| Git repository selection | N/A | No Git invocation. |
| Commit state | N/A | No VCS automation. |
| Push state | N/A | No VCS automation. |
| PR commands | N/A | No PR automation. |
| Owned MT5 process/journal | Applicable | Spawn-only origin plus later owner-sealed journal/report succeed. Premature, foreign, concurrent, timeout, truncated, rewritten, substituted, or ownership-gap cases refuse without killing foreign processes; RED tests cover each case. |

## Migration / Rollout

Additive schema migration only; legacy artifacts cannot gain professional PASS by backfill. Deliver generation-attempt ledger, instrumentation, owned spawn evidence, observer/receipt, PR4a adapters, then PR4b.

## Open Questions

None.
