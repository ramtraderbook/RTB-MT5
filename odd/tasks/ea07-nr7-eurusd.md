# EA07 NR7 EURUSD research runs
Branch: `research/ea07-nr7-eurusd`. The three native evaluation campaigns are separate; approval is conditional on validated preparation.
No publication, credential access, modification to prior campaigns, or live trading.

## Specs
S1: “### EA07 `nr7` — rango mínimo 7

  **Modos:** scalp M15 RR1.5 cooldown10; swing H4 RR2 cooldown6; daily D1 RR2 cooldown4.
  Candidata `j` dentro de **1,2,3 barras previas**: `High[j]-Low[j]` igual al mínimo de los 7
  rangos terminados en `j`; rango positivo. No debe haber cierre por encima de `High[j]` ni
  por debajo de `Low[j]` en barras intermedias `j+1..i-1`. **BUY:** `Close[i]>High[j]` y
  `EMA50[i]>EMA50[i-5]`; SL=Low[j]-0.1ATR; TP RR. SELL simétrico. No usar stop-entry del libro
  original: esta implementación entra en mercado después de cierre confirmatorio. Excluir
  VOLATILE.”
S2: “por dios lanza los Run!!! EURUSD 15m 1h y 4h!!!”
S3: “si” approves: “**EA07 `nr7` v3:** M15 y H4 quedan iguales. H1 usa **2R y 6 barras de cooldown**, con las mismas reglas NR7. Con Ask `112` y SL `99`, el TP sería `138`; si está `VOLATILE`, no entra.” The verified v2 source is the baseline; D1 is unchanged and not among the requested RUNs.
S4: The same “si” approves: “**Tres campañas aisladas:** IS **2022-01-01 → 2025-10-31**, OOS **2025-11-01 → 2026-08-30**, **USD 10.000** de capital y **USD 50** de riesgo inicial al stop por operación.” “**Monte Carlo:** DD P90 ≤25%, beneficio P10 ≥1%, pérdida crítica del 75% con frecuencia ≤5%. Captura nueva de costos y cobertura en Darwinex-Demo, sin ampliar los límites usados en EA06.” “**Desatendido:** hasta 64 Model1, 2 revalidaciones Model4 y **un único OOS por modo** si supera los filtros; 24 h por campaña y sin reintentos.” “Si la cobertura, la reserva del OOS o los costos no se pueden validar, no despacho la campaña afectada.”

S5: “si continua por dios!!!” approves: “probar el margen del stop en `0,08 × ATR` y `0,12 × ATR` solo en sensibilidad, manteniendo `0,10 × ATR` como base y para el OOS de los tres modos” and “No cambiarían las señales, el RR ni el riesgo por operación.”

## Tasks
- T1 [done] — S1–S3 — H1 2R/6 added to the same EA; M15/H4/D1 preserved — worktree + independent verification — `66b94633`.
- T4 [blocked: independent verifier timed out] — S1, S3, S5 — Bounded stop-buffer input and offline baseline/OAT grid checks implemented, `9dfe0ac0`; independent result unavailable. Campaign-level isolation of alternatives is T2.
- T5 [in progress] — S1–S5 — Supply diagnostic evidence for the already-approved positive and volatility-refusal cases, without any signal/execution change — worktree + independent verification — commit pending.
- T2 [pending] — S2–S5 — Prepare and validate distinct campaign declarations, prior-attempt check, holdout, cost evidence, profile, and admission — parent/native — M15 profile capture outstanding; commit pending only for versioned deliverables.
- T3 [pending] — S2–S5 — Dispatch each admissible isolated RUN under its frozen limits and report retained evidence; no unauthorized reruns — parent/native — operational evidence, no run-data commit.

## Log
L1 — Original scoped EA request:

