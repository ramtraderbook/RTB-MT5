# Design: Staged-Fidelity Professional Approval

## Technical Approach

Keep `run_candidate_pipeline()` and `freeze_approved_package()` authoritative. A profile-bound candidate freezes one versioned plan, screens the full grid with Model 1 M1-OHLC, freezes a deterministic stable/diverse shortlist, then evaluates every shortlisted point with decisive Model 4. Only Model 4 chooses the winner and supplies WFO, causality, OOS, and approval evidence. Any missing, drifted, or ambiguous evidence is `INCONCLUSIVE` before OOS.

## Architecture Decisions

| Topic | Decision and rationale |
|---|---|
| Immutable v2 ledger | Add migration 043; never alter migrations 034/038-042 or historical rows. Separate append-only plan, dispatch, claim, outcome/recovery, promotion, and decisive-result tables. Retries are new charged dispatches, never row updates. This preserves audit history and makes crash ambiguity explicit. |
| Fidelity boundary | Add `ExploratoryExecutionReceipt`/`M1OhlcDatasetIdentity`; do not relax `TesterExecutionReceipt.require_decisive()`, `ReservationIdentity`, or Model 4 attestation. Screening proves owned execution, Model=1, M1, exact window, canonical OHLC bar count/digest, and report identity, but is always non-decisive. Model 4 retains evaluation-scoped pre/consumed/post tick proof. |
| Promotion v1 | The plan freezes Decimal quantization, normalization bounds, objective/selectability, plateau radius/epsilon/minimum-neighbours, `K`, `minK`, tie order, and policy versions. Eligible plateaus rank by worst/median/objective stability; greedy farthest-point normalized distance adds diversity. Canonical parameter JSON breaks all ties. Select `min(K, eligible)` only when at least `minK`; otherwise inconclusive. |
| One pass | Screening, promotion, and decisive reevaluation are internal phases of one logical optimization pass. Increment `optimization_passes` once, only after the exact decisive result is accepted. |
| Complete lineage | Summary/freeze v2 bind plan, both dataset identities, every dispatch/claim/outcome/recovery, screening root, promotion root, decisive root, WFO-selection root, validation root, causality, OOS, and categorized totals. This closes the current mismatch: summary omits optimization attempts while API integrity compares all attempts. |
| Compatibility without authority | Canonical hash-valid schema-v1 runtime profiles remain executable for legitimate legacy routes, but only provenance-complete schema-v2 envelopes are approval-eligible. Runtime projection validates exact bytes/model/schema; it never upgrades v1 authority. |
| Bounded tick observation | Owned `CopyTicksRange` reads feed raw, ordered, non-overlapping chunks directly into the canonical digest/count accumulator. No complete ndarray union is retained; only an explicit independent-reader capability may return precomputed evidence to an attestor. |
| Fixed parameters | A fixed input has canonical `minimum == maximum == default` and `optimizable=false`; an equal-bounds optimizable axis is invalid. Legacy non-optimizable ranged declarations remain readable, and fixed inputs are carried at their default while excluded from optimization axes. |
| Proof separation | The controlled same-candidate harness proves application sequencing and read-only projection, not strategy edge. The Research-01 harness proves real ownership, scoped pinning, independent observations and fail-closed drift; an honest PASS, REJECT, or INCONCLUSIVE satisfies that technical proof and never requires post-hoc edge search. |

## Data Flow

```text
profile windows + OHLC/tick identities -> immutable plan v2
 -> Model1 screening ledger -> recompute/freeze shortlist
 -> exact Model4 decisive ledger -> Model4 winner
 -> WFO (same frozen shortlist, Model4 train/validate)
 -> causality -> one OOS -> summary v2 -> existing freeze authority
```

Each point follows `DISPATCH -> CLAIM -> OUTCOME`; exact committed replay causes zero spawn. A claimed-uncommitted point blocks until an authenticated `SEALED` or `ABANDONED+replacement` recovery is appended. Every selection dispatch/retry costs one; WFO validation and OOS are separate execution totals.

## File Changes

| File | Action | Responsibility |
|---|---|---|
| `backend/src/rtb/storage/{schema,evidence}.py` | Modify | Migration 043 and typed append-only v2 repositories; legacy readers remain. |
| `backend/src/rtb/optimization/{models,config,promotion}.py` | Modify/Create | Plan/root models and pure promotion-v1 recomputation. |
| `backend/src/rtb/tester/exploratory.py` | Create | Model 1 reservation, bar identity, attestation, and receipt. |
| `backend/src/rtb/tester/{tickdata,receipt,attestation}.py` | Modify | Bind evaluation-scoped identities without weakening decisive checks. |
| `backend/src/rtb/orchestrator/{driver,producers}.py`, `campaign/optimization_gate.py` | Modify | Phase orchestration, claim/recovery, exact gate, single pass. |
| `backend/src/rtb/walkforward/professional.py` | Modify | Use only frozen shortlist; classify train versus validation totals. |
| `backend/src/rtb/api/{models,projections,routes/campaigns.py}` | Modify | Read-only dossier projection; never recompute PASS. |
| `backend/tests/`, `frontend/e2e/` | Modify | RED, integration, legacy, live MT5, and dossier proof. |

## Interfaces / Contracts

`StagedOptimizationPlanV2`, `AttemptDispatchV2`, `FrozenPromotionV2`, and `DecisiveOptimizationResultV2` use canonical JSON/SHA-256 roots. Categories are `screening_model1_m1_ohlc`, `decisive_model4`, `wfo_selection_model4`, `wfo_validation_model4`, and `final_oos_model4`; only the first three influence selection cost.

## Testing Strategy

RED unit tests pin byte-identical promotion, ties, `K/minK`, non-finite input, roots, dataset scope, schema-v1/v2 runtime compatibility, fixed-parameter semantics, streaming tick equivalence, and Model 1 rejection by decisive APIs. Integration tests cover complete staged acceptance, Model 4 reranking, every crash boundary/retry charge, WFO shortlist containment, summary/freeze root closure, OOS write-once, legacy reads, and structural no-trade scans. A controlled harness proves one MCP-minted candidate across nine transitions, one DB, API, and GET-only Playwright and is labelled non-edge. Opt-in Research-01 separately proves Model 1 bars, Model 4 ticks, ownership, scoped pins, and honest PASS/REJECT/INCONCLUSIVE outcomes; drift/foreign process/partial evidence must be inconclusive with no package.

## Threat Matrix

| Boundary | Applicability | Safe/failure behavior and RED test |
|---|---|---|
| Documentation-like paths | N/A | No executable classification change. |
| Git repository selection | N/A | No Git invocation. |
| Commit state | N/A | No VCS automation. |
| Push state | N/A | No VCS automation. |
| PR commands | N/A | No PR automation. |
| Owned MT5 process | Applicable | Only the claimed owned spawn may attest; foreign/concurrent process, timeout, partial output, substituted report, or pre/post drift is inconclusive and never kills foreign processes. RED tests cover each case and claim recovery. |

## Migration / Rollout

Migration 043 is additive and append-only. No backfill: v1 evidence remains readable as `legacy/unavailable` and cannot impersonate v2 approval. Enable v2 only for newly frozen staged plans; rollback disables new dispatch while retaining all rows. Expanded windows or changed policy require a new profile/candidate identity. No-trade, causal ordering, drift refusal, and OOS write-once invariants remain unchanged.

## Open Questions

None.
