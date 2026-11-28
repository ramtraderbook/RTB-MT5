# EA06 squeeze rev. 1 — EURUSD
Two isolated research missions; one chart-relative source version. No demo/live orders.

## Specs
S1: “El objetivo del RUN es buscar EDGE.” EURUSD only. “Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30”. M15 and H1 independently. USD 50 initial price-stop risk excluding fees; no lot rounding up.
S2: Confirmed closed-bar BB20,2; BW=(upper-lower)/SMA20. Any of six preceding bars at/below its own trailing nearest-rank P20 including itself. Long close above upper and SMA, short mirror. Enter next bar; SL=min(previous low,signal close−0.8 ATR14), short mirror. TP from the pre-send executable quote (Ask for long, Bid for short) ± RR times quote-to-stop distance. No post-fill recalculation. Cooldown starts at confirmed entry. No invalid or >3.5 ATR stop, no VOLATILE (ATR14 > 2× its trailing 100-bar mean), no cooldown entry or overlapping positions. SL/TP exits only. M15 look/RR/cooldown 160/1.6/16; H1 120/2/8. Generic, no literal market/period/window.
S3: USD 10000; MC DD 25%, P10 >=1%, critical loss 75%, frequency <=5%. Fresh Darwinex-Demo native contract/cost proof before evaluation; approved incremental spread 0–4 points and swap 0–8.4 USD/lot/weighted night within verified observation bounds. No retrospective tuning. Per mission 64 Model1, 2 Model4 revalidations, 1 OOS, 1 admission, zero retries, 24h.
S4: “Al terminar, entregá el cierre en el chat: etapas, motivo y UNA tabla acumulada derivada de cada base, incluida la misión H1 detenida. Columnas: activo, TF, resultado, etapa del rechazo, profit IS USD, PF, trades, DD máx. y win rate. Marcá ▶ en el RUN nuevo; agregá neto, PF y trades OOS solo si se midieron. No conviertas datos ausentes en ceros.”
S5: “No modifiques ni reintentes esa misión.” “Conservá literalmente la intención publicada. Expresá el preset H1 mediante los inputs admitidos: `lookback=120`, `rr_x10=20`, `cooldown_bars=8`.” “Antes de crear otra campaña, comprobá con el mismo criterio del materializador que el diseño destino es admisible. El preview de compatibilidad por sí solo ya pasó una vez y no detectó el problema.”
S6: “La sesión anterior terminó sin autorización explícita para una misión H1 nueva. Si no te la doy junto con este prompt, pedímela una sola vez antes de crearla. Con autorización, usá una base aislada nueva y el runner compartido. No repitas M15 ni cambies los criterios a partir de su resultado.”
S7: “Verificá cobertura y costos con captura propia vigente de Darwinex-Demo: spread observado ≤8 puntos, estrés adicional 0–4 puntos; swap absoluto observado ≤16,8 puntos, estrés adicional 0–8,40 USD/lote/noche ponderada. No dupliques comisiones ni amplíes límites.”

## Tasks
T1 S1–S2: published source resolved from authenticated durable authority; exact requested manifest, qualified — done (retained local evidence, no commit).
T2 S1–S3: isolated M15 through shared runner reached economic rejection at optimization; OOS unspent — done (retained local evidence, no commit).
T3 S1–S5: diagnose stopped H1, read both DBs, verify and save new H1 library draft with production checks — done (local draft, no commit).
T4 S3, S5–S7: authorize, freshly capture Darwinex-Demo coverage/cost evidence and preflight the exact new target before campaign creation — done (local evidence, no commit).
T5 S1–S7: shared runner on a new empty isolated DB; closure verified from retained evidence and all three databases — done (local evidence, no commit).

## Log
L1: Operator requested EA06 squeeze as described in conversation, confirmed interpretation and both mission budgets/cost method. No launch as of preparation.
L2: Prior-attempt coverage query returned measured_count=0 for proposed M15/H1 shapes; name scan of 555 primary/mission databases found no squeeze. Catalogue HTTP timed out, durable authority not yet ruled out. Historical coverage Research-01 build 6182 includes both windows; current profile check pending.
L3: GET /strategy-library?name=squeeze returned HTTP 200 []. Operator: “Sí, usar la cotización para ambos lados”. No kernel changes.

L4: M15 native spread 8 points, swaps -8.5/+1.5 points. Refused previous 6-point cap before campaign creation. Operator authorized 8 observed and 0–4 incremental points for both missions. H1 needs its own capture.

L5: Operator continuation constraints (verbatim):

