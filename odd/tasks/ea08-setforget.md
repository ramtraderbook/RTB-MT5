# EA08 setforget — EURUSD M15 and H1
Research preparation and evaluation of one portable EA version in two isolated missions.
The operator selected offline audited LIMIT support; no demo/real order authority was granted.

## Specs

### S1 — Objective and RUN parameters

> El objetivo del RUN es buscar EDGE.
> Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30
> TimeFrame:  M15, 1 hora
> Activo: EURUSD
> Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)
> Si a continuacion, se detalla un activo, diferente, o timeframes diferentes o riesgo diferente, pues lo vas a obviar y vas a utilizar lo detallado anteriormente.
> Si te falta alguna condicion o logica, pues tu la estableces segun el contexto dado..
> Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar...
> Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion.
> No te confudas o bloquees por periodos de teimpo utilizados para OS, recuerda que aunque ya hayamos RUN con un activo en un deterimado rango de tiempo, si utilizamos EA diferentes, los resultados seran diferentes, asi que no importa que utilicemos un rango de tiempo OOS que ya hayamos utilizado.

### S2 — Strategy

> Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): ### EA08 `setforget` — vela de rechazo en pivote confirmado
>
> **Modo:** **solo D1**. RR2, `swing_n=4`, tolerancia al nivel `0.5ATR`, limit caduca en 4 barras, cooldown3, pivotes no mayores de 150 barras. Calcular SMA50, SMA200. Ignorar velas de rango <0.8ATR. **BUY pin bar:** mecha inferior ≥60% del rango y cuerpo absoluto ≤35% del rango; o **BUY engulfing:** barra previa roja, actual verde, envolvente de cuerpo (`Close[i]>=Open[i-1]`, `Open[i]<=Close[i-1]`) y cuerpo actual >=0.8ATR. Debe existir mínimo swing confirmado con `j<=i-4`, antigüedad `i-j<=150` y `abs(Low[i]-Low[j])<=0.5ATR[i]`. Filtro favorable es **`Close[i]>SMA200[i] OR SMA50[i]>SMA50[i-10]`**, no sustituir por AND. Si pin, BUY LIMIT `(High[i]+Low[i])/2`; si engulfing, BUY MARKET a cierre. SL = min(Low[i], nivel swing cercano mínimo) -0.1ATR; riesgo permitido 0.5–3ATR; TP2R. SELL espejado por máximos de swing y sombras superiores. **Cuidado con el look-ahead:** un swing de n4 solo es observable 4 velas después de que ocurrió, nunca antes.

### S3 — Audited LIMIT route selected

> Preparar soporte LIMIT auditado
>
> Ampliar y verificar el kernel para Strategy Tester, con vencimiento en 4 barras y sin habilitar operativa en demo o real.

### S4 — Monte Carlo

> Montecarlo:
> Caída máxima aceptable: 25%
> Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)
> Límite de ruina:  75% del capital inicial, 5% de las simulaciones.

### S5 — Costs

> Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados.

### S6 — Closures

> Al cerrar cada RUN, además del cierre normal, mostrame UNA tabla resumen acumulada
>    con todos los RUN de la misma EA/versión (activos y timeframes anteriores incluidos),
>    calculada desde la base de cada misión, nunca copiada a mano:
>
>    | Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |
>
>    - Marcá el RUN nuevo con ▶ y los pendientes como "en curso".
>    - Si algún RUN llega a OOS, agregá columnas "Neto OOS" y "PF OOS" y "Trades"
>    - Debajo, 2-3 líneas de lectura; sin elegir parámetros a partir de la tabla.

### S8 — v1 on four more H1 assets

> v1 en los 4, incluido USDJPY — Igual que la anterior, pero primero verifico y, si hace falta, agrego soporte de costos para ganancias en JPY.

Assets: XAUUSD, XTIUSD, GBPUSD, USDJPY; timeframe H1; same v1 version via library reuse; S1 windows, risk and S4/S5 policy unchanged.

### S7 — LIMIT-only result validation selected

> Sí, agregar la validación solo para LIMIT
>
> Completar kernel y validación, sin cambiar los demás backtests ni habilitar operativa en demo o real.

## Tasks

- T1 [done] — S2–S3 — Map the existing pending-order lifecycle and tester-only boundary; read-only handoff and parent spot check in L5; commit: —.
- T7 [done] — S3 — Prove Model1 native bar-expiry feasibility in an isolated tester-only fixture, M15/H1; evidence L8; commit in current feature branch: `a7ca8883`.
- T8 [done] — S7 — Verify and commit the host-only opt-in environment-bound LIMIT report gate; `job-4`, L12; commit: `6d7afd6c`.
- T9 [done] — S7 — Bind LIMIT to the program-owned tester input and scope digest; tested reserved-key rejection, ordinary calls, and native feasibility with Model4 requested; commit: `5e4c9fb1`.
- T10 [done] — S7 — Implement a dormant kernel seal primitive and verify scope, native SHA-256 bytes and no-replace behavior; commit: `b8b6a8a6`.
- T11 [done] — S3/S7 — Distinguish typed tester LIMIT intent identity from legacy STOP and prove no cross-kind STOP authority; commit: `373c3a70`.
- T12 [done] — S3/S7 — Record interrupted arming as unsettled and keep the new LIMIT ABI unavailable to authored source during development; commit: `74696e51`.
- T13 [done] — S3 — Implement checked tester-only GTC placement, verify direct native ResultVolume and keep placement dormant until terminal proof; commit: `a2635902`.
- T14 [done] — S3 — Implement causal arming, including fourth-bar clock, exact deadline and one checked modification; direct native clock proof and dormant review; commit: `658a1818`.
- T15 [done] — S3/S7 — Verify the explicitly armed kernel lifecycle and sealed-report boundary for expiry, with native BUY/SELL, same-journal no-seal control, and H1 Model4-requested probe; commits: `3b28c186`, `d9f180ab`.
- T16 [done] — S7 — Bind declared audited LIMIT evidence lexically to exact authored bytes/design without enabling dispatch; commit: `f5fc3fcf`.
- T17 [done] — S7 — Bind declared source/design/EX5 in separate authored-only receipt v2 with normal v1 readers unchanged; commit: `d05d22ca`.
- T18 [done] — S7 — Add mandatory gate a verified build can select in the native smoke/diagnostic adapters, without changing ordinary defaults; commit: `f1355a3a`.
- T3 [done] — S1–S3 — Author and compile one portable Strategy Tester-only `EA08-setforget r1`; verify the controlled authored signal decisions without dispatching the strategy; evidence L27; commits: `1dfff861`, `a56c6520`, `3476ac85`.
- T2 [done] — S3/S7 — Mandatory LIMIT proof integrated across authored pre-mint, sealed baked mint, driver dispatch, post-mint qualification and cross-timeframe library reuse; proven natively by M15-006, the version qualification and H1-002. Evidence L28–L47; commits: `1d5003b2`, `ae8604f8`, `73a438a3`, `813e0b9e`, `500630dd`, `63e1bed3`, `ac1c41b5`, `b0c0ca22`, `62e03499`, `36c1fd05`, `b1ab3d60`, `3ee1fb9f`, `ed04c20f`, `e18c569b`, `ef0dc210`, `c3ddd2e0`, `0d53bd45`, `47ff9657`, `04e188ae`.
- T19 [done] — S1–S3/S7 — One portable version registered and natively qualified: `v-4f4561a007d34cc2e14abd81149de82e` (manifest `fb6d9c41…`, strategy `strategy-20261128-eurusd-m15-ea08-setforget-ea-001`); evidence L45.
- T4 [done] — S1/S4/S5 — Fresh Darwinex-Demo profiles per mission, full real-tick coverage, approved EURUSD scenario frozen before evaluation, MC policy DD P90 25% / P10 ≥1% / ruin 75% ≤5%; evidence L40, L44.
- T5 [done] — S1–S6 — M15-006 closed natively: REJECTED at optimization; DB-sourced closure table delivered; evidence L44, L47.
- T6 [done] — S1–S6 — H1-002 reused the exact version (link, no new entry) and closed natively: REJECTED at optimization; cumulative DB table delivered; evidence L46–L47.
- T20 [checked; MC conversion not exercised] — S1/S5/S8 — Verify and, if missing, add USDJPY (JPY profit currency) support for cost stress and LIMIT cash-risk sizing without FX guessing; commit: —.
- T21 [done] — S5/S8 — Per-asset approved cost scenarios, fresh profiles and real-tick coverage for XAUUSD, XTIUSD, GBPUSD, USDJPY H1; ask only for genuinely missing approvals; commit: —.
- T22 [closed: three measured rejections; XTIUSD technically inconclusive] — S1–S6/S8 — Run four isolated H1 library-reuse missions of v-4f4561a0… and deliver DB-sourced cumulative closures; operations; commit: —.

