# Frontend Shell Specification

## Purpose

React views (`frontend/src/pages/`, `frontend/src/components/`) that provide the
single human operator path over persisted projections and five closed actions:
guided campaign creation, next-start binding, readiness and durable drive,
confined approved export, and on-demand audit. React never authors. In the
interactive human/operator flow, MCP performs real authoring, verification, and
minting. The separate provider-neutral autonomous service is a programmatic
surface with caller-injected dependencies and no CLI. Only the generic MCP
`compile`/`backtest`/`optimize` tools are declaration-only; specific authoring
verification tools execute real gated work.

## Requirements

### Requirement: Campaigns list view

The system MUST render the list of campaigns from `GET /campaigns`.

#### Scenario: Populated, empty, and error states

- GIVEN the campaigns fetch is in flight
- WHEN the view renders
- THEN it shows a loading state
- GIVEN the fetch resolves with zero campaigns
- THEN the view shows an empty state
- GIVEN the fetch fails with a 5xx status
- THEN the view shows a "backend unavailable" error state

### Requirement: Campaign detail and candidates view

The system MUST render campaign detail (`GET /campaigns/{id}`) and its
candidates (`GET /campaigns/{id}/candidates`).

#### Scenario: Unknown campaign

- GIVEN `GET /campaigns/{id}` returns 404
- WHEN the view renders
- THEN it shows a "not found" error state and does not render partial
  candidate data

### Requirement: Candidate detail with complete evaluation dossier

The system MUST render candidate detail and dossier projections including
independently nullable optimization, OOS, walk-forward, sensitivity, and Monte
Carlo evidence, attempts, lifecycle timeline, lineage, reports, limitations,
and persisted visualization availability. Raw JSON MUST NOT be the primary
interpretation surface.

#### Scenario: Partial evidence chain

- GIVEN a candidate whose `monte_carlo_result` is null and the other three
  blocks are populated
- WHEN the detail view renders
- THEN the three populated blocks render as tables/JSON
- AND the missing block is marked absent, not shown as an error

### Requirement: Approved packages view

The system MUST render `GET /approved-packages` with loading, error, and
empty states.

#### Scenario: Empty package list

- GIVEN no approved packages exist
- WHEN the view renders
- THEN it shows an empty state, not an error

### Requirement: Audit results views

The system MUST render per-package audit results
(`GET /approved-packages/{id}/audits`) and global audit results
(`GET /audit-results`).

#### Scenario: Unknown package

- GIVEN `GET /approved-packages/{id}/audits` returns 404
- WHEN the per-package view renders
- THEN it shows a "not found" error state

### Requirement: Audit-trigger form invokes the validated endpoint only

The audit-trigger form MUST submit `terminal_id`, `candidate_id`,
`window_start_utc`, `window_end_utc` to `POST /audits/run`. Client-side
validation MUST be limited to required-field presence; the form MUST NOT
duplicate or bypass server-side window-bound or terminal-mode validation.
Any 200 response, including a `BLOCKED` verdict with `blocked_reason`,
MUST display as a valid result, not an error.

#### Scenario: BLOCKED verdict displays as a result

- GIVEN the server evaluates the audit and persists a `BLOCKED` verdict
- WHEN `POST /audits/run` returns 200
- THEN the form displays the verdict and `blocked_reason` as a successful
  result, not an error banner

#### Scenario: Server-side errors surface distinctly

- GIVEN the server returns 403 (wrong mode), 404 (unknown terminal or
  candidate), 422 (invalid window bounds), or a 5xx
- WHEN the form submission fails
- THEN the form surfaces the specific error type without inventing or
  duplicating window/mode validation client-side

### Requirement: Loading/error/empty state parity

Every fetch-backed view MUST implement all three states: loading
(in-flight), error (mapped per the status taxonomy — 404 "not found",
5xx "backend unavailable" via `status`/`error`, never `detail`), and
empty (a successful response with zero items), wherever an empty result
is possible.

#### Scenario: Consistent error mapping across views

