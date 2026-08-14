```yaml
schema: gentle-ai.verify-result/v1
evidence_revision: sha256:7c11517dea163862050b56208b82c77582740fedcd8c0cb11c8bee219d814948
verdict: pass
blockers: 0
critical_findings: 0
requirements: 9/9
scenarios: 17/17
test_command: "& 'C:\\Users\\Administrator\\Desktop\\RTB-MT5\\.venv\\Scripts\\python.exe' -m pytest -q; Push-Location frontend; npm.cmd test -- --run; Pop-Location"
test_exit_code: 0
test_output_hash: sha256:d46aeb33c3102d3db71fa8498efa04208ad1995c3d1a62f26563385df6d89869
build_command: "& 'C:\\Users\\Administrator\\Desktop\\RTB-MT5\\.venv\\Scripts\\python.exe' -m ruff check backend/src backend/tests scripts; Push-Location frontend; npm.cmd run lint; npm.cmd run build; Pop-Location; git diff --check"
build_exit_code: 0
build_output_hash: sha256:6fb5273fb1777c7e9a9c6f53db113ce06ee7fa42f458dacac98d4951280e0826
```

## Verification Report

**Change**: `professional-operator-flow`
**Version**: N/A
**Mode**: Standard (no Strict TDD configuration was active)

### Completeness

| Metric | Value |
|---|---:|
| Tasks total | 12 |
| Tasks complete | 12 |
| Tasks incomplete | 0 |
| Requirements complete | 9 / 9 |
| Scenarios compliant | 17 / 17 |

### Build & Tests Execution

**Tests**: Passed.

```text
Backend: 5566 passed, 9 deselected, 1597 warnings in 149.70s
Frontend: 36 test files passed, 355 tests passed in 37.86s
Focused unsupported-state client test: 1 passed
Combined exit: 0
SHA-256: d46aeb33c3102d3db71fa8498efa04208ad1995c3d1a62f26563385df6d89869
```

The nine deselected tests are the repository's gated `mt5live` / `real_terminal`
checks. No real MT5 terminal was started, stopped, or killed.

**Build and static checks**: Passed.

```text
Ruff: All checks passed
Oxlint: passed
TypeScript + Vite: passed; 55 modules transformed
git diff --check: exit 0 (working-tree line-ending notices only)
Combined exit: 0
SHA-256: 6fb5273fb1777c7e9a9c6f53db113ce06ee7fa42f458dacac98d4951280e0826
```

**Coverage**: Not configured; no project coverage threshold is declared.

### Closed Verification Findings

| Finding | Result | Runtime evidence |
|---|---|---|
| Write-once collections required raw JSON | ✅ CLOSED | Repeatable typed rows from backend `parent[]` descriptors; UI test adds perturbation and axis rows and verifies serialized arrays. |
| Unsupported job state was not proven fail-closed | ✅ CLOSED | Backend integration rejects corrupt persisted state; `frontend/src/api/workflow.test.ts` supplies `state: paused` and proves `getOperatorJob` returns `Invalid response body`. |
| Missing authoring prerequisite was only implied | ✅ CLOSED | Authoring integration asserts the MCP-session restart item is incomplete. |
| Relative server-owned paths reached absolute-path grammar | ✅ CLOSED | Relative-settings integration asserts launch DB, DB, registry, config, and tick terminal directory arguments are absolute. |
| Inherited queued job could block exclusivity forever | ✅ CLOSED | Startup reconciliation proves `lost`, replacement admission, and zero process lookup. |

### Spec Compliance Matrix

