# Generic costs, durable strategy library and artifact lifecycle
Objective: generic evidenced FX cost conversion for any linear instrument, one durable program-owned strategy identity reused across RUNs, and automatic owner-scoped artifact cleanup without losing useful evidence.
Integration branch: `feat/generic-costs-durable-library-lifecycle`; base `50dcd800ab4c9e3a32cfa8b3c39295442678a5fc` (`main`). Delivery strategy: `ask-on-risk`, resolved as `feature-branch-chain` by user approval (L9); no publication or integration into `main` yet.
Runner: exact PI session `01a1822d-6444-7197-bcd6-4d00f1aa6a62` (user-selected writer under ODD); parent coordinator owns architecture, review, git and dispatch boundaries. Checks: `./.venv/Scripts/python.exe -m pytest` focused files, `ruff check`; no full backend suite until T7.

## Specs

### S1 — Generic cost conversion, not per-asset configuration
> "el programa deberia funcionar de manera general para cualquier activo o para la mayoria de activos... no deseo una confugiracion default solo para un determinado activo... si tenemos que configurar de activo a activo pues, no seria lo ideal. pero por el momento necesito para: AUDCAD  │ GBPJPY    USDCHF  │ USDJPY....... aparte de los que ya tenemos configurados..."
> "## 1. Costos: conversión genérica, no configuración por activo... acepto"

Convert profit-currency cost stress to account currency from captured broker currency metadata and historical direct, inverse or cross rates. No ticker table, no per-slice inferred FX (pairing prorates closing profit, L5), no current or nearest quote fallback, no interpolation across unknown coverage, no zero-PnL exemption. Same-currency cost declarations (v1) keep their bytes, and profile identities and hashes stay unchanged. Missing historical currency evidence pauses preparation. The adverse-cost model keeps its limitations; it is not a historical cost reconstruction. Acceptance: AUDCAD, GBPJPY, USDCHF and USDJPY are admitted only with genuine evidence; existing supported instruments are unchanged.

### S2 — The strategy belongs to the program, not to a RUN
> "La ideas siempre fue generar la EA y que quede de manera general en la base de datos de programa para poder utilizarla con cualquier otro activo en cualquier otra RUN del pipeline en cualquier otro rango de tiempo... para no tener que gastar tiempo y tokenes en generar la misma estrategia cada vez que quiero correr un pipeline completo en diferentes activos y rangos de tiempo.."
> "## 2. Biblioteca: la estrategia pertenece al programa, no a una RUN......
> - EA y versión: código, contrato de inputs y procedencia, conservados de forma duradera.
> - RUN: activo, timeframe, fechas, parámetros, perfil y resultados propios... y claro una EA ya sea una de la bilioteca de estrategia llamada por su nombre o instrucciones en lenguaje natural para que el programa cree la EA y la registre en la biblioteca...
> Es decir facilidad para reutilizacion de EA en otras RUN de pipeeline con cualquier activo o rango de tiempo.. me expico?"

EA identity is stable and independent of RUN id, asset, timeframe and date; existing ids remain valid. A display name resolves an existing strategy/version; ambiguity asks for a precise selection and never silently authors again. Source is generated only for new natural-language authoring or an explicit strategy change. Reuse keeps the algorithm source, runs the target validations, and never copies old campaigns, results, OOS, calibration or foreign attempt history. A program-owned durable authority independent of mission folders preserves original version ids, native receipts and hashes (verified, never recomputed or relabelled). Qualification that becomes stale because bytes changed is not a time expiry. Existing origins physically depend on their databases, so no origin cleanup happens before the durable authority is proven.

### S3 — Automatic prevention and cleanup of useless artifacts
> "No quiero llenar el disco duro con data/codigo/archivos innecesarios o cuestiones que no sera utiles para nada... asi que el pipeline mismo deberia borrar lo que no sea de nada utilidad para el futuro.."
> "## 3. Espacio: prevención automática y limpieza del inventario existente
> pues creo que entiendes la idea. no debemos guardar basura o ruido o data que no servira para nada en el futuro.. el programa no deberia generar problemas de disco duro (lleno) en el futuro... pero tampoco debemos elimar data util e importante solo por eliminar..."

