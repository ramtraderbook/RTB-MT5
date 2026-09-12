# 02-outcomes: Outcome projection, indicators, and diagnostics

Implement only this numbered unit, then STOP. Read `docs/improvement-handoff/proposal.md`, `docs/improvement-handoff/design.md`, and `docs/improvement-handoff/reports/README.md` first. Read `docs/improvement-handoff/reports/01-readiness.md` and verify its declared deliverables against actual files/evidence; absent, partial, blocked, or contradicted prerequisites stop this unit.

## Execution contract

Follow current repository AGENTS/skills and review policy. Inspect git state, preserve concurrent edits, keep technical artifacts in English. This is direct bounded work, not an SDD lifecycle. All proposal DEFERRED exclusions apply; none is activated here. No automatic commit/push/PR, environment installation, operational DB access, terminal/audit execution, data download, order mutation or OOS spending. Ordinary isolated tests are permitted after side-effect inspection. Exact runtime authorization is separate.

Keep tests and docs with the behavior. Resolve verification commands from current configuration; record scope/results and unavailable proof without inventing PASS. Scope edits to this unit and its report, use minimal existing mechanisms, and record a non-destructive rollback boundary. If scope cannot fit a coherent bounded unit, report partial with the next same-stage slice; do not expand silently.

## Work and acceptance

Implement the shared evidence-bound interpretation described in design.md, reusing supervisor JSON parsing and existing persisted output. First specify the exact evidence identity for unique evaluations and the mapping for each supported outcome; verify required evidence is available. Preserve raw job state and exit semantics, inspect existing consumers, and keep unknown/contradictory historical cases explicit.

Expose separate execution, research result, stage/reason, candidate/family counts, and safe existing errors. Aggregate the complete filtered scope with consistent as-of semantics, not the 200-row UI page. Add no analytics store or mutable counter ledger.

Test approval, measured and technical rejection, operator decision, inconclusive, exit/JSON mismatch, wrong subject, missing evidence, repeated jobs for one decision, legitimate distinct evaluations, candidate state changed afterward, filtering, and more than 200 jobs. Verify reads do not reconcile or mutate. Include the concrete count key and sample reconciliations using fixtures, not asserted production counts.

## Finish

Write `docs/improvement-handoff/reports/02-outcomes.md` using the report contract, with actual verification evidence and limitations. Do not advance automatically. Next prompt: only after the user explicitly supplies the next numbered prompt.
