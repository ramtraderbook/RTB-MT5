# Step 06 runtime observation contract

> ## NO OBSERVATIONS RECORDED
>
> Step 06 did not authorize or execute runtime work. This is the future-only output contract; it contains no values, results, inferred identities, or completion claims.

## Scope

Only a later explicitly authorized execution of the frozen runtime protocol may append an observation artifact in this shape. Raw jobs, OOS evidence, and audit rows remain authoritative. Missing, unknown, and unreconcilable facts remain explicit; process state never becomes a research conclusion by inference.

## Top-level record

| Field | Required content / missing-value rule |
|---|---|
| `schema_version`, `protocol_id`, `protocol_version`, `prepared_from_commit` | Frozen identity, including `322202bb440f1460cb1c37fbd175a3fc22f651ae`; absent is `not_observable`. |
| `database_identity`, `registry_identity` | Frozen database and registry path/digest/terminal declarations; a mismatch stops observation. |
| `cohort_window` | Frozen start/end and actual terminal stop if any; never synthesize timestamps. |
| `resource_budgets` | Separate frozen numeric limits and consumed values for cohort hours, admitted jobs, per-member runs, idempotency attempts, retries, recoveries, queue/wait hours, interventions, and OOS spends. |
| `productivity_baseline` | Frozen comparable identity/digest or explicit `unavailable` decision/reason. |
| `target_consent` | Approver, timestamp, scope, and decision for the proposed 9/10 operational target; absent means target unavailable. |
| `consents` | OOS, demo-install/enable, and per-audit scoped authorization references; missing is never implicit consent. |
| `observation_status` | `not_started`, `active`, `completed`, `stopped`, or `inconclusive`; never infer `completed` from a job. |
| `reconciliation`, `limitations` | Sources checked, result/conflicts, and non-claims. Use `not_performed`, `missing`, `unknown`, `unavailable`, or `not_applicable` plus a reason. |

## Cohort member table

One retained row exists for each of ten predeclared members. No unfavorable outcome permits replacement.

| Field | Type / meaning |
|---|---|
| `member_ordinal`, `campaign_public_id`, `campaign_row_id`, `candidate_public_id`, `candidate_row_id` | Frozen subject identity. |
| `registry_identity`, `terminal_id`, `profile_name`, `profile_digest`, `workspace_root_identity` | Frozen durable API admission context. |
| `expected_strategy_id`, `expected_strategy_version`, `candidate_strategy_readback`, `package_strategy_version_readback` | Preflight/readback result. `expected_strategy_version` is exactly `1`: durable admission derives strategy ID but omits `--strategy-version`, so the child CLI uses its real default `1`. Any other expected version is `blocked_before_request`. |
| `execution_profile_id`, `execution_profile_digest`, `dataset_snapshot_digest`, `tick_pin_identity` | Frozen professional/dataset context. |
| `api_route`, `request_idempotency_key`, `workspace_root_value`, `job_id`, `job_kind`, `job_state`, `recovery_lineage` | Durable admission and persisted execution identity. The no-override request records `workspace_root_value: null`; a non-null path requires manifest authorization. |
| `created_at_utc`, `started_at_utc`, `finished_at_utc`, `waits`, `retries`, `recoveries` | Persisted timings and ordered activity with authorization references. |
| `execution_outcome`, `research_outcome`, `failure_included`, `inconclusive_reason` | `active`/`completed`/`failed`/`lost`/`unknown`; `oos_passed`/`oos_failed`/`unknown`; include every refused/failed/lost/inconclusive/unknown case. |
| `interventions`, `unexpected_rescue` | Ordered expected/unexpected actions; `unknown` cannot count as no rescue. |
| `numerator_eligible`, `denominator_contribution_hours` | Exact identity gate and whole elapsed contribution, including queue/waits/retries/failures/losses/interventions. |

## Evaluation identity and aggregate

A conclusive record contains exactly this database-local identity, plus frozen subject/protocol binding:

```json
{
  "evaluation_identity": {"kind": "oos_result", "id": "<positive integer oos_results.id>"},
  "bound_campaign": {"public_id": "<frozen>", "row_id": "<frozen>"},
  "bound_candidate": {"public_id": "<frozen>", "row_id": "<frozen>"},
  "protocol": {"id": "<frozen>", "version": "<frozen>"}
}
```

This is an illustration, not an observation. A missing/conflicting/invalid/unbound OOS row has `evaluation_identity: null`, `research_outcome: "unknown"`, and `numerator_eligible: false`.

| Aggregate field | Rule |
|---|---|
| `unique_conclusive_evaluations` | Unique valid OOS identities for passed or failed OOS rows only. |
| `elapsed_wall_clock_hours` | Entire frozen cohort interval through its declared stop, including all waits/retries/recoveries/interventions and outcomes. |
| `productivity_per_hour` | Unique conclusive identities divided by elapsed wall-clock hours; unavailable for zero/unknown elapsed time. |
| `admitted_job_completion` | Process measure, separate from productivity. |
| `explained_completions_without_unexpected_rescue` | Operational count only, reported only when target consent approves it; never a quota, acceptance criterion, confidence statement, or profitability evidence. |
| `inconclusive_count`, `failed_count`, `lost_count`, `refused_count`, `unknown_count` | Included, never post-hoc exclusions. |
| `baseline_comparison` | Comparison to the frozen productivity baseline, or explicit unavailable result/reason. |

## Audit records and account limitation

Each audit is separate from the cohort and records: approved package ID/digest, integer candidate row ID, audit-readonly terminal, canonical window, active baseline `backtest_id`, threshold-config identity, scoped audit consent, and returned audit result ID/hash/verdict/persistence status.

It also records an **immediate pre-POST human account/terminal attestation**: timestamp, evidence reference, terminal ID, expected login/kind, actor, and explicit acceptance that `/audits/run` cannot programmatically pre-bind account login/kind. Missing attestation means `audit_status: blocked_before_request`.

After a result, `account_reconciliation` compares observed persisted login/kind and terminal with that attestation and the manifest. A mismatch is retained as `BLOCKED`/inconclusive, with its evidence reference. It is never retried, replaced, or relabelled as programmatically pre-enforced. `PASS`, `FAIL`, and `BLOCKED` remain audit outcomes and imply no order action.

## Limitations

The observation must state that it does not establish profitability, market realism beyond the frozen run, economic validity, calibrated confidence, independence, causation for a failure, or permission for another run. It must state every runtime stop and every unavailable baseline/consent/budget/reconciliation fact.
