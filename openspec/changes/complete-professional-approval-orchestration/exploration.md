## Exploration: Complete professional approval orchestration

### Current State
RTB-MT5 already has the safety-critical terminal state machine, the legacy production driver, immutable campaign profiles, attested tester receipts, optimization-trial storage, causal validation, true walk-forward primitives, professional evidence storage, and the fail-closed approval gate. The standard `run_candidate_pipeline()` does not compose those professional primitives: it calls ordinary `run_backtest`, records no tester receipts or optimization trials, runs temporal-stability walk-forward rather than the separate true walk-forward engine, never produces causal evidence, never evaluates the full professional OOS policy, and reaches the freeze step without a `professional_approval_evidence` row. The gate therefore correctly refuses profile-bound campaigns.

The gap is larger than calling one final writer. Production adapters are also missing for several inputs: causal observations are not derived from RTB-Flow evidence; the OOS professional metrics (`stressed_net_expectancy`, profit concentration, subperiod stability, IS degradation, and search-cost-bound Deflated Sharpe) are not assembled by the driver; and true walk-forward selection/evaluation callbacks are only test-level seams. Campaign creation currently requires the operator to paste a 29-field execution-profile JSON object in React. Some fields can be read from MT5/account/symbol/dataset state, while commission, slippage, session/timezone interpretation, consumed-cache proof, and effective tester state cannot be guessed safely.

The existing real-terminal full-program test is useful but not professional proof: it creates an unprofiled campaign and accepts either approval or rejection. The existing Playwright professional workflow uses mocked HTTP routes. An external TUI/LLM is intentionally outside the application, so deterministic automation can prove the MCP stdio contract and tool trace, but cannot certify every third-party model/client implementation.