| Requirement | Scenario | Runtime evidence | Result |
|---|---|---|---|
| Confined idempotent export | Unsafe export | approved-export refusal, traversal, and divergent-content tests | ✅ COMPLIANT |
| Confined idempotent export | Approved export | export and identical-reuse tests | ✅ COMPLIANT |
| Bounded MCP assistance | Recipe assistance | authoring integration test | ✅ COMPLIANT |
| Bounded MCP assistance | Missing prerequisite | authoring integration asserts incomplete restart prerequisite | ✅ COMPLIANT |
| Safe guided creation | Invalid or partially activated creation | campaign rejection and activation-outcome tests | ✅ COMPLIANT |
| Safe guided creation | Confirmed creation | repeatable collection controls and confirmed-creation tests | ✅ COMPLIANT |
| Typed response interfaces | Contract parity | schema-driven omission and collection serialization tests | ✅ COMPLIANT |
| Typed response interfaces | Invalid lifecycle value | `workflow.test.ts::fails closed when a successful job response carries an unsupported state` | ✅ COMPLIANT |
| Truthful operator path | Refused drive | candidate-detail refusal test | ✅ COMPLIANT |
| Truthful operator path | Approved export succeeds | approved-packages copyable-path test | ✅ COMPLIANT |
| Truthful preparation and rebinding | Blocked terminal after rebind | readiness blocker and truthful-rebind tests | ✅ COMPLIANT |
| Truthful preparation and rebinding | Candidate is ready | readiness command and candidate-detail tests | ✅ COMPLIANT |
| Durable exclusive drive | Unconfirmed or lost drive | OOS confirmation, fingerprint mismatch, and abandoned-queued tests | ✅ COMPLIANT |
| Durable exclusive drive | Drive completes | supervisor output and terminal-state tests | ✅ COMPLIANT |
| Read endpoints are strictly read-only | Reads remain mutation-free | read-route integration suite | ✅ COMPLIANT |
| Read endpoints are strictly read-only | Mutation boundary | sanctioned-route and no-edit/removal scans | ✅ COMPLIANT |
| Safety boundaries | Structural scan | no-trade, tester-import, closed-dispatch, and process-isolation tests | ✅ COMPLIANT |

**Compliance summary**: 17 / 17 scenarios compliant.

### Correctness (Static Evidence)

| Requirement | Status | Notes |
|---|---|---|
| Confined idempotent export | ✅ Implemented | Approved-only, confined, conflict-safe, and idempotent. |
| Bounded MCP assistance | ✅ Implemented | Checklist and brief-only behavior remain bounded and non-writing. |
| Safe guided creation | ✅ Implemented | Required collections use backend-derived scalar controls rather than JSON. |
| Typed response interfaces | ✅ Implemented | Closed lifecycle parsing is now directly exercised. |
| Truthful operator path | ✅ Implemented | Refusal, progress, export, and MCP/process claims remain truthful. |
| Truthful preparation and rebinding | ✅ Implemented | Readiness is report-only and binding affects the next MCP start. |
| Durable exclusive drive | ✅ Implemented | Closed paths, exclusivity, process identity, restart recovery, and durable outcomes are present. |
| Read endpoints are strictly read-only | ✅ Implemented | Sanctioned mutations do not edit pins, evidence, packages, or baselines. |
| Safety boundaries | ✅ Implemented | Closed arguments, `shell=False`, no API-to-tester import, and no discovered-process kill. |

### Coherence (Design)

| Decision | Followed? | Notes |
|---|---|---|
| Backend-owned campaign schema | ✅ Yes | React consumes scalar and `[]` child descriptors without copying engine defaults. |
| Tester-free shared leaves | ✅ Yes | API dependency boundary remains intact. |
| Durable closed jobs | ✅ Yes | Persisted lifecycle, absolute server paths, restart reconciliation, and closed dispatch are coherent. |
| Honest next-start binding | ✅ Yes | File state remains distinct from open MCP session state. |
| Confined idempotent export | ✅ Yes | Composition-root ownership is preserved. |
| Brief-only bounded recipes | ✅ Yes | No browser MQL5 authoring or candidate-minting path exists. |

### Issues Found

**CRITICAL**: None.
**WARNING**: None.
**SUGGESTION**: None.

### Deferred Environment-Gated Evidence

Nine real-terminal tests remain intentionally deselected by the repository's
default markers. They are not failures and require the dedicated MT5 validation
environment.

### Verdict

**PASS**

All 12 tasks, 9 requirements, and 17 scenarios are supported by passing runtime
evidence. The full offline backend/frontend regression suites and all configured
static/build gates pass.
