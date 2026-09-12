# Design: additive interpretation, unchanged authority

## Current source map

Verified by focused source inspection during handoff preparation; future agents must recheck current bytes.

| Source | Existing behavior to reuse |
|---|---|
| `backend/src/rtb/orchestrator/bootstrap.py` | `LauncherOutcomeKind`, `_EXIT_CODES`, `build_result_document` distinguish approval, gate/operator rejection, decision required, inconclusive, refusal, failure |
| `backend/src/rtb/operator_jobs/supervisor.py` | `_terminal_outcome` already parses JSON and checks kind for special cases; `_finish_communicated` preserves output and extracts failed-job stderr errors |
| `backend/src/rtb/operator_jobs/projections.py` | Progress projection is SELECT-only |
| `backend/src/rtb/api/routes/jobs.py` | Pure keyset pagination, limit capped at 200; list deliberately does not reconcile |
| `frontend/src/pages/OperatorJobsPage.tsx` | Requests 200 jobs, not an exhaustive global dataset |
| `backend/src/rtb/operator_jobs/admission.py` | Real-tick admission and active-drive/idempotency checks already exist |
| `backend/src/rtb/campaign/usage.py` | Structural design complexity and injected-clock usage computation; distinguish read computation from mutating limit enforcement |
| `backend/src/rtb/operator_jobs/watchdog.py` | Stall detection and persisted stall decisions already exist |
| `backend/src/rtb/reporting/significance.py` | Wald interval, adequacy flag, documented independence limitation |
| `backend/src/rtb/analytics/sharpe.py` | Approximate DSR with mixed bias sources, not calibrated economic certainty |
| `backend/src/rtb/campaign/professional_gates.py` | Promotion consumes significance and search-cost availability |
| `backend/src/rtb/api/routes/audits.py` | Existing audit endpoint connects to terminal; not an ordinary read-only HTTP preview |
| `CLAUDE.md` | Search history should be frozen as evidence, not wired into a gate |

## Authority and compatibility

Keep raw job state, exit, stdout/stderr, and historical evidence unchanged. Add a shared interpretation projection consumed by API/UI and relevant existing consumers. Do not silently redefine legacy states. Inspect consumers before changing public contracts.

Launcher JSON is a claim, not approval authority. Validate supported schema/kind, exit consistency, job/campaign/candidate binding, and the required authoritative evidence for the specific outcome. A kind alone cannot establish a measured conclusion. Conflicting, missing, or unbindable records project unknown with a reason.

Prefer existing persisted artifacts. Add persistence only for a demonstrably absent indispensable fact, with rationale and compatibility/migration tests. Do not rewrite historical verdicts from current candidate state or introduce mutable counter truth.

## Interpretation matrix

| Evidence | Execution interpretation | Research interpretation | Conclusive numerator |
|---|---|---|---|
| Bound measured approval | Completed | Approved | Yes, unique evaluation |
| Bound measured gate rejection | Completed | Measured rejection | Yes, unique evaluation |
| Compilation/design/rule refusal | Completed or failed as recorded | Technical/non-measurement rejection | No |
| Operator rejection/decision | Recorded process outcome | Operator decision, not financial evidence | No |
| Inconclusive | Completed if supported | Insufficient evidence | No |
| Exception/lost process | Failed/lost | Unknown unless separate bound evidence exists | Not from process status |
| Missing/conflicting evidence | Preserve raw state | Unknown | No |

This matrix is conceptual; resolve exact existing identifiers and evidence requirements before code changes. Keep stage/reason visible rather than collapsing all negative outcomes.

## Counting and time

Define a unique evaluation by the existing immutable decision/evidence identity plus bound subject/context, not job ID, candidate ID alone, or new arbitrary hash. Stage 02 must document its concrete key and examples. If evidence cannot distinguish duplicate from new evaluation, classify unresolved instead of guessing. Repeated display/recovery of one decision counts once.

Candidate distinctness and structural family distinctness are separate aggregates, never economic independence. Aggregate the full filtered scope with consistent as-of boundaries; pagination must not alter totals. Explain events that lack timestamps/identity. Time-filter historical membership using recorded facts, not present-day state.

Use job timestamps for defensible spans. Progress timestamps are observations, not automatically full stage boundaries. Unknown spans stay unknown. Do not infer manual actions from retries. Reuse existing event data first; instrument missing facts narrowly.

## Readiness and unattended behavior

Readiness is a preview of the same computations used authoritatively later. No side-effecting admission call from a read endpoint. Do not enforce a new policy through the preview. Display unsupported/unknown checks honestly. No automatic data substitution, period shortening, complexity-ceiling changes, terminal killing, or downloads.

Recover only recognized transient failures with existing bounded mechanisms. Reconcile uncertain execution before launch. New human decisions stop; known authorized decisions proceed. Preserve process ownership, idempotency, OOS consumption, and no-order capability.

## Determinism and methodology

Same recorded inputs and interpretation-policy version must produce the same projection. Freeze policy/context where required rather than reinterpret history. Seed numerical tests and record generators, repetitions, tolerances, and uncertainty. Numerical characterization does not validate MT5 market realism or demonstrate strategy profitability.

Methods or approval policies change only prospectively under an explicitly approved specification. No automatic DSR gate, exposure blocker, or threshold relaxation.

## Verification and rollback

Each unit resolves commands from current repository configuration before execution and records exact command, cwd, exit, scope, and limitations. Current starting points: root `uv run --locked --all-extras python -m pytest -q <targets>`; documented Ruff checks; `pyright --project pyproject.toml` is telemetry-scoped, not whole-backend proof. Frontend package scripts expose test, lint, build, and test:e2e. Confirm setup rather than installing or changing environments automatically.

Use isolated temporary fixtures, no operational database or MT5 connection. Default marker exclusions do not replace inspection for side effects. Live/real-terminal tests, external downloads, and terminal/audit calls require separate authorization. Keep functional tests with each behavior, identify rollback by owned files/behavior, and never undo concurrent edits. Follow actual repository review policy; unavailable proof stays unavailable, never invented PASS.
