# Library-reuse Model4 attestation inputs

Fix the observer/authority input mismatch that refuses every attested Model4 dispatch of a library-reused candidate.
Branch: fix/library-reuse-attestation-inputs. Origin: odd/tasks/run-xauusd-h1-macd-rsi-v4-library.md L6-L7.

## Specs
- S1 User: "corrijw el defecto!!" — fix the defect found in mission 20261101-xauusd-h1-macd-rsi-003: winner-revalidation committed INCONCLUSIVE with TickAttestationError "observed parameters or period differ from authority".
- S2 Root cause: linked-reuse dispatch authorizes 14 inputs (9 design parameters + InpDiagnosticMode, InpFixedLot, InpMagicNumber, InpMaxPositions, InpRiskPerTrade) while the instrumented observer RTBInputJson() serializes only the 9 design parameters, and _verify_actual requires exact equality.
- S3 The fix must not weaken the check (promise to the user: "sin relajar el chequeo"): every input the authority names must be observed at runtime with exactly that value; the period must still match.
- S4 The instrumented observer also serializes each kernel-reserved input the authored source soundly declares (exactly once, with its static-contract type: long, int, double, double, bool); an undeclared, mistyped, duplicated or commented reserved input is never referenced, so the blocking static check keeps its structured rejection.
- S5 Authored candidates (authority names only design parameters) keep passing; an observed key outside the authority is accepted only when it is a kernel-reserved input; any other extra or missing key refuses.
- S6 Historical evidence, pins and migrations are unchanged; no retroactive verdict change.

## Tasks
- T1 [done] (S2-S6) RED tests, observer kinds + kernel inputs at both instrumentation sites, subset-exact comparison (route: inline; commit: see L3).
- T2 [in_progress] (S3,S5) Independent verification: round 1 FAIL (S4, L4); fix applied; round 2 pending (route: gentle-ai-verify; commit: none).
- T3 [pending] (S1) Merge to main after verification.

## Log
- L1 User: "corrijw el defecto!!"
- L2 Evidence: approved authored 20261023-xauusd-h4-macd-rsi-003 requested exactly 9 keys and passed Model4; library-reused 20261101-xauusd-h1-macd-rsi-003 requested 14 (driver.py:5151-5185, preflight.py _dispatch_parameters) and failed after 2h15m.
- L3 RED: new tests failed on import (no fix) and the integration check showed main's observer misses InpDiagnosticMode, InpFixedLot, InpMagicNumber, InpMaxPositions, InpRiskPerTrade. GREEN: 13/13 new tests; affected suites (attestation, relative sources, flow, strategy library, professional, MCP verification) 3712 passed, 5 deselected; ruff clean.
- L4 Verify round 1 (task mvz6pvyv-14-dan6) on 9e35636e: FAIL, one blocker: MCP freeze_and_mint instruments/compiles (verification.py:515,538,1766) before its blocking static check (:1825), so a source missing InpRiskPerTrade got CompiledArtifactMissingError instead of a structured static rejection. Other S met; differential 32 probes/version: baseline authored ACCEPT/linked REFUSE, candidate both ACCEPT; pyright 0.
- L5 Round-1 fix: rtb.flow.staticcheck.declared_kernel_inputs(source) reuses the static tokenizer and declaration grammar; observer_input_kinds(design, source) adds only soundly declared kernel inputs. New tests: missing/mistyped/duplicated/commented omitted; authority naming an unobserved kernel input refuses; verifier regression test_attestation_input_static_gate.py. 19 focused tests pass; ruff clean.
- L6 Round-2 affected suites (attestation, static gate, relative sources, production path, flow, strategy library, professional, MCP verification, staticcheck): 3777 passed, 8 deselected.
