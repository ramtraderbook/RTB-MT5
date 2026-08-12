## Exploration: Complete P3 Product and Observability

### Current State
RTB-Flow and the evaluation pipeline are complete but deliberately separated. `register_strategy_design()` persists a `DRAFTED` design, `run_generation_loop()` performs the bounded code/compile/static/smoke/semantic loop and returns a `GenerationResult`, and `freeze_and_mint()` is the sanctioned closing gate that atomically persists the `GENERATED` candidate. `run_candidate_pipeline()` then accepts only an already-minted candidate in `GENERATED` or a later resumable state. The production `python -m rtb.orchestrator` launcher preserves that boundary and targets one existing `candidate_id`; there is no higher-level service that owns the design-to-mint-to-evaluation sequence. Generation also has no provider-specific production implementation: `GenerationDeps.generate_mq5_fn` is intentionally injected, so the new layer must not select a model or provider.

Individual backtest reports already receive a stamped trial count from `driver._search_trial_count()` and derive a complete `SearchCostReport` through `search_cost_of()`. The HTML and terminal surfaces show the per-trade Sharpe, single-look confidence, trial count, selection bar, and deflated confidence. `ReportWriter`, however, writes only `PerformanceSummary` headline metrics plus provenance into `<report>.metrics.json`. Both the generated index and `GET /reports` read that small sidecar, so neither can expose the already-computed search-cost evidence. The index currently estimates only exploratory sweep breadth/best/median profit factor from report rows; that is not the persisted Deflated Sharpe calculation.

### Affected Areas
- `backend/src/rtb/orchestrator/autonomous.py` — new higher-level, state-aware service that coordinates design registration/generation, authoritative minting, and the existing candidate driver without widening the driver's entry contract.
- `backend/src/rtb/orchestrator/models.py` and `backend/src/rtb/orchestrator/errors.py` — autonomous outcome/config shapes and explicit pre-mint failure/refusal taxonomy.
- `backend/src/rtb/orchestrator/bootstrap.py` and `backend/src/rtb/orchestrator/__main__.py` — extract/reuse candidate-drive composition so the autonomous path does not duplicate the launcher's artifact, usage, identity, staging, and safety ordering.
- `backend/src/rtb/orchestrator/__init__.py` — expose the autonomous service while retaining `run_candidate_pipeline()` as the candidate-only primitive.
- `backend/src/rtb/flow/authoring.py`, `backend/src/rtb/flow/generation.py`, `backend/src/rtb/flow/verification.py`, and `backend/src/rtb/flow/minting.py` — existing sanctioned steps consumed by the new service; behavior should remain authoritative rather than be reimplemented.
- `backend/src/rtb/reporting/sink.py` — stamp the existing `SearchCostReport` payload into the same report sidecar at emission time.
- `backend/src/rtb/reports_root.py` — define and fail-softly read a separate search-cost sidecar contract; `METRIC_FIELDS` must remain limited to `PerformanceSummary` fields.
- `backend/src/rtb/reporting/index_page.py` — carry sidecar search-cost data into the embedded index snapshot.
- `backend/src/rtb/api/models.py` and `backend/src/rtb/api/routes/reports.py` — expose the identical additive fields through the live `GET /reports` payload.
- `frontend/report/index/page.js` and `frontend/report/index/page.test.js` — render the paired single-look/deflated confidence and trial count without confusing them with the existing exploratory profit-factor summary.
- `backend/src/rtb/reporting/copy_es.py` — index labels and the approximation caveat for search-cost evidence.
- `backend/tests/test_orchestrator_autonomous.py`, `backend/tests/test_orchestrator_integration.py`, `backend/tests/test_report_metrics_sidecar.py`, and `backend/tests/test_api_reports.py` — fresh/resume/failure sequencing, single driver dispatch, sidecar fidelity/type degradation, snapshot/API parity, and independent metric verification.

