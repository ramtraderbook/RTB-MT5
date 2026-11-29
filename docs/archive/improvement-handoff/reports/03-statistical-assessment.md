# Step 03 statistical assessment — closure report

## Status: ready

Step 03 is complete for its bounded characterization-only scope. It adds no production formula, threshold, gate, persistence, exposure policy, or approval change. The current methods are arithmetically consistent with independent references, and representative samples from every synthetic mechanism/dependence/edge regime match production at the declared tolerance. The controlled measurements show that within-sample block dependence, payoff variability, and latent common-factor search dependence materially change behavior. This is evidence for a later explicit methodological decision, not evidence of economic advantage or exhaustive production equivalence.

The Step 03 focused gates are green. The full backend suite is not: one test-only source scanner already fails on immutable base `8cf086a0` because it mistakes Step 01's nested preview statuses for top-level MCP outcomes. That separately attributed repository-gate limitation is recorded below rather than hidden or repaired inside this unit.

**Base/HEAD/CWD:** `8cf086a0230178a5aaaa654dedcb909dbfc47d61`; `main`; `C:/Users/Administrator/Desktop/RTB-MT5`. The implementation candidate adds only two test-only files and this report. Final tree identity is frozen after this self-referential report.

## Ownership and prerequisite

- **Implementation owner:** delegated `gentle-ai-worker` for the isolated test harness; parent session for this evidence report.
- **Methodological review responsibility:** independent verifier for formula/experiment fidelity, followed by the repository's bounded independent review before closure. No reviewer approval is invented here.
- **Step 02 prerequisite:** `reports/02-outcomes.md`, the published commit chain through `8cf086a0`, and the current implementation were checked. The report's opening identity preserves its pre-publication historical base, while its later sections and the published final commit preserve the correction/rejudgment record. The actual OOS interpretation, database-local evaluation identity, bounded full-scope aggregation, API/UI contracts, and final verification are present. No Step 02 outcome is reinterpreted here.

Inputs read included the shared proposal, design, report contract, prompt 03, report 02, significance and Sharpe implementations/tests, professional promotion consumers, attempt memory, report sidecars, and frozen OOS decision evidence.

## Changed behavior and explicit non-changes

| Path | Purpose |
| --- | --- |
| `backend/tests/test_statistical_characterization.py` | Deterministic test-only experiment, shared vectorized sample/metric seams, independent arithmetic references, replay and import-surface guards. |
| `backend/tests/test_statistical_equivalence.py` | Representative differential checks from harness vector calculations to production significance and Sharpe APIs. |
| `docs/improvement-handoff/reports/03-statistical-assessment.md` | Predeclaration, measured findings, exposure audit, limitations, and disposition. |

No runtime code imports the harness. No EA generator, schema, production statistic, policy, UI, API, threshold, gate, attempt-memory query, historical row, or OOS evidence format changed.

## Predeclared experiment

The experiment was fixed before measurement and was not tuned after results:

- NumPy `Generator(PCG64)` with seeds `20260301` through `20260310`.
- Significance: `N={2,3,5,10,20,50,100,250}`; 2,000 repetitions per scenario; fixed `+/-1` and independent `LogNormal(-0.5, 1.0)` magnitudes; `p=0.5` no-edge and `p=0.6` positive-edge; IID, repeated block-5, and repeated block-20 dependence.
- Sharpe/search: `N={20,50,100}`; `M={1,5,20,100}`; latent common-factor parameter `rho={0,0.8}`; 1,000 repetitions per scenario; Gaussian and independent signed-lognormal no-edge/positive-edge mechanisms. Sign and magnitude use separate latent tensors with the same configured common-factor parameter. For signed-lognormal returns, `rho` does not state the final return or trial-estimator correlation.
- Measurements: Wald coverage, `above/crosses/below`, adequacy and unmeasurable rates; selected maximum Sharpe, expected-maximum gap, bar-clear rate, and `DSR >= 0.95`; Wilson 95% intervals only within each fixed scenario's independent repetitions.
- Arithmetic references cover significance, sample Sharpe, moments, PSR, expected maximum, and deflated/undeflated confidence at `rtol=atol=1e-12`, including degenerate refusal behavior.
- Calibration has no invented pass threshold. Synthetic results characterize these formulas under declared mechanisms; they do not validate market realism.

