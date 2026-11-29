# Step 06 pilot preparation — closure report

## Status: prepared — runtime blocked pending exact authorization

**Scope:** documentation-only correction of the Step 06 runtime protocol and future observation contract. No runtime action is authorized. Step 06 stops here; do not begin Step 07 without its explicit numbered prompt.

**CWD / prerequisite:** `C:/Users/Administrator/Desktop/RTB-MT5`. `HEAD` and `origin/HEAD` were verified as `322202bb440f1460cb1c37fbd175a3fc22f651ae`. Step 05 remains ready with human disposition **A**: bounded heuristics are retained and no production method change is made.

## Initial verifier result and corrected blockers

The independent verifier initially returned **FAIL** for five documentation blockers. This correction changes only the three allowed Step 06 files:

1. The cohort route is now only durable `POST /candidates/{candidate_id}/drive`, with the exact current `DriveRequest` body fields and returned persisted job identity. Direct CLI is explicitly ineligible for the cohort.
2. The manifest now separately freezes/digests registry identity, productivity-baseline identity or explicit unavailable decision, explicit 9/10 target consent, and distinct numeric resource/run/retry/recovery/OOS budgets.
3. The second verifier correction records the actual version-1 child-CLI default and blocks any member requiring another version; unrelated `--max-attempts` remains outside `DriveRequest`.
4. Audit account safety now states the API request cannot pre-bind login/kind; it requires an immediate human account/terminal attestation and post-result reconciliation, retaining mismatches as BLOCKED/inconclusive without retry/replacement.
5. The observation contract now carries registry, productivity baseline, separate budgets/target consent, and audit preflight/reconciliation fields.

A later verifier preserved that first FAIL and returned a second **FAIL** for two remaining documentation defects: the durable child actually inherits CLI `strategy_version=1`, and the PowerShell workspace placeholder serialized a string rather than JSON null. The final correction requires version-1 manifest/readback evidence, blocks other versions, and uses `workspace_root = $null`. The verifier-created `/tmp/step06-whitespace.err` contained only its LF/CRLF warning; the parent removed that attributed temporary file and repository state was unaffected.

No source, test, configuration, active binding, scanner, database, terminal, MT5, audit, OOS, EA installation, download, environment, RDD, commit, push, or Step 07 artifact changed.

## Created documentation units

| Path | Purpose |
|---|---|
| `docs/improvement-handoff/reports/06-runtime-protocol.md` | Human-frozen durable API cohort protocol, manifest, stop rules, and API/audit templates. |
| `docs/improvement-handoff/reports/06-runtime-observation.md` | Future-only bounded output contract marked **NO OBSERVATIONS RECORDED**. |
| `docs/improvement-handoff/reports/06-pilot-preparation.md` | This corrected closure report. |

## Static source verification

Source inspection confirmed that `DriveRequest` accepts `terminal_id`, `profile`, `oos_spend_confirmed`, optional `workspace_root`, and optional `idempotency_key`; `POST /candidates/{candidate_id}/drive` admits the durable job. Admission derives strategy ID but omits `--strategy-version`; the child CLI parser's real default is `1`. The outcome projection's conclusive identity is `EvaluationIdentity(kind="oos_result", id=oos_results.id)` only when exact supervised binding validates. `POST /audits/run` requires terminal, integer candidate row ID, and a canonical non-zero/non-inverted UTC window, but its request body has no account login/kind fields.

No command was run to inspect help, execute a template, initialize/open a database, start the API, contact MT5, drive a candidate, spend OOS, run an audit, install/enable an EA, download data, run tests, or change the environment.

## Local documentation verification record

All commands below run in `C:/Users/Administrator/Desktop/RTB-MT5` and are limited to static source/markdown inspection:

