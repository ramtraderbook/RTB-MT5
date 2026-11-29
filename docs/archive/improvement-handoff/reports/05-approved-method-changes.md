# Step 05 approved method changes — decision-preparation report

## Status: ready — disposition A recorded; no production method change

**Decision:** the human selected disposition A. Production formulas and policies remain unchanged. Both current outputs remain prospectively classified as explicitly bounded, non-calibrated heuristics under policy v3 / envelope v1. This preserves gate behavior and frozen historical evidence while prohibiting any calibrated p-value, economic-validity, or independence claim. The decision defers an under-specified correction; it does not erase or resolve the known limitations.

**Scope:** decision preparation and this report only. No production, test, formula, gate, threshold, algorithm, policy, persistence, API, UI, or OOS evidence changed.

**CWD/working tree:** `C:/Users/Administrator/Desktop/RTB-MT5`; Step 04 is published on `main` as `50744d03`, while this Step 05 report remains its separate local delivery unit. RDD is disabled/unmanaged; no ordinary review receipt is asserted.

## Inputs and prerequisite evidence

Read: the shared proposal and design, report contract, prompts 03 and 05, reports 03 and 04, and the current working-tree status.

Step 04's prerequisite is satisfied by this controller session's final external handoff evidence:

- Initial frozen tree: `3609771f02bdacbd04643fa0e8491006d40fd9ac`.
- `JD-A-001` (HIGH) and `JD-B-001` (MEDIUM) independently found the same positional-compatibility defect.
- Correction round 1 tree: `dcc884c9d5cdf08473b970e521683a16bf6de6e8`.
- Both finding IDs were scoped-rejudged and verified.
- Final focused verification: `3 passed`; Ruff and diff checks clean.
- Terminal disposition: `JUDGMENT: APPROVED`.

Report 04's internal `pending scoped re-judgment` text is intentionally the frozen pre-final record. The final handoff is external, matching the established report pattern: an in-report frozen record does not rewrite itself after the independent final disposition. It is not a contradiction and does not confer Step 05 method-change approval.

### Approval and publication are separate

Judgment Day approved corrected tree `dcc884c9d5cdf08473b970e521683a16bf6de6e8`; that approval did not authorize delivery. A later explicit human instruction separately authorized publication. Step 04 was then committed and pushed as `50744d03`, with its six approved code/test blobs unchanged; report 04 received only the authorized clarification distinguishing the historical 154-line candidate from the final 172-line code/test candidate. This Step 05 report remains a separate unit.

## Consumer-specific limits and recommendation

| Consumer | Limitation that actually affects it | Change or preserve now — and why |
| --- | --- | --- |
| Professional OOS promotion gate (`professional_gates.py`) | Its `above` decision consumes a Wald hit-rate interval whose standard error omits realized-payoff uncertainty and trade dependence. Step 03 therefore did not establish calibrated false-positive behavior for the gate's real inputs. | **Preserve the formula and policy now, but classify the result as bounded screening evidence.** No replacement statistic, parameters, or compatibility policy has enough evidence for a safe gate change. |
| Frozen OOS significance evidence (`oos_metrics.py`, policy v3 / envelope v1) | Stored fields encode the current Wald interpretation. Replacing the formula in place would make old and new decisions appear comparable under one version when they are not. | **Preserve all historical bytes and version meanings.** Any later approved method must use a prospective policy/evidence version; it must never rewrite or recompute old envelopes. |
| CLI/HTML/approval/sidecar consumers | They present the frozen significance and search-cost fields. Their immediate risk is interpretive overclaim, not arithmetic divergence from the producer. | **Preserve values and expose the bounded/non-calibrated meaning.** A future consumer change must remain version-aware rather than relabel historical evidence as if it used a new method. |
| Approximate DSR/search-cost reporting (`sharpe.py`) | Configuration count measures exposure breadth, not effective independent trials; neighboring trials share market history and the observed bias direction is not generally known. | **Preserve it as non-gating context.** Do not infer or substitute effective-N: an unsupported reduction could make search exposure look safer than the evidence warrants. |
| Attempt-memory configuration counts | They deliberately describe where a family searched without reading prior outcomes. They cannot estimate cross-trial Sharpe dispersion or independence. | **Preserve this coverage-only boundary.** Reading prior results to estimate dependence would introduce the leakage this architecture excludes. |

