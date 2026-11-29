# Step 07 final acceptance — bounded software closure

## Status: accepted within the implemented software scope

**Software implementation for Steps 1–5 is accepted within its bounded scope.** This is not global operational acceptance: the separately prepared pilot has not been authorized or executed; no demo observation has occurred; and statistical/economic validity is **not established**.

**Base and publication:** `HEAD`, `main`, `origin/main`, and `origin/HEAD` resolve to `322202bb440f1460cb1c37fbd175a3fc22f651ae`. That published commit contains Steps 1–5. The three Step 06 documents and this Step 07 document are local, uncommitted documentation. Approval and publication are distinct facts.

**Step 06 prerequisite:** preparation received a final independent static **PASS** after two preserved historical **FAIL** rounds. It completed preparation only. Runtime was not authorized or executed.

## Acceptance-state matrix

| Acceptance area | State | Evidence boundary | Not established / excluded |
|---|---|---|---|
| Software implementation | **Accepted** | Published Steps 1–5 source/test changes and bounded focused evidence inspected. | Does not authorize runtime use. |
| Tests and reviews | **Accepted for bounded claims** | Focused test/review evidence is retained by report and commit identity; the current six-node isolated selection is recorded below. | No global-suite green claim. Historical scanner failure remains. |
| Publication | **Published for Steps 1–5** | `322202bb...` is both local and origin main. | Step 06 and this report are not published. |
| Pilot operation | **Pending** | Step 06 protocol is prepared only. | No dispatch, OOS spend, terminal/API/database runtime, or cohort result. |
| Demo observation | **Pending** | Step 06 observation artifact explicitly records no observations. | No installation/enabling, audit observation, or demo result. |
| Statistical/economic validity | **Not established** | Step 03 characterized bounded formulas; Step 05 disposition A retained them unchanged. | No calibrated probability, independence, profitability, market-realism, or economic-validity claim. |

## Requirement-to-evidence reconciliation

| Requirement | Inspected evidence | Accepted bounded conclusion | Limit / non-claim |
|---|---|---|---|
| Readiness before mint | Step 01 report; published `campaign/usage.py`, `flow/authoring.py`, and MCP authoring surface | Additive, observational structural-complexity preview reuses later authority; it does not authorize or enforce. | Unknowns remain explicit; no operational readiness rate. |
| Execution/process versus OOS result | Step 02 report; `operator_jobs/outcomes.py`, `outcome_read_model.py`, and `api/routes/jobs.py` | Raw process classification is separate from a validated bound OOS pass/fail; unbound, malformed, legacy, or conflicting evidence is unknown. | OOS pass is not approval; process state is not a research conclusion. |
| Database-local identity, full scope, pagination | Step 02 report; `outcome_read_model.py`; API listing tests | A valid identity is `oos_results.id` within one database. SQL computes the filtered summary across the complete scope while keyset pages are bounded to at most 200 rows. | IDs cannot be merged across database copies; candidate/family counts are not economic independence. |
| Diagnostics and time limits | Step 02 and Step 04 reports; outcome read model and watchdog/recovery tests | Listing exposes safe diagnostic presence, not raw output. Documented timestamps and configured watchdog boundaries support bounded process interpretation. | No production duration, stall-onset, manual-intervention, or frequency measurement. |
| Mixed retry/recovery and test depth | Step 04 report; `orchestrator/models.py`, `orchestrator/driver.py`, driver/integration tests | Terminal retry guidance follows the terminal failure after mixed attempts; retry count remains true. Resume evidence prevents OOS re-dispatch. | Recovery fixtures are component/legacy-depth evidence; they are not a complete modern detached-supervisor E2E measurement. |
| Determinism and historical preservation | Step 02–05 reports; immutable OOS binding/read model and deterministic Step 03 harness evidence | Bound identities, SELECT-only reads, seeded characterization, and disposition A preserve historical evidence rather than rewriting it. | Determinism does not establish market validity; old evidence is not recalculated under a new method. |
| Disposition A and method limits | Step 03 and Step 05 reports; published `322202bb...` | No formula, gate, threshold, policy, persistence, or OOS-evidence change was approved. Existing Wald/DSR outputs remain bounded, non-calibrated heuristics. | No replacement method, effective-N, bootstrap/HAC choice, automatic DSR gate, or calibrated inference. |
| Exposure, pilot, and demo | Step 06 protocol, preparation, and observation contract | The protocol freezes what a later authorized cohort must capture; the observation document says **NO OBSERVATIONS RECORDED**. | No exposure measurement, 9/10 result, productivity result, demo observation, audit result, or profitability evidence. |

