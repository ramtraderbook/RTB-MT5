# Standing RUN defaults and cumulative EA run table

Goal: the operator launches a RUN with "mis defaults" plus a strategy, instead of pasting the full message.
Branch: `feat/run-defaults`. No push. No tester launch, campaign, or database write is authorized.

## Specs

- S1: `docs/RUN_DEFAULTS.md` records the operator's standing values (verbatim quotes in L1, additions in L2):
  "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30"; NO default timeframe (L4): the launch instruction names one or more, one mission per timeframe;
  NO default asset (L3): the launch instruction names it; "maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)", so 50 USD is
  risk to the stop and commission, fees and swap are extra; initial capital 10,000 USD; objective "buscar EDGE".
- S2: Monte Carlo defaults: maximum drawdown 25% read at P95; P10 net profit at least 1%; ruin is LOSING 75% of
  initial capital (25% remains) in at most 5% of simulations. Name the exact policy fields.
- S3: Launching with these defaults selects `desatendido` and authorizes spending the single OOS look of each
  mission; "Solo cuando el riesgo es grande pues te detienes a preguntar". The document alone authorizes nothing:
  only an operator message that launches a RUN invoking the defaults does. Native gates and stop policies stay.
- S4: "Si a continuacion, se detalla un activo, diferente, o timeframes diferentes o riesgo diferente, pues lo vas a
  obviar": values inside the strategy text do not override the defaults. An explicit override in the launch
  instruction itself, outside the strategy text, does. Asset and timeframe have no default (L3, L4): they come from the launch
  instruction. If either is missing, ask for what is missing in one question before preparing anything; an asset or
  timeframe found only in the strategy text is not adopted silently, it may be offered in that question.
- S5: Missing strategy logic is proposed and shown complete in ONE confirmation before authoring the EA, consistent
  with `docs/AUTHOR_INTENT_CONFIRMATION.md`; after it, do not ask again except for large risk.
- S6: "Toda EA debe ser creada de una manera general": not bound to an asset, timeframe or evaluation date range.
- S7: Costs: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé
  variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente
  autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S8: An OOS date range already used by a different EA is not a blocker.
- S9: `CLAUDE.md` references the document briefly from the operator protocol, and `docs/README.md` indexes it.
  The document gives the short launch message, in Spanish: "Lanzá un RUN con mis defaults. Activo: ... Timeframes: ... Estrategia: ...".
- S10: `scripts/ea_runs_summary.py --campaign-id <id>` prints one Markdown table of every RUN of the same EA version as
  that campaign's, across all assets and timeframes, "calculada desde la base de cada misión, nunca copiada a mano":
  `| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |`
- S11: "Marcá el RUN nuevo con ▶ y los pendientes como "en curso"." The new RUN is the one given by `--campaign-id`.
- S12: "Si algún RUN llega a OOS, agregá columnas "Neto OOS" y "PF OOS" y "Trades"". Otherwise those are absent.
- S13: The script is strictly read-only: no migration, no write, no MT5. Sources come from
  `config/final-results-sources.json` (`--sources` overrides). A database that cannot be read, or whose EA identity
  cannot be proven, is reported, never silently dropped. Missing measurements show as unavailable, never zero.
  An unknown campaign exits nonzero with a clear message.
- S14: At closure of every RUN the session shows that script's table plus "2-3 líneas de lectura; sin elegir parámetros
  a partir de la tabla". The script does not write the reading lines.

## Tasks

- [x] T1 — S10-S13 — `scripts/ea_runs_summary.py` and its tests — gentle-ai-worker — commit: 9d10ae25
- [x] T2 — S1-S9, S14 — `docs/RUN_DEFAULTS.md`, `CLAUDE.md`, `docs/README.md` — gentle-ai-worker — commit: e7403d43

## Log

- L1 (operator, 2026-12-23): asked whether the standing launch message is necessary or already project default. The
  message's requirements are quoted verbatim in S1-S14. Its Monte Carlo text: "Caída máxima aceptable: 25%",
  "El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)",
  "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."
- L2 (operator, 2026-12-23): "si!!!" to: store the defaults in `docs/RUN_DEFAULTS.md` referenced from `CLAUDE.md`,
  automate the cumulative table with a read-only script, P95 fixed. The approved proposal also listed 10,000 USD
  capital, OOS authorization, risk to the stop, ruin as 75% loss and a single logic confirmation.
- L3 (operator, 2026-12-23): "no vamos a poner defualt activos, cierto?" Asset default removed; S1, S4 and S9 rewritten,
  T2 reopened. Timeframes, windows, risk and Monte Carlo values are unchanged.
- L4 (operator, 2026-12-23): "quita tambien time frames". Timeframe default removed; S1, S4 and S9 rewritten.
- L5 (evidence, 2026-12-23): focused tests 15 passed (12 script, 3 documentation gates); ruff clean on the changed files.
  Real read-only runs for ea31337-rsi and keltner-pulse v4 matched recorded closures (XTIUSD M15 OOS +484.20, PF 1.32,
  60 trades). Full suite not run: no existing production code changed. 99 campaigns lack a provable EA version and are
  counted on stderr. Risk: none.
