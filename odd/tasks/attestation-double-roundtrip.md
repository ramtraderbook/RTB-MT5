# Attestation observer: round-trip double inputs

The instrumented observer reports double inputs with `DoubleToString(value,17)`; MQL5 documents 0..16 digits, so a value needing more than 8 decimals may be observed rounded and an honest Model4 run refused. Fix the rendering, never the comparison.
Branch: fix/attestation-double-roundtrip. Origin: Judgment Day JD-A-001/JD-B-002 informational (odd/tasks/library-reuse-attestation-inputs.md L11).

## Specs
- S1 User: "soluciona el punto 2. no sobreoptimización ni sobre ajuste. no rompas el programa".
- S2 Measure natively, before changing anything, how MQL5 renders doubles with the candidate formats; choose the format whose output parses back to the exact same IEEE double for every probed value.
- S3 The observer emits that format for every double input (design and kernel); the attestation comparison stays exact (no tolerance, no rounding of the authority).
- S4 Existing compiled Experts keep their old observer and keep working exactly as before; only new compiles get the new rendering.
- S5 No change to strategies, parameters, gates, optimization, results or historical data.

## Tasks
- T1 [done] (S2) Native probe on research_01 (no trading). Evidence L3.
- T2 [done] (S3,S4) Tests first (RED observed on the format assertion), then the one-line serializer change in rtb/tester/attestation.py. Evidence L4.
- T3 [done] (S5) Regression suites, independent verification, merge. Evidence L5.

## Log
- L1 User: "soluciona el.punto 2. no sobreoptimización ninsobre ajuste. no rompas el programa".
- L2 Probe EA RtbDoubleFormatProbe.mq5 (OnInit prints DoubleToString 17/16, StringFormat %.17g and %.16e for ten values; no orders) compiled and run once through the program's own guard/compile/run_backtest on research_01, EURUSD H1, Model 1, 2025-01-06..08.
- L3 Measured: DoubleToString(v,17) and (v,16) print identical 16 FIXED decimals (e.g. 1e-10 -> 0.0000000001000000, 0.1 -> 0.1000000000000000); StringFormat("%.17g") prints 17 significant digits (0.1 -> 0.10000000000000001, 1e-10 -> 1e-10). All ten probe values round-trip in both, but 16 fixed decimals cannot represent e.g. 0.000123456789012345678 (truncated), while %.17g round-trips every finite double (20,000 random bit patterns checked). Probe EA removed from the terminal afterwards.
- L4 Observer now emits StringFormat("%.17g",name) for double inputs. Comparison in _observed_inputs_match unchanged and exact. The legacy measured strings still match, so already-compiled Experts keep working (S4). Instrumented sources are recorded once per attempt (authority seed) and later verified against that record, never regenerated; library versions retain the authored (uninstrumented) source, so no stored hash depends on the old text. Tests: new test_attestation_double_roundtrip.py (23), test_attestation_input_static_gate.py + test_tick_attestation.py (130) with their two literal assertions updated.
- L5 Regression (10 files incl. generation, verification, library reuse, MCP, production path): 601 passed, ruff clean; the single failure test_mcp_server.py::TestNoGenericDispatchEntryPoint::test_server_module_source_has_no_generic_attribute_passthrough is pre-existing on main (also failed in the 2026-11-03 full suite before this change). Independent gentle-ai-verify: PASS S1-S5 (comparison AST-identical, 19,986 sampled values round-trip through the real parser, legacy strings match, no observer golden hash). Its proposed boundary test added as test_observer_json_boundary.py (8 passed).