Tests must not allocate GiBs of real disk or leave temps in durable trees. The pipeline deletes only regenerable artifacts of terminal runs it owns, after durable evidence is verified. Failed-run artifacts stay protected until a safe reference/recovery classification exists; this is not a requirement to keep every failed raw dump forever. Code, databases, proof, unsuccessful-trial history, library origins and active jobs are never classified as disposable by size or age. Disk growth is reduced, not guaranteed eliminated.

### S4 — Audit existing files, delete only with exact approval
> "ademas deberiamos realizar una verificacion de los archivos del programa para borrar todo lo que no sea para nada util para el futuro..."

A read-only inventory classifies existing roots and their database/evidence references. Historical deletion happens only for an exact list the user approves; no blanket scan-and-delete, and runtime cleanup is never a code-deletion mechanism.

### S5 — Do not break the working pipeline
> "no corrompas el programa, recuerda de que el pipeline ya funciona de inicio a fin..."

Every unit preserves the end-to-end pipeline: differential checks against the base, existing records valid, no migration of history, and an independent verifier for each named high-risk item.

## Tasks

Forecast (authored lines including tests and docs, honest estimate from the corrected map): about 3,150 lines total. The per-task numbers are estimates, not caps.

| Task | Specs | Route | Status / evidence | Commit |
| --- | --- | --- | --- | --- |
| T0 Tracking | S1-S5 | Delegated: exact PI (user-selected) | Done: this document plus Engram mirror `odd/generic-costs-durable-library-artifact-lifecycle/tasks`, read back (L4) | slice 01 |
| T1 Test-temp hygiene | S3/S5 | Delegated: exact PI | Implemented (L7); independently verified PASS (L8); delivery strategy approved (L9): sparse 1 GiB fixture (FSCTL_SET_SPARSE before extending; 196,608 allocated bytes), `tmp_path_retention_policy = "failed"`, CLAUDE.md temp-location rule; about 145 authored lines | slice 01 |
| T1b Library test isolation | S2/S3/S5 | Delegated: exact PI | Implemented and independently verified PASS (L10-L11): stdio helper passes an isolated `library_artifact_root`, the runner subprocess relocates only the root through its existing sitecustomize, and a conftest guard detects writes to the real library root; the 26 historical files are byte-identical. About 140 authored lines; Risk item 5 | slice 02 (uncommitted; parent owns git) |
| T2 Generic evidenced FX | S1/S5 | Delegated: exact PI | Human-approved (L3); scoped Dispatch pending. Route-symbol metadata and historical-rate evidence capture, append-only evidence record, cost declaration v2 only for unequal currencies, admission. Needs authorized capture evidence. Risk item 1 (stored format). ~900 lines | — |
| T3 Stable identity and name entry | S2/S5 | Delegated: exact PI | Human-approved (L3); scoped Dispatch pending. Identity generated once from the confirmed intent, name resolution with precise-selection refusal, authored-duplicate exit, CLAUDE.md duplicate-cause correction. Risk item 3. ~350 lines | — |
| T4 Durable cross-origin version authority and reuse | S2/S5 | Delegated: exact PI | Human-approved (L3); scoped Dispatch pending. Write-once version authority independent of mission folders; materialization into a clean target without importing campaigns, results or foreign evidence rows. Risk items 1/3. ~800 lines | — |
| T5 Owner-scoped automatic artifact lifecycle | S3/S5 | Delegated: exact PI | Human-approved (L3); scoped Dispatch pending. Post-commit cleanup of regenerable files in owned terminal tester jobs, failure retention, strict-child guard. Risk item 1. ~450 lines | — |
| T6 Read-only historical inventory | S4/S5 | Delegated: exact PI | Human-approved (L3); scoped Dispatch pending. Classification and reference report only; deletion needs an exact approved list. ~400 lines | — |
| T7 Integrated regression and independent verification | S1-S5 | Parent + independent verifier | Human-approved (L3); scoped Dispatch pending. Differential base-vs-change checks, focused suites, docs. ~100 lines | — |