A 1/10 timing probe ran first: 1.039 seconds, with a linear full-run forecast of 10.394 seconds; maximum RSS was unavailable on Windows. The complete harness then took 17.23 seconds including replay and probe tests.

The first implementation accidentally reused one latent tensor for signed-lognormal sign and magnitude and used `abs(latent)`. Parent readback rejected that output before independent verification because it violated the predeclaration. A causal test and separate sign/magnitude tensors corrected it. The discarded digest `42dd98d7...` is not evidence. The replacement digest is:

```text
201f063750f177233229793e6170164502a1f22b9e7e1a0a47089a0b1da0e5f2
```

## Measured findings

The full matrix contains 96 significance scenarios and 96 Sharpe/search scenarios. The harness restarts the same seed set across scenarios, so scenario estimators are dependent. Grouped percentages below remain descriptive equal-denominator means; pooled binomial/Wilson uncertainty is NOT justified and is deliberately omitted. The harness retains Wilson 95% intervals within each fixed scenario, where repetitions are independent conditional on that scenario. Those intervals quantify finite Monte Carlo repetition uncertainty, not model uncertainty.

### Significance screening

| No-edge mechanism | Dependence | Descriptive mean `above` | Descriptive mean coverage | Descriptive mean unmeasurable |
| --- | --- | ---: | ---: | ---: |
| Fixed | IID | 2.18% | 85.84% | 10.07% |
| Variable payoff | IID | 8.88% | 85.84% | 10.07% |
| Fixed | Block 5 | 10.53% | 33.91% | 45.34% |
| Variable payoff | Block 5 | 15.22% | 33.91% | 45.34% |
| Fixed | Block 20 | 11.31% | 11.24% | 66.32% |
| Variable payoff | Block 20 | 12.96% | 11.24% | 66.32% |

Coverage here counts an unmeasurable repetition as uncovered and intentionally includes `N=2/3/5`; it is not conditional coverage. On IID fixed-payoff samples at `N>=20`, measured coverage was 93.85–95.55% and no-edge `above` was 2.20–3.40%. The adequacy flag was zero for `N<=5`, 24.55% at `N=10, p=.5`, 98.70% at `N=20, p=.5`, and 100% from `N=50` in the sampled IID cases.

Payoff uncertainty is NOT represented by the Wald hit-rate standard error. Even with IID trades and `N>=20`, variable-payoff no-edge `above` measured 11.85%, 10.45%, 11.40%, and 12.80% at `N=20,50,100,250`. The current criterion is therefore a screening heuristic under variable realized payoff, not a calibrated 5% one-sided test. Dependence worsened both availability and false-direction behavior.

For the declared positive edge under IID fixed payoff, `above` increased with evidence: 13.8% at `N=20`, 36.05% at `N=50`, 54.35% at `N=100`, and 90.2% at `N=250`. This is detection behavior under the synthetic mechanism, not power for real strategies.

### Sharpe and search-cost approximation

| Mechanism | Edge | Latent common-factor `rho` | Descriptive mean `DSR >= .95` | Descriptive mean clears bar |
| --- | --- | ---: | ---: | ---: |
| Gaussian | None | 0.0 | 1.81% | 47.98% |
| Variable payoff | None | 0.0 | 2.84% | 44.73% |
| Gaussian | None | 0.8 | 1.45% | 23.84% |
| Variable payoff | None | 0.8 | 2.63% | 29.92% |
| Gaussian | Positive | 0.0 | 21.17% | 93.52% |
| Variable payoff | Positive | 0.0 | 23.85% | 91.84% |
| Gaussian | Positive | 0.8 | 12.40% | 59.78% |
| Variable payoff | Positive | 0.8 | 17.61% | 71.33% |