| Exact command | Result |
|---|---|
| `grep -nE 'class DriveRequest|terminal_id: StrictStr|profile: StrictStr|oos_spend_confirmed: StrictBool|workspace_root: StrictStr|idempotency_key: StrictStr|@router.post\("/candidates/\{candidate_id\}/drive"' backend/src/rtb/api/routes/jobs.py` | PASS — current source exposes the documented durable route/request fields. |
| `grep -nE -- 'arguments = .*rtb.orchestrator|--strategy-version|default=1' backend/src/rtb/operator_jobs/admission.py backend/src/rtb/orchestrator/__main__.py` | PASS — admission omits `--strategy-version`; the child parser defaults it to `1`. |
| `wc -l docs/improvement-handoff/reports/06-runtime-protocol.md docs/improvement-handoff/reports/06-runtime-observation.md docs/improvement-handoff/reports/06-pilot-preparation.md` | PASS at the final Step 06 correction checkpoint — 112, 76, and 73 lines respectively; each was below 400. Later Step 07 attribution edits change only this preparation report. |
| `git diff --check -- docs/improvement-handoff/reports/06-runtime-protocol.md docs/improvement-handoff/reports/06-runtime-observation.md docs/improvement-handoff/reports/06-pilot-preparation.md` | PASS — no tracked-diff whitespace error. |
| `for file in docs/improvement-handoff/reports/06-runtime-protocol.md docs/improvement-handoff/reports/06-runtime-observation.md docs/improvement-handoff/reports/06-pilot-preparation.md; do git diff --no-index --check /dev/null "$file"; test $? -eq 1 || exit $?; done` | Expected exit `1` per new file because `--no-index` reports a file difference; emitted only LF-to-CRLF working-copy warnings, not whitespace diagnostics. |
| `for file in docs/improvement-handoff/reports/06-runtime-protocol.md docs/improvement-handoff/reports/06-runtime-observation.md docs/improvement-handoff/reports/06-pilot-preparation.md; do if grep -nE '[[:blank:]]+$' "$file"; then exit 1; fi; done` | PASS — no trailing whitespace. |
| Markdown readback of all three files | PASS — completed after correction. |

## Second historical verifier FAIL and correction

After the initial five-blocker correction, the next verifier returned **FAIL** for two remaining documentation defects: (1) the protocol incorrectly said strategy version was candidate-derived/no default inherited, although durable admission omits `--strategy-version` and the child CLI defaults to `1`; and (2) the PowerShell no-override template serialized an `OR_NULL` placeholder string instead of JSON null. The correction requires `expected_strategy_version = 1`, matching candidate/package evidence, blocks every other version, and uses `workspace_root = $null` unless a manifest-authorized non-null path replaces it.

That verifier also reported `/tmp/step06-whitespace.err`. Exact provenance was confirmed: it was verifier-owned, contained only the LF/CRLF warning, and the parent removed it. The repository was unaffected. No repository temporary file was created or used by the correction.

## Final independent static verification

The final independent static verification **PASSED** after both documented correction rounds. Against published base `322202bb440f1460cb1c37fbd175a3fc22f651ae`, it read the three documents and current source contracts, confirmed the durable API route/body, supervised OOS binding, inherited strategy version 1, `$null` workspace handling, complete manifest, account-attestation limitation, and absence of observations. At that checkpoint it observed exactly the three Step 06 documents at 112, 76, and 73 lines.

The verifier used read-only `git status`/`rev-parse`/`ls-files`, direct source `grep`, `wc -l`, `git diff --check`, and one `git diff --no-index --check /dev/null <file>` per document. Tracked checks were clean; each standalone check returned the expected content-difference exit 1 with only LF/CRLF warnings and no whitespace diagnostic. It ran no template, Python command, test, database, API, MT5, audit, OOS, installation, download, scanner, RDD, commit, or push.

Both earlier FAIL results remain historical; neither is restated as a pass. This final PASS establishes **preparation completed** only. Runtime remains **not authorized / not executed** and has no pilot, productivity, 9/10, audit, or demo observation.

## Runtime blockers and human authorizations

Runtime remains blocked until a human freezes: existing database and registry identities; ten non-replaceable campaign/candidate members; exact terminal/profile/workspace/profile-dataset-tick pins; API idempotency keys; distinct numeric budgets; cohort window; member-scoped OOS consents; productivity baseline identity or explicit unavailable decision; explicit target consent; human demo installation/enabling consent; and every audit's scoped authorization, account/terminal attestation, expected account, package, baseline, threshold, and window.

Those values cannot be derived here without prohibited operational access and were not invented. `DATA-COVERAGE.md` is terminal/broker/build-specific historical context, not runtime authorization.

## Operational versus statistical boundary

The proposed **9/10 explained completions without unexpected rescue** remains a human-approved operational target only—not a quota, acceptance criterion, statistical confidence claim, or profitability claim. Productivity remains unique valid OOS identities per whole cohort wall-clock hour, with waits, retries, failures, losses, recoveries, and interventions in the denominator; inconclusive outcomes are excluded only from the numerator.

Disposition A remains unchanged: Wald/DSR-related outputs are bounded non-calibrated heuristics and non-gating search-cost context. This documentation neither resolves their limitations nor authorizes a method change.

## Rollback and next boundary

Rollback is non-destructive review/edit limited to these three Step 06 documentation files. No operational or evidence rollback exists because none was created. Runtime observations remain pending explicit authorization of the frozen protocol; a later prompt, including Step 07, does not authorize a drive, audit, OOS spend, EA installation, or terminal action.
