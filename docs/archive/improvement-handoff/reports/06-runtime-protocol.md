# Step 06 runtime protocol — prepared, not authorized or executed

> **Runtime status: NOT AUTHORIZED / NOT EXECUTED.** This is a human-approval artifact, not permission to create a database, start the API, dispatch a drive, spend OOS, connect MT5, install/enable an EA, or call an audit.

## Boundary

This prepares a bounded observation of the existing durable research-drive and demo-audit paths. It establishes neither statistical confidence nor economic validity. Step 05 disposition A remains unchanged: policy v3 / envelope v1 outputs are bounded, non-calibrated heuristics; no formula, gate, threshold, policy, or evidence changes.

Research and demo remain separate. The cohort uses only the durable API drive route, which creates a persisted operator job. A research terminal has no order-mutation capability. An `audit_readonly` terminal also has no order-mutation capability; a human installs and enables any approved EA on a demo account. No real trading is authorized.

## Frozen human authorization manifest

Before runtime, a human must create, approve, and freeze one manifest. Every value below is unresolved by design. Do not derive it through operational database, MT5, audit, or terminal access during preparation.

| Field | Required frozen value |
|---|---|
| `protocol_id`, `protocol_version`, `prepared_from_commit` | Unique protocol label/version and `322202bb440f1460cb1c37fbd175a3fc22f651ae`. |
| `database_identity` | Existing approved database path plus immutable file/backup identity; never a new database. |
| `registry_identity` | Registry path, canonical content digest, and declared research/audit terminal IDs. |
| `cohort_window_started_at_utc`, `cohort_window_ends_at_utc` | One predeclared wall-clock interval that includes queueing, waits, retries, recoveries, and interventions. |
| `cohort` | Exactly ten numbered, non-replaceable members: public campaign/candidate IDs; internal row IDs; API route; research terminal; profile name and digest; optional workspace-root value/digest; symbol/period; expected strategy ID; **`expected_strategy_version = 1`**; and tick/profile/dataset identities. |
| `campaign_and_profile_pins` | Campaign windows/state, OOS-promotion/execution-fidelity/robustness pins, profile ID/digest/model, terminal build, dataset snapshot/digest, tick-pin identity, and real-tick admission evidence. |
| `resource_budgets` | Distinct numeric values for: cohort wall-clock hours, admitted drive-job count, per-member run count, API idempotency attempts, retry count, recovery count, queue/wait hours, intervention count, and OOS-spend count. Each limit has a stop action. |
| `productivity_baseline` | Either an identity/digest for a pre-existing defensibly comparable measurement window **or** an explicit frozen `unavailable` decision with reason. |
| `target_consent` | Named approver, timestamp, scope, and explicit approval/rejection of the proposed 9/10 operational target. |
| `oos_consents` | Member-scoped named authorization, timestamp, and scope for OOS spend. |
| `demo_and_audit_consents` | Human demo-install/enable authorization and a separate scoped authorization for every audit request. |
| `audit_subjects` | Approved package ID/digest, integer approved candidate row ID, audit terminal, expected account login/kind, canonical audit window, active baseline `backtest_id`, and threshold-config identity. |
| `stop_rules_version` | This protocol's stop rules and the observation schema version. |

A missing field, digest, numeric budget, target consent, or explicit unavailable decision blocks runtime. Never invent a value, use a fixture, select a convenient account/window, or replace a candidate, job, or window after an outcome.

### Identity preflight

Before each POST, a human-approved readback must match the manifest's public/internal campaign and candidate identities, registry identity, terminal/profile/workspace-root values, profile/dataset/tick pins, expected strategy ID, and **strategy version 1**. Durable admission derives `strategy_id` from the frozen candidate but creates its child CLI without `--strategy-version`; the child therefore uses its real parser default, `1`. Candidate/package evidence must also expect version 1. A member needing any other version is runtime-blocked because `DriveRequest` has no `strategy_version` field. `--max-attempts` is unrelated to admission and is not a `DriveRequest` field.

`EvaluationIdentity` cannot be preassigned. A conclusive evaluation is exactly `EvaluationIdentity(kind="oos_result", id=oos_results.id)`, bound to the persisted supervised job and the manifest's campaign/candidate/protocol identities. Missing, conflicting, invalid, or unbound OOS evidence is inconclusive/unknown, never a guessed identity.

## Eligible durable cohort

A member is eligible only when its frozen record names one active campaign and minted, driver-eligible candidate, and preflight/readback matches every frozen identity. It must be admitted through `POST /candidates/{candidate_id}/drive`; the returned persisted `job_id` is required for cohort observation and supervised OOS binding. Direct `python -m rtb.orchestrator` is ineligible for this cohort because it does not create that durable API operator-job admission record.

Retain every admitted job and outcome: `refused`, `failed`, `lost`, completed inconclusive outcomes, retries, recoveries, and normal candidate rejection. Process state is not a research conclusion. Only a valid bound `oos_results` row is conclusive, whether passed or failed.

