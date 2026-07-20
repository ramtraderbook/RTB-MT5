# Tasks: Phase 4 — Campaign State Machine + OOS Write-Once Lock

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~1800-2400 (new package + repos + migration + exhaustive/trigger tests) |
| 400-line budget risk | High |
| Chained PRs recommended | Yes |
| Suggested split | PR1 migration+repos -> PR2 state machine+limits -> PR3 OOS lock+service -> PR4 integration |
| Delivery strategy | auto-chain |
| Chain strategy | feature-branch-chain |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Migration 002 + campaign repos, all trigger proofs green | PR1 (base: tracker) | `pytest backend/tests/test_storage_campaigns.py -v` | `:memory:` sqlite, no MT5 | Revert schema.py migration append + campaigns.py |
| 2 | State machine, limits, exhaustive matrix | PR2 (base: PR1) | `pytest backend/tests/test_campaign_machine.py backend/tests/test_campaign_limits.py -v` | `:memory:` sqlite | Revert rtb/campaign/{states,machine,limits,errors}.py |
| 3 | OOS one-look service, restart-proof | PR3 (base: PR2) | `pytest backend/tests/test_campaign_service.py -v` | temp-file sqlite, reopen connection | Revert rtb/campaign/service.py |
| 4 | Tester wiring, window immutability, e2e | PR4 (base: PR3) | `pytest backend/tests/test_campaign_integration.py -v` | full flow, `:memory:` sqlite | Revert integration test + wiring calls only |

## Phase 1: Migration Foundation (spec: oos-write-once-lock)

- [x] 1.1 RED: `test_storage_campaigns.py` — raw-SQL proofs: UPDATE/DELETE on `oos_results` row raises `sqlite3.IntegrityError`; 2nd insert same `campaign_id` raises; candidate INSERT after campaign OOS row exists raises; UPDATE of non-`state` candidate column after own OOS row raises; candidate `state` regression to pre-OOS state raises; `transition_log` UPDATE/DELETE raises. Confirmed genuinely RED first: `ModuleNotFoundError: No module named 'rtb.storage.campaigns'` at collection.
- [x] 1.2 GREEN: append migration 002 in `rtb/storage/schema.py` (`user_version` 1->2, additive only): STRICT tables `campaigns`, `candidates`, `oos_results` (UNIQUE `campaign_id`), `transition_log` (append-only) with CHECK-constrained state enums, all triggers from 1.1.
- [x] 1.3 GREEN: migration idempotence + downgrade-refusal test; verify Phase 1-3 tables/data untouched after migration.

## Phase 2: Storage Repositories (spec: campaign-state-machine, campaign-limits)

- [x] 2.1 RED: `CampaignRepository.create` rejects missing/zero/non-positive limit (`MissingLimitsError`), no row persisted.
- [x] 2.2 GREEN: `rtb/storage/campaigns.py` — `CampaignRepository`, `CandidateRepository`, `OOSResultRepository`, `TransitionLogRepository`; windows set once at creation, reject mutation of existing campaign windows/limits (no update method exists for either — immutable by omission).
- [x] 2.3 RED->GREEN: `OOSResultRepository.locked(campaign_id)` derives lock purely from row existence (no cached flag); test opens a **fresh connection** after insert and asserts lock still true.

## Phase 3: State Machine Core (spec: campaign-state-machine)

- [x] 3.1 `rtb/campaign/states.py` — frozen `Mapping[State, frozenset[State]]`; 12 candidate states, 3 campaign states (ACTIVE/CAMPAIGN_REJECTED/COMPLETED, OOS_CLOSED derived).
- [x] 3.2 RED: exhaustive state x state matrix in `test_campaign_machine.py` — every legal edge from design succeeds; every other pair + terminal-state source rejected, no mutation.
- [x] 3.3 GREEN: `rtb/campaign/machine.py::transition()` fail-closed, guard order: campaign ACTIVE -> OOS lock -> limits -> table lookup; absent entry raises `IllegalTransitionError`.
- [x] 3.4 RED->GREEN: determinism test — identical `(state, event, now_utc)` repeated N times yields identical result; no wall-clock reads inside decision logic.
- [x] 3.5 `rtb/campaign/errors.py` — `IllegalTransitionError`, `CampaignClosedError`, `OOSWriteOnceViolationError`, `MissingLimitsError`, `CampaignLimitExceededError`.

## Phase 4: Campaign Limits (spec: campaign-limits)

- [x] 4.1 `rtb/campaign/limits.py` — `CampaignLimits` frozen dataclass, 6 required fields, no defaults.
- [x] 4.2 RED: one boundary test per limit (candidates, generations, opt passes, runtime, parameter_count, complexity_score) in `test_campaign_limits.py`.
- [x] 4.3 GREEN: wire checks at candidate creation, ->OPTIMIZED, and every service entry (runtime vs injected `now_utc`); first violation -> same transaction: campaign `CAMPAIGN_REJECTED` + `transition_log` row `reason='limit:<name>'` + raise `CampaignLimitExceededError`.
- [x] 4.4 Pin open question: `complexity_score` is caller-supplied in Phase 4 (ceiling check only vs `max_strategy_complexity_score`); scoring formula deferred to Phase 5 — note in `limits.py` docstring.

## Phase 5: OOS Write-Once Service (spec: oos-write-once-lock)

- [x] 5.1 RED: `test_campaign_service.py` — re-optimize/re-parameterize an OOS-evaluated candidate raises `OOSWriteOnceViolationError`; generation request after an `oos_results` row exists raises `CampaignClosedError` regardless of pass/fail.
- [x] 5.2 GREEN: `rtb/campaign/service.py::record_oos_result()` — one transaction: insert `oos_results` + candidate transition (pass -> `OUT_OF_SAMPLE_PASSED`, fail -> `CANDIDATE_REJECTED` + campaign `CAMPAIGN_REJECTED`); generation/optimization referencing the locked-OOS window rejected.
- [x] 5.3 RED->GREEN: restart-proof test — record OOS, close connection, reopen a fresh one, assert generation and 2nd evaluation still refused (DB-derived, no in-memory flag anywhere in the package).

## Phase 6: Integration

- [x] 6.1 Wire `rtb.tester.report.BacktestReport` as sole source for the `BACKTESTED` transition; assert no second execution path exists.
- [x] 6.2 `test_campaign_integration.py` — full happy path IDEA -> ... -> `APPROVED_FOR_DEMO`; one `CAMPAIGN_REJECTED` via limit hit; one via OOS fail; assert single-transaction audit trail in `transition_log`.