## Log

### L1 — Original request

```text
Hola, vamos a lanzar el pipeline/campana/ flujo completo, para la estrategia en lenguaje natural/codigo que te voy a compartir mas adelante...
El objetivo del RUN es buscar EDGE.
Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30
TimeFrame:  M15, 1 hora
Activo: EURUSD
Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)
Si a continuacion, se detalla un activo, diferente, o timeframes diferentes o riesgo diferente, pues lo vas a obviar y vas a utilizar lo detallado anteriormente.
Si te falta alguna condicion o logica, pues tu la estableces segun el contexto dado..
Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar...
Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion.
No te confudas o bloquees por periodos de teimpo utilizados para OS, recuerda que aunque ya hayamos RUN con un activo en un deterimado rango de tiempo, si utilizamos EA diferentes, los resultados seran diferentes, asi que no importa que utilicemos un rango de tiempo OOS que ya hayamos utilizado.
Montecarlo:
Caída máxima aceptable: 25%
Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)
Límite de ruina:  75% del capital inicial, 5% de las simulaciones.
Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados.

Al cerrar cada RUN, además del cierre normal, mostrame UNA tabla resumen acumulada
   con todos los RUN de la misma EA/versión (activos y timeframes anteriores incluidos),
   calculada desde la base de cada misión, nunca copiada a mano:

   | Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |

   - Marcá el RUN nuevo con ▶ y los pendientes como "en curso".
   - Si algún RUN llega a OOS, agregá columnas "Neto OOS" y "PF OOS" y "Trades"
   - Debajo, 2-3 líneas de lectura; sin elegir parámetros a partir de la tabla.

Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): ### EA08 `setforget` — vela de rechazo en pivote confirmado

**Modo:** **solo D1**. RR2, `swing_n=4`, tolerancia al nivel `0.5ATR`, limit caduca en 4 barras, cooldown3, pivotes no mayores de 150 barras. Calcular SMA50, SMA200. Ignorar velas de rango <0.8ATR. **BUY pin bar:** mecha inferior ≥60% del rango y cuerpo absoluto ≤35% del rango; o **BUY engulfing:** barra previa roja, actual verde, envolvente de cuerpo (`Close[i]>=Open[i-1]`, `Open[i]<=Close[i-1]`) y cuerpo actual >=0.8ATR. Debe existir mínimo swing confirmado con `j<=i-4`, antigüedad `i-j<=150` y `abs(Low[i]-Low[j])<=0.5ATR[i]`. Filtro favorable es **`Close[i]>SMA200[i] OR SMA50[i]>SMA50[i-10]`**, no sustituir por AND. Si pin, BUY LIMIT `(High[i]+Low[i])/2`; si engulfing, BUY MARKET a cierre. SL = min(Low[i], nivel swing cercano mínimo) -0.1ATR; riesgo permitido 0.5–3ATR; TP2R. SELL espejado por máximos de swing y sombras superiores. **Cuidado con el look-ahead:** un swing de n4 solo es observable 4 velas después de que ocurrió, nunca antes.
```

### L2 — Operator choice

`User selected: 1. Preparar soporte LIMIT auditado (value: research_limit_support)`

### L3 — Initial evidence (2026-11-28)