### EA07 `nr7` — rango mínimo 7

  **Modos:** scalp M15 RR1.5 cooldown10; swing H4 RR2 cooldown6; daily D1 RR2 cooldown4.
  Candidata `j` dentro de **1,2,3 barras previas**: `High[j]-Low[j]` igual al mínimo de los 7
  rangos terminados en `j`; rango positivo. No debe haber cierre por encima de `High[j]` ni
  por debajo de `Low[j]` en barras intermedias `j+1..i-1`. **BUY:** `Close[i]>High[j]` y
  `EMA50[i]>EMA50[i-5]`; SL=Low[j]-0.1ATR; TP RR. SELL simétrico. No usar stop-entry del libro
  original: esta implementación entra en mercado después de cierre confirmatorio. Excluir
  VOLATILE.

L2 — Exact issued interpretation:

**EA07 `nr7` · v2 — interpretación para aprobar**

| Modo | Temporalidad | TP | Cooldown |
|---|---|---:|---:|
| Scalp | M15 | 1,5R | 10 barras |
| Swing | H4 | 2R | 6 barras |
| Daily | D1 | 2R | 4 barras |

- **Candidata:** entre las tres barras anteriores al cierre `i`, califica la que tenga rango positivo e igual al mínimo de las siete barras que terminan en ella. Los empates con el mínimo valen. Ningún cierre intermedio puede quedar fuera de su rango. Si varias confirman la ruptura, manda la más reciente.
- **Entrada:** compra si `Close[i] > High[j]` y `EMA50[i] > EMA50[i-5]`; venta con ambas desigualdades invertidas. Una sola evaluación al primer tick de la barra siguiente. Se entra a mercado, sin órdenes pendientes ni reintentos dentro de esa barra.
- **Volatilidad:** uso `ATR(14)` de la barra cerrada `i`. Es `VOLATILE` si supera estrictamente **2 veces** la media de los últimos **100 ATR(14)** cerrados, incluido `i`. Si faltan datos válidos, no opera. Tomé la regla de EA05 como precedente, no como estándar del programa.
- **Salida y riesgo:** SL en `Low[j] − 0,1 × ATR` para compra, o `High[j] + 0,1 × ATR` para venta. El TP usa el RR del modo, calculado desde la cotización de entrada (Ask/Bid); el precio ejecutado puede cambiar el RR efectivo. Sin otras salidas ni reversión. Máximo una posición propia; el cooldown cuenta desde la última entrada confirmada, no desde el cierre. El tamaño se calcula con el riesgo monetario declarado para cada RUN, sin monto por defecto.

**Ejemplo hipotético:** en M15, una candidata válida `[100, 110]` rompe con cierre `111`, EMA50 de `104` a `105` y ATR `10`. Si el Ask es `112` y los filtros permiten entrar: **compra, SL `99`, TP `131,5`**. Si en cambio el ATR es `21` con media `10`, **no opera**, aunque la ruptura confirme.

¿Aprobás esta **EA07 `nr7` v2** para preparar el MQL5? Esa aprobación no lanza campañas ni backtests.

L3 — Operator: “si”

L4 — Operator: “por dios lanza los Run!!! EURUSD 15m 1h y 4h!!!”

L5 — Operator: “si”, in direct approval of:

- **EA07 `nr7` v3:** M15 y H4 quedan iguales. H1 usa **2R y 6 barras de cooldown**, con las mismas reglas NR7. Con Ask `112` y SL `99`, el TP sería `138`; si está `VOLATILE`, no entra.
- **Tres campañas aisladas:** IS **2022-01-01 → 2025-10-31**, OOS **2025-11-01 → 2026-08-30**, **USD 10.000** de capital y **USD 50** de riesgo inicial al stop por operación.
- **Monte Carlo:** DD P90 ≤25%, beneficio P10 ≥1%, pérdida crítica del 75% con frecuencia ≤5%. Captura nueva de costos y cobertura en Darwinex-Demo, sin ampliar los límites usados en EA06.
- **Desatendido:** hasta 64 Model1, 2 revalidaciones Model4 y **un único OOS por modo** si supera los filtros; 24 h por campaña y sin reintentos.