Step 03 established arithmetic consistency and characterization limits, not economic validity, calibrated probability, trade independence, or an effective-independent-trial estimate. The proposal and design require prospective, explicitly approved method and approval-policy changes; they also prohibit an automatic DSR gate, global exposure blocker, threshold relaxation, OOS replay, and trial-result leakage.

## Recommended disposition: no production change now

Retain both outputs prospectively under policy v3 / envelope v1 with their existing roles and explicit limitations:

- The OOS screening gate behavior and historical frozen evidence remain stable.
- Search-cost context remains visible without claiming an effective independent trial count.
- No calibrated p-value, economic-validity, or independence claim is permitted.
- This report neither approves a correction nor closes the identified methodological limitations.

This recommendation is conservative because the defect is understood but the replacement contract is not. Passing arithmetic tests proves implementation consistency, not that the current statistic is calibrated or that an unselected replacement would be better.

No bootstrap, HAC method, block length, effective-N rule, threshold, algorithm, or other replacement is selected.

## Historical-evidence preservation contract

If correction research later earns approval, preservation requires all of the following:

1. Existing policy v3 / envelope v1 rows remain byte-for-byte historical evidence and retain their original interpretation.
2. The new method is prospective and versioned; old candidates are never silently reclassified through new arithmetic.
3. Reports and projections select interpretation from the frozen evidence version, not current code defaults.
4. No migration recomputes results, no OOS window is replayed, and no prior trial result is read to tune the new method.

## Alternative requiring separate approval

Authorize a separate prospective correction-research specification before any implementation. That specification must provide, before code or policy edits:

1. Exact statistic, one-sided decision, sample floor, dependence assumptions, deterministic inputs, and version.
2. Characterization under payoff, dependence, and search regimes.
3. Independent reference calculations and differential checks.
4. Policy/envelope versioning and legacy-evidence compatibility.
5. A consumer audit covering all gate, evidence, reporting, and projection readers.
6. Explicit preservation of: no OOS replay, no result leakage, no threshold relaxation, no global blocker, and no DSR gate.

The alternative authorizes research specification only. It does not authorize a bootstrap, HAC, block-length choice, effective-N rule, threshold, algorithm, formula change, policy change, or production implementation.

## Human disposition recorded

The human selected **A — retain the bounded heuristics and close Step 05 as no-change**. Consequently:

- current formulas, gate behavior, policy v3, and envelope v1 remain unchanged;
- historical evidence retains its original bytes and interpretation;
- the Wald output remains screening evidence, not a calibrated probability claim;
- approximate DSR remains non-gating search-cost context, not an independence or economic-validity claim;
- no correction research, method specification, or production implementation is authorized by this decision.

Disposition B remains an unselected future option requiring a new explicit instruction.

## Verification and boundaries

No tests were rerun for this documentation-only disposition. Step 04 publication occurred separately under explicit human authorization as `50744d03`; this report is the distinct Step 05 delivery unit. No operational resources, database access, terminal/audit activity, OOS work, scanner fix, review receipt, or Step 06 activity occurred within Step 05.

Verification after writing this report is limited to markdown readback, line count, tracked diff-check, and a standalone new-file whitespace check.

Rollback is non-destructive review/edit limited to this report. No runtime or historical-evidence rollback exists because no runtime or evidence bytes changed.

## Next boundary

Step 05 stops with disposition A recorded and no production change. Any future correction research requires a new explicit instruction and separate approval of its exact method and compatibility contract. Do not proceed to Step 06.
