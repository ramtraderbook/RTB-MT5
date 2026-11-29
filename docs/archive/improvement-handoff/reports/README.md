# Implementation reports

Future agents create only their own report after actual work. A report is evidence to inspect, not automatic permission to advance.

Use exact paths `01-readiness.md`, `02-outcomes.md`, `03-statistical-assessment.md`, `04-reliability.md`, `05-approved-method-changes.md`, `06-pilot-preparation.md`, `07-final-acceptance.md` in this directory.

Each report contains:
- Status: ready, partial, or blocked; declared scope and current base/working-tree identity.
- Inputs read, predecessor evidence checked, discoveries versus assumptions.
- Changed files and behavior; units deliberately not changed.
- Exact verification commands/cwd/results, named tests, skipped checks and limitations.
- Evidence that history, no-trade, OOS and compatibility invariants remain intact.
- Rollback boundary limited to owned changes; no destructive rollback command.
- Open decisions, remaining work, and exact next prompt (or same-prompt resume).
- Statistical/pilot authorizations, if applicable, quoted with their scope; no inferred consent.
- No secrets, raw sensitive logs, or invented production metrics.

A ready report requires actual acceptance evidence for its bounded scope. A documented conditional no-op in stage 05 can be ready; unapproved required policy changes remain blocked. Stage 06 can be ready for preparation while runtime observations are explicitly pending. Stage 07 must distinguish implementation readiness from unperformed pilot/demo or economic validation.
