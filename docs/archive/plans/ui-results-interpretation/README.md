# Results interpretation UI: closure record

**Current outcome: implementation scope is closed.** The user explicitly accepted one verification limitation: R5 remains **PARTIAL** because real browser-menu zoom at 200% was not successfully exercised. That unavailable check does **not** prove the UI fails at 200%. No commit, push, or merge was authorized.

This README preserves the original plan and handoff below as historical context. It is not a request to reopen implementation, rerun verification, or reinterpret the original requirements.

## Closure at a glance

| Category | Closure record |
|---|---|
| Completed evidence | Successor fixture/unit, lint, isolated-build, E2E, and 360px RED/GREEN overflow evidence are recorded in [verification.md](verification.md). |
| Partial requirement | R5: physical browser-menu zoom at 200% was not successfully exercised; the explicit user acceptance closes this limitation without treating it as a failure. |
| Historical review | `JUDGMENT: ESCALATED` remains historical exactly; no later APPROVED/pass verdict exists. Successor evidence does not mutate that review. |
| Future, non-blocking improvements | Monte Carlo tick precision and comparison-table header `scope` remain future improvements, not fixes claimed by this closure. |
| Delivery boundary | No commit, push, or merge was authorized. |

## Historical plan and handoff

Prepared from source inspection on 2026-09-13. The following material is the pre-implementation plan/history, retained for traceability.

Improve the reading journey **campaign context -> candidate outcome -> supporting evidence -> comparison/report**. Keep execution in terminal/MCP and reuse the rich generated reports instead of rebuilding their analytics in React.

## Historical implementation instructions

1. Read [design.md](design.md): requirements, source contracts, layout, and exclusions.
2. Follow [tasks.md](tasks.md): ordered, independently checkable behavior slices.
3. Use [verification.md](verification.md): fixture-only checks and evidence recording.

The core was W1-W6. W0 was the ownership/preflight check. Deferred features were **not authorized by this plan**. Do not interpret this historical plan alone as proof of tests passing or visual approval; the closure evidence is in [verification.md](verification.md).

## Important limits discovered in the code

- The campaign list API has dates, identity, and operational state, **not** candidate totals, pass rates, blockers, or report-availability counts. The core overview therefore shows context and a detail link, not a fabricated KPI dashboard.
- Candidate dossiers already expose professional summaries and limitations. Promote them; do not replace them with a new computed verdict.
- Campaign comparison already resolves `row.report_slugs` against the report catalogue. Improve discovery and loading/error states; do not claim linkage is entirely absent. No explicit pair-of-candidates lookup exists in the inspected frontend contract.
- React has a persisted Monte Carlo fan artifact; generated Monte Carlo reports have aggregate percentiles only. They are different evidence products.
- Generated reports have an existing Spanish copy source and `es-AR` formatting; React is English. Preserve these domains rather than silently translating the application or introducing a new localization system.

## Historical copy/paste task for PI

```text
Implement the CORE results-interpretation UI plan in:
docs/plans/ui-results-interpretation/README.md
Read design.md, tasks.md, and verification.md in that directory before editing.

First reread the live target code/contracts, inspect repository status, and establish
ownership of each target file. Other agents may be working: do not overwrite,
revert, stage, or normalize their changes. If a target overlaps active work or the
plan no longer matches the API, stop the affected slice and report the conflict.
Do not invent an API or statistical interpretation to make the design fit.

Apply W1-W6 in order with the smallest independent behavior slices, tests and
verification evidence kept with each slice. Keep the pipeline in terminal/MCP;
do not add, remove, move, or change existing execution controls or API semantics.
No backend/schema changes, runtime dependencies, report regeneration from live
data, database access, MT5, research runs, shared service restarts, or visible
terminal launches. Browser checks must use isolated synthetic fixtures and an
owned free port, with unmatched API requests blocked before navigation.
Do not kill a process to obtain a port. Do not install dependencies or browsers
automatically; report missing tooling. Do not commit, push, open a PR, enable
receipt-driven review, or apply deferred features without separate authorization.

Preserve persisted values, reasons, limitations, provenance, row order, and the
numeric Monte Carlo fallback. No winners, new scores, imputation, interpolated
missing samples, recomputed gates, or claims that operational OOS proves economic
validity. Preserve generated reports' self-contained/CSP-compatible format and
existing Spanish copy; English for React and new technical documentation.

Return completed work-unit IDs, changed files, actual commands/results, browser
evidence, unresolved limitations, and exact remaining work. Never label NOT RUN
checks as passed. Consult verification.md for the baseline and test plan.
```

## Reference patterns, not dependencies

These references motivated the earlier source-based audit; this handoff does not claim a fresh browser comparison or endorse metric equivalence.

| Reference | Borrow | Do not import |
|---|---|---|
| [FreqUI repository](https://github.com/freqtrade/frequi), [historical backtests](https://www.freqtrade.io/en/stable/freq-ui/#backtesting) | Discover and compare existing results | Execution controls or its trading model |
| [QuantStats](https://github.com/ranaroussi/quantstats) | Coherent presentation of performance and risk | Period-return metrics as if they were MT5 per-trade measurements |
| [Backtesting.py heatmaps](https://kernc.github.io/backtesting.py/doc/examples/Parameter%20Heatmap%20%26%20Optimization.html) | Inspect parameter regions rather than only a maximum | New optimization or synthesized surfaces; existing reports already cover this |
| [MLflow tracking](https://mlflow.org/docs/latest/ml/tracking/) | Group identity, parameters, metrics, and artifacts | Platform migration, backend integration, or experiment execution |

**Historical next owner:** PI applicator, starting with W0. This instruction is superseded by the closure record above; this documentation did not establish exclusive ownership of implementation files.