Within the `edge='null'` (no-edge) subset under the latent `rho=0` generator, the empirical selected-maximum minus the implemented expected-maximum bar averaged `-0.00058`, close to zero for this bounded mixture. Within the same no-edge subset at latent `rho=.8`, it averaged `-0.09535`: applying the independent-trial count to configurations sharing latent common factors made the bar materially too high in this experiment. Final-return and trial-estimator correlations were not measured, particularly after the signed-lognormal transform. The observed direction is conservative here, but it does not prove the approximation is conservative generally.

Within the individual `N=100, M=1` scenarios, no-edge `DSR >= .95` was 3.9% (Wilson 2.87–5.29%) for Gaussian returns and 6.7% (5.31–8.42%) for variable payoff. Within the individual `N=100, M=100, rho=0` scenarios, it was 0% (upper Wilson 0.38%) and 0.3% (0.10–0.88%); positive-edge detection was 32.2% and 33.2%. With latent `rho=.8`, positive-edge detection at the same `N/M` fell to 5.8% and 12.4%. These intervals remain per-scenario; none is a pooled interval. Search count is therefore a meaningful exposure signal, but neither count, latent `rho`, nor structural fingerprint proves independent final returns or trials.

## Exposure and frozen-evidence audit

| Fact | Stored/frozen use | What it cannot prove |
| --- | --- | --- |
| Structural fingerprint | Groups similar design structure across attempts. | Economic independence; it intentionally ignores values and direction. |
| Declared/swept axes and grid shape | Attempt memory records coverage and configuration breadth without reading outcomes. | Independent search draws or cross-trial Sharpe dispersion. |
| Trial/configuration count | Frozen into search-cost report/OOS evidence and used by approximate DSR. | Effective independent trial count; neighboring grid cells reuse market history. |
| Significance evidence | Frozen from paired net trade results into the immutable OOS decision envelope. | Independent trades, regime stability, or payoff-ratio certainty. |
| Promotion decision | Consumes significance computed from the OOS results plus policy thresholds and search-cost availability; the decision envelope subsequently freezes that evidence. | Economic validity beyond that candidate/evidence envelope. |

`attempt_memory.py` deliberately avoids result-bearing tables and `candidates.params_json`; it reports where a family searched, not what it found. Approval reporting reuses frozen evidence rather than recomputing history. One inspected programmatic statistics input accepts prior dispatched Sharpe values from its caller; its length alone is not provenance or independence authority.

## Disposition

### Required now

No production correction is authorized or applied in Step 03. Arithmetic matched independent references, and the observed weaknesses are consistent with the documented independence and approximation limitations.

The evidence DOES require one explicit future methodological disposition before anyone upgrades the current outputs to calibrated probability claims: variable payoff and trade dependence are not covered by the Wald standard error, while configuration count is not effective independent search count. Until a prospective specification is approved, preserve the current gate and describe its output as bounded screening evidence—not demonstrated economic advantage or a calibrated p-value.

### Prospective Step 05 decision, not approval

A later specification may choose either:

1. **No method change:** retain the current heuristic and its existing frozen evidence, with the limitations above explicit; or
2. **Prospective correction research:** define a joint net-expectancy uncertainty method and an effective-dependence contract before changing any formula. The specification must pin the statistic, one-sided decision rule, sample floor, dependence assumptions, deterministic inputs/version, evidence migration policy, and old-candidate compatibility. No bootstrap, Wilson replacement, effective-sample-size rule, DSR gate, or threshold is selected by this report.

Global exposure gates, historical trial-result storage, threshold relaxation, OOS repetition, and automatic DSR gates remain deferred/excluded.

## Verification evidence

Commands ran from `C:/Users/Administrator/Desktop/RTB-MT5` in the locked environment.

### Current correction verification

```text
./.venv/Scripts/python.exe -m pytest -q -s backend/tests/test_statistical_characterization.py backend/tests/test_statistical_equivalence.py
```

Independent result: `55 passed in 16.37s`; 192 scenarios and digest `201f063750f177233229793e6170164502a1f22b9e7e1a0a47089a0b1da0e5f2` were unchanged. The representative differential matrix covers each declared significance mechanism/dependence/edge combination, each Sharpe mechanism/latent-rho/edge combination, bounded `N/M` cases, and degenerate/refusal cases. Finite values compare to production at `rel=abs=1e-12`; `None`, counts, enums, and booleans compare exactly. This sampling supports the checked cases only, not exhaustive equivalence.