### Affected Areas
- `backend/src/rtb/orchestrator/driver.py`, `models.py`, `service.py`, `__main__.py`, and `autonomous.py` — compose profile-bound evidence without duplicating the state loop; preserve legacy resume behavior and OOS write-once semantics.
- `backend/src/rtb/tester/backtest.py`, `profile.py`, `receipt.py`, and `tickdata.py` — use attested runs for decisive stages and provide an ownership-safe profile-discovery boundary.
- `backend/src/rtb/optimization/runner.py`, `storage/evidence.py`, `campaign/professional_gates.py`, and `analytics/` — persist every dispatched trial/receipt and assemble the complete statistical promotion input from real stored evidence.
- `backend/src/rtb/causality/` and `backend/src/rtb/flow/` — add a trustworthy producer for warmup and timestamp-availability evidence; validation alone is insufficient.
- `backend/src/rtb/walkforward/professional.py` and `campaign/walk_forward_gate.py` — supply real train-select-freeze-forward callbacks, persist true-WFO evidence, and retain the state machine's required walk-forward row without mislabelling temporal stability.
- `backend/src/rtb/campaign/approval_gate.py` and `storage/schema.py` — keep the freeze gate authoritative; add only the provenance/linkage needed for automatically captured and manually overridden immutable profiles.
- `backend/src/rtb/api/models.py`, `api/routes/campaigns.py`, `api/routes/workflow.py`, `api/projections.py`, `frontend/src/pages/CampaignCreatePage.tsx`, `CampaignGuidedConfig.tsx`, and candidate dossier UI — replace raw profile JSON entry with a captured-profile workflow and expose precise blockers/provenance. The API must remain LLM-free and must not import `rtb.tester`.
- `scripts/` and `config/` — provide one bootstrap/doctor command that validates the locked environment, database, registry, terminals, MCP binding, pipeline profile, and generated execution-profile artifact.
- `backend/tests/`, `frontend/e2e/`, `openspec/specs/`, `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, and `docs/GUIA_DE_USO.md` — prove and document the real operator path and its external-LLM boundary.

### Approaches
1. **Extend the standard driver through a professional evidence coordinator** — profile-bound campaigns automatically use a small coordinator/adapters around the existing state-dispatch loop; legacy campaigns retain their current path.
   - Pros: one production/resume path, no second approval authority, reuses write-once gates, API jobs and autonomous handoff continue to call the same driver.
   - Cons: touches several domain boundaries; receipt/trial/causal/true-WFO ordering must be designed carefully; migration/provenance work is required.
   - Effort: High

2. **Add a separate professional driver** — leave `run_candidate_pipeline()` unchanged and create a second composition for profile-bound campaigns.
   - Pros: smaller immediate regression surface in the legacy driver; easier initial experimentation.
   - Cons: duplicates state/resume/OOS logic, creates two authorities that will drift, complicates API readiness/jobs and makes long-term maintenance worse.
   - Effort: High

3. **Precompute professional rows outside the driver** — a bootstrap or external script writes the missing evidence, then the existing driver freezes normally.
   - Pros: least modification to the driver.
   - Cons: not an automatic production flow, weakens lineage and retry guarantees, invites manual evidence fabrication, and does not satisfy the requested user journey.
   - Effort: Medium

### Recommendation
Use approach 1. Introduce a `ProfessionalEvidenceContext/Coordinator` owned by the orchestrator composition root, not by the API and not by the approval gate. It should load the immutable campaign profile, wrap each decisive MT5 dispatch with dataset/effective/report attestation, persist trial receipts atomically with the trial result, require causal PASS before the first OOS launch, execute true walk-forward before professional approval, assemble the statistical policy from persisted evidence, and append exactly one lineage-hashed professional summary before the existing freeze call. Missing or mismatched evidence must return `INCONCLUSIVE` without spending a new OOS look or fabricating a PASS. Existing state rows remain authoritative resume markers; new evidence writers must be idempotent-by-verification or append-once with explicit attempt identity.

Profile capture should be a separate operator/bootstrap capability that produces an immutable canonical profile plus field-level provenance. Detect terminal/account/symbol/build/dataset values from read-only, process-owned observation; require explicit declarations for values MT5 cannot attest instead of inferring them. A manual override creates a new canonical profile identity and an append-only provenance/supersession record; it never edits a bound profile. Do not perform this capture inside FastAPI or by eagerly connecting the research MCP server, because both would violate existing tester ownership/layering behavior. The design phase must spike the Windows ownership-safe probe (prefer an existing Job-owned composition/script) and publish a field detectability matrix before schema is finalized.

Deliver as chained work units because the change will materially exceed the 400-line review budget and affects determinism/fidelity:

1. Profile capture/provenance plus bootstrap doctor and guided campaign selection, with no driver behavior change.
2. Attested backtest adapter, receipt persistence, optimization-trial/search-cost accounting, and statistical metric assembly.
3. RTB-Flow causal evidence producer and pre-OOS gate, independently testable and rollbackable.
4. True-WFO production adapters and the professional coordinator/final evidence composition.
5. Full proof and operator surfaces: deterministic approval integration test, pinned real-MT5 approval fixture, real API plus Playwright dossier check, MCP stdio protocol trace, and documentation updates.

For the end-to-end claim, use a pinned real-terminal fixture with fixed EA bytes, terminal profile, dataset digest, dates, and expected evidence lineage. If the environment drifts, it must become inconclusive rather than accepting a different dataset. Run Playwright against the real API/database produced by that run, not mocked routes. Record a real MCP stdio client transcript that performs the authoring/mint tool sequence; describe an actual TUI/LLM smoke as interoperability evidence, not a deterministic product test or an in-app model dependency.

### Risks
- Capturing every profile field automatically may be impossible from one MT5 API/report surface. Guessing broker costs, timezone, sessions, consumed cache, or effective tester state would create false fidelity; unresolved fields must remain explicit declarations.
- Eager `MetaTrader5.initialize()` on a research terminal leaves a foreign terminal process that the guarded tester correctly refuses. Profile discovery must run under provable process ownership and clean up only its own process tree.
- Causal validation currently has no production observation producer. Deriving timestamps only from prose/design metadata would be false evidence; the producer must bind to kernel/runtime observations or fail inconclusive.
- Professional statistical metrics do not all have production calculators today. Their formulas, units, subperiod partition, stress-cost source, and IS/OOS comparison must be specified before implementation.
- True WFO is additional expensive search and can consume large runtime budgets. Its window geometry, search budget accounting, resumability, and relationship to the existing `walk_forward_results` state gate need explicit design.
- Existing write-once OOS and evidence tables make ordering and crash recovery load-bearing. A retry must never rerun OOS, duplicate trials, or append contradictory professional summaries.
- A real-MT5 approval fixture can become brittle when terminal build, broker history, or cache bytes change. Pin all observable inputs and treat drift as an explicit inconclusive test precondition, not a reason to loosen checks.
- The scope is high-risk for fidelity/determinism and will exceed one reviewable PR; independent review and chained delivery are required.

### Ready for Proposal
Yes. The proposal should lock the single-driver/coordinator direction, fail-closed legacy/profile split, field-level profile provenance, no in-app LLM/provider, no trade/order mutation, and the five chained work units. The design must resolve two documented gaps before apply: the ownership-safe MT5 profile probe and the authoritative causal/statistical evidence producers.