No cohort member, job slot, or window is replaced after refusal, failure, loss, rejection, pause, or inconclusive result. Existing recovery may run only within the frozen recovery budget and only through its existing durable lineage; it never creates a new cohort member, window, or evaluation identity. OOS is never replayed.

## Measurement and target

```text
productivity = count(unique conclusive EvaluationIdentity values) / elapsed cohort wall-clock hours
```

The denominator starts at the frozen cohort-window start and ends at its frozen end or frozen terminal stop. It includes queue time, waits, retries, failures, losses, recoveries, pauses, and human interventions. Inconclusive outcomes are excluded only from the numerator. Report admitted-job completion separately.

**9 of 10 explained completions without unexpected rescue** is only a proposed human-approved operational target. It is not a quota, acceptance criterion, statistical confidence statement, or permission to remove difficult cases. If `target_consent` is absent or rejects it, report the target as unavailable. “Explained” is a persisted terminal outcome or recorded bounded stop/reconciliation explanation; it never makes an inconclusive result conclusive.

Compare productivity only to the frozen `productivity_baseline`. If its explicit decision is `unavailable`, report no comparison and do not manufacture an improvement rate.

## Intervention and stop rules

For every wait, retry, recovery, decision, and intervention, retain actor, timestamp, member/job ID, trigger, authorization reference, action, result, and denominator effect.

- **Expected intervention:** a frozen workflow action, such as member-scoped OOS consent or a persisted screening/divergence decision.
- **Unexpected rescue:** any undeclared action needed to obtain, resume, alter, or explain an outcome, including manual process intervention, identity repair, or changed runtime input.

Stop before dispatch for any missing/mismatched manifest or readback field, absent consent, non-research terminal, invalid admission, closed cohort window, or exhausted budget. Stop the affected member for missing/conflicting evidence or unreconcilable identity. Log unexpected rescue and stop that member; do not treat it as “without unexpected rescue.” A later new protocol requires new human approval.

## Current API templates

These templates match current request parsers. They demonstrate later frozen values only and do not authorize execution.

### API serving prerequisite

```powershell
./.venv/Scripts/python.exe -m rtb.api `
  --db <FROZEN_EXISTING_DATABASE_PATH> `
  --registry <FROZEN_REGISTRY_PATH> `
  --port 8010
```

### Cohort drive — durable API admission, research terminal only

```powershell
$driveBody = @{
  terminal_id = '<FROZEN_RESEARCH_TERMINAL_ID>'
  profile = '<FROZEN_PROFILE_NAME_UNDER_PIPELINE_PROFILE_ROOT>'
  oos_spend_confirmed = $true
  workspace_root = $null
  idempotency_key = '<FROZEN_UNIQUE_IDEMPOTENCY_KEY_1_TO_200_CHARS>'
} | ConvertTo-Json -Compress

Invoke-RestMethod -Method Post `
  -Uri 'http://127.0.0.1:8010/candidates/<FROZEN_PUBLIC_CANDIDATE_ID>/drive' `
  -ContentType 'application/json' `
  -Body $driveBody
```

The route accepts `terminal_id`, `profile`, `oos_spend_confirmed`, optional `workspace_root`, and optional `idempotency_key`; no campaign, strategy-version, max-attempts, symbol, period, config path, or tick-pin field belongs in this request. This no-override template serializes `workspace_root` as JSON null. A non-null frozen path may replace `$null` only when manifest-authorized. A valid accepted response supplies the durable `job_id`; record it immediately. `oos_spend_confirmed: $true` is valid only after the frozen member-specific consent. A refusal never authorizes trying another terminal or changing inputs.

### Demo audit — separate audit_readonly authorization per request

```powershell
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8010/audits/run' `
  -ContentType 'application/json' `
  -Body '{"terminal_id":"<FROZEN_AUDIT_READONLY_TERMINAL_ID>","candidate_id":<FROZEN_APPROVED_CANDIDATE_ROW_ID>,"window_start_utc":"<FROZEN_UTC_START>","window_end_utc":"<FROZEN_UTC_END>"}'
```

The POST body cannot pre-bind account login or account kind. Immediately before this POST, a human must make a separate account/terminal attestation with timestamp, evidence reference, expected login/kind, terminal ID, and explicit acceptance that the request contract cannot programmatically pre-enforce that account binding. Without it, the audit is blocked.

After the result, reconcile the persisted observed account login/kind, terminal, package, baseline, window, and audit identity against the attestation and manifest. Retain an account mismatch as `BLOCKED`/inconclusive evidence; do not retry, replace the request, or claim pre-enforcement. The endpoint rejects a non-`audit_readonly` terminal before connecting and may persist an audit record; it is read-only for orders, not a read-only HTTP preview.

Runtime remains blocked pending the complete frozen authorization manifest and scoped consents.