```text
./.venv/Scripts/python.exe -m pytest -q backend/tests/test_reporting_significance.py backend/tests/test_approval_significance.py backend/tests/test_analytics_sharpe.py
```

Independent result: `110 passed in 6.45s`, with one existing FastAPI/Starlette deprecation warning.

```text
./.venv/Scripts/python.exe -m ruff check backend/tests/test_statistical_characterization.py backend/tests/test_statistical_equivalence.py
git diff --check
```

Independent result: Ruff passed; whitespace check passed. Relative to frozen pre-correction snapshot `1a0147c1...`, the equivalence correction is `+326/-67 = 393` lines, within one 400-line unit. The cumulative current test surface is 658 lines (`476 + 182`) and is not presented as one budget unit; the report is a separate documentation unit. Current imports remain limited to `rtb.analytics.sharpe` and `rtb.reporting.significance`; the AST guard checks `from rtb... import ...` statements, not every possible import syntax.

### Historical pre-correction evidence

Before the current correction, the single harness recorded `5 passed`, the same 192 scenarios, and the same surviving digest; the user's supplied independent reproduction confirmed those same facts plus Ruff and diff-check. That is historical/third-party evidence, not a substitute for the current 55-test run. The discarded `42dd98d7...` run predates the signed-lognormal generator correction and remains invalid historical evidence. Current checks supersede test counts, timing, and equivalence scope while preserving the unchanged characterization digest.

### Repository-wide limitation

The previously authorized full backend command was executed before the current correction and was not repeated solely for this test/report change:

```text
./.venv/Scripts/python.exe -m pytest -q
```

Observed: `1 failed, 7698 passed, 13 deselected` in 871.92 seconds, with 1,632 warnings. The failure was `backend/tests/test_mcp_outcome.py::TestOkIsAdditiveOnly::test_every_emitted_status_literal_is_classified`, reporting nested statuses `available` and `unknown`. A separate immutable-base reproduction on `8cf086a0` observed the same failure (`1 failed in 3.82s`). Git provenance attributes both literals to Step 01 commit `e5a55368`; they describe nested `pre_mint_structural_complexity.status`, while the stale scanner assumes every textual `status` is a top-level MCP outcome. No correction belongs to Step 03, and no full-suite PASS is claimed.

No production database, MT5/live terminal, audit, network/download, EA generation, trade/order operation, OOS execution, environment installation, frontend suite, commit, push, Step 04, formula change, policy approval, or economic validation occurred.

## Limitations and rollback

Synthetic Bernoulli, Gaussian, lognormal, block, and latent common-factor data do not model MT5 execution, market microstructure, overlapping positions, regime shifts, costs, slippage, or live profitability. Per-scenario Wilson intervals quantify finite independent repetition counts only. Reused seeds induce dependence between scenario estimators, so aggregating heterogeneous `N/M` scenarios is descriptive and has no pooled uncertainty interval here. The signed-lognormal transform means configured latent `rho` is not necessarily realized return or estimator correlation. No measured rate should be transferred to a real strategy without its assumptions.

Rollback is limited to the three owned new paths above through non-destructive review/edit. No migration or runtime compatibility rollback exists because production bytes are unchanged.

## Initial bounded Judgment Day

Initial snapshot `b0443fed5de735585f21d24cd3e474af93520720`, tree `3260702bf1ef5f314a39d44a9ca0df0c93030362` froze these rows:

- `JD-A-001` — MEDIUM, deterministic severe finding; corrected in round 1 by binding both reported gaps to the `edge='null'`/no-edge subset.
- `JD-B-001` — WARNING, corroborating informational row; no separate fix.
- `JD-A-002` — WARNING, one-time informational and nonblocking; unchanged.

Scoped rejudgment and the final verdict remain pending the external final handoff. The original frozen findings remain preserved outside this correction record.

## Next boundary

Step 03 stops here. The exact next prompt is `docs/improvement-handoff/prompts/04-reliability.md`, and it requires a new explicit user instruction. This report grants no Step 04 execution or Step 05 methodological approval.
