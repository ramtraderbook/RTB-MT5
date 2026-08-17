# Proposal: Complete Professional Approval Orchestration

## Intent

Connect existing professional evidence and the fail-closed freeze gate to the standard driver so a profile-bound campaign can honestly reach `APPROVED_FOR_DEMO`. Replace raw profile JSON with safe capture and explicit declarations for facts MT5 cannot attest.

## Proposal question round

The user authorized the recommendation. Assumptions: research/demo only; reproducibility outranks convenience; uncertain fields stay explicit; external terminal/TUI LLMs author through MCP; the application remains LLM-free.

## Scope

### In Scope
- Immutable profile capture with provenance and append-only overrides.
- A coordinator for attested runs, search-cost accounting, causal preflight, statistical OOS policy, true WFO, and lineage summary.
- Bootstrap/doctor, guided profile selection, blockers, dossiers, and pinned real-MT5 proof.
- Five chained slices: profile/doctor/UI; receipts/statistics; causality; WFO/coordinator; E2E/docs.

### Out of Scope
- An application LLM/API provider or second driver.
- Trading/order mutation, real-capital setup, or relaxed one-look/write-once gates.
- Guessing unattestable costs, timezone/session semantics, or tester state.

## Capabilities

### New Capabilities
- `professional-approval-orchestration`: Resumable composition of all evidence required for demo approval.
- `execution-profile-capture`: Discovery, declarations, provenance, and diagnostics.

### Modified Capabilities
- `research-orchestrator-driver`: Profile-bound coordination with legacy compatibility.
- `tester-execution-profile`: Immutable captured/overridden field provenance.
- `causal-strategy-validation`: Runtime observations for pre-OOS decisions.
- `walk-forward-robustness`: Production true-WFO adapters and resume semantics.
- `campaign-creation-guidance`: Guided selection replaces raw JSON entry.
- `candidate-evaluation-dossier`: Lineage, blockers, and honest inconclusive outcomes.

## Approach

Keep one state loop and freeze authority. The coordinator reads persisted evidence, dispatches guarded research-terminal work, and writes idempotent or append-once records. Missing or drifted inputs return `INCONCLUSIVE` before OOS. FastAPI never owns tester processes.

## Affected Areas

| Area | Impact |
|---|---|
| `backend/src/rtb/{orchestrator,tester,optimization,causality,walkforward,campaign,storage}` | Evidence and approval composition |
| `backend/src/rtb/api`, `frontend/src` | Guided capture and dossiers |
| `scripts`, `config`, tests, `docs` | Doctor, proof, guidance |

## Risks

| Risk | Mitigation |
|---|---|
| Duplicate OOS/evidence after crash | Persisted state, attempt identity, atomic/write-once writers |
| False fidelity from discovery | Detectability matrix; declaration or inconclusive |
| Real-MT5 fixture drift | Pin inputs; drift is inconclusive |

## Rollback Plan

Revert each slice independently. Disable profile-bound coordination while preserving additive evidence and legacy campaigns; never delete audit records or rewrite OOS history.

## Dependencies

- Existing guarded MT5 ownership, evidence schema, immutable profiles, and MCP boundary.
- Design spikes for safe Windows probing and authoritative causal/statistical producers.

## Success Criteria

- [ ] A pinned campaign reaches honest approval or a precise fail-closed outcome with complete lineage.
- [ ] Resume never repeats OOS or writes contradictory evidence.
- [ ] Real API/Playwright and MCP stdio traces prove the path without an in-app LLM.
- [ ] Structural scans prove no trade/order-mutation surface exists.