The user approved all three issues (L3). T0, T1 and T1b are verified; T2 is in read-only routing, and T2-T7 implementation waits for its respective scoped Dispatch. Design details for T2-T6 (minute-rate tables, version snapshots) are proposals, not established facts.

## Log

### L1 — Original user intent (verbatim)

"el programa deberia funcionar de manera general para cualquier activo o para la mayoria de activos... no deseo una confugiracion default solo para un determinado activo... si tenemos que configurar de activo a activo pues, no seria lo ideal. pero por el momento necesito para: AUDCAD  │ GBPJPY    USDCHF  │ USDJPY....... aparte de los que ya tenemos configurados..."

"La ideas siempre fue generar la EA y que quede de manera general en la base de datos de programa para poder utilizarla con cualquier otro activo en cualquier otra RUN del pipeline en cualquier otro rango de tiempo... para no tener que gastar tiempo y tokenes en generar la misma estrategia cada vez que quiero correr un pipeline completo en diferentes activos y rangos de tiempo.."

"No quiero llenar el disco duro con data/codigo/archivos innecesarios o cuestiones que no sera utiles para nada... asi que el pipeline mismo deberia borrar lo que no sea de nada utilidad para el futuro.."

"ademas deberiamos realizar una verificacion de los archivos del programa para borrar todo lo que no sea para nada util para el futuro..."

### L2 — User clarification (verbatim)

"## 1. Costos: conversión genérica, no configuración por activo... acepto"

"## 2. Biblioteca: la estrategia pertenece al programa, no a una RUN......
- EA y versión: código, contrato de inputs y procedencia, conservados de forma duradera.
- RUN: activo, timeframe, fechas, parámetros, perfil y resultados propios... y claro una EA ya sea una de la bilioteca de estrategia llamada por su nombre o instrucciones en lenguaje natural para que el programa cree la EA y la registre en la biblioteca...
Es decir facilidad para reutilizacion de EA en otras RUN de pipeeline con cualquier activo o rango de tiempo.. me expico?"

"## 3. Espacio: prevención automática y limpieza del inventario existente
pues creo que entiendes la idea. no debemos guardar basura o ruido o data que no servira para nada en el futuro.. el programa no deberia generar problemas de disco duro (lleno) en el futuro... pero tampoco debemos elimar data util e importante solo por eliminar..."

"no corrompas el programa, recuerda de que el pipeline ya funciona de inicio a fin..."

### L3 — Implementation approval (verbatim)

"si y verifica que funcione engram" — the user's reply to the parent asking to implement all three issues, with historical deletion still subject to approval of an exact inventory. All three issues are human-approved; the current Dispatch covers T0 and T1, and T2-T7 wait for later scoped Dispatches.

### L4 — Tracking and delivery gate

Created this document before any test or config edit; mirrored under Engram topic `odd/generic-costs-durable-library-artifact-lifecycle/tasks` (project `rtb-mt5`) and read back. The delivery chain decision (`ask-on-risk`) is pending with the parent before the first commit; no commit is made in this Dispatch.

### L5 — Diagnostic corrections carried forward

Read-only phases (task_77ead0dc5f9e, task_d522e8f09903). Per-slice implied FX is rejected: `rtb/analytics/pairing.py:258-272` sets `profit = deal.profit * exit_fraction`, and an isolated probe (entries 1.0@100 and 1.0@110, one 2.0@120 close, profit 30, true rate 1, shared position id) gave implied rates 0.75 and 1.5. Library duplicates come from `strategy-<design_id>` plus the date-symbol-period design naming rule, not from `RTB_DEPENDENCY` bytes. Qualification evidence rows have FKs to origin designs and campaigns (`storage/schema.py:5379, 5474, 5824-5825`), so they cannot be imported into a target. Unattended runner tests registered pytest temp databases as durable catalogue origins (5 of 15 descriptors). `backend/var` measured 6.4G on 2026-10-28; tester job directories are never removed by production code.

