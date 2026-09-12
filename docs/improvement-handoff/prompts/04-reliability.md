# 04-reliability: Timing and unattended root-class fixes

Implement only this numbered unit, then STOP. Read `docs/improvement-handoff/proposal.md`, `docs/improvement-handoff/design.md`, and `docs/improvement-handoff/reports/README.md` first. Read `docs/improvement-handoff/reports/03-statistical-assessment.md` and verify its declared deliverables against actual files/evidence; absent, partial, blocked, or contradicted prerequisites stop this unit.

## Execution contract

Follow current repository AGENTS/skills and review policy. Inspect git state, preserve concurrent edits, keep technical artifacts in English. This is direct bounded work, not an SDD lifecycle. All proposal DEFERRED exclusions apply; none is activated here. No automatic commit/push/PR, environment installation, operational DB access, terminal/audit execution, data download, order mutation or OOS spending. Ordinary isolated tests are permitted after side-effect inspection. Exact runtime authorization is separate.

Keep tests and docs with the behavior. Resolve verification commands from current configuration; record scope/results and unavailable proof without inventing PASS. Scope edits to this unit and its report, use minimal existing mechanisms, and record a non-destructive rollback boundary. If scope cannot fit a coherent bounded unit, report partial with the next same-stage slice; do not expand silently.

## Work and acceptance

Inspect actual existing progress, intervention, ownership, watchdog and recovery mechanisms. Derive complete spans only from defensible boundaries. Reuse recorded manual decisions; if an indispensable fact is absent, document why narrow new instrumentation is necessary before adding it. Expose unknown timing explicitly.

Cluster reproducible failures by root cause, rank by observed frequency/cost where available, and implement only evidenced shared-root fixes. Do not manufacture production frequencies or create per-incident recovery paths. Use the existing bounded recovery mechanisms.

Test contention, supervisor loss, restart, stalled progress, uncertain completion reconciliation, duplicate prevention, bounded transient retry, and new-decision pause using isolated fakes/fixtures. Verify recovery never replays OOS or financial rejection. Retain safe ownership/security. Report covered classes, unresolved nonreproductions, concrete durations and intervention definitions, and rollback per root-class unit. Stop partial if remaining required classes cannot be verified without separately authorized runtime.

## Finish

Write `docs/improvement-handoff/reports/04-reliability.md` using the report contract, with actual verification evidence and limitations. Do not advance automatically. Next prompt: only after the user explicitly supplies the next numbered prompt.