### Approaches
1. **Add a higher-level autonomous orchestration service** — Compose the existing flow functions, then invoke `run_candidate_pipeline()` only after a successful authoritative mint. Keep code generation and terminal effects injected, and reuse candidate-drive preparation from the existing composition root.
   - Pros: Preserves every existing state-machine and safety boundary; keeps model/provider selection external; supports deterministic unit/integration tests; avoids subprocess parsing and duplicate gate logic.
   - Cons: Requires a new outcome contract and careful fresh-versus-resume semantics across design and candidate state.
   - Effort: High

2. **Widen `run_candidate_pipeline()` to accept IDEA/DRAFTED inputs** — Move generation and minting into the existing candidate driver.
   - Pros: One apparent entry point.
   - Cons: Breaks the driver's candidate-only invariant; there is no candidate row before minting; couples provider-facing generation to evaluation; risks duplicating `freeze_and_mint()` and weakening resume/refusal ordering.
   - Effort: High

3. **Chain the MCP tools and candidate CLI as subprocesses** — Register/author/mint through MCP, then invoke `python -m rtb.orchestrator` with the minted id.
   - Pros: Minimal library refactoring.
   - Cons: Not a coherent autonomous service; depends on a long-lived external server and JSON/stdout parsing; makes failure recovery and exact-once dispatch harder; duplicates composition and cannot be tested cleanly with the established dependency seams.
   - Effort: Medium

### Recommendation
Implement approach 1. Add `run_autonomous_design_pipeline()` above, not inside, `run_candidate_pipeline()`. It should validate all side-effect-free inputs first; resolve or register the design; execute the existing bounded `run_generation_loop()` with caller-supplied `GenerationDeps`; persist an exhausted generation through `record_generation_failure()`; pass successful artifacts through the authoritative `freeze_and_mint()` gate; freshly resolve the minted candidate; then reuse the launcher's candidate preparation/staging and call `run_candidate_pipeline()` exactly once. Resume should dispatch from persisted truth: `DRAFTED` remains in the generation/mint half, while a design already bound to a resumable candidate skips generation and enters the existing driver. No provider/model default belongs in this change.

For observability, keep one `.metrics.json` file but add a distinct, typed `SEARCH_COST_FIELDS` contract populated from `search_cost_payload(search_cost_of(...))` at report emission. Do not fold these fields into `METRIC_FIELDS`, whose documented meaning is values copied from `PerformanceSummary`. Readers must remain field-at-a-time fail-soft and preserve integer trial counts, finite probabilities, verdict, and approximation state. Carry the same fields through `ReportEntry` and `ReportResponse`, then render trial count plus BOTH undeflated and deflated confidence in the index (never the deflated value alone), with the approximation caveat. This exposes stamped historical evidence rather than recomputing against live attempt memory or inferring Deflated Sharpe from aggregate profit factors.

### Risks
- A crash between drafting, filesystem generation, minting, and candidate dispatch spans SQLite and filesystem boundaries; resume must use persisted design/candidate state and must not re-scaffold or re-mint blindly.
- `run_generation_loop()` returns success without persisting it, while `freeze_and_mint()` reruns authoritative static/semantic evidence. The autonomous layer must not treat the first result as a mint or add an unbounded outer repair loop when fresh verification disagrees.
- The current launcher contains load-bearing refusal-before-write and staged-artifact cleanup ordering. Copying that logic into the new service would create two authorities; shared preparation must be extracted with behavior-pinning tests.
- Concurrent autonomous invocations can race on design registration, minting, strategy identity, and campaign write-once evidence. Existing typed repository failures must remain visible and exact-once driver dispatch must be tested.
- Search-cost fields include strings, booleans, integers, and nullable finite floats, unlike the current numeric-only metric reader. Broadening `read_report_metrics()` directly could silently admit malformed types or violate API model expectations.
- Older reports have no search-cost fields and loose reports legitimately have `trial_count=None`; the index must degrade to an explicit unavailable state, never assume one trial.
- Deflated confidence is approximate and is not a calibrated p-value. Aggregate rendering must retain that caveat and the paired undeflated value.

### Ready for Proposal
Yes — the code establishes the boundaries and sanctioned primitives clearly. The proposal should preserve the candidate driver's entry contract, keep provider selection injected, require state-aware resume/exact-once dispatch, and treat the sidecar values as stamped evidence copied from the existing search-cost calculation.
