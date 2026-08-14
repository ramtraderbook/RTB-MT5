# Tasks: Professional Operator Flow

## Review Workload Forecast

Estimated changed lines: 3,000-4,500. Delivery strategy: auto-chain.
Suggested split: P0a -> P0b -> P1a -> P1b -> P2 -> P3 -> P4a -> P4b -> P5 -> P6.

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Test | Runtime harness | Rollback |
|---|---|---|---|---|
| P0a | Honest creation result | `npm test -- CampaignCreatePage` | Create with `activated` true/false | page/test |
| P0b | Safe dev preflight | `pytest -q backend/tests/test_dev_script.py` | `python scripts/dev.py --only web` fresh checkout | script/test |
| P1a | Schema API | `pytest -q backend/tests/test_api_campaign_create.py` | `GET /campaigns/creation-schema` | schema route/tests |
| P1b | Guided wizard | `npm test -- CampaignCreatePage` | Preview and submit omitted optionals | wizard/tests |
| P2 | Readiness/commands | `pytest -q backend/tests/test_api_readiness.py` | `GET` ready/foreign-terminal fixtures | leaves/route/UI |
| P3 | Next-start bind | `pytest -q backend/tests/test_api_binding.py` | `POST /campaigns/{id}/bind` | bind route/UI |
| P4a | Durable jobs | `pytest -q backend/tests/test_operator_jobs.py` | supervisor fixture exits/restarts | migration/repository |
| P4b | Drive workflow | `pytest -q backend/tests/test_api_drive.py` | submit/poll refused and success | drive route/UI |
| P5 | Confined export | `pytest -q backend/tests/test_api_export.py` | export/reuse temp approved root | export route/UI |
| P6 | Briefs | `pytest -q backend/tests/test_api_authoring.py` | checklist/recipe without candidate write | authoring route/UI |

Each PR follows prior slices; run Ruff, pytest, Vitest, lint, and build.

## P0: Honest Surface

- [x] 1.1 RED: test separate creation/binding outcomes; update `CampaignCreatePage.tsx` with next-session MCP guidance.
- [x] 1.2 RED: test fresh-checkout/no-disruption in `test_dev_script.py`; preflight `npm.cmd` and `frontend/node_modules` in `scripts/dev.py` before restart.

## P1: Safe Campaign Wizard

- [x] 2.1 RED: test required/default/nullable/seed semantics and pre-write 422; create `rtb/campaign_schema.py` and wire the schema route/models.
- [x] 2.2 RED: test omitted optionals, dates, collections, preview, and confirmation; add typed schema-driven controls under `frontend/src/api`, `components`, and `CampaignCreatePage.tsx`.

## P2: Readiness

- [x] 3.1 RED: prove foreign MT5 is report-only and no tester import/kill exists; extract `rtb/pipeline_config.py` and `rtb/process_inventory.py`, adapt guard, add readiness API.
- [x] 3.2 Add server-composed command UI and blocker tests in `CandidateDetailPage.tsx`.

## P3: Honest Rebinding

- [x] 4.1 RED: test atomic next-start binding and unchanged-open-session response; add sanctioned bind route via `rtb.research_binding` and wire `CampaignDetailPage.tsx`.

## P4: Durable Pipeline Drive

- [x] 5.1 RED: test migration 31, terminal uniqueness, unknown kind/extra flag/traversal rejection, fingerprint mismatch=`lost`; add `storage/operator_jobs.py` and `operator_jobs/` repository/dispatcher/supervisor.
- [x] 5.2 RED: test OOS confirmation, duplicate, refusal, completion, output, and restart recovery; add drive/job routes, startup wiring, polling UI, and sanctioned-route coverage.

## P5: Approved Export

- [x] 6.1 RED: test unapproved/traversal/conflict fail unchanged and identical reuse; add closed export job plus copyable-path UI in `ApprovedPackagesPage.tsx`, and revise `CLAUDE.md`.

## P6: Authoring Guidance

- [x] 7.1 RED: test missing prerequisites and bounded recipe emits brief without candidate/MQL5 writes; add backend recipe data and checklist/brief UI to campaign detail.
- [x] 7.2 Run no-trade scan and repository gates; document deferred real-MT5 validation and inert migration rollback.

## Verification Remediation

- [x] 8.1 Render schema-derived collection rows for sensitivity perturbations and optimization axes without raw JSON controls.
- [x] 8.2 Fail closed through the API on an unknown persisted operator-job state and prove missing authoring prerequisites at runtime.
- [x] 8.3 Normalize server-owned job paths before closed-grammar validation and reconcile inherited queued jobs to `lost` without process signalling.
- [x] 8.4 Prove the frontend API client rejects an unsupported operator-job state before UI consumption.
