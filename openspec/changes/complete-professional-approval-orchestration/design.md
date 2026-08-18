# Design: Complete Professional Approval Orchestration

## Technical Approach

`run_candidate_pipeline()` remains driver; `freeze_approved_package()` remains approval authority. PR4a adds immutable causal authority, one same-spawn diagnostic, and one authenticated precondition. Missing, drifted, ambiguous-time, or incomplete evidence is pre-OOS `INCONCLUSIVE`; gates remain strict.

## Decisions

| Topic | Choice and rationale |
|---|---|
| Profile identities | `ExecutionProfileProjection` validates canonical schema-v2 provenance, extracts every `value`, constructs schema-v1 `TesterExecutionProfile`, and preserves `campaign_profile_sha256` and `runtime_profile_sha256`. Unlike hashes cannot substitute; provenance remains. |
| Causal authority | Author/mint persists immutable domain/schema-tagged bytes covering campaign/candidate/design/code, both profile hashes, IANA timezone, and ordered `(indicator,timeframe,required_warmup_bars)`. `causal_authority_sha256` hashes exactly them; backfill/inference is forbidden. |
| Sole execution owner | `run_attested_diagnostic()` alone reserves/claims/spawns/commits. A ledger-free primitive stages immutable EX5, launches once, observes, and returns report/receipt facts. Compatible `run_attested_backtest()` owns its surrounding lifecycle. The real adapter snapshots logs, invokes once, attributes that append/rewrite, and returns same-spawn report, canonical log bundle, and decisive receipt. |
| In-band authority | The kernel emits canonical domain/schema-tagged `START`/`END` bound to attempt/reservation. MQL5 read-only `input` values reinitialize before `OnInit`; `START` records actual inputs, `_Symbol`/`_Period`, `TerminalInfo*`, `AccountInfo*`, `SymbolInfo*`, and sessions. Observed fields never echo requests. |
| Dataset/model proof | Pre/post snapshots remain provenance pins, not consumption proof. Hash input is exact bytes `RTBTICK` (`52 54 42 54 49 43 4B`), NUL `00`, schema uint32 BE `00000001`, then one fixed record per delivered `OnTick`, preserving order and duplicates: tag `01`; `time` signed int64 BE; `time_msc` signed int64 BE; raw IEEE-754 binary64 bits BE for bid, ask, last; volume unsigned uint64 BE; raw binary64 bits BE for `volume_real`; flags unsigned uint32 BE. MQL uses a double/ulong union; Python uses binary64 packing/bit reinterpretation over pinned `CopyTicksRange`. No division, rounding, locale text, point/digits conversion, null, omission, or native byte order is allowed. Missing/non-finite double, out-of-range integer, negative `time_msc`, `time != floor(time_msc/1000)`, invalid flags, or failed bit reinterpretation refuses; finite bit patterns including -0/+0 are preserved. SHA-256 covers the exact header plus records; `END` binds digest and unsigned uint64 count. Decisive `Model=4` requires frozen Model 4 plus exact independent count/digest equality; INI alone never attests it. |
| Causal observations/time | `END` also carries per-dependency source-open/source-close, availability, decision server time, and available warm-up. The pinned IANA zone converts server-local instants; nonexistent or ambiguous DST instants refuse. Subtracting timeframe seconds, appending `Z`, or using global warm-up is forbidden. |
| Bindings | Reservation binds attempt/reservation, campaign/candidate/design/code, both profile hashes, authority digest, parameters, period, and UTC window. Receipt binds reservation/authority, terminal, dataset pins and delivered-stream digest/count, report digest, actual inputs/period/window, and frame digest. Signed outcome binds attempt/reservation/receipt plus authority/report/log/frame identities. Signed causal envelope binds all preceding identities and digests. |
| Crash/replay/gates | Pre-spawn refusal requires exact authority, ownership, unclaimed reservation, and no foreign/concurrent terminal. Claimed-but-uncommitted never redispatches. Exact committed replay canonical-rehashes persisted evidence and performs zero spawn. OOS writer and freeze call the identical `require_oos_causality_precondition()`, which exact-matches and rehashes every binding above. |

## Flow and Ownership

```text
schema-v2 profile -> projection + two hashes -> immutable causal authority
professional owner -> reserve/claim -> atomic adapter -> ledger-free one spawn
  -> START -> OnTick digest -> END -> report + attributed log + receipt -> commit
  -> signed causal envelope -> shared precondition -> OOS -> same check -> freeze
```

## PR4a-3 Stacked Slices

1. **3a, execution seam (<=400 authored lines):** ledger-free primitive, compatibility wrapper, one-spawn/zero-replay/crash RED tests; autonomous API extraction targeting main.
2. **3b, in-band observer (<=400):** canonical START/END protocol, tick canonicalizer, Python expected digest, environment/DST and frame-substitution RED tests; autonomous decisive receipt producer targeting main.
3. **3c, composition/gates (<=400):** production adapter and dependency wiring in `models.py`, `__main__.py`, `driver.py`; identical OOS/freeze precondition and end-to-end replay/bypass RED tests targeting main.

## Threat Matrix and Validation

| Threat | Required response |
|---|---|
| Foreign PID, concurrent lease, ownership gap | Refuse before spawn; never signal foreign processes. |
| Timeout, crash, spawn failure | Leave claimed evidence non-replayable; no commit/envelope. |
| Missing, duplicate, reordered, noncanonical START/END; attempt/reservation substitution | `INCONCLUSIVE`; no receipt commit. |
| Report/log truncation or substitution | Digest/correlation mismatch; `INCONCLUSIVE`. |
| Tick omission, duplicate/order/substitution drift (including `volume_real` only), cache drift, requested/observed environment drift | Independent count/digest or exact-field mismatch; `INCONCLUSIVE`. Golden-byte, width/signedness, endian, -0, nonfinite-refusal, duplicate/order, and `volume_real`-substitution RED cases are mandatory. |
| Any decisive-axis substitution in receipt/outcome/envelope/OOS/freeze | RED test; shared precondition rejects. |

Process integration is applicable and tested through the registered research executable and owned Job. Documentation-like paths and Git/commit/push/PR classifiers are N/A: no VCS automation changes.

## Rollout / Open Questions

Additive migration only; no historical mutation. The official MQL5 input/runtime/session/tick and SHA-256 APIs, plus MT5 `CopyTicksRange`, provide the selected same-spawn authority. No authority question remains; PR4b later reuses these attempt/replay rules for true WFO.
