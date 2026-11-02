# Library-reuse Model4 attestation inputs

Fix the observer/authority input mismatch that refuses every attested Model4 dispatch of a library-reused candidate.
Branch: fix/library-reuse-attestation-inputs. Origin: odd/tasks/run-xauusd-h1-macd-rsi-v4-library.md L6-L7.

## Specs
- S1 User: "corrijw el defecto!!" — fix the defect found in mission 20261101-xauusd-h1-macd-rsi-003: winner-revalidation committed INCONCLUSIVE with TickAttestationError "observed parameters or period differ from authority".
- S2 Root cause: linked-reuse dispatch authorizes 14 inputs (9 design parameters + InpDiagnosticMode, InpFixedLot, InpMagicNumber, InpMaxPositions, InpRiskPerTrade) while the instrumented observer RTBInputJson() serializes only the 9 design parameters, and _verify_actual requires exact equality.
- S3 The fix must not weaken the check (promise to the user: "sin relajar el chequeo"): every input the authority names must be observed at runtime with exactly that value; the period must still match.
- S4 The instrumented observer also serializes the five kernel-reserved inputs (static-contract types long, int, double, double, bool) only when the authored source passes run_static_checks(), which then guarantees each is declared once, unconditionally, with its type; a statically invalid source (missing, mistyped, commented or conditional declaration) gets none, so the blocking static check keeps its structured rejection.
- S5 Authored candidates (authority names only design parameters) keep passing; an observed key outside the authority is accepted only when it is a kernel-reserved input; any other extra or missing key refuses.
- S6 Historical evidence, pins and migrations are unchanged; no retroactive verdict change.

## Tasks
- T1 [done] (S2-S6) RED tests, observer kinds + kernel inputs at both instrumentation sites, subset-exact comparison (route: inline; commit: see L3).
- T2 [done] (S3,S5) Judgment Day APPROVED, 0 fix rounds (L11) (route: jd-judge-a/b; commit: none).
- T3 [done] (S1) Fast-forwarded main to 7e0cf76d and pushed origin; user's 7 uncommitted root files untouched.

## Log
- L1 User: "corrijw el defecto!!"
- L2 Evidence: approved authored 20261023-xauusd-h4-macd-rsi-003 requested exactly 9 keys and passed Model4; library-reused 20261101-xauusd-h1-macd-rsi-003 requested 14 (driver.py:5151-5185, preflight.py _dispatch_parameters) and failed after 2h15m.
- L3 RED: new tests failed on import (no fix) and the integration check showed main's observer misses InpDiagnosticMode, InpFixedLot, InpMagicNumber, InpMaxPositions, InpRiskPerTrade. GREEN: 13/13 new tests; affected suites (attestation, relative sources, flow, strategy library, professional, MCP verification) 3712 passed, 5 deselected; ruff clean.
- L4 Verify round 1 (task mvz6pvyv-14-dan6) on 9e35636e: FAIL, one blocker: MCP freeze_and_mint instruments/compiles (verification.py:515,538,1766) before its blocking static check (:1825), so a source missing InpRiskPerTrade got CompiledArtifactMissingError instead of a structured static rejection. Other S met; differential 32 probes/version: baseline authored ACCEPT/linked REFUSE, candidate both ACCEPT; pyright 0.
- L5 Round-1 fix: rtb.flow.staticcheck.declared_kernel_inputs(source) reuses the static tokenizer and declaration grammar; observer_input_kinds(design, source) adds only soundly declared kernel inputs. New tests: missing/mistyped/duplicated/commented omitted; authority naming an unobserved kernel input refuses; verifier regression test_attestation_input_static_gate.py. 19 focused tests pass; ruff clean.
- L6 Round-2 affected suites (attestation, static gate, relative sources, production path, flow, strategy library, professional, MCP verification, staticcheck): 3777 passed, 8 deselected.
- L7 Verify round 2 (task mvz8a584-15-nk6v) on 00e61ff6: FAIL S4 only: a declaration inside an inactive #ifdef was counted by declared_kernel_inputs, reproducing the undeclared observer reference; S1-S3, S5, S6 PASS; differential unchanged; 9 declaration-form probes agree.
- L8 Round-2 fix: declared_kernel_inputs removed; observer_input_kinds adds KERNEL_INPUT_TYPES only when run_static_checks(source, design).passed (static bans conditional compilation and enforces the reserved-input contract). Duplicated declarations pass static and fail MQL compile independently of this change, so they are not covered. RED: verifier conditional regression failed on 00e61ff6; GREEN 20 focused tests; ruff clean.
- L9 User: "si skill dia del juicio y luego continua con el plan establecido". Round-2 fix committed b9e8dfb1 (tree c5e8c26c...). Judgment Day launched with two blind judges (mvz8zdmj-16-kjhq, mvz8zdp2-17-ue9m), scope: the three fix commits plus the linked-reuse dispatch -> attested Model4 -> observer boundary (driver, preflight, producers, backtest, materialization). Plan after APPROVED: merge to main, launch prepared mission 20261102-xauusd-h1-macd-rsi-004.
- L10 Round-3 affected suites on b9e8dfb1 content: 3778 passed, 8 deselected.
- L11 Judgment Day on b9e8dfb1: judge A JD-A-001 HIGH (DoubleToString(value,17) is outside MQL5 0..16 digits so >8-decimal doubles may be observed rounded); judge B JD-B-002 same issue as WARNING, JD-B-001 WARNING (no driver-level linked-reuse Model4 e2e test; fake START echoes the .set map), JD-B-003/004 SUGGESTION (doc: recompile wording, "declared once" overstated). No severe row confirmed by both: JUDGMENT: APPROVED; final verification = round-3 suites 3778 passed on this tree. Precision issue is pre-existing for design doubles and does not affect this run (grid values 1-2 decimals, risk 50.0, approved H4 passed); kept as informational follow-up with the e2e test. B-003/B-004 doc wording corrected outside the JD fix boundary.
- L12 main 39987eee..7e0cf76d pushed. Root checkout imports the fix. Mission 20261102-xauusd-h1-macd-rsi-004 (prepared, preview executable both directions, 0 campaigns) launched as job-35.
