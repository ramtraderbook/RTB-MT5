# Prove broker-grid price identity without binary equality

Status: source correction complete and independently verified. A later separately authorized native run confirmed the observed pending-order path; position-management and full strategy acceptance remain pending. See `xauusd-h1-bb-atr-price-native.md`.

## Boundary

The operator explicitly approved correcting and verifying kernel price identity with deterministic tests and independent review, **without another backtest**. This grants no MT5/MetaEditor/Doctor/SDK execution, profile capture, campaign, runner, trading, publication or renewal of any consumed authority. The earlier two Model1 executions are spent; their absolute deadline remains unchanged.

Preserve the EA, its nine parameters, USD50 nominal risk per operation, declared price-normalization policy, all frozen missions and journals, the verified expiry correction and genuine UNKNOWN protections. Do not clear uncertainty, repair old intents or change economic gates. No commit/stage/push/merge requested.

## Observed defect and evidence limit

The frozen confirmation rejected live ticket 7 because `ORDER_PRICE_OPEN` was `1776.8699999999999`, while the request retained `1776.8700000000001`: exactly one binary64 ULP. The current baseline kernel SHA is `9883a1c9c70616aab3580e9bc9d57eada13b69d2c582db1394676e586521dd21`.

The recorded profile provides point/digits, not an actual native trade-tick-size value. Tests using tick 0.01 are conditional fixtures, not new terminal observations. Future runtime code must read and validate `SYMBOL_TRADE_TICK_SIZE` for the context symbol; no point/digits/default-tick substitution.

## Price identity contract

- Entry, SL and positive TP must each prove membership in the same integer trade-tick cell for observed and requested values. Preserve exact zero-only optional TP and zero stop-limit sentinel behavior. Do not move a price or accept another legitimate cell.
- Use the existing pending admission grid tolerance (`tick * 1e-7`), not a new absolute epsilon or slippage allowance. Charge binary64 division/reconstruction uncertainty against that existing tolerance; fail closed when grid membership cannot be certified.
- A simple quotient cap is insufficient: a read-only independent Fraction oracle found a half-cell that aliases to the same binary64 value below 2^52. Even lower caps alone can hide exact ratio errors greater than the existing tolerance.
- Prefer a quotient-space certificate: finite normal positive price/tick; finite quotient and representable positive integer index; residual plus a conservative, documented arithmetic-roundoff bound must fit the existing dimensionless 1e-7 tolerance. Reject underflow/overflow, ambiguous precision, half-cells, off-grid values and neighboring cells. Verify the certificate against exact Fraction/Decimal oracles, not only duplicate floating arithmetic.
- Use the **same certified membership** before dispatch and during live/history readback, preventing accepted orders from entering an unsupported verification domain. A new checked tick-size metadata read during order observation is an explicit code change, not an observational-only no-query claim.
- Keep magic/symbol/side/setup/expiry/filling/getter/deal/nonlive/volume checks, terminal-volume correction, journal transitions and uncertainty blocking unchanged. Existing outgoing request-to-request equality is not broker readback and stays exact.

## Tasks

- [x] PI1 — Complete as a source-only, uncommitted work unit (no commit requested): implement the narrow checked grid-price contract with meaningful regression RED/GREEN, exact baseline-delta/source-query checks and focused self-verification. Tests must exercise production arithmetic through a bounded, checked evaluator rather than claim a Python model executes MQL.
- [x] PI2 — Complete: independently execute focused tests, lint and scoped diff checks; challenge numerical safety with exact oracles and verify the actual metadata failure path, same predispatch/readback contract, untouched safety/expiry semantics and frozen artifacts. Apply only bounded verified corrections if necessary.
- [x] PI3 — Complete (uncommitted; no delivery requested): record final code identity and evidence; reconcile EX5 and deferred native acceptance. Report skipped native compilation/execution, unchanged 0/30 historical gate, and no economic or strategy approval.

## Review scope

Intended source/test surfaces: `backend/mql5/kernel/TradeManagement.mqh`, `backend/tests/test_flow_kernel_price_identity.py`, `backend/tests/test_flow_kernel_pending_observation.py`, and only necessary contract assertions in `backend/tests/test_flow_kernel_pending_execution.py`. No EA/declaration/profile/storage changes. Keep the meaningful unit reviewable; preserve the original kernel hash bridge by explicitly reversing only named authorized deltas, not changing opaque pins.

## Implementation evidence