> No repitas M15. La misión `backend/var/missions/20261127-eurusd-m15-squeeze-001` cerró con
> rechazo económico en optimización: IS −8.084,16 USD, PF 0,82, 1.327 trades, DD 88,55%, win
> rate 36,17%. No consumió OOS.
>
> Diagnosticá H1 desde
> `backend/var/missions/20261128-eurusd-h1-squeeze-001/evidence/unattended-run.json`. La
> preparación pasó, pero materializar la EA falló: `preset()` en
> `preparation/prepare_library_runs.py` de la misión M15 cambió “16” por “8” en `behavior`, que
> es inmutable en la biblioteca. H1 dejó una campaña y un diseño, cero candidatos, cero
> backtests y cero OOS. No modifiques ni reintentes esa misión.
>
> Prepará la corrección en modo `library`, sin reescribir MQL ni publicar otra EA:
> - Versión exacta: `v-4108072c6d3b1026b1c1584976983c3d`
> - Manifest SHA-256: `44e164e4ceabee4437784d5b29270e6ea65040d4e15eed51592f312c1cecde81`
> - Conservá literalmente la intención publicada. Expresá el preset H1 mediante los inputs
> admitidos: `lookback=120`, `rr_x10=20`, `cooldown_bars=8`.
> - Antes de crear otra campaña, comprobá con el mismo criterio del materializador que el
> diseño destino es admisible. El preview de compatibilidad por sí solo ya pasó una vez y no
> detectó el problema.
>
> La sesión anterior terminó sin autorización explícita para una misión H1 nueva. Si no te la
> doy junto con este prompt, pedímela una sola vez antes de crearla. Con autorización, usá una
> base aislada nueva y el runner compartido. No repitas M15 ni cambies los criterios a partir de
> su resultado.
>
> Límites por misión: EURUSD H1, IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30;
> capital 10.000 USD, riesgo al stop 50 USD antes de costos. Monte Carlo: DD máximo 25%, P10
> neto mínimo 1%, ruina = pérdida del 75% del capital en no más del 5% de simulaciones. Verificá
> cobertura y costos con captura propia vigente de Darwinex-Demo: spread observado ≤8 puntos,
> estrés adicional 0–4 puntos; swap absoluto observado ≤16,8 puntos, estrés adicional 0–8,40
> USD/lote/noche ponderada. No dupliques comisiones ni amplíes límites. Hasta 64 Model1, 2
> revalidaciones Model4, 1 OOS, 1 admisión, cero reintentos y 24 h.
>
> Al terminar, entregá el cierre en el chat: etapas, motivo y UNA tabla acumulada derivada de
> cada base, incluida la misión H1 detenida. Columnas: activo, TF, resultado, etapa del rechazo,
> profit IS USD, PF, trades, DD máx. y win rate. Marcá ▶ en el RUN nuevo; agregá neto, PF y
> trades OOS solo si se midieron. No conviertas datos ausentes en ceros.

L6: Both canonical `--summary-only` commands exited 0 (inspection only). The SELECT-only projection from the M15 DB confirmed net -8084.16 USD, PF 0.82, 1327 trades, max drawdown 88.55%, win rate 36.17%, optimization `all_points_unprofitable`, no OOS. H1 has one campaign, one DRAFTED design, no candidates/backtests/OOS; the runner evidence records `immutable design intent: behavior differ`.

L7: Direct materializer checks on a read-only snapshot reproduced the refusal with the old persisted H1 design. A corrected copy passed the same production target-declaration, direction, intent, effective input and source-bound checks with the authenticated origin `behavior` byte-exact; the sole design change was restoring `behavior`. Retained source SHA-256 `5097dcaa2d8c9ed88b420d533837038bf88381095606d7e126924221fac7a338`. The stopped H1 database/evidence hashes were unchanged across the probe. The historical profile preview was not executable on recheck (not a stored READY schema-v2 Model-4 provenance-valid profile); this is not a new profile/cost check or clearance to launch. Non-launchable draft `backend/var/diagnostics/ea06-squeeze-h1-preflight.json` omits profile and new strategy identity and was checked again after serialization. No MT5, campaign creation, source write, publication or dispatch.

L8: Operator selected “Sí, autorizo la misión nueva” for the new, isolated EURUSD H1 mission with the exact version and limits above, conditional on passing current Darwinex-Demo coverage/cost and exact-design checks before campaign creation. Neither existing mission may be repeated.

L9: For `20261128-eurusd-h1-squeeze-002`, profile-only job-1 exited 0. `evidence/cost-policy-freeze.json` records native Darwinex-Demo spread 8 points and swaps -8.5/+1.5 points; incremental scenario stays 0–4 points and 0–8.40 USD/lot/weighted night. `evidence/canonical-preflight.json` records all seven exact real-tick windows with no missing ranges, both-direction executable compatibility, repeated production materializer design/input checks with the fresh profile, and a passing canonical mission preview with zero campaigns/designs/candidates/backtests/OOS. Profile SHA-256 `e24f4103a1d986b140f8a40c596edd8fcc0abdbced41b65b0eaa5963281ef832`. The exact validated runner configuration is `backend/var/missions/20261128-eurusd-h1-squeeze-002/runner-prepare.json`.

L10: Submitted one shared runner invocation as `job-2` for mission `20261128-eurusd-h1-squeeze-002`; wait on the job exit event. Inspect retained `evidence/runner.console.stdout.txt`, `evidence/runner.console.stderr.txt`, `evidence/runner.exit-code.txt`, `evidence/unattended-run.json` and the three DBs before reporting any verdict. No retries authorized.

L11: `job-2` exited 0 (shared runner protocol completion); the native drive exited 3 and the submitted mission with native evidence is `REJECTED`. Materialization reused the exact immutable version/source/manifest, and mint recorded evaluation link `reuse-20261128-eurusd-h1-squeeze-run-002-candidate-20261128-eurusd-h1-squeeze-c002`; no second EA was published. Compile, static, smoke, semantic, mint and in-sample cleared. The retained reason is `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`. Verified in-sample projection: -2429.00 USD, PF 0.87, 541 trades, max DD 28.39%, win rate 31.42%. No robustness results, Model4 attempts, OOS dispatch owner or OOS row. Budget reservations: six Model1 and one drive admission, no retries. Console stderr was empty. All three DBs were checked read-only; neither prior mission was rerun. Report: `backend/var/reports/20261128-eurusd-h1-squeeze-c002/optimization-20261127-200656.html`.