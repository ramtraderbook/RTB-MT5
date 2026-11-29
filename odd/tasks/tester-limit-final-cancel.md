# Tester-only end-of-test LIMIT cancellation
One kernel correction on the development branch. Preserve the original EA08 build, frozen mission and campaign evidence.

## Specs
S1. Context approved by “dale por que paras”: “registrar `CANCELED` **solo cuando se verifique el ticket exacto, el volumen íntegro sin ejecutar y la ausencia de ejecuciones**.” If anything is unproved, keep refusing the seal and the report.
S2. “sin cambiar la estrategia ni omitir el control”. Prove it with the isolated XTIUSD H1 fixture; no new mission, OOS, historical rewrite or v2.

## Tasks
- T1 [verified] — S1–S2 — Implement with a native regression, existing control, focused suites and independent verification. Route: inline + verify. Commit: 9b53dce2 (one local fix slice; not published).

## Log
L1. Operator: “dale por que paras”
L2. Prior isolated native XTIUSD H1 Model1 probe verified late cancellation with no live order, full residual volume and no deals, checked history CANCELED, ledger LIVE; host refused missing completion. Same binary's earlier expiry sealed. Original campaign not a regression fixture.
L3. RED, job-95: late cancellation returned checked CANCELED but no seal/report, 1 failed / earlier expiry control passed. GREEN, job-96: both native cases passed on XTIUSD H1 Model1 in January 2021, checking that a live ticket fails, the journal records the correct terminal state and ticket, and the host admits only the matching seal. The stored XTIUSD profile was obtained from the original mission through read-only SQLite and the canonical runtime projection. No evaluation or broker trading.
L4. Local kernel 1.17.1, commit 9b53dce2, accepts exactly one remaining LIVE LIMIT only on checked no-fill cancellation; existing guards and post-append history and seal rechecks stay. Independent verifier: 191 offline passes, 16 simulated contrasts per revision. Parent final scope: 192 offline passed, Ruff and diff checks clean. Broader run and untouched 04e188ae both had 611 passes, 30 failures with identical test IDs (28 obsolete STOP-expiry source expectations, 2 observation erasure expectations), 2 native exclusions. Those failures were not changed or waived; not a green whole suite.
L5. Confirmed original EA bytes and frozen kernel digest unchanged, original XTIUSD -002 still COMPILED with zero candidate_backtests/OOS rows and no new XTIUSD mission. The fix does not qualify or retroactively upgrade the immutable published EA.