### L6 — Quote restoration and scope wording (parent correction)

The parent supplied authoritative replacements for quotes whose accents and box characters had been dropped by stdin transport encoding (not user typos): "## 1. Costos: conversión genérica, no configuración por activo... acepto", "- EA y versión: código, contrato de inputs y procedencia, conservados de forma duradera.", "- RUN: activo, timeframe, fechas, parámetros, perfil y resultados propios... y claro una EA ya sea una de la bilioteca de estrategia llamada por su nombre o instrucciones en lenguaje natural para que el programa cree la EA y la registre en la biblioteca...", "## 3. Espacio: prevención automática y limpieza del inventario existente", and the asset list "AUDCAD  │ GBPJPY    USDCHF  │ USDJPY". Specs and Log now carry them. Task statuses distinguish human approval (all three issues) from pending scoped Dispatches, and S3 states that failed-run artifacts stay protected until safe reference/recovery classification exists, not forever.

### L7 — T1 evidence (test-temp hygiene)

Files: `backend/tests/test_flow_adapters.py` (local `_allocated_bytes`/`_mark_sparse` helpers; the sparse-history test asserts logical size `1024**3` and allocated bytes <= 1 MiB, with the bounded reads unchanged), new `backend/tests/test_test_storage_hygiene.py`, `pyproject.toml` (`tmp_path_retention_policy = "failed"`), `CLAUDE.md` (temp-location rule). RED: the sparse test failed with 1,073,741,824 allocated bytes, and `fsutil sparse queryflag` reported the file was not sparse; both retention tests failed under the default policy `all` (the passing `tmp_path` was kept). GREEN: the files are set sparse, logical 1,073,742,180 bytes and 196,608 allocated; retention 2 passed. Commands: `pytest -q backend/tests/test_flow_adapters.py -k sparse_history` 2 passed; `pytest -q backend/tests/test_flow_adapters.py backend/tests/test_test_storage_hygiene.py` 97 passed; `pytest -q backend/tests/test_flow_diagnostics.py backend/tests/test_reporting.py backend/tests/test_report_metrics_sidecar.py backend/tests/test_tracking.py backend/tests/test_local_migration_gates.py` 382 passed (library deprecation warnings only); `ruff check` on both test files passed. pytest 9.1.1 semantics (`_pytest/tmpdir.py:303-336`): failed policy removes a passing test's `tmp_path` even with a custom `--basetemp`, but removes the session basetemp only when all tests passed and no `--basetemp` was given; factory `mktemp` dirs persist until then. Not committed; the delivery gate stays with the parent.

### L8 — Independent verification of T0/T1 (Risk item 5)

Verifier: native `gentle-ai-verify` subagent (task `mvs4anf1-3-tro1`, follow-up `mvs4idr4-4-ccy8`), child session `01a18294-7a17-71bf-877b-40d1cc894d6f`, model `openai-codex/gpt-6.1-sol`, effort `high` (as configured in `~/.gentle-shell/agent/subagents.json`; unchanged). Read-only on the repository; RDD stays off, no receipt review. Scratch `C:/Users/Administrator/AppData/Local/Temp/2/gpBCajlv/gavjzOaq/tmp.aQI2ZuA030` with `base/` (`git archive 50dcd800`) and `cand/` (base plus exactly the five candidate files). Module origin asserted inside pytest: `<scratch>/cand/backend/src/rtb/__init__.py` and `.../rtb/flow/adapters.py`.

Observed: cand `pytest -q -p no:cacheprovider backend/tests/test_flow_adapters.py -k sparse_history` 2 passed; cand `... test_flow_adapters.py test_test_storage_hygiene.py` 97 passed; base `test_flow_adapters.py -k 'not sparse_history'` 93 passed; 10 independent scratch probes passed, covering all eight combinations of default/failed retention, automatic/custom basetemp and passing/failing sessions (exits, passing-temp removal, failed preservation, factory dirs, session cleanup); an independent sparse file had 1,073,741,824 logical and 65,536 allocated bytes, and `fsutil sparse queryflag` said set as sparse; an AST diff showed the sparse-test body unchanged except sparse marking and two assertions, so bounded reads and `before_size` are intact; `ruff check --no-cache` passed. Diff scope: 3 tracked files with 80 additions plus the 2 new files; `backend/src` and `backend/mql5` byte-identical; only `tmp_path_retention_policy` changed in the pytest config (markers and addopts unchanged); docs agree with `_pytest/tmpdir.py:303-336`. The baseline non-sparse GiB was not reallocated (its RED is in L7).

