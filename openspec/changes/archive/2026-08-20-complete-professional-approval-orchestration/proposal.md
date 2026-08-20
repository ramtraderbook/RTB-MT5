# Proposal: Complete Professional Approval Orchestration

## Intent

Complete the single professional driver without exhaustive real-tick search. Model 1 M1 OHLC may screen broadly; only Model 4 evidence may select, validate, or approve.

## Proposal Question Round

The user authorized staged fidelity. Assumptions: charge every selection-influencing attempt/retry; freeze shortlist rules before Model 4; remain LLM-free and research/demo-only.

## Scope

### In Scope
- Deterministic Model 1 screening up to the existing cap (currently 2,000), producing non-decisive evidence.
- A frozen stable/diverse shortlist, followed by Model 4 reevaluation and ranking.
- Model 4-only downstream market evaluation: true WFO training/validation and final OOS; causality and freeze accept only Model 4-bound decisive lineage.
- Immutable profile/tick provenance, full search-cost accounting, resumability, dossiers, doctor/UI, pinned real-MT5 and MCP stdio proof.
- A controlled, non-edge same-candidate proof of all nine application transitions, one DB, the read-only API, and GET-only Playwright.
- A separate Research-01 technical proof of owned execution, evaluation-scoped pinning, drift refusal, and honest terminal verdicts; `PASS`, `REJECT`, and `INCONCLUSIVE` are all valid technical outcomes.

### Out of Scope
- Model 1 satisfying any professional gate or approving `APPROVED_FOR_DEMO`.
- A second driver, native optimizer, application LLM/provider, trade mutation, or relaxed OOS write-once rules.
- Hiding failed/retried attempts, choosing only the single OHLC winner, or guessing unattestable execution facts.
- Treating a controlled approval-path fixture as strategy-edge evidence, or requiring profitable untouched-OOS discovery to validate the software path.

## Capabilities

### New Capabilities
- `professional-approval-orchestration`: Resumable staged-fidelity composition through unchanged freeze authority.
- `execution-profile-capture`: Immutable discovery, declarations, provenance, and diagnostics.

### Modified Capabilities
- `research-orchestrator-driver`: Stage-aware dispatch, resume, and promotion.
- `in-sample-optimization`: Model 1 screening and deterministic shortlist.
- `optimization-gate`: Separate screening from Model 4 selection evidence.
- `report-search-cost-index`: Charge influencing attempts/retries across stages.
- `walk-forward-robustness`: Model 4-only true WFO.
- `tester-execution-profile`: Bind model to evaluation stage.
- `campaign-tick-data-pinning`: Require scoped tick identity for Model 4 decisive lineage, not OHLC screening.
- `candidate-evaluation-dossier`: Expose stage, shortlist, costs, fidelity, drift, and blockers.
- `causal-strategy-validation`: Accept only forward-causal, Model 4-bound decisive evidence before OOS.
- `campaign-creation-guidance`: Guided immutable profile selection replaces raw JSON.

## Approach

Keep one state loop and approval authority. Persist screening, freeze a stable/diverse shortlist, then re-rank only from Model 4 attempts. Missing trials, policy changes, drift, or ambiguous recovery yields `INCONCLUSIVE` before OOS.

## Affected Areas

| Area | Impact |
|---|---|
| `backend/src/rtb/{orchestrator,optimization,tester,walkforward,campaign,storage}` | Staged evidence and gates |
| `backend/src/rtb/api`, `frontend/src`, tests, `docs` | Capture, dossier, proof |

## Risks

| Risk | Mitigation |
|---|---|
| OHLC ranking does not survive ticks | Promote a diverse shortlist; re-rank only in Model 4 |
| Retry inflation or crash ambiguity | Append-only attempt identities; fail closed on uncommitted claims |
| Real-MT5 drift | Scoped pins; drift is inconclusive |

## Rollback Plan

Disable staged promotion and profile-bound coordination while preserving append-only evidence and legacy campaigns. Never delete audit rows or rewrite OOS history.

## Success Criteria

- [ ] Model 1 evidence can never satisfy a professional gate.
- [ ] Shortlist replay is deterministic and every influencing attempt/retry is counted.
- [ ] Model 4 receipts exclusively support ranking, WFO, OOS, causality acceptance, and freeze.
- [ ] Resume never repeats OOS or contradicts committed evidence; structural no-trade scans remain green.
- [ ] One controlled MCP-minted candidate proves the nine transitions and read-only DB/API/browser projection without claiming real edge.
- [ ] Research-01 independently proves ownership, scoped pinning, and drift-to-`INCONCLUSIVE`; its honest `PASS`, `REJECT`, or `INCONCLUSIVE` verdict is recorded without tuning or replay.
