# Design: Complete Professional Approval Orchestration

## Technical Approach

`run_candidate_pipeline()` remains the sole driver and `freeze_approved_package()` remains approval authority. PR4a adds one immutable causal-authority declaration, one attested diagnostic execution, and one shared authenticated precondition. Missing authority, drift, ambiguous server time, or uncertain execution remains `INCONCLUSIVE` before OOS. Legacy unprofiled campaigns retain their existing path.

## Architecture Decisions

| Topic | Choice | Rationale / rejected alternative |
|---|---|---|
| Profile identities | Add a deterministic `ExecutionProfileProjection`: validate the bound canonical schema-v2 envelope, extract every `value`, force runtime `schema_version=1`, construct `TesterExecutionProfile`, and retain both `campaign_profile_sha256` and `runtime_profile_sha256`. | The envelope hash covers provenance while receipts intentionally hash executable values. Comparing unlike hashes or discarding either identity is unsound. |
| Causal authority | Before candidate execution, the MCP authoring/mint boundary appends one `candidate_causal_authorities` row. Its exact canonical, domain/schema-tagged bytes cover campaign, candidate, design, code, both profile hashes, IANA timezone, and ordered `(indicator,timeframe,required_warmup_bars)` entries; `causal_authority_sha256` hashes those bytes. Updates/deletes are forbidden. | The driver cannot infer dependencies, warm-up, or timezone. Existing candidates without this declaration are not backfilled and remain inconclusive. |
| Runtime observations | Diagnostic instrumentation emits each dependency's actual source-open, source-close, availability, decision server-time, and available warm-up count. Conversion uses the pinned `zoneinfo.ZoneInfo` key; nonexistent or ambiguous local instants fail. | Subtracting timeframe seconds from `bar_time`, appending `Z`, or using one global warm-up count invents evidence across gaps/DST. |
| Single execution | `run_attested_diagnostic()` owns one claim/spawn/commit. Reservation binds attempt/reservation, campaign/candidate/design/code, both profile hashes, authority digest, parameters, period, and UTC window. Receipt echoes reservation/authority digests and attests terminal, dataset, report digest, actual parameters/period/window. Signed outcome binds attempt/reservation/receipt identities plus authority/report/log digests. Signed causal envelope binds every preceding identity and digest. | Omitting an axis permits cross-run substitution or authority relabelling. |
| Replay | A byte-identical committed attempt is verified and reused. An unclaimed reservation may execute once; any claimed-but-uncommitted attempt requires explicit recovery and never redispatches. Causal authority/evidence are append-once. | Automatic claim takeover cannot prove the original process stopped. |
| Gates | Both OOS writer and freeze call `require_oos_causality_precondition()`. It canonical-rehashes authority bytes and exact-matches every listed attempt/reservation/receipt, report/log, campaign/candidate/design/code, profile, terminal, dataset, parameter, period, window, and authority binding across receipt, signed outcome, and signed envelope. | Umbrella checks hide omitted axes; duplicated checks drift. |

## Data Flow

```text
schema-v2 profile -> deterministic runtime projection
author/mint -> canonical authority bytes + causal_authority_sha256
driver -> digest-bound reservation/claim -> MT5 -> report + log + receipt -> signed commit
       -> derive/sign causal envelope -> shared precondition -> OOS writer
       -> true WFO/professional summary -> same precondition -> freeze
```

## Interfaces and Files

| File | Change |
|---|---|
| `storage/schema.py`, `storage/campaigns.py` | Migration and append/read validation for causal authority; profile projection. |
| `causality/models.py`, `causality/storage.py` | Per-dependency warm-up, dual profile hashes, v2 envelope, exact shared precondition. |
| `tester/backtest.py`, `flow/adapters.py`, diagnostic MQL/logger contract | Atomic attested diagnostic bundle and explicit runtime timestamps/counts. |
| `orchestrator/professional.py`, `orchestrator/models.py` | Sole receipt-bound producer; no timestamp/warm-up inference. |
| `orchestrator/__main__.py`, `orchestrator/driver.py`, `campaign/service.py`, `campaign/approval_gate.py` | Production composition and identical OOS/freeze enforcement. |

## Three PR4a Slices

1. **PR4a.1, authority/projection (<=400 lines):** migration, immutable repository, dual-hash projection, RED drift/absence/DST cases. Autonomous result: authority can be persisted and verified but cannot authorize PASS.
2. **PR4a.2, attested producer (<=400 lines):** explicit diagnostic contract, single execution bundle, causal v2 derivation, replay/crash RED cases. Autonomous result: producer persists authority-bound evidence; gates remain closed unless fully valid.
3. **PR4a.3, production wiring (<=400 lines):** composition-root dependencies plus shared OOS/freeze call sites and end-to-end fake-boundary tests. Autonomous result: standard driver can reach the existing gate honestly. Each slice targets main, is independently revertible, and preserves prior append-only rows.

## Testing and Threat Matrix

Unit tests substitute every decisive axis listed above at each applicable receipt/outcome/envelope/gate binding; none may PASS. They also cover projection, authority rehashing, manifests, warm-up, IANA/DST refusal, and signatures. Integration tests cover one spawn, correlation, replay, claimed-crash refusal, direct gate bypass, and root wiring. Process integration is applicable: only the registered research executable inside its owned Job may run; foreign PID, concurrent lease, spawn failure, timeout, crash, or ownership gap fails without signalling foreign processes. Documentation-like paths, Git selection, commit state, push state, and PR commands are N/A because no classifier or VCS automation changes.

## Migration / Rollout

Additive migration only; no historical backfill or deletion. Roll out the three stacked-to-main slices above. PR4b then persists and resumes true WFO using the same attempt and replay rules.

## Open Questions

None.