- Writer observed RED: 27 failures against the original missing helpers/metadata/strict equality; final GREEN: 236 focused tests across seven modules. Scoped Ruff and diff checks passed after fixing a line-length issue and test-evaluator defects; seven pytest invocations total. No native compilation or execution occurred.
- Pure certificate: normal finite positive inputs, finite quotient and representable positive index; residual plus conservative `2 * DBL_EPSILON * max(q, index)` arithmetic budget must be strictly less than the established dimensionless `1e-7` grid tolerance. Unsafe precision fails before dispatch and during readback.
- Exactly one new checked actual tick query during order observation, no point/digits fallback. Diagnostics include the already-read tick. Positive entry/SL/TP share identity; zero TP and stop-limit sentinels stay exact. Volume and all other identity/history/expiry/UNKNOWN checks remain unchanged.
- Kernel SHA-256: `ee82f13a48b183ee38b3f518cd022e4fb8d718778bcacb7135357131af2dc849`; new identity-test SHA: `c9c62a434cce7c6e815295f15fe66c67e8467a3c234604163cfc75f158cc7735`; observation-test SHA: `0514191e0f6172066c5e082fa996c111bd69da46318ec6f72433c60ef850025b`.
- Named inverse deltas restore baseline `9883a1c9…`; original observer erasure and expiry inverse still restore `f326a502…`. This is code-delta evidence, not MQL/runtime evidence.
- Native ASSESS is unassessable because unrelated untracked enumeration exceeds the 8 MiB limit (316,860 entries). RDD remains off; a separate independent verifier is mandatory, with no global cleanup.

## Independent verification

- Verdict: **PASS, source-only**; no severe source or policy defect. Kernel hash remains `ee82f13a48b183ee38b3f518cd022e4fb8d718778bcacb7135357131af2dc849`.
- Independent pytest: **257 passed**, twice, with `-B -p no:cacheprovider`, across price identity, observation, pending execution/expiry/orders, arithmetic, close-all, TP normalization and layout. This is a different module selection from the writer's 236-test command; neither is a full-suite claim. Scoped Ruff `--no-cache` and four-surface diff checks passed.
- Independent production-extracted arithmetic oracle: **16,000 fixed-seed cases**, 4,174 accepted and 11,826 rejected; no exact Fraction grid-membership/index violations. Adversarial high-quotient/half-cell cases, neighboring ticks and invalid inputs refused. A newly executed retrospective baseline run had 30 expected failures (27 missing-helper plus three source-contract checks); this is not a claim about the writer's historical RED execution.
- Numerical review confirms the conservative budget exceeds division error and addition-rounding uncertainty; near-integer subtraction satisfies Sterbenz. Finite positive normal inputs and representable index checks prevent unprovable precision being treated as equality. This proves the source arithmetic contract, not MQL execution or SDK fault injection.
- Source review confirms one checked actual tick read per order observation, same membership before reservation/send and in readback, no point/digits fallback, checked getter short-circuiting, exact optional-zero sentinels, unchanged nonprice/volume/expiry/UNKNOWN logic and unchanged other SDK query order. Exact named inverse deltas restore both prior kernel hashes.
- Isolated header delta versus frozen confirmation: **41 additions / 5 deletions**; new test module 214 lines. `test_flow_kernel_pending_execution.py` is unchanged from HEAD.
- Both canonical and observational EA hashes, corrected declaration hash and **all 16 frozen confirmation inputs** independently matched. Preservation evidence is scoped, not a blanket workspace claim.

## Resolved input-identity incident

The parent initially paired the historical mission-pipeline hash with the wrong repository path. The frozen manifest binds **mission-relative** `config/pipeline.json`, whose exact file under `backend/var/missions/20261016-xauusd-h1-bb-atr-expiry-confirm-001/` still hashes to `3306b88e…`. Root `config/pipeline-gbpjpy-h1-r2-breakout.json` is a different template and currently hashes to `3960f688…`. No restoration, repinning or native action occurred. The root path is absent from commit `0b57f583…`, so its historical byte equality is unverified; neither whole-workspace preservation nor new drift is inferred from that limitation.

## Native and delivery limits

The code-only work unit performed no native compilation, SDK execution/fault injection, profile capture, backtest or runner. Later, under a **separate explicit** 14:28:20.627–15:58:20.627Z authority, kernel 59403b… (pure metadata-observer augmentation erasing exactly to ee82) was compiled and run once. Independent native evidence confirms actual first checked trade tick size 0.01, 16 accepted pending orders, 12 expiries, four Friday cancellations, Monday rearming and zero UNCERTAIN/outstanding intents. Successful raw binary price pairs were not printed; full staged binary digest is unavailable after cleanup and raw compiler warning counts remain unverified. This is pending-path confirmation, not proof of every EA behavior. Zero fills leave position close/BE/trailing unexercised. Smoke **0/30 remains failed**, with no semantic verification, minting, library publication or economic approval. Original old 2/2 authority and UNCERTAIN journals remain untouched; the new grant used 1/2 with the conditional second unused because no defect was demonstrated. RDD remains off/unmanaged. See the separate native task document for exact evidence; no staging or commit was requested or performed.

## Initial evidence

- Read-only exploration located exact broker entry/SL/TP comparisons in `RtbPending_Order`; context has no cached trade tick; `RtbPending_ValidRequest` already reads the actual metadata.
- The precision challenge executed two pure-stdlib scripts only; no source or native changes. It supplied a reproducible half-cell counterexample near 2^52 and demonstrated why a roundoff certificate is necessary.
- Branch `feat/xauusd-h1-bb-atr-kernel-support`; HEAD `0b57f5835f035190cc009a534fb201221cc806ff`; baseline kernel hash rechecked. Existing unrelated changes preserved.