- GIVEN any read view's fetch fails with 404 or a 5xx status
- WHEN the view renders its error state
- THEN the displayed message matches the taxonomy mapping used by the API
  client, with no view inventing its own error text from `detail`

### Requirement: Backend isolation boundary

Phase 8b MUST NOT modify any file under `backend/src/rtb/`. The Python
safety scan and test suite remain unaffected by this change.

#### Scenario: No backend files touched

- GIVEN the phase 8b change set
- WHEN the diff is reviewed
- THEN no file under `backend/src/rtb/` appears in it
- AND `pytest` results are unchanged by this change

### Requirement: Operator-readable evaluation views

The shell MUST render dossier, timeline, lineage, reports, optimization attempts,
and comparison with readable labels, units, thresholds, verdicts, unavailable
explanations, and limitations. Report catalogues MUST distinguish pipeline
reports from exploratory or auxiliary reports and MUST expose truthful loading,
error, and empty states. Comparison provenance MUST be visible in the rendered
body. Drawdown labels MUST identify balance, equity, or intratrade measurements
as the available data supports. Enum-like design and status values containing
underscores MUST be normalized for display without changing their raw values.

#### Scenario: Evidence is incomplete

- GIVEN a candidate has partial or failed evidence
- WHEN its view renders
- THEN persisted results and failure reasons remain interpretable without raw JSON
- AND each missing stage is labelled by its truthful status

#### Scenario: Report catalogue request states and grouping

- GIVEN the report catalogue is loading, fails, resolves empty, or contains mixed report kinds
- WHEN the dossier renders
- THEN the view exposes the matching truthful request state
- AND populated reports are visibly grouped as pipeline or exploratory and auxiliary reports

#### Scenario: Comparison and metric provenance

- GIVEN comparison metrics include provenance and drawdown measurements
- WHEN the comparison renders
- THEN provenance is readable in the page body without relying on a title tooltip
- AND each drawdown label names the series actually measured

#### Scenario: Raw enum semantics remain stable

- GIVEN a design or status value contains underscores
- WHEN it is displayed to the operator
- THEN the visible label uses normalized spacing
- AND application logic and API values retain the original raw value

### Requirement: Accessible honest fan chart

The shell MUST render persisted observed balance, percentile bands, and representative curves by trade step with units, provenance, sampling disclosure, accessible text/table equivalence, and responsive legibility. It MUST distinguish loading, error, partial, unavailable, and legacy states and MUST NOT interpolate, synthesize, or recalculate.

#### Scenario: Complete artifact renders accessibly

- GIVEN complete validated evidence
- WHEN the dossier renders
- THEN chart and text alternative identify axes, units, bands, sampling, and provenance

#### Scenario: Partial evidence remains honest

- GIVEN validated evidence omits an optional curve or the artifact is unavailable
- WHEN the dossier renders
- THEN only persisted curves appear with a partial or unavailable explanation and aggregate metrics remain visible

### Requirement: Truthful operator path

The shell SHALL guide schema-driven creation, readiness, next-start binding, drive progress, export, and authoring assistance. Raw robustness JSON MUST NOT be primary. Irreversible actions MUST disclose consequences and require confirmation; asynchronous and MCP/process states MUST remain truthful, with no kill controls or installation claims.

#### Scenario: Refused drive
- GIVEN a drive reports `refused` before candidate progress
- WHEN the view updates
- THEN refusal and recovery are shown instead of indefinite polling or inferred success

#### Scenario: Terminal projection refresh is causal
- GIVEN polling observes a terminal operator job
- WHEN dossier or readiness refresh fails
- THEN the shell retains the active job projection and retries within its bound
- AND it publishes terminality only after both post-terminal projections succeed

#### Scenario: Terminal dossier belongs to another candidate
- GIVEN polling observes a terminal operator job for the current route
- WHEN the dossier request returns HTTP 200 with a different candidate id
- THEN the shell treats the response as a projection failure, displays an error, and retries
- AND it retains the active job projection instead of publishing terminality

#### Scenario: Approved export succeeds
- GIVEN an approved bundle is prepared
- WHEN the result renders
- THEN its copyable path is shown without claiming installation or trading
