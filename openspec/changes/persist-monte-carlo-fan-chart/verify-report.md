```yaml
schema: gentle-ai.verify-result/v1
evidence_revision: sha256:2b5c7c05194e668f2654514e83a3335d6b6716b05f1d97d4c5fdd907f90006ec
verdict: pass
blockers: 0
critical_findings: 0
requirements: 8/8
scenarios: 12/12
test_command: C:\Users\Administrator\Desktop\RTB-MT5\.venv\Scripts\python.exe -m pytest -q backend/tests/test_robustness_visualization.py backend/tests/test_robustness_engine.py backend/tests/test_robustness_golden.py && C:\Users\Administrator\Desktop\RTB-MT5\.venv\Scripts\python.exe -m pytest -q backend/tests/test_monte_carlo_visualization_persistence.py backend/tests/test_montecarlo_gate.py backend/tests/test_orchestrator_driver.py && C:\Users\Administrator\Desktop\RTB-MT5\.venv\Scripts\python.exe -m pytest -q backend/tests/test_api_monte_carlo_visualization.py backend/tests/test_api_read.py backend/tests/test_api_projections.py && cd frontend && npm test -- --run src/components/MonteCarloFanChart.test.tsx src/components/EvaluationDossier.test.tsx src/pages/CandidateDetailPage.test.tsx src/api/candidates.test.ts src/api/guards.test.ts && cd .. && C:\Users\Administrator\Desktop\RTB-MT5\.venv\Scripts\python.exe -m pytest -q && C:\Users\Administrator\Desktop\RTB-MT5\.venv\Scripts\python.exe -m ruff check backend/src backend/tests && cd frontend && npm test -- --run && npm run lint && cd .. && schema-30-oracle && git diff --check && fixed-seed-independent-oracle
test_exit_code: 0
test_output_hash: sha256:42298d8bd65917965c533aa4f608e8774664c0ab02abc9331d33f143cfb84715
build_command: cd frontend && npm run build
build_exit_code: 0
build_output_hash: sha256:ba906255a48cad94c5747809fd41ea0a167717a1dbca57b2ee2b8265cf6312b8
```

## Verification Report

**Change**: `persist-monte-carlo-fan-chart`
**Version**: N/A
**Mode**: Standard (HYBRID persistence)

### Candidate and evidence binding

| Item | Value |
|---|---|
| Commit | `e957ec52acf70c27d50d9bc9a64ed09bdee3c7de` |
| Tree | `b819a4d4def6f3f8cede9477d4205b7eaa3c8c4d` |
| Comparison base | `79372d91062775dd31ff9dcf25ecaacba062e856` (`merge-base origin/main HEAD`) |
| Evidence revision | SHA-256 of the sorted 49-path `base..HEAD` content-hash manifest, excluding this report |
| Native attempt | `sha256:3028089cc756f43d389087219116f4eb5c67692d13b16ebe5a537c36be1149cc` |

### Completeness

| Metric | Value |
|---|---:|
| Tasks total | 12 |
| Tasks complete | 12 |
| Tasks incomplete | 0 |
| Requirements | 8/8 |
| Scenarios | 12/12 |

The five filesystem delta specs (5 requirements/7 scenarios) and the persisted combined specification for the new `monte-carlo-visualization-artifact` capability (3 requirements/5 scenarios) were consumed together. This is the authoritative 8/12 verification scope.

### Build and test execution