Based on the inspected published source, tests, and reports, **no mandatory production-source work remains inside the bounded Steps 1–5 acceptance.** Missing runtime evidence is not reclassified as code debt and does not create global acceptance.

## Current isolated verification record

The following isolated selection was executed exactly once for this Step 07 acceptance, before this report was written; it was not repeated after the documentation update:

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_api_operator_jobs.py::test_list_serializes_database_local_oos_identity_and_empty_scope backend/tests/test_api_operator_jobs.py::test_list_caps_page_at_200_without_capping_the_summary backend/tests/test_operator_job_outcome_read_model.py::test_missing_reference_is_summarized_and_filterable_beyond_page backend/tests/test_operator_job_outcome_read_model.py::test_select_only_one_query_and_unrelated_error_propagates backend/tests/test_orchestrator_driver.py::test_mixed_retryable_then_nonretryable_reports_true_attempt_count backend/tests/test_orchestrator_integration.py::TestResumeOnRestartIdempotency::test_resume_from_out_of_sample_passed_does_not_redo_oos_and_proceeds
```

**Result:** `6 passed, 1 warning in 2.60s`.

The API/read-model nodes use temporary or in-memory SQLite fixtures and cover database-local identity, empty/full-scope aggregates beyond a 200-row page, missing-reference unknown/filter behavior, one SELECT-only query, and propagation of unrelated database errors. The driver node uses the fake-tester seam to cover mixed retryable/nonretryable attempt accounting. The integration node uses fake tester and isolated persistence to prove resumed `OUT_OF_SAMPLE_PASSED` processing does not redo OOS. These tests do not access a production database, MT5, a terminal, audit, OOS runtime, downloads, or trading.

Reuse prior evidence by its report/commit identity: Step 01 focused preview evidence; Step 02 integrated outcome/read-model/API/UI evidence and final bounded correction record; Step 03 seeded characterization/differential evidence; Step 04 focused retry/recovery evidence and reviewed correction; Step 05 no-change disposition at published `322202bb...`. None proves a global suite is green.

**Historical repository limitation retained separately:** `backend/tests/test_mcp_outcome.py::TestOkIsAdditiveOnly::test_every_emitted_status_literal_is_classified` fails on immutable base `8cf086a0` and later published history because its scanner mistakes nested `pre_mint_structural_complexity` statuses (`available`, `unknown`) for top-level MCP outcome statuses. This unchanged scanner failure is not a Step 07 result and is not repaired here.

## Published and local inventory

| Scope | Files / granularity |
|---|---|
| Published Step 01 | Campaign usage, Flow/MCP authoring, and their focused tests; documented in report 01. |
| Published Step 02 | API models/routes; operator-job outcome interpretation/read model; OOS binding/outcome tests; frontend workflow/jobs page and tests; documented in report 02. |
| Published Step 03 | Test-only statistical characterization and differential-equivalence harnesses; report 03. |
| Published Step 04 | Orchestrator retry-disposition model/driver/bootstrap behavior and focused tests; report 04. |
| Published Step 05 | `docs/improvement-handoff/reports/05-approved-method-changes.md` only; disposition A, no production change. |
| Local/uncommitted Step 06 | `docs/improvement-handoff/reports/06-runtime-protocol.md`, `06-runtime-observation.md`, `06-pilot-preparation.md`. |
| Local/uncommitted Step 07 | `docs/improvement-handoff/reports/07-final-acceptance.md` only. |

## Deferred exclusions confirmed

All proposal exclusions remained excluded in this closure: no new formula, gate, threshold, policy, database schema/data work, MT5/terminal/audit/OOS execution, order/trade capability, download, install, pilot/demo observation, or observation-file filling. No runtime template was executed. No source, test, configuration, protocol, or observation document was changed by Step 07.

## Residual risks and non-destructive rollback

- Outcome aggregates are database-local; malformed or legacy evidence is intentionally unknown.
- The compact retry taxonomy and focused recovery fixtures do not measure production failure frequencies, modern owner-loss traversal, intervention cost, or real terminal behavior.
- Statistical results are controlled numerical characterization only; trade dependence, payoff variability, market regimes, execution costs, and real profitability remain unresolved for economic claims.
- A prepared protocol cannot prevent human/runtime identity or account mistakes by itself; its required preflight, manifest, consent, and reconciliation remain future work under separate authorization.

Rollback is documentation-only and non-destructive: review/edit this uncommitted report, or separately review/edit the three uncommitted Step 06 documents. Published Steps 1–5 are outside this report's rollback authority. No database, evidence, terminal, or runtime rollback exists because Step 06/07 created none.

## Indispensable inputs before any pilot

### A. Obtainable only by future, separately authorized inspection

- Existing database and registry identities, campaign/candidate row and public identities, and their frozen profile/dataset/tick/package/baseline readbacks.
- A defensibly comparable productivity-baseline identity or evidence that it is unavailable.
- Per-audit observed account/terminal evidence for the required immediate attestation and later reconciliation.

### B. Explicit human decisions and consents

- One frozen protocol manifest with cohort window, distinct numeric resource/run/retry/recovery/OOS budgets, and a target decision.
- Member-scoped OOS-spend consents, human demo-install/enable consent, and separate scoped authorization for each audit.
- Approval or rejection of the proposed operational 9/10 target; no target, member count, or budget is invented by this report.

**Stop:** no next implementation prompt and no runtime authorization follows from this acceptance report.

## 2026-09-13 operational -002 closure

This isolated run began with the documented failed attempt: its pipeline copy was outside an immediate `config/` directory, so it failed before tester dispatch ([final observation](../../../backend/var/pilots/20260913-gbpjpy-h1-r2-runtime-pilot-002/final-observation.json), [initial supervision](../../../backend/var/pilots/20260913-gbpjpy-h1-r2-runtime-pilot-002/drive-supervision.json)). The original failure remains preserved. An explicitly bounded [recovery authorization](../../../backend/var/pilots/20260913-gbpjpy-h1-r2-runtime-pilot-002/recovery-authorization.json) permitted one replacement drive only, with unchanged identities, criteria, and evidence.

That recovery took **4h28**; total elapsed operation was approximately **5h54**. It supervised exactly one OOS dispatch, which was rejected by the frozen policy, as recorded in the [recovery supervision](../../../backend/var/pilots/20260913-gbpjpy-h1-r2-runtime-pilot-002/recovery-drive-supervision.json) and its [SHA-256 sidecar](../../../backend/var/pilots/20260913-gbpjpy-h1-r2-runtime-pilot-002/recovery-drive-supervision.sha256). This was not failure-free or unattended-without-rescue. The original ten-member pilot remains deferred, not completed by this isolated run.

The run does not establish statistical validity, independence, profitability, or freedom from historical exposure; those limitations remain. `research.db` was read for authoring, not claimed never accessed. Early checks occur before capture and profile/campaign/job creation, not before every database initialization or migration; current GREEN exists, but complete chronological RED→GREEN evidence was not independently observed. The operational review also found the monitoring defect: repeated detail GETs reconciled live owners and accumulated identical errors. The linked runtime artifacts and [operational-admission fixture provenance](../../../backend/tests/fixtures/operational_admission/provenance.json) remain unchanged and are not rehashed here.