Verdict: T0 PASS, T1 PASS; S3 and S5 PASS within this unit's scope; S1, S2, S4 and T2-T7 PENDING. A first-pass workspace-mutation finding (`.claude/settings.local.json`, `.openclaude/`) was withdrawn by the verifier: both files predate the session (2026-08-27, 2026-07-26) and are ignored by the user-global `~/.config/git/ignore`, which the verifier's scratch `HOME` override had hidden. Advisory, non-blocking: `GetVolumeInformationW` is called without explicit argtypes/restype (worked on this machine). Unexercised: the non-Windows branch, the unsupported-volume skip and native-error paths. Scratch cleanup limitation: the parent's guarded cleanup of `.../gpBCajlv/pytest-of-Administrator/pytest-0` (the 1 GiB RED fixture, length 1,073,741,824) was denied by tool policy, so it and the verifier scratch remain for the parent's decision; no worker deletes them.

### L9 - Approved feature-branch chain

User reply (verbatim): "si", answering the parent's proposal to organize deliveries in a chain on an integration branch while keeping `main` untouched until the whole feature is verified. Chain: `main` -> integration branch `feat/generic-costs-durable-library-lifecycle` -> slice 01 `feat/generic-costs-durable-library-lifecycle-01-test-storage` -> slice 02 (library test isolation, planned). Each slice is based on its immediate predecessor and owns its behavior, tests and documentation. Actual PR creation, push and merge remain separate publishing decisions; no remote operation is performed here. The delivery choice is cached for the feature, not asked again for each unit.

Slice 01 starts at `50dcd800` and ends with verified test-temp hygiene plus this logbook. Parent repeated the 97-test focused command: 97 passed in 2.86 seconds. RDD is `off` by clone-local choice (`disabled/unmanaged`); the independent risk-item-5 verification in L8 is complete. Runtime harness: real pytest subprocess retention probes and NTFS sparse allocation; MT5 is not applicable because no production source changes. Rollback boundary: revert only the two test files, pytest retention setting and corresponding CLAUDE.md rule; preserve the feature log and unrelated existing files. Before the next production unit, T1b isolates the two unattended-library test entry points so tests cannot contaminate durable library evidence; historical descriptors are not deleted.

### L10 - T1b seam decision (verbatim user reply)

User reply (verbatim): "1", choosing option A as relayed by the parent: add `backend/tests/helpers/unattended_mission_stdio_server.py` to the allowed surfaces for the explicit constructor root, relocate only the library root through the runner test's existing sitecustomize, and add the real-library manifest guard. No `backend/src` change, no publication-logic bypass, no historical deletion. Reason: `rtb/mcp/__main__.py:1605` passes `DEFAULT_STRATEGY_LIBRARY_ROOT` explicitly and neither the MCP CLI nor `scripts/run_unattended_mission.py` exposes a library-root option, so a CLI seam would have required a production change.

Slice 01 recorded: commit `f702c7d5d266a77ef05969a532013cad14f6344a` on `feat/generic-costs-durable-library-lifecycle-01-test-storage`, 259 authored lines. Active slice: `feat/generic-costs-durable-library-lifecycle-02-library-tests`, based on slice 01; integration branch and `main` stay at `50dcd800`.

### L11 - T1b evidence (library test isolation)