| Check | Result | Exact output SHA-256 |
|---|---|---|
| Focused domain (`test_robustness_visualization.py`, engine, golden) | PASS — 77 passed in 1.12s | `923eda8363fb88f86353e3d41896bf165a356fcd6db07437570583f88832f3b0` |
| Focused persistence/gate/driver | PASS — 125 passed in 6.07s | `4729c559c6eba397f3799bf6a6a9e81cd3872196fb76db5fe85c1c416cb8dd07` |
| Focused API/read/projections | PASS — 55 passed in 4.14s | `812c1332756b76cd5a3380e0452c11f76870f9475198743dd0198b261a295f7a` |
| Focused UI/client/guards | PASS — 5 files, 58 tests in 4.17s | `11d770362aeb85ea367450697cbfac19d0d97549993cdc03a623d252d24bc5f4` |
| Full backend pytest default | PASS — 5535 passed, 9 deselected in 147.32s | `95f4911c5445a019e977fa420bc24eae92dc89e8f46ba686131c9ec496481948` |
| Ruff `backend/src backend/tests` | PASS | `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| Full frontend Vitest | PASS — 34 files, 346 tests in 36.14s | `5c8cb3f4a0a68c49c25f348f33a2101519504f6a7528a23f4c6fbb5ce0797ee8` |
| Frontend lint | PASS | `e467c875c2c96dccb3991f1c98f69443572b85d428d7bff06159fe48cd600876` |
| Frontend production build | PASS — TypeScript/Vite, 53 modules | `ba906255a48cad94c5747809fd41ea0a167717a1dbca57b2ee2b8265cf6312b8` |
| In-memory schema check | PASS — `latest_version=30`, `PRAGMA user_version=30` | `daac52806f11f718ec2858ce11b6732e5e549da89a6770b7dcbc6552e97b5107` |
| `git diff --check` | PASS | `fff7353235f7add3157f363c614d20e27998feccca44ab8c7b5be3fd287adbb5` |
| Independent fixed-seed oracle | PASS | `b8f9305f2b0d9d348a783ed91f71943eb6b5a34fbd1ba50fb44b30b4200b9107` |

The API run emitted one upstream Starlette/httpx deprecation warning and the full backend run emitted 1597 already-known upstream warnings. Neither warning represents a product failure. Coverage percentage was not requested or produced; scenario coverage is proven below.

### Spec compliance matrix

| # | Requirement | Scenario | Source evidence | Runtime evidence | Result |
|---:|---|---|---|---|---|
| 1 | Versioned deterministic visualization evidence | Original run produces reproducible evidence | `robustness/engine.py::run_monte_carlo_with_visualization`; immutable `MonteCarloVisualizationV1` | `test_companion_run_preserves_aggregate_bytes_and_is_byte_identical`; independent seed-17 oracle | COMPLIANT |
| 1 | Versioned deterministic visualization evidence | Reading never reconstructs evidence | candidate route reads repository projection only | `test_route_executes_selects_only_and_never_calls_engine` traces SELECT statements and monkeypatches engine to fail if called | COMPLIANT |
| 2 | Bounded visualization artifact | Oversized evidence is rejected | model constants cap axis 4096, paths 25, points 135168, JSON 2 MiB | max-axis acceptance plus over-step and byte-cap fail-closed tests | COMPLIANT |
| 3 | Atomic and immutable candidate persistence | Transaction failure leaves no partial state | driver orders result → artifact → transition in one transaction; repository uses one-to-one immutable identity | injected artifact failure asserts rollback leaves neither verdict nor artifact, then retry succeeds | COMPLIANT |
| 3 | Atomic and immutable candidate persistence | Legacy evidence remains readable | additive migration 030; absence is represented, never backfilled | 029→030 migration and legacy-candidate tests preserve aggregate reads and return typed artifact-unavailable | COMPLIANT |
| 4 | Original simulation emits visualization evidence | Aggregate behavior is preserved | companion runner reduces the same matrix and does not alter aggregate serializer | byte-for-byte aggregate equivalence test and engine/golden regressions | COMPLIANT |
| 5 | Truthful visualization availability | Visualization cannot be trusted | repository/API validation rejects bad version, SHA, shape, non-finite and oversized payloads | persistence validation matrix plus malformed/unsupported/hash-mismatch API cases | COMPLIANT |
| 6 | Candidate visualization read contract | Valid artifact is returned verbatim | candidate-bound GET projects stored canonical JSON | FastAPI valid-artifact case asserts supported/available payload identity | COMPLIANT |
| 6 | Candidate visualization read contract | Invalid or legacy artifact fails closed | typed unavailable projection with reason; no recomputation path | invalid and legacy endpoint cases return unavailable while aggregate dossier remains readable | COMPLIANT |
| 7 | Validated visualization client contract | Invalid payload is unavailable | `frontend/src/api/guards.ts` validates bounds, alignment, finite numbers and provenance | guard tests accept bounded aligned envelope and reject missing, non-finite and misaligned payloads | COMPLIANT |
| 8 | Accessible honest fan chart | Complete artifact renders accessibly | `MonteCarloFanChart.tsx` supplies labelled SVG/textual equivalent and renders observed, percentile bands and representative paths | component test asserts bands, paths, observed curve, provenance and accessible textual equivalent | COMPLIANT |
| 8 | Accessible honest fan chart | Partial state remains honest | dossier preserves aggregate drawdown ladder and explicit loading/error/unavailable states | chart loading/error tests plus legacy/partial dossier and candidate-page tests | COMPLIANT |

**Compliance summary**: 12/12 scenarios compliant; exactly 8/8 requirements satisfied.

### Independent oracle

The oracle used `PnLSeries(10,-4,8; starting balance 1000)`, seed 17, 30 simulations, dropout-only with rate zero, and independently constructed the 30×3 matrix without calling engine internals. It independently applied linear percentiles and stable `(final balance, simulation index)` rank selection, then compared every band and representative path to the runtime artifact.

| Evidence | Value |
|---|---|
| NumPy | 2.5.1 |
| Shape | 4 axis points, 7 bands, 25 paths |
| Input SHA-256 | `f4fee040c08ad0af860c11a061a086df6956332ee317b60a301e38cf3aecb491` |
| Independently serialized bands SHA-256 | `292e9f75d9006adc493032f5e5fe108b27416991dc9b81b0b54652542141c525` |
| Paths SHA-256 | `b5b7a5b86ff0eb38b66e4391c055a4db174ddf8867369bf26f39f74f0b8bc7e8` |
| Artifact SHA-256 | `73138e95e8d7c76e617d71beb20f2b9385e4a9e07567d65e4c4b5988bca0fb5e` |

### Design coherence and explicit boundary checks

| Decision/boundary | Status | Evidence |
|---|---|---|
| Artifact is generated from the original matrix, not replayed | Yes | companion runner and byte-equivalence/oracle tests |
| Persistence is additive, one-to-one, immutable and atomic with the gate verdict | Yes | schema 030, repository trigger/validation tests, rollback/retry injection |
| GET is SELECT-only and never invokes the Monte Carlo engine | Yes | SQL trace callback and engine-fail monkeypatch in API test |
| Legacy candidates have no fabricated artifact | Yes | migration/endpoint/UI partial-state tests return explicit unavailable state |
| Bounds fail closed at model, repository and client boundaries | Yes | over-step, point/byte, malformed, finite/alignment/version/SHA tests |
| UI is accessible and honest under complete/loading/error/legacy states | Yes | labelled chart plus textual equivalent and explicit state tests |
| Real MT5 terminal harness | N/A | change consumes persisted out-of-sample evidence and does not modify terminal execution; no live-MT5 coverage is claimed |

### Issues found

**CRITICAL**: None.
**WARNING**: None.
**SUGGESTION**: None.

### Verdict

**PASS** — the candidate at commit `e957ec52` satisfies all 8 requirements and 12 scenarios. Focused and full runtime suites, lint/build, schema 30, diff hygiene, atomic rollback, SELECT-only read behavior, legacy absence, bounded/accessibility behavior, and an independent fixed-seed oracle all passed.
