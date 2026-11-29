# Step 01 readiness — closure report

## Outcome

**Ready for parent-owned RDD inspection after documentation normalization.** Step 01 adds an observational structural-complexity preview to the existing MCP `check_prior_attempts` tool; it creates no new tool and does not change mint-time enforcement.

This Step 01 unit changes **five code/test files plus this report (six files total)**:

- `backend/src/rtb/campaign/usage.py`
- `backend/src/rtb/flow/authoring.py`
- `backend/src/rtb/mcp/authoring.py`
- `backend/tests/test_campaign_usage.py`
- `backend/tests/test_mcp_authoring.py`
- `docs/improvement-handoff/reports/01-readiness.md`

No commit, push, production database access, terminal/audit action, download, OOS spend, candidate mint, policy change, or order operation occurred. Parent owns review; this report claims no RDD or Judgment Day verdict.

## Change contract

| Topic | Result |
| --- | --- |
| Existing tool | `check_prior_attempts` keeps its existing tool identity and gains an additive `pre_mint_structural_complexity` output contract. No new tool was created. |
| Preview | `available` returns `calculated`, immutable `maximum`, `relation` (`below`, `equal`, or `above`), and explanation. `unknown` returns an explicit reconciliation reason. |
| Authority | `strategy_complexity()` is the public pure helper; `compute_campaign_usage()` and mint-time `enforce_campaign_limits()` remain the later authoritative enforcement path. |
| Scope | The MCP handler reconciles only the bound `AuthoringContext` campaign identity. The caller supplies neither campaign nor complexity score. |

The preview is informational only: it never rejects, mints, authorizes a later mint, or changes campaign usage behavior.

## Current independent evidence

The independent verifier recorded the following evidence for this Step 01 implementation. It is separate from the historical readiness evidence below.

### RED: isolated baseline

- **Method/base:** `git archive HEAD 4cef3536`, applying the test-only diff in an OS temporary directory and using the original venv.
- **Command:**

  ```text
  ./.venv/Scripts/python.exe -m pytest -q backend/tests/test_mcp_authoring.py::TestCheckPriorAttemptsTool::test_check_prior_attempts_previews_bound_campaign_complexity_before_mint
  ```

- **Observed result:** exit **1**, `KeyError: 'pre_mint_structural_complexity'`.

### GREEN and static checks

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_mcp_authoring.py::TestCheckPriorAttemptsTool backend/tests/test_flow_authoring.py::TestCheckPriorAttempts backend/tests/test_campaign_usage.py
```

Independent GREEN: **38 passed**. Coverage includes unregistered MCP designs, below/equal/above relations, incompatible bound identity, deterministic repeated reads, immutable/no-write behavior, no MT5 call during dispatch, and existing mint-limit coverage.

```text
./.venv/Scripts/python.exe -m ruff check backend/src/rtb/campaign/usage.py backend/src/rtb/flow/authoring.py backend/src/rtb/mcp/authoring.py backend/tests/test_campaign_usage.py backend/tests/test_flow_authoring.py backend/tests/test_mcp_authoring.py
```

Independent result: **All checks passed**.

```text
git diff --check
```

Independent result: exit **0**.

The verifier also confirmed no live mutation: no production database, MT5/terminal, audit, download, OOS, mint, or order operation occurred. Broad backend, live-terminal, frontend, and frontend E2E suites remain **unverified** for this bounded Step 01 unit.

## Closure-normalization validation

No behavioral tests were rerun for this documentation-only closure correction. The current focused checks are limited to the permitted edit surfaces:

```text
./.venv/Scripts/python.exe -m ruff check backend/src/rtb/campaign/usage.py
```

```text
git diff --check
```

## Historical evidence and limitations (not current evidence)

The prior readiness work remains historical context only; it does not validate this MCP-only additive preview. Its recorded evidence included:

- Focused backend results of **7 passed**, then **10 passed** after `JD-A-001`; API/M1 focused results of **54 passed**; later focused backend results of **64 passed**; frontend focused results of **20 passed**, then **21 passed**; and an independent read-only verifier result of **61 passed**.
- A diagnostic combined invocation with `backend/tests/test_real_tick_admission.py` that selected 64 tests and recorded **63 passed, 1 failed**. The failure was order-dependent: the legacy-coverage physical SQLite-byte assertion observed a file-layout/checkpoint change. The isolated three-case test and complete focused module passed. That diagnostic remains non-green and was not broadened into an unrelated test-order/physical-file change.
- Historical focused Ruff, frontend lint, TypeScript, and `git diff --check` evidence, including the recorded pre-existing Starlette TestClient deprecation warning and four existing frontend optional-chaining warnings.
- Prior Judgment Day terminal outcomes remain historical records only: this closure neither alters them nor creates a new Judgment Day outcome.

Historical readiness limitations also remain unchanged: preview is observational; later dispatch rechecks authority; no-trade capabilities, OOS safeguards, immutable campaign pins, and M1 capacity checks are unchanged; and unpersisted unattended authorization/decision facts remain `unknown` rather than inferred.

## Review boundary

Review the additive `check_prior_attempts` output contract and the public helper name first. Do not treat this as a production behavior expansion: there is no new MCP tool, state-machine change, persistence change, route change, capability change, campaign-policy change, or external launch behavior change.

Rollback is limited to the five listed code/test files and this report, using non-destructive review/edit only. Preserve all unrelated and concurrent working-tree changes. Stop after parent-owned RDD inspection; do not advance to Step 02 without explicit user instruction.