Files: `backend/tests/conftest.py` (`PROGRAM_LIBRARY_ROOT`, `snapshot_library_root`, autouse `_program_library_root_untouched`, which detects and never reroutes), `backend/tests/helpers/unattended_mission_stdio_server.py` (`library_artifact_root=default_library_artifact_root(generation_root)`), `backend/tests/test_unattended_mission_runner.py` (the sitecustomize sets `rtb.mcp.session.DEFAULT_STRATEGY_LIBRARY_ROOT` from `RTB_RUNNER_LIBRARY_ROOT`; the test asserts one origin whose `database_path` is its own database), `backend/tests/test_unattended_mission_stdio.py` (the same origin assertion), and the new `backend/tests/test_library_test_isolation.py` (guard path equals the production default; snapshot detects add, rewrite and remove). Diff vs `f702c7d5`: 4 tracked files +80/-1 plus a new 57-line file; `backend/src` and `backend/mql5` unchanged.

RED (scratch `C:/Users/Administrator/AppData/Local/Temp/2/gpBCajlv/tmp.gwBcKP5ghI`, `base/` = `git archive f702c7d5`): the runner and stdio files gave 148 passed but created 3 origin descriptors under the copy's library root (`test_connected_stdio_mission_a0`, `test_runner_uses_actual_public0/1`). Guard RED (`cand/` = base plus the new conftest): 148 passed and 3 teardown errors naming each descriptor. GREEN (`cand2/` = base plus the five files): `pytest -q -p no:cacheprovider backend/tests/test_unattended_mission_runner.py backend/tests/test_unattended_mission_stdio.py backend/tests/test_library_test_isolation.py` 152 passed; library suites `test_strategy_library.py test_strategy_library_origins.py test_strategy_library_materialization.py test_mcp_strategy_library.py` 329 passed; the copy's library root stayed empty after both; `ruff check --no-cache` on the five files passed. Module origin `<scratch>/cand2/backend/src/rtb/mcp/session.py`. Real catalogue: 26 files, sha256 manifest digest `eb3b933a95a2a0adea126487d5deca2cfe88ece5a8525ce4c7eb4452570fddac` before and after (byte-identical).

Independent verification (Risk item 5, global autouse guard): fresh native `gentle-ai-verify` (task `mvs7zt2i-5-bkml`, session `01a182f3-45f1-740b-92d9-43edf94d5e31`, `openai-codex/gpt-6.1-sol`, effort high), scratch `C:/Users/Administrator/AppData/Local/Temp/2/gpBCajlv/gaP6OSgT/tmp.KMq0oRpKo0`. It reproduced base RED (3 descriptors), guard RED (3 teardown errors), cand 152 passed, library 329 passed, root file count 0, ruff passed, module origin under scratch inside pytest, the same real manifest digest before and after, and an exact git status. Verdict: T1b PASS; S2, S3 and S5 PASS within T1b; S1, S4 and T2-T7 pending; no blockers. Advisories: the snapshot compares size and mtime, not bytes; teardown detection cannot prevent damage or catch a write restored before teardown; two snapshots per test add small overhead. The verifier offered two extra guard-behavior probes; they were not added after verification and are left for the parent to scope.

### L12 - Parent T1b verification and slice closure

Parent repeated `./.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider backend/tests/test_unattended_mission_runner.py backend/tests/test_unattended_mission_stdio.py backend/tests/test_library_test_isolation.py` in the actual workspace: 152 passed in 43.90 seconds, one pre-existing Starlette/httpx deprecation warning. Independent per-file SHA-256 snapshots before and after were identical: 26 real-library files, zero changes. `git diff --check` passed. The real subprocess MCP entrypoint is exercised with only external boundaries faked; live MT5 is not applicable to this test-only unit.

Parent `gentle-ai review assess` (explicit intended untracked test file) returned high, escalated item 5 because the global conftest guard changes the test environment. Independent verification is in L11. RDD remains off by clone-local choice (`disabled/unmanaged`); no receipt review is started. Whole-suite verification remains T7. Rollback removes the five test-file changes in this slice, not production code, stored catalogue data or T1 sparse/retention changes. Historical descriptors and retained scratch remain untouched. The next bounded dispatch is a read-only T2 routing map; no currency implementation is claimed complete.
