# Kumo Breakout v1 — XTIUSD H1 unattended RUN
Operations only: reuse the exact approved Kumo EA (source SHA 310d7b42...), no app edits, no demo/live trading.
Preserve the closed EURUSD Kumo 001-003 records.

## Specs
- S1: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10"; "TimeFrame:  1 hora"; "Activo: XTIUSD".
- S2: "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)"
- S3: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..."
- S4: "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S5: "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."
- S6: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S7: "Estrategia en lenguaje natural/o referencia a EA de la biblioteca (http://localhost:5183/strategies): Kumo Breakout"

## Tasks
- T1 [S4,S7] inline, done: approval L3, single publication L4; commit: n/a.
- T2 [S1,S6] inline, done: profile/coverage and cost freeze L5-L6; commit: n/a.
- T3 [S1-S7] inline, done: canonical RUN reached native CANDIDATE_REJECTED at optimization, verified L7; commit: n/a.

## Log
### L1 — original request (verbatim, see S1-S7)
Full text retained in the conversation of 2026-10-31; identical to odd/tasks/run-eurusd-h1-kumo-breakout-unattended.md S1 except "Activo: XTIUSD" and "Kumo Breakout".

### L2 — read-only findings
Library: name filter "Kumo Breakout" returns []; only entry strategy-20261030-eurusd-h1-kumo-breakout-003 is pending-f189e9f48f5fc26b4fed2d87, versions [] (never published, no version_id). Library mode impossible until published.
Source 003/source/kumo-breakout.mq5 SHA 310d7b42... is chart-relative (PERIOD_CURRENT dependencies, _Symbol/_Period): S4 satisfied without edits.
Prior measured attempt: EURUSD H1 Kumo 003 CANDIDATE_REJECTED at sensitivity (robust_point_fraction 0.5 < 1.0).
Market change EURUSD->XTIUSD is material per docs/AUTHOR_INTENT_CONFIRMATION.md: renewed approval required.
Approved XTIUSD cost scenario exists (Holy Grail XTIUSD RUN L9-L10, native observation 2026-11-01T01:22Z): +0..2 spread points, +0..64.85 USD/lot/night, weights [0,1,1,1,1,1,0].
External scope grants were per-RUN; need extension.

### L3 — explicit package approval
User: "si aprobado", answering the exact package question: kumo-breakout v1 on XTIUSD H1 (Ichimoku 8/29/34 + AO, same entry/exit/stop/50 USD risk, Darwinex-Demo USD10000), single publication of pending-f189e9f48f5fc26b4fed2d87 then library-mode reuse, reuse of the approved XTIUSD cost scenario frozen before evaluation, and extension of C:/MT5/Research-01, MetaQuotes Common and the evidence signer to this RUN for capture/compile/backtest/signing only. No demo/live trading.

### L4 — single publication and qualification
Metadata: name Kumo Breakout; supported inputs TenkanPeriod 7..9, KijunPeriod 28..30, SenkouPeriod 33..35 (exactly the original design's declared bounds). Script preparation/publish_existing_version.py (adapted XAUUSD precedent) job-1 exit0/18s: bind origin 003, register, get, grant pmv-b68515143d6140c1b24261c7f236150a, one post-mint smoke passed, refresh, get. Version v-f189e9f48f5fc26b4fed2d8746fa9ff0, manifest 2f1d73ba84cee7a45759fda8a6f487fb0c65e148ac369683558b65059ccc7922, source 310d7b42... unchanged, qualified=true, compile/static/semantic/smoke passed. Evidence evidence/origin-publication.json. Same library strategy, no duplicate.

### L5 — target declarations and profile capture launched
preparation/prepare_profile_declarations.py: design from Kumo 003 (strategy_id/symbol retargeted only), pipeline from approved Holy Grail XTIUSD pipeline (same MC risk_policy 25/P10 1%/ruin 75%/5%, identical approved cost_stress) with sensitivity replaced by percentage-oat-v1 over Tenkan 7-9/Kijun 28-30/Senkou 33-35; pipelineSHA 7cd3b334da84af438d14e5a0b19777292e8859a9a1eb30289cbd026aec2bbb15. Prior attempts (main research.db, ro) measured_count 0. Fresh --init-db, 0 campaigns. Doctor profile-only capture launched as job-2. finalize_library_mission.py prepared (cost freeze, LONG/SHORT previews, runner config, M1 budget 48/2 M4/1 OOS/1 drive/0 retries/46800s), compiled, not run yet.

### L6 — profile verified, preparation frozen, RUN launched
Job-2 exit0/3m09, stderr empty: profile1 completed, all 7 windows covered==tradable, missing_ranges []. Finalize first attempt refused LONG preview (my script omitted expected_manifest_sha256; selection unknown). Removed only that failed attempt's two own outputs (cost-policy-freeze.json, library-reuse-previews.json; no evaluation), added the digest, reran: LONG/SHORT compatible/qualified/executable, all 10 criteria compatible; cost_stress identical to approved freeze; frozen-preparation.json storedSHA d1e73d50..., runtimeSHA 5e4b36b4..., 0 campaigns. Launched canonical shared runner as job-3 (stdout/stderr evidence/runner.*.log). No outcome yet.

### L7 — native economic rejection verified
Job-3 exit0/3m33, runner stderr empty. Mission mission-6f84c0d89f7747248c0612f426a977c4 REJECTED (native_economic_rejection); candidate 20261031-xtiusd-h1-kumo-breakout-candidate-001 CANDIDATE_REJECTED from BACKTESTED, reason optimization:rejected:all_points_unprofitable:points=1:min_trades=30; drive job c80214d22ff84139974b990d2bae4df9 failed (gate). Transitions: minted, compiled, smoke passed trades=18, backtested trades=62. Compile/static/smoke/semantic/mint passed, no REFUTED/EXIT_UNOBSERVED; materialized exact source 310d7b42 from v-f189e9f4, publication linked; durable_authority_unavailable warning reported (not repaired). Canonical IS (CandidateBacktestRepository in-sample backtest1, inputs 8/29/34, 2022-01-01..2025-10-31, _window summary): net -1273.29, gross +921.43/-2194.72, PF 0.42, ret/DD -1.0, 62 trades/124 deals, maxDD 1273.29/12.73%, stagnation 1339.42 d, expectancy -20.54, win 20.97%, avg win 63.94/avg loss -43.63, final 8726.71, traded 2022-01-10 05:00..2025-09-01 10:00:40 (broker time). Currency unavailable in runner projection. 0 OOS/professional attempts/WF/sensitivity/MC rows; reservations 6 MODEL1 + 1 DRIVE_ADMISSION. Reports HTTP200: in-sample-20261031-230320.html, optimization-20261031-230529.html, index. No retry, retuning or cost change.