**¿Aprobás esta ficha para preparar y lanzar los tres RUNs, incluido ese único OOS por modo?** Si la cobertura, la reserva del OOS o los costos no se pueden validar, no despacho la campaña afectada.

L6 — Read-only preparation: documented EURUSD coverage is Darwinex-Demo/Research-01/build 6182 as of 2026-09-09, not fresh evidence (`docs/DATA-COVERAGE.md:25–35`). Bounded isolated worktree at `.worktrees/ea07-nr7-eurusd` from `1cd616d0`, preserving the other branch. The known fixed strategy can use a one-point optimization, but the native sensitivity config requires a real, named base parameter and positive steps (`backend/src/rtb/sensitivity/config.py:166–167,194–196`; `backend/src/rtb/sensitivity/grid.py:160–166`). No sensitivity parameter or perturbation is yet approved. The final design shape and structural prior-attempt fingerprint depend on that open decision; the standalone H1 source draft adds only the already-approved mode and does not authorize authoring a typed campaign design. No profile, database, native dispatch or measurement performed.

L7 — T1 verified: H1 `2R/6`; reversing the new H1 branch and revision comment restores v2 source bytes. Writer RED 1 failed/7 passed (missing H1), GREEN 8 passed, adjacent suite 18 passed, Ruff clean. Independent RED/GREEN reproduced, and H1 production static validator passed an in-memory fixture; removing the ATR dependency declaration correctly failed. Independent probe’s first attempt lacked two fixture fields and was corrected, not a passing check. Parent reran the 18 source checks and Ruff. Risk: item 6 (no native compile, execution, or restart proof). T2 awaits explicit selection of a real sensitivity input/perturbation; the operator’s baseline remains fixed. No OOS or campaign started.

L8 — Parent commit `66b94633` on `research/ea07-nr7-eurusd`, not pushed. Proposed, not approved: use the ATR stop buffer alone as a real pre-OOS sensitivity axis, with baseline `0.10 × ATR` and one lower/upper test at `0.08 × ATR` and `0.12 × ATR`. No optimization or final OOS variation, and no other strategy change. Keep the fixed baseline if proposed axis is refused, with no canonical RUN dispatched.

L9 — Operator: “si continua por dios!!!” approved L8’s exact sensitivity proposal; it did not change the previously approved baseline, windows, risk or limits.

L10 — Coverage-only read verified zero structural prior/measured matches for M15, H1, H4 in the canonical `research.db` using the exact named integer parameter and closed-bar/cash-risk capability shape (mode=ro, query_only). This is not full OOS exposure evidence. T4 wrote only the source/test contract: accepted 8/10/12, baseline 10, fixed grid one point, OAT 10/8/12 in a fixture. RED 1 failed/8 passed; GREEN 10; adjacent checks 20 and Ruff clean on the parent rerun. Commit `9dfe0ac0`, not pushed. The first independent attempt required a committed candidate; the attempt on that candidate timed out in its tool run and returned no verification. No MT5 or campaign dispatched. T2 preparation continues independently.

L11 — T2 independent preparation: validated distinct `20261128-eurusd-{m15,h1,h4}-nr7-001` profile-only declarations and seven program-derived coverage windows per timeframe. Startup script initially failed due to an unused nonexistent import; removing it resolved the failure before any files were written. Reused only declared broker/clock inputs and the IS-contained validation slice from the authorized EURUSD precedent; removed the prior cost observation and pinned P90 and the exact authorized sensitivity. Job `job-2` launched the sanctioned Doctor profile-only command on the new M15 isolated path under `research_01`; it does not create a campaign or dispatch a strategy backtest. H1/H4 captures must not overlap it on the same terminal. The committed source emits records only after an entry direction and lacks distinguishing diagnostic predicates; T5 will expose actual condition readings/no-trade data without changing any decision or inputs.