- `docs/DATA-COVERAGE.md:23–56` documents EURUSD on `Darwinex-Demo` / `Research-01` build 6182 through 2026-09-08, with a viable start of 2020-02-06. This covers the requested dates on that measured context, not a selection or fresh attestation of a RUN profile.
- `backend/mql5/kernel/TradeManagement.mqh:13,2155` exposes checked STOP placement; references to LIMIT at lines 101 and 2015 are not a placement API. Do not substitute a different order kind. Catalogue lookup `name=setforget` timed out; `name=EA08 setforget` returned `200 []`; neither proves absence or qualification.
- The configured explorer timed out waiting on an outside-worktree access prompt. No native fallback was exposed. The exploration budget is exhausted for the implementation map; no kernel, EA or mission was changed.
- [Darwinex execution-cost guide](https://help.darwinex.com/execution-costs), read 2026-11-28: illustrative commission of EUR 5 round trip per 1 EURUSD lot (EUR 100,000 notional), excluding spread and swap. This is a public reference, not confirmation for the mission account or historical ranges. The public instrument table redirected repeatedly. No spread points, swap amount per lot/cutoff, calendar, or validity dates were calibrated or frozen. Evidence still required: exact bound account/profile, non-overlapping incremental adverse stress justified for the evaluation window, and unambiguous frozen Monte Carlo settings.

### L4 — Continue preparation

> vamos resuelve y run!!!

### L5 — Kernel map and prior profile evidence

- Read-only in-repository explorer finished; spot-checked `backend/mql5/kernel/TradeManagement.mqh:1966–2258`. STOP-only behavior spans typed journal evidence, permission and quote predicates, final SDK send, and order/history authentication. Any new LIMIT path must refuse outside `MQL_TESTER` before opening the pending journal or reaching SDK mutation. No STOP behavior or past journal format should change.
- MT5 documents native expiration as a date/time; it does not offer a chart-bar counter. A first tick starts a chart bar, which may follow a session gap. Proposed technical hypothesis: retain GTC until the fourth observed eligible bar begins, then arm the native order's absolute expiry at the end of that bar and verify native history. This needs native proof before production design; no silent replacement with four wall-clock intervals.
- SELECT-free readback of prior approved NR7 M15/H1 `pipeline-ready.json` fields confirmed P90 drawdown ≤25%, P10 ≥1%, loss of 75% of starting capital in at most 5% of simulations, and prior incremental bounds of 0–4 points spread and 0–8.40 USD/lot/night swap (broker-server 00:00 and frozen weekly multipliers). The retained 2026-11-28 profile observations were 8 points spread and −8.5/+1.5 points long/short swap. These are precedent, not a new EA08 policy, fresh EA08 profile, or historical calibration.
- Registered separate same-clone worktree `.worktrees/ea08-setforget` at `b6ec72fc`, on branch `research/ea08-setforget`, leaving unrelated edits untouched.

### L6 — Controlled native feasibility probe launched

Added two test-only files in the EA08 worktree: `backend/tests/test_flow_kernel_limit_expiry_native.py` and `backend/tests/fixtures/mql5/tester_limit_expiry_probe.mq5.in`. Ruff passed, two opt-in cases collected, and an independent read-only review passed the tester-only guards after a verified correction made staging unique per invocation. Job `job-1` is the gated Model1 probe on historical EURUSD 2021-01-08 through 2021-01-12 (outside both EA08 windows), M15 followed by H1. It checks an actual session gap, arming a GTC LIMIT's deadline during the fourth eligible bar and verifying expiry by the first observed next bar. It uses no strategy, research database or campaign, and does not grant support or execution proof until its output is inspected.

### L7 — First run diagnosed, test corrected

- Local `GET /strategy-library` returned HTTP 200 and 224 entries; no EA08/setforget match in the names or IDs exposed by that view. This is not a proof against unindexed or inaccessible sources.
- `job-1` exited 1 after 2 failures. Both M15/H1 native probes compiled and ran; admission recorded phase −2 with native retcode 10009 (`DONE`) before testing expiry. The fixture wrongly required `PLACED` alone. Corrected the test to accept the two result codes used by the audited kernel only with no result deal and positive matching `PLACED` order readback. No kernel change and no campaign retry. `job-2` runs the corrected isolated technical probe.

### L8 — Model1 native feasibility passed

`job-2` exited 0, two passed. Actual MT5 Model1 pending BUY LIMITs remained live across the weekend through the start of the fourth observed bar, accepted native expiry during that bar, and appeared in history as EXPIRED at the first observed next bar in both timeframes. M15 placed/deadline/observed 1610149500/1610325900/1610325900; H1 1610146800/1610334000/1610334000. Zero executed trades. This validates only the tested gap scenario and USD research fixture; it does not prove LIMIT journal/replay, robustness to near-freeze modifications, SELL, Model4, or EA08 strategy behavior. No campaign, IS/OOS assessment or kernel change occurred.

### L9 — Production boundary challenge

The independent repository-local challenge found no LIMIT completion validator. `rtb.tester.backtest.run_backtest` checks the report file and returns its path (`backtest.py:1436–1451,1505`); the existing diagnostic START/END check (`:813–830`) attributes a run, not order lifetime. `pending_registry.py:184–188,234–248` provisions pre-dispatch genesis, not positive final evidence. A kernel-only change could leave a native report available after an unconfirmed expiry; it is not enough to prevent the pipeline from measuring the wrong strategy. The smallest safe expanded route is opt-in, dispatch-bound LIMIT completion validation before any consumer gets the report. Existing runs must keep their present behavior. At this point, only the gated feasibility fixture was committed; no kernel, backend admission, campaign or live-order change.

### L10 — Operator choice

`User selected: 1. Sí, agregar la validación solo para LIMIT (value: approve_limit_only_result_validation)`

### L11 — Host guard and isolated base recovery

- Host-only LIMIT guard tests: RED 6 for absent opt-in behavior; independent review identified a byte-identical active-journal replacement window; regression RED 1 before the guard carried the creation-time identity and matching directory identities through arming. Parent GREEN 138 plus Ruff; independent recheck confirmed the exact fix by inspection (no runner in verifier's worktree). New gate: strict explicit `require_limit_completion`, captured custody before any job, and a bounded v1 completion seal matching the exact dispatched journal and its final SHA-256 before any report copy. The real MQL writer and automatic lifecycle-based activation are still absent. Cooperative file observations do not eliminate same-user races or substitute for native proof.
- Broad `job-3`: 1110 passed, 1 failed, 2 deselected. The scanner hit `strategy_library/catalogue.py:235`, which is syntactically invalid in original base `b6ec72fc` and valid in `main`/`origin/main` at `f611d93f`; no EA08 diff touched it. Created a new registered worktree `.worktrees/ea08-setforget-main` (`research/ea08-setforget-main`) at clean `main`, cherry-picked only the probe (`a7ca8883`) and applied only the three host-guard paths. Preserved the former worktree and unrelated local catalogue edits. Broad verification is running as `job-4`.
- Public-path differential against a scratch checkout of prior code: exit 0, exact stdout, empty stderr, emitted namespace, report content and reserved-input refusal match. Two preliminary scratch setups failed (Windows short-path alias, then wrong fixture INI encoding); resolved the setup before comparison. No new campaign or strategy IS/OOS run was launched.

### L12 — Host guard work unit closed

Clean-base `job-4` passed Ruff and 1111 tests with 2 native-only exclusions; committed `6d7afd6c`. Together with the separately verified native feasibility fixture this proves the explicit Python report gate and the Model1 weekend mechanism, not the combined production path. Next: program-owned LIMIT dispatch identity, kernel lifecycle/replay and terminal seal, then confirm wiring and end-to-end refusal before strategy authoring or RUN admission.

### L13 — Dispatch identity and additional feasibility evidence

- `job-5`: two native January 2021 technical probes passed with tester `Model=4` requested, same gap/dates as L8; two Model1 cases not selected. Positive modification/readback and expiry matched at the first observed next bar. This is not a decisive receipt or tick-coverage claim; no strategy IS/OOS or campaign.
- Program-owned dispatch input `InpRTBRequireLimitCompletion` is emitted only on explicit host activation and included in the existing namespace digest. RED 8 for missing input support; independent review then identified a pair-iterable substitution before `dict()` normalization. Regression RED 1; now the exact same snapshot is checked before direct/attested work, ordinary pairs remain compatible, and authoring adapters still forward the caller's typed mapping. An initial implementation that copied the authoring map was caught by its existing identity test and corrected. Parent GREEN 246 plus Ruff and whitespace; independent source recheck cleared the blocker. The wider `job-6` tester and pipeline suite passed (1236 passed, 5 excluded by markers, one Starlette dependency warning), and the transport sub-slice was committed as `5e4c9fb1`.
- Production propagation map: `rtb.tester.attestation.instrument_mql_lifecycle` already owns fixed handler wrapping; MCP-authored and materialized library sources get it from `verification.py` only at mint, too late for initial compile/smoke/semantics. M1 exploratory, common driver, decisive M4/OOS and verification adapters have distinct crossings. Do not presume the boolean reaches all of them or enable based on an unauthenticated text scan. Remaining work: connect the typed requirement to the exact source/build authority, author and verify the kernel ledger/expiry and seal producer, and prove the pipeline rejects a missing seal in both ordinary and decisive paths before EA08 is admitted.

### L14 — Local slice boundary

Verified preparation slice ends at `5e4c9fb1` (probe, host opt-in seal enforcement, reserved mode transport). Start the native journal/lifecycle slice after this boundary on `research/ea08-setforget-main`. No publication or merge was requested; no kernel runtime activation or mission dispatch is established.

### L15 — Kernel seal primitive verified

`b8b6a8a6` adds the dormant tester-only writer (native program mode, matching existing journal, no active/unsettled/blocked state). Source RED 1, GREEN 141; `job-7` compiled production kernel and passed native SHA/readback-shape and default-off refusal. Independent review found direct-final-write could leave a valid marker after a late failure. Added a RED source-order assertion, changed to verified/closed staging and final no-replace MQL `FileMove` (no overwrite authority); GOLD: 216 offline passed, 5 gated exclusions; `job-8` compiled the corrected kernel and passed native wire and no-replace sandbox tests (1 passed, 4 deselected). Independent recheck cleared the source issue. This neither tests an armed full `FILE_COMMON` path nor establishes completed LIMIT lifecycle. No caller in production and no campaign.

### L16 — Typed identity verified; execution/propagation split

`373c3a70` preserves exact STOP spec bytes, separates LIMIT request tags and initial GTC state, and refuses LIMIT rows in STOP mutation/authentication. Source RED 1, 217 offline GREEN/5 gated exclusions, Ruff, independent static review, and actual clean native compile/typed-wire/default-off proof (`job-9`, 1 passed/4 deselected). No order dispatch or production adoption.

The next technical ABI is tester-gated `Trade_PlaceOwnLimit(ctx, side, entry, sl, tp, volume, intent_id, cash_risk_ceiling)`, `Trade_ServiceOwnLimits(ctx)` and `Trade_FinalizeOwnLimits(ctx)`, each returning checked `bool`. The compound T2 uses disjoint kernel and Python paths, with one shared proof contract (program-owned true, same provisioned journal, digest seal before result admission). Successful placement on the first tradable tick counts as bar one; fourth eligible observed bar arms native expiry at that bar's end; unknown/late/unreconciled states produce no admitted measurement. Existing STOP behavior and authorization remain unchanged. This is a design for verification, not a claimed implementation or extra user requirement.

### L17 — Arming reservation and closed source gate; second local slice boundary

The first writer invocations were partial because they lacked exact approved offline commands; neither wrote files. Continuations with explicit bounded commands produced the arming journal foundation and draft static tests, not native placement or dispatch propagation. Worker tests: arm RED 3 / GREEN 138; the Python draft failed collection, so the parent corrected the package import and then observed RED 5 (plus 1 non-code control) before implementing the closed authored-source gate. Parent GREEN 572 and Ruff; independent recheck cleared this dormant scope; native `job-10` compiled and ran the kernel-only probe (1 passed, 4 excluded). `74696e51` closes the second local slice after `5e4c9fb1`. Placement, servicing, and finalization were still false; the static gate reserved the three names and forced flag even through macro aliases. Nothing is published.

### L18 — Checked GTC placement in progress, still gated off

A narrower writer continuation implemented checked tester-only GTC placement behind an internal service-ready predicate that always returns false. It requires typed permissions/geometry, positive ticket/setup/readback and journal reserve before one SDK placement; no automatic call path activates it. Worker RED 3, then RED 1 on absent result-volume check, GREEN 141; independent placement review and native compile/probe `job-11` are pending. Still needed: actual chart-bar servicing/arming, timely terminal proof, positive finalization, and source-bound mandatory propagation across verification and all native drive stages. No campaign or strategy window used.

### L19 — Placement and causal arming milestones

`job-11` measured accepted, live test orders returning `ResultVolume=0.01` and no fill. Corrected checked placement to allow finite zero or exact requested volume only when zero result deal and full checked live order/zero executed deals independently agree; source RED 1 then 148 GREEN/Ruff, independent recheck, and corrected native compiled predicate `job-12` (1 pass). `a2635902` closed dormant placement. Next worker RED 3 / GREEN 144 for causal arming. Parent GREEN 151 and Ruff; independent review and `job-13` (5 passed) proved the actual kernel bar-clock while the fixture did the SDK arm, with requested Models 1/4 on M15/H1. `658a1818` commits that dormant arm support, not a production journal-to-ACK claim.

### L20 — Armed terminal integration is under test

Native worker added tester-only terminal/deal authentication, actual service-ready state and finalization. RED 4/GREEN 146; parent GREEN 153 and `job-14` compiled it without arming. Independent review found contradictory history could accept a deal later than its order's terminal timestamp and the bare missing-seal test could admit an earlier stop as expected. Parent reproduced/source-red 1, now passes the exact terminal timestamp into the checked LIMIT deal scan and verifies the native predicate; legacy STOP path remains unchanged. The negative fixture requires exact absent-seal refusal plus the same order's `ARM_ACK` then `EXPIRED` in its owned journal. Parent GREEN 229/Ruff. The technical 2021 M15 fixture uses retained captured root provenance (not retained dataset coverage or a strategy profile). `job-15` refused before dispatch on ordinary TEMP job directory DACL (`foreign writable pending principal`: 3 failed; wire probe passed). A Windows protected security descriptor at creation of the fixture's new scratch directory passes actual custody; no existing ACLs changed. `job-16` got past issuance, and all 3 armed cases refused as no seal; negative-control journal stopped at `ARM_RESERVE` with no `ARM_ACK`, locating a real native arming problem. The intended negative must retain `ARM_ACK` and `EXPIRED`, so that failure is not a pass. `job-17` runs one fresh isolated diagnostic with exact attributed test events and arm SDK retcode, without changing the lifecycle gate to let a report through. The authored static gate is still closed. Mandatory source/build propagation across all real stages remains unsatisfied; no strategy IS/OOS or campaign started.

### L21 — Native expiry and sealed report proof passed

`job-17` diagnostic measured SDK `DONE`/zero deal but the native MODIFY changed `ORDER_TYPE_FILLING` from RETURN (2) to FOK (0); the gate correctly refused. A final-send adapter restores only RETURN after validating the exact intended modification. `job-18` passed four selected native cases. Independent review then found ignored SDK-field passthrough; rejecting those raw default fields produced a safe native trip in `job-19` (3 failed). The final adapter builds a zeroed request with only validated named fields, no uncontrolled type/deviation/comment passthrough, one base send and identical SDK snapshot. Source RED/GREEN and 230 offline passes plus Ruff; independent recheck cleared that exact boundary. `job-20`: both real M15 native BUY/SELL expiries with attested journal/host seals and the exact same-journal EXPIRED-but-no-seal refusal passed (3). `job-22`: both H1 BUY/SELL also passed with tester Model4 requested (2, not a decisive attested receipt). Kernel unit `3b28c186`; no fills, release/qualification, whole-stage propagation or strategy measurements established. No OS/global or existing ACL changes; only newly created fixture scratch has explicit protected custody.

### L22 — Source binding and build scope

`f5fc3fcf` is a source-only typed evidence unit, not an execution grant: audited explicit capability, exact raw bytes and typed design; malformed/undeclared use refuses. Worker RED 9/GREEN 443; parent added tier and CR-masked-role regressions, with independent recheck and final 445/Ruff. The worker's next partial only guarded pre-mint entry points (RED 3/GREEN 232); no receipt or flag propagation. Parent implemented declared-only compiled v2 holding exact design/source/EX5 on the existing sovereign compile receipt. First focused tests passed, a foreground broad call timed out at 27s (duration), and `job-21` ran 291 passed/3 marker exclusions/1 Starlette warning. Its verifier found legacy-reader fallback on v2 and baked-source ambiguity, reproduced both (RED 2), then required explicitly v2-only reads and rejected program attestation namespaces as non-authored input. Parent targeted GREEN 16 with Ruff; broad `job-23` and source recheck pending before commit. Authoring smoke/semantic still explicitly refuse LIMIT and authored static remains closed. Future mandatory consumption must bind v2 or separate baked proof by phase; none of these changes may turn a tester-only strategy into an installable demo/real EA.

### L23 — Build and adapter milestones; pre-authoring read-only check

`job-23`: 292 passed, 3 marker exclusions, one existing Starlette dependency warning. Independent source recheck cleared v1-only default readers and the baked-source refusal. Authored v2 committed `d05d22ca`. H1 case tests committed `d9f180ab`. Native smoke/diagnostic transport can now carry literal `require_limit_completion=True` for an authenticated build with captured pending custody; RED 2, GREEN 180 incl Ruff, independent narrow inspection; commit `f1355a3a`. Legacy path omits the keyword. Calling the armed transport from the verified build and the whole driver chain is not implemented. No strategy runs.

Canonical `check_prior_attempts` ran SELECT-only against `research.db` for rough `EA08-setforget r1` shapes: EURUSD closed-bar/fixed cash risk, audited `tester_limit_4_observed_bars`, one integer `AtrPeriod` axis (12/14/16). First validation rejected `bar_close`; corrected to canonical `closed_bar` before query. M15 fingerprint `5297fa360f85242a96a05f1f61f426f2a02473d61eb9447d357ab0967db2af97`: 0 previous/0 measured. H1 `463f284432bbe8ff3c9e9bd632d8d1e3df75145585c6cb3c4d0bfe69fc734ffd`: 0/0. This is only this retained canonical family/shape, not a global holdout audit. No protected results or stored settings read. If design signature changes, recheck prior attempts before authoring. Exact interpretation confirmation still required before authoring, separately from system wiring.

### L24 — Interpretation presented for one exact approval

`EA08-setforget r1`: one portable, tester-only source; two independent EURUSD M15/H1 runs using the user-specified windows. Evaluate closed signal bars (market action at the first available tradable tick); strict local extrema over four bars on each side, confirmed only once all four right bars close; use the nearest qualifying swing within 150 bars, ties newest. Preserve all exact S2 rejection/engulfing and OR filters, pin first if both qualify. e.g. ATR 0.0010, high 1.1008, low 1.0998, open 1.1004, close 1.1006 and confirmed low 1.0997, with permitted filters: place BUY LIMIT 1.1003, SL 1.0996, TP 1.1017, four actual bars starting at placement. A still-unconfirmed low with three right bars is no trade. Engulfing alone places market next tradable tick; SELL mirrors, both use initial 0.5–3 ATR and planned 2R, priced at instrument tick size and volume rounded down under USD 50 initial price-stop risk before fees; gaps can exceed it. One pending order or position at a time; three full chart bars after position closure before reentry; unfilled expiry alone has no added cooldown. ATR Wilder baseline 14, only 12/14/16 as admissible IS tuning values, other operator rule thresholds fixed, no OOS tuning. Rendering/operational readiness remains separate.

### L25 — Exact interpretation approved

`User selected: 1. Aprobar EA08-setforget r1 (value: approve_ea08_setforget_r1_authoring)`

Approval authorizes EA source preparation with the exact L24 interpretation. It neither waives mandatory proof propagation nor makes technical fixtures evidence of strategy performance. No additional operational risk or cost policy was authorized by this response.

### L26 — Partial EA and pre-mint work reconciled

- T3: draft and source checks exist. `job-25` compiled a prior draft and passed one native synthetic Wilder test on extracted arithmetic; it did not run EA08 or exercise entry paths. The draft was edited afterward for loss tick value sizing, inclusive price boundaries and retaining a pending signal until ready on the same bar. Latest focused run: 20 passed, 112 deselected across T3 and T2; Ruff exited 1 with 10 E501 findings in the draft tests (two EA tests, eight selector-test lines). Source-contract checks do not prove MQL behavior. Latest-source compilation, behavioral scenarios and independent recheck are still required. Verify the Wilder warm-up read bound separately from the unchanged 150-bar pivot horizon. Verify that the kernel's LIMIT admission agrees with strategy sizing when generic and loss tick values differ. No source commit or strategy dispatch.
- T2: the private v2 selector checks exact design, source and EX5 and arms a native adapter with captured custody. Its focused unit checks passed; it is not called by `verify_smoke` or `verify_semantic`, and lifecycle-layout and public integration tests are missing. Static author admission and production mint stay closed; all-stage proof remains pending.
- Neither M15 nor H1 was dispatched. Qualification/registration, broker/cost and Monte Carlo freeze, both measurements and cumulative closures remain pending.

### L27 — Operator requests launch; authored work unit closed

> lanza el run por dios!!!

- No supported route currently dispatches this EA unchanged: the independently checked authored static admission and pre-mint verification refuse LIMIT, the private v2 selector is not called, and exploratory/decisive producer propagation is missing. No campaign was created. SELECT-only local profile list answered 200 with 10 READY stored rows; compatibility with the required market/windows, freshness and authorized cost/policy pins was not established.
- Fixed the 10 draft Ruff E501 findings. `job-28`: 578 passed / 2 native marker exclusions, Ruff and whitespace. `job-27` exercised the controlled authored signal decisions but failed log parsing because the fixture omitted its required sentinel; `job-29` passed with the framing corrected. A second independent source check found the exact physical pivot tie could select the older pivot due to floating subtraction. `job-31` RED was exactly tie=0 with six other fields matched; bounded price-scale comparison (far below a EURUSD tick) corrected it. `job-32` GREEN exercised BUY, SELL, an unconfirmed low, completed-bar cooldown, same-bar quote deferral/no re-dispatch, engulf-only market and newest-pivot tie using exact extracted handler with controlled inputs and stubbed order calls. It placed no orders.
- LIMIT-only kernel risk guard uses loss tick value and verified integer price cells; STOP formula and refusal remain unchanged. Source contracts RED then 101 passed / 2 marker exclusions, plus Ruff and whitespace. `job-30` compiled and passed the no-order native seal control; `job-33` compiled the final exact EA with the changed kernel and statically compared the unchanged STOP scope against baseline. Exact exported compile-only source SHA-256 `bb061e01bf74b82b200c37142c4bffd55d80db2b5144254c1dfffe3e8c8de604`. Local review slices: kernel `1dfff861`; authored EA and Wilder/source contracts `a56c6520`; controlled native test fixture `3476ac85`. These prove T3's authoring scope, not native order execution, pipeline qualification or any IS/OOS result. T2 active; T19/T4 and both RUNs remain pending. No push or merge.

### L28 — Dormant T2 lifecycle and static slices verified

- `1d5003b2` requires exactly one file-scope OnInit/OnTick/OnTester with the three direct checked LIMIT roles, one context spelling and safe preprocessing. The selector binds a current v2 build to this layout before preparing the adapter; delayed service in a newly compiled v2 receipt refused in the regression. Initial arity test caught context plus seven, corrected before GREEN. `job-34` passed 590 with 2 native marker exclusions. Independent review identified manual lifecycle calls; reproduced RED 2, corrected by reserving handler references, then 35 targeted passes plus Ruff, and independent clearance.
- `ae8604f8` adds a private pre-mint static lane requiring a strict bound source. It keeps every other static rule and dependency declaration, including the reserved program input and internal names. RED 1 then 357 passed and Ruff; independent read-only clearance. Baseline differential matched all public static findings and verdicts in eight comparison calls. Neither slice authorizes native execution. `job-35` runs a combined offline regression on both committed slices; no strategy process or campaign launched. Next dependent work: link verification to this static gate, authenticate the staged binary, and propagate mandatory proof through the other native producers.

### L29 — Pre-mint implementation under verification; no strategy dispatch

- `job-35` closed the dormant combined regression: 683 passed, 2 native exclusions, Ruff and whitespace. Native smoke/semantic adapters now re-hash staged EX5 bytes before tester dispatch against the authored v2 build digest; a swapped staged copy refuses and cleans up. Transport RED 4/GREEN 6. Direct verification requires strict authored static and kernel integrity checks, uses the bound receipt and rechecks it before accepting evidence. Missing/v1/mismatched builds and static failures do not dispatch. Ordinary static/mint remain closed.
- `job-36` focused suite passed before the broad run; broad phase: 649 passed, 2 failed, 3 deselected, one pre-existing Starlette warning. The failures were old tests requiring unbound LIMIT to refuse before attempting artifact lookup. Restored that ordering and error family; the first correction assumed a non-null deps object and then corrected the no-deps case. Independent review also caught the real MCP reservation wrapper hiding the native adapter, and the cached custody check occurring too late for a smoke claim. Preserved the native adapter through budget composition, uses v2 on declared direct smoke/semantic reservation only, rechecks custody before the claim and again at dispatch, and added a composed regression. Independent recheck cleared those two findings. Legacy composition differential matched reservation/native order, kwargs, and returned values for smoke, semantic and mint. `job-37` rechecks targeted and broad paths; `job-38` covers existing MCP and single-session reservation behavior. Not yet a completed or committed pre-mint slice. A concurrent custody change can still cause a refusal after a claim; checks are cooperative.
- Read-only API profile list returned 10 READY stored records; the projected symbol values contain no EURUSD on that API's source. This is not a search of other isolated sources, live readiness, or authority to reuse any prior profile. No campaign creation, EA08 dispatch, IS or OOS consumed.

### L30 — Authored pre-mint closed offline; all-stage transport in progress

- `job-37`: focused 20 passed; broader 653 passed / 3 live exclusions, one existing Starlette warning, Ruff and whitespace. `job-38`: 247 passed / one existing warning, same sources. Independent pre-mint recheck and legacy seam differential passed. Local commit `73a438a3` binds authored smoke and semantic eligibility, source/build/staged digest, current custody, reservation composition and host completion gate. No native EA08 smoke or semantic call was made. Scope is offline and does not qualify either market context or library materialization.
- Independent driver map confirms separately dispatched generic, exploratory Model1 and professional Model4 paths. Authored evidence cannot authenticate baked bytes or the driver’s later rebuilds. `job-39` compiled separate M15/H1 observer-instrumented temporary sources, with the same authored OnTester finalizer retained, using concrete dependency plans and the complete input-kind map. Root and feature attestation module blob hashes matched. This is compile-only feasibility, not generation authority, a native receipt, or production use.
- New host-namespace layer (uncommitted while checked) checks the trusted EX5 pin before job creation and as the digest used to derive the namespace before journal issuance. Early and during-INI substitution RED 2 then 31 focused passes, Ruff, independent clearance. Ordinary namespace/deposit behavior matched on a baseline differential; the first scratch attempt refused Windows short-path alias and the canonical scratch path passed unchanged. `job-40` checks surrounding host/adapters. Same-user replacement after final host hash is not atomic isolation. No campaign, no EA08 dispatch, no IS/OOS consumed.

### L31 — Host binary pin closed; policy interpretation needed

`job-40` passed 351 tests plus Ruff and whitespace. Independent verification cleared the staged binary pin in the host namespace; committed `813e0b9e` on the feature branch. Next engineering work is authenticated baked build binding and propagation to generic, exploratory, and decisive native dispatch, with ordinary mint still closed. Neither RUN is admissible yet. S4's “75% del capital inicial” does not say whether the measure is a loss of 75% (25% capital remaining) or a remaining balance of 75% (25% loss). NR7 is precedent only. Ask the operator to choose for EA08 before freezing the write-once policy; preserve 5% as the maximum acceptable frequency. No metrics or campaign state written.

### L32 — Operator confirms EA08 ruin interpretation

`User selected: 1. Perder el 75% del capital (value: ea08_ruin_loss_75pct)`

For both EA08 missions, the ruin event is loss of 75% of starting capital (25% remains), with frequency limited to 5% of simulations. This resolves the interpretation only; no cost range, profile, or campaign policy was written, and neither RUN dispatched.

### L33 — Dormant baked-proof and producer transport work in verification

- Parallel workers used disjoint surfaces. Baked worker RED 2/GREEN 29 adds a strict source re-derivation check from authored bytes, exact private static evidence, design timeframe and a supplied generation digest. This digest is matched but not authenticated by preflight. Public observer-kind differential matched four baseline calls. The other worker only delivered the dormant CandidateArtifacts pin and default test; no broader coverage was claimed.
- Parent reproduced absent native transport in Model1 exploratory and Model4 owned producer callbacks (RED 2, three ordinary controls passed), then bound the supplied pin through both callbacks with captured custody and without any ordinary LIMIT keywords. 37 combined focused tests, Ruff, whitespace and independent read-only clearance. No production caller installs the pin, and the generic driver and mint remain closed. Professional receipt/final-OOS sealing still follows the underlying host returning an admitted report.
- `job-41` exited 4 before collection: a named attestation test path does not exist. `job-42` uses the observed `test_relative_dependency_timeframe.py` along with actual generation/producer suites. Both current slices remain uncommitted pending that check. No MT5 tester, campaign, IS or OOS dispatched.

### L34 — Baked and owned transport slices closed; selected proof under verification

- Corrected `job-42`: 369 passed, Ruff and whitespace. Committed the exact baked source reconstruction `500630dd` and the dormant Model1/Model4 producer transports `63e1bed3`. No production candidate installs the pin yet, so these changes alone do not allow a RUN.
- Added dormant caller-independent selected-generation lookup and verification of the retained authored-normalized digest, exact regeneration and staged source, and candidate/staged EX5 against the code authority for the retained seed. Isolated storage fixture uses a real migrated in-memory database and intentionally fake compiler bytes. RED 6, 40 focused tests pass, Ruff, independent clearance on the dormant scope. `job-43` runs broader generation and production regressions before integration. No change to the ordinary mint guard, execution authority, or historical strategy data. Neither EA08 mission has started.

### L35 — Selected-generation verifier closed offline

`job-43`: 200 passed / 3 live exclusions, one existing Starlette warning, Ruff and whitespace. Committed `ac1c41b5`: read the selected generation record and bind its retained author/observer/staged digests; still no driver installation. Profile-bound GENERATED consumes the already-selected compilation without recompiling the EX5 (legacy compile does not provide relevant authority). The driver must attach the exact pin from fresh staged data for every entering or resumed LIMIT candidate and wrap generic dispatch; then connect mint and validate library materialization. `job-44` is checking additional consumers before driver composition. No campaign, no MT5 strategy dispatch and no IS/OOS consumed.

### L36 — Driver LIMIT installation under verification

- `job-44` passed 133 tests with two existing warnings; no native execution. The driver now resolves a declared LIMIT capability from the retained candidate design, validates the selected generation and the exact approved staged source/EX5, rechecks captured professional terminal/symbol/custody, and installs the pin in owned producers and the generic runner. Caller data cannot inject the pin or substitute custody. The binding is required even when resuming after GENERATED. Ordinary dispatch omits LIMIT controls.
- Initial driver `job-45` passed 305 tests with two existing warnings; independent review nevertheless found the CLI's deferred dependency factory could pin generation before this check, and generic fixed directories could collide with one-use custody. Added read-only staged preflight before that factory, matched terminal/symbol before writes, unique generic LIMIT dispatch directories, and no whole-stage automatic retries for LIMIT. Focused 20 passed plus Ruff and whitespace. Independent recheck cleared those findings, not a durable no-replay guarantee across drives. `job-46` checks the revised service and driver. Not yet a committed slice. Mint remains fail-closed; neither EA08 mission launched.

### L37 — Driver enforcement closed offline; authored mint under regression

- `job-46`: 220 passed with two existing warnings, Ruff and whitespace. Committed driver enforcement and early CLI preflight `b0c0ca22`, including generic unique job directories. This is not durable prevention of a human-authorized later drive or a native EA08 result.
- Authored mint now has a distinct program-owned bake: re-verify original v2 and static/custody, retain the original raw authored bytes and v2 receipt in its generation seed, compile exact baked bytes with no authored receipt for them, and authenticate the baked staged pair before arming the mandatory diagnostic and mission reservation. A guarded fake completion failure leaves DRAFTED and selects nothing; the ordinary semantic evidence floor still applies. Initial broad `job-47`: 440 passed, 3 live exclusions, one existing warning. Independent review found fresh authored revisions needed precedence over an unselected stale bake and compound seed digest needed rechecking against its current plan. Both reproduced RED, corrected, 7 focused passed plus Ruff and independent recheck. `job-48` runs the revised storage/mint/MCP regression; the new slice remains uncommitted.
- Library publication currently expects ordinary v1 proof and must not claim this version qualified. Target library reuse and mission capability admission are separate remaining work. Doctor help confirmed the profile-only entry point; no capture, campaign, strategy IS/OOS or native order dispatch.

### L38 — Sealed authored mint closed; publication remains unqualified

- `job-48` passed 415 with 3 live exclusions, one existing warning, Ruff and whitespace. Committed compound seed read identity `62e03499` and authored sealed baked mint `36c1fd05`. No native strategy verification was performed.
- Both bounded workers returned partial; no source edits remained. Parent finished their two scoped slices. Static/capability RED 2 then GREEN: explicit typed mission capability plus profile/captured-custody and exact authored v2 gates in the static tool; ordinary checker remains closed. Selected publication RED 2 then GREEN: baked generation compile/semantic/static evidence authenticates the exact pair and publishes in isolated fixtures, but missing native smoke remains unqualified. Independent review found misleading v1 receipt wording; RED 2, correction names selected seed/code authority, four focused tests and independent recheck pass. `job-49`: 416 passed, one existing warning, Ruff, including API layering and ordinary publication, before the final wording correction. `job-50` verifies the corrected version and relative reuse controls. Neither new slice is committed yet.
- Post-mint validation must use the frozen validation authorization and selected baked pair; never borrow authored smoke. Target reuse must independently verify its own materialized source, native proofs and market context. No strategy RUN or campaign.

### L39 — Todo reconciliation after verified mission static and publication slice

> The todo plan has not been reviewed during several tool-use turns. Check whether it still matches the work performed and update tasks where needed. Do not mark work done without verification.

- `job-50` passed 71, with 195 deselected, one existing Starlette warning and a clean whitespace check. These existing relative-timeframe controls are not proof of LIMIT reuse. The scoped independent review cleared the compile-basis correction. Commit `b1ab3d60` is the verified slice boundary (five files, 242 changed lines; branch reported 4,393 authored changed lines in 27 commits vs. origin/main). No delivery action was taken.
- Post-mint work remains in progress: the new LIMIT deadline guard test was RED (unexpected keyword) then GREEN (1 passed, 77 deselected; scoped Ruff and whitespace clean). It checks refusal after issuance but before launching; the authorization route is not wired to it, no sealed subject-bound smoke is verified, and these changes remain uncommitted. T19, T4, T5 and T6 remain pending. Neither isolated RUN has started.
- The Engram tracker mirror rejected the preceding update at its maximum observation length; the synchronized local copies are current.

### L40 — Operator: “ya? lanzaste los RUNs. resuelve y soluciona todo”

- Frozen run worktree `.worktrees/ea08-run` (detached `b1ab3d60`, own locked venv via `uv sync --locked --all-extras`) so missions import committed code while development continues elsewhere.
- M15 mission `20261128-eurusd-m15-ea08-setforget-001` prepared from the NR7 M15 template: AtrPeriod axis 12/14/16 (step 2), OAT sensitivity ±1 bounded 11..17, MC risk_policy DD P90 25%, P10 ≥1%, ruin 75%/≤5%; budgets 64 Model1 / 2 Model4 / 1 OOS / 1 drive / 0 retries / 24 h. Doctor profile 1 (sha 6b7d2cba…, captured 2026-11-29T04:26Z, Darwinex-Demo, spread 8 pts, swaps -8.5/+1.5, full real-tick coverage IS and OOS, no missing ranges). Previously approved EURUSD incremental scenario frozen (spread +0–4 pts, swap +0–8.40 USD/lot/night, cutoff 00:00 broker, multipliers 0,1,1,3,1,1,0, valid 2021-12-31..2026-10-31). Preview refused a both-false no-trade example (B5); removed it, preview PREVIEWED with four directional examples.
- Runner: preview, authorize, bind, prior attempts, register, write, compile and static passed; pre-mint smoke refused `PendingRegistryRefusal: LIMIT completion proof missing or unreadable`. No measurement, no mint, no IS/OOS.
- Root cause (read-only explorer, tester log `20261128.log:321166-321168`): LIMIT live readback compared `ORDER_VOLUME_INITIAL` exactly — observed 1.6099999999999999 vs requested 1.6100000000000001 — so pending service authority failed and the finalizer refused the seal (OnTester 0). Fix: `RtbPending_SameVolume` (|Δ| ≤ 1e-8, far below the 0.01 step) for every pending live/history volume comparison; structural test RED→GREEN. Kernel-dependent suites running. Recovery is a new isolated mission `-002` with a fresh profile; `-001` is preserved and not retried.

### L41 — M15-002 native smoke: volume fix confirmed, first real LIMIT fill not settled

- Kernel-dependent regression (`job-55`, 67 files): 3,480 passed; the volume change broke 2 predicate-pin tests (updated with an explicit `inverse_volume_fix` projection) and 2 erasure-digest tests that already fail at `b1ab3d60` (pre-existing, kernel LIMIT commits never refreshed those pins); 1 unrelated pre-existing failure in `test_strategy_library_name_selected_run.py` (also fails at `b1ab3d60`). Committed `3ee1fb9f`.
- Mission `-002` (fresh profile sha 206b0dd2…, 2026-11-29T05:06Z, same facts and frozen scenario; preview PREVIEWED) passed the old 2022-01-19 volume point, then at the first real LIMIT fill (SELL pin 2.17 lots, placed 2022-02-10 03:15, filled ~03:18:40) logged `pending_limit_terminal_unconfirmed` with no annotated predicate; smoke again refused for the missing seal. Earlier natives only proved unfilled expiry. No measurement.
- `ed04c20f` annotates every terminal-settlement refusal (limit_terminal_stamp, limit_deal_time with series sync, limit_history_order/done/deals/live/reread/terminal_state). Mission `-003` (fresh profile) will reveal the exact predicate; `-001`/`-002` preserved, not retried.

### L42 — M15-003 diagnostic: server-side LIMIT cancellation for insufficient margin

- `-003` (fresh profile, preview PREVIEWED) logged `limit_history_terminal_state`: ticket 159, state=2 (CANCELED), remaining 2.17, executed 0, deadline 0. Tester at 2022-02-10 03:18:40: `not enough money for order [#159 sell limit 2.17 EURUSD at 1.14188]` (equity 8,137.01, required margin 8,251.34 at the account's 1:30 EURUSD margin). Not a fill: the tester refused activation.
- `e18c569b`: LIMIT history settles `ORDER_STATE_CANCELED` only after full deal enumeration with zero execution, full remaining volume, not live and authenticated setup/done; service appends the existing `CANCELED` kind (grammar already allows LIVE→CANCELED) and the finalizer accepts it. Same no-fill/no-retry meaning as the checked market `REJECTED_NO_MONEY`. Structural test RED→GREEN; kernel suites 167 passed plus the 2 pre-existing digest pins.
- Economic consequence to disclose at closure: with USD 50 risk and tight stops the lot can exceed available margin at 1:30; such signals are skipped by the broker, not resized. Mission `-004` prepared with a fresh profile.

### L43 — M15-004/-005: authoring passes; drive admission and dispatch fixes

- `-004` (`e18c569b`): compile, static, sealed smoke, semantic VERIFIED, mint and generation passed; drive refused `AdmissionInvalidRequestError: profile is missing or outside repository` because the MCP `pipeline_profile_root` is the running checkout (`.worktrees/ea08-run`) and the mission lived under the root `backend/var/missions`. Missions now live under `.worktrees/ea08-run/backend/var/missions/` (gitignored).
- `-005`: authoring passed again; the detached drive owner failed at once with `AttributeError: 'Candidate' object has no attribute 'code_sha256'` in `verify_limit_dispatch_admission` — the offline test used a fake candidate shape; the minted digest lives on `strategy_designs.code_sha256`. `ef0dc210` reads `record.code_sha256` (required, non-null) and the test now uses the real storage `Candidate` (RED AttributeError → GREEN 12 passed). No measurement in either mission; both preserved, not retried.
- `-006` prepared and launched from `ef0dc210`.

### L44 — M15 RUN closed: rejected at optimization (first measured RUN)

- `-006` (`ef0dc210`, profile 1 sha via fresh capture 2026-11-29, frozen approved scenario, preview PREVIEWED): compile, static, sealed smoke, semantic, mint, generation, in-sample passed; optimization **rejected** `all_points_unprofitable: 3 grid point(s), none profitable with >= 30 trades` (AtrPeriod 12/14/16). No Model4, no OOS spent. IS (AtrPeriod 14): net −9,039.18 USD, PF 0.80, 1,217 trades, max DD 90.39%, return/DD −1.0, stagnation 1,397.9 days, win rate 30.5% (canonical PerformanceSummary from persisted deals; `ea08_cumulative_table.py`).
- Disclosure: at the 1:30 account margin, USD 50 risk with tight stops can exceed free margin; such LIMIT activations/market entries are refused by the tester (no resize), and the IS balance fell below 10k early, so later skips are likely. Not a parameter change and not used to select anything.
- Post-mint LIMIT qualification (uncommitted, offline): `verify_smoke` authenticates and arms the selected bake for minted designs; post-mint validation accepts the removed authored receipt only for LIMIT; `_LimitedAdapter` guards survive arming and an input transform keeps reused targets native (target-owned magic). Flow-level test RED→GREEN (version reaches 4/4 passed, qualified; tampered EX5 refused, nothing recorded); 991-test regression green before the adapter-transform change; broader reuse suites running (`job-73`).
- H1 mission `20261128-eurusd-h1-ea08-setforget-001` prepared in library mode (design identical to the published one except market timeframe and strategy id); fresh H1 profile capture running (`job-74`).

### L45 — Version qualified natively; H1 reuse launched

- Reuse/adapter suites (`job-73`): 1,320 passed; only the pre-existing `test_strategy_library_name_selected_run` failure. Committed `c3ddd2e0`.
- Independent verifier (risk items 2/3): two blockers. (1) Post-mint grant hashed the absent authored receipt → `TypeError`; reproduced natively (`grant_post_mint_validation` refused, zero effect). Fixed in `0d53bd45`: the grant pins `rtb-limit-selected-build-v1|attempt|source|ex5` for a minted LIMIT bake, receipt bytes otherwise (RED→GREEN). (2) Absolute 1e-8 volume identity could equate 1e-8/2e-8 lots on hypothetical micro-step symbols. A relative bound changed kernel bytes, which correctly made the minted workspace unverifiable (`the workspace kernel copy is not the audited kernel`). `47ff9657` restores the minted kernel bytes (sha 5339512f…); limitation kept and disclosed: tolerance 1e-8 lots, EURUSD step 0.01; symbols with steps near 1e-8 are out of scope for this version.
- Native qualification on M15-006 (`47ff9657`): register → grant (1 Model1 dispatch) → post-mint smoke passed → refresh: `v-4f4561a007d34cc2e14abd81149de82e`, manifest `fb6d9c41…`, compile/static/semantic/smoke passed, qualified, durable authority retained. Attempt evidence 1–2 preserved under renamed files.
- Regression `job-77`: 781 passed; one setup error in `test_mcp_post_mint_validation.py` passed on isolated rerun (40 passed) — transient while the kernel file was being restored.
- H1 mission `20261128-eurusd-h1-ea08-setforget-001` (library mode, same version/manifest, requested AtrPeriod 14, 7 doctor coverage windows, preview PREVIEWED) launched (`job-79`).

### L46 — H1-001: reuse authoring passed; dispatch provenance fix

- H1-001 (`47ff9657`): library materialization of `v-4f4561a0…`, target compile/static/sealed smoke/semantic/baked mint passed, candidate link recorded (no new library entry). Drive failed immediately: `verify_reuse_dispatch_provenance` required the authored compile receipt that a minted LIMIT bake removes (`trusted compile receipt is missing or malformed`). Outcome NEEDS_DECISION (technical); no measurement.
- `04e188ae`: reuse dispatch provenance authenticates a LIMIT target by its selected generation seed/code authority (same witness as publication); ordinary targets unchanged. Unit test RED→GREEN. Reuse suites regression `job-81` running. H1-002 prepared (fresh profile) and launched (`job-82`); H1-001 preserved, not retried.

### L47 — H1 RUN closed; both RUNs rejected at optimization

- H1-002 (`04e188ae`, fresh profile, frozen scenario, preview PREVIEWED): reuse authoring, drive, smoke, in-sample passed; optimization rejected `all_points_unprofitable` (AtrPeriod 12/14/16, none profitable with ≥30 trades). No Model4, no OOS spent. IS (AtrPeriod 14): net −3,264.21 USD, PF 0.84, 561 trades, max DD 35.72%, stagnation 1,398.4 days, win rate 31.0%.
- Cumulative DB table (`ea08_cumulative_table.py`): H1 rejected/optimization −3,264.21/0.84/561/35.72%/31.0%; M15 rejected/optimization −9,039.18/0.80/1,217/90.39%/30.5%. Technical stops without RUN results: M15 -001…-005, H1-001 (all preserved, none retried).
- Residuals: technical-attempt mints (M15 -004/-005) may have left unqualified pending versions; write-once, not removed. Volume identity tolerance stays 1e-8 lots (minted kernel bytes). Pre-existing failures unchanged: 2 erasure-digest pins in `test_flow_kernel_pending_observation.py`, 1 in `test_strategy_library_name_selected_run.py`. Branch `research/ea08-setforget-main` not pushed or merged.

### L48 — Operator: “realizamos v2 onorimero evaluamos v1 en XAUUSD XTIUSD GBPUSD USDJPY 1h?”

Recommendation given: evaluate v1 first (cheap reuse, separates asset vs logic; v2 without an operator hypothesis would overfit). Caveats raised: USDJPY profit currency JPY may be unsupported by cost stress; only previously approved cost scenarios may be applied; added trials raise search cost. Operator selected: **“v1 en los 4, incluido USDJPY”** — “Igual que la anterior, pero primero verifico y, si hace falta, agrego soporte de costos para ganancias en JPY.”

### L49 — Four-asset H1 batch: three rejected, USDJPY stopped by an invalid sensitivity domain

- Costs: each asset froze the operator-approved EA06 scenario unchanged after a fresh Darwinex-Demo capture within the EA06 observation ceilings (XAUUSD spread 41 / swaps −54.1/29.9; GBPUSD 19 / −3.7/−3.6; USDJPY 12 / 9.2/−19.1; XTIUSD frozen in -001). All previews PREVIEWED.
- XAUUSD H1: REJECTED optimization — IS −1,704.28, PF 0.89, 463, DD 23.24%, win 31.5%. GBPUSD H1: REJECTED optimization — −1,698.36, PF 0.91, 520, DD 27.02%, win 32.5%.
- XTIUSD H1 -001: technical stop before admission (`detached owner handoff timed out before admission`, no orphan, no measurement); -002 prepared, not run.
- USDJPY H1: IS +580.92, PF 1.04, 490, DD 15.39%, win from DB pending; optimization PASSED (funnel shortlist). Sensitivity grid point (AtrPeriod 15, offset −1 from selected 16) aborted: the EA's OnInit accepts only 12/14/16 (`tester stopped because OnInit reports incorrect input parameters`) → `LIMIT completion proof missing` → INCONCLUSIVE (exit 4), no robustness verdict, no Model4/OOS. Root cause is the preparation choice of ±1 sensitivity (L40), outside the approved/EA input domain; the pinned robustness config is write-once, so the same candidate cannot proceed.

### L50 — Operator: sensitivity protocol for the remaining H1 assets

Operator selected **“Base fija 14, sensibilidad en 12 y 16 (recomendado)”** — “Sin optimización: AtrPeriod 14 es la base del IS, revalidación y OOS; 12 y 16 se usan solo como vecinos de robustez. Respeta el rango del EA en todos los casos.” Applied to new missions USDJPY H1 -002 and XTIUSD H1 -002 only: optimization axes `[]`, sensitivity AtrPeriod step 2, n_steps 1, bounds 12..16 (grid checked offline: 14, 12, 16 as integers). Costs, MC policy, budgets and windows unchanged. Earlier closed RUNs keep their original protocol (their fixed-14 IS was already unprofitable). USDJPY-001 preserved as INCONCLUSIVE; it is not resumed.

### L51 — Final fixed-14 closures; no OOS spent

- USDJPY H1 -002: native REJECTED at walk-forward after fixed-point selection and passing sensitivity. IS +580.92 USD, PF 1.04, 490 trades, max DD 15.39%, win rate 35.3%. Profitable fold fraction 0.3333 (minimum 0.60); largest fold share 1.0000 (maximum 0.65). No MC, Model4 or OOS. No empirical JPY cost-conversion test at MC.
- XTIUSD H1 -002: version reuse linked, pre-mint checks passed. SELECT-only mission DB: candidate COMPILED, drive exit 4 INCONCLUSIVE, one attempt, `LIMIT completion proof missing or unreadable`; zero candidate_backtests and zero oos_results. Correlated the drive smoke's issued namespace (smoke-limit-29194c0935ef4265a3408051b9ef9051) with the native agent's 20261129 journal. Its test start is 11:49:39.760; at 11:50:14.604 the tester reports order #298 BUY LIMIT canceled due to end of test, then OnTester result 0. No admitted seal. Pre-mint smoke success is not drive smoke success; no smoke balance is an IS measurement. The different -001 handoff timeout remains preserved. Zero retries; no new mission launched.
- Correction to L49's heading: the original four-asset batch had two measured rejections and two technical stops. Final outcomes across the four requested new symbols: three measured rejections, one technical stop without measurement; cumulative unique measured symbol/timeframe combinations including EURUSD: five (four distinct measured symbols). No strategy changes or OOS dispatch.
