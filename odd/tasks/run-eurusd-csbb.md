# CSBB (CCI + Stochastic + Bears + Bulls): new EA and unattended EURUSD H1/M15 RUNs

New generic EA `csbb-cci-stoch-bears-bulls` revision 1 (authored), EURUSD H1 full unattended pipeline,
publication once, then EURUSD M15 reusing the exact published version. Goal: search for EDGE.

## Specs

- S1. RUN parameters (user, verbatim): "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30";
  "TimeFrame:  M15, 1 hora"; "Activo: EURUSD"; "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser
  50$ + comisiones+fees+swap..)". Asset/TF/risk stated later in the strategy text are ignored ("TF for entry and
  control of the transaction is not lower than H1" is overridden).
- S2. "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier
  rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S3. Monte Carlo (verbatim): "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El
  beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de
  ruina:  75% del capital inicial, 5% de las simulaciones."
- S4. Costs (verbatim): "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del
  RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios
  previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S5. Unattended: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande
  pues te detienes a preguntar..." OOS reuse allowed ("no importa que utilicemos un rango de tiempo OOS que ya
  hayamos utilizado").
- S6. Approved interpretation (user: "Aprobado"), `csbb-cci-stoch-bears-bulls` rev1, chart-relative (PERIOD_CURRENT):
  - Indicators on closed bar [1]: CCI(120, typical price), Stochastic(K10, D3, slowing 6), Bears Power(13), Bulls Power(13).
  - BUY: CCI > +100, Stoch main rising (main[1] > main[2]), main[1] < 80, main[1] > signal[1], Bulls[1] > 0;
    fresh signal only (true on [1], false on [2]); entry at the next bar open.
  - SELL (mirror): CCI < -100 (source "below +100" read as a typo), main falling, main[1] > 20, main[1] < signal[1],
    Bears[1] < 0; fresh only.
  - Zone [0;+100] buys only / [-100;0] sells only = direction filter (never sell with CCI > 0, never buy with CCI < 0).
  - SL = 20 pips + spread at entry (1 pip = 10 points on 3/5-digit quotes); breakeven at +30 pips (SL to entry,
    tighten only); TP parameter tp_pips default 80 (explicit user approval L5; supersedes original default60); lot sized for USD 50 risk to SL (costs separate).
  - Exit/reversal: SL/TP/BE; a fresh opposite signal at bar close closes and reverses. One position max.
  - Examples: CCI 135, Stoch 62 (prev 55, signal 58), Bulls +0.0008 -> BUY. Stoch at 84 -> no trade; later drops to
    70 then 74 with main > signal -> BUY. CCI 60 -> no trade. Long held + fresh SELL -> close and go short.
- S7. Grid pin: tp_pips {40,60,80,100,120}. Capital USD 10,000. Fresh budgets per RUN: 32 Model1, 2 Model4, 1 OOS,
  1 drive, 0 retries, 24 h. Costs: fresh native observation + previously authorized incremental scenario (extra
  spread 0-3 points, extra swap 0-8.1 USD/lot/night, broker 00:00 cutoff, Wednesday x3); commission baseline.
- S8. Closure per RUN plus ONE cumulative table for all RUNs of the same EA/version, computed from each mission DB:
  "| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | DD máx | Win rate |"; new RUN
  marked ▶, pending "en curso"; if OOS reached add "Neto OOS", "PF OOS", "Trades"; 2-3 reading lines below,
  without choosing parameters from the table.

- S9. User selected "Corregir el runner y continuar M15" for the explicit proposal: "una corrección acotada del runner para reutilizar los inputs fijos originales, con tests y revisión independiente, y después continuar M15 sin cambiar la EA, versión ni criterios". Preserve native refusal for unsupported requested inputs and different omitted defaults, existing mission limits, full target design and immutable publication; no new version or source authoring.

- S10. User request verbatim: "run XAUUSD,  XTIUSD  GBPUSD USDJPY 1h". Four sequential exact-version H1 library RUNs; inherit the approved interpretation, IS/OOS windows, USD10000 capital, USD50 projected price-stop risk, MC policy and per-RUN budgets. Fresh own profiles/coverage and previously approved asset-specific cost methods, no EURUSD stress copied to other assets; same source bytes, no re-authoring or pip rescaling. Preserve cumulative closure across all six RUNs.

- S11. User closure request verbatim: "comot push lerge sincronizado todo y limpieza. demos por terminado". Integrate committed CSBB work into main, push to origin, verify local/remote synchronization, and remove only the task branch. Preserve unrelated branches/worktrees, untracked files and all operational evidence; no new RUN or retry.

## Tasks

- T1 (S2, S6) EA source, design, README, tests; offline checks — route: worker/parent — DONE offline: five focused tests and Ruff passed; native lifecycle remains T2 (L5) — commits: 70d7041f, b3757314; correction commit recorded below
- T2 (S1, S3-S5, S7) EURUSD H1 mission: fresh DB, profile capture, cost research/freeze, authorization, runner;
  closure — route: parent — DONE: H1 rejected at optimization, closure delivered (L7)
- T3 (S7) Publish/qualify the version once (same EA) — route: parent — DONE: version qualified (L8)
- T5 (S9) Correct shared-runner library input subset handling, regression tests/docs, independent verification — route: worker + verifier — DONE scoped correction: parent386tests/Ruff; independent execution unavailable, inspection recorded — commits:50aa0d9a,8c5a838b
- T4 (S1, S7-S9) EURUSD M15 library RUN reusing the published version; cumulative closure — route: parent — DONE: M15 economic rejection at sensitivity (L12)

- T6 (S10) Prepare mission-only factories/declarations for four H1 assets — route: worker/parent — DONE: four declarations structurally checked (L14)
- T7 (S10, S8) XAUUSD H1 native preparation, same-version runner and cumulative closure — route: parent — DONE operational closure: technical stop at mint, no candidate/IS/OOS (L16)
- T8 (S10, S8) XTIUSD H1 native preparation, same-version runner and cumulative closure — route: parent — DONE operational closure: technical stop at mint, no candidate/IS/OOS (L18)
- T9 (S10, S8) GBPUSD H1 native preparation, same-version runner and cumulative closure — route: parent — DONE operational closure: technical mint stop, no candidate/IS/OOS (L20)
- T10 (S10, S8) USDJPY H1 native preparation, same-version runner and cumulative closure — route: parent — DONE operational closure: technical mint stop, no candidate/IS/OOS (L22)

- T11 (S11) Final post-merge checks, main integration, origin synchronization, task-branch cleanup — route: parent — DONE: delivered8c3ffbb0; closure record follows (L25)

## Log

- L1. User original request (verbatim, strategy text): "Hola, vamos a lanzar el pipeline/campana/ flujo completo ...
  El objetivo del RUN es buscar EDGE. Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-08-30 TimeFrame:
  M15, 1 hora Activo: EURUSD Riesgo: maximo de perdida aceptada 50$ por operacion ... Estrategia ...: CSBB
  Indicators: CCI (120); Stochastic (10; 3; 6); Bears (13); Bulls (13). BUY: CCI is above the level of (+100),
  Stochastic is directed upwards, but still below its level of 80; Bulls above zero shows a strong signal. If
  Stochastic is already at the level of 80 or higher, wait for a decrease and a new intersection of lines (the main
  one is above the signal line). SELL: CCI is below the level of (+100), Stochastic goes down, but still above its
  level of 20; Bears below the zero line shows a strong signal. If Stochastic is already at the level of 20 or
  lower, wait for growth above the level and intersection of lines (the main one is below the signal line). Special
  conditions: TF for entry and control of the transaction is not lower than H1. In the CCI range of [0; +100; 0]
  trade only for the purchase, in the range of [0; −100; 0] only sell. SL is 20 pips + spread; after 30 points of
  profit, the transaction should be shifted to breakeven. Exit or reversal: at the reverse signal or by SL/TP."
- L2. No CSBB/CCI+Bears+Bulls EA in any mission/pilot strategy library (366 entries checked) -> authored mode.
  Interpretation S6 presented per docs/AUTHOR_INTENT_CONFIRMATION.md; user selected "Aprobado".
- L3. T1: backend/mql5/strategies/csbb_cci_stoch_bears_bulls/{strategy.mq5,design.example.json,README.md} and
  backend/tests/test_flow_csbb_lifecycle.py (worker draft, parent review): 4 passed (source contracts, public static
  checks, PERIOD_CURRENT dependencies portable on EURUSD H1/M15 and USDJPY H4); Ruff clean; complexity 48 (limit 80).
  Tests written with the source (no behavior-level RED). Legacy bool entry wrappers, as the 4uj precedent. Deviation:
  tp_pips default 60 -> 80, because the optimization grid is centred on the parameter default and only 80 makes the
  approved grid {40,60,80,100,120} expressible. Source SHA dda8c7ba69037bf4bae92050a8ecd821cf1d18f2f36d3fdfe83aa815a13ee2e5.
- L4. Independent verifier mwl6aykk-4-uvrr: T1 NOT complete. Missing seven consumed dependency observations;
  order_refused payload literals long/short are malformed key/value diagnostics; TP default60->80 lacked explicit
  interpretation approval. Four structural tests passed; native lifecycle proof remains pending. No strategy
  evaluation dispatched. Profile-only preparation job-1 completed exit0 after5m49s; source/bundle bindings require
  correction and revalidation before any shared runner launch, preserving existing authority expiry/budgets.
- L5. User selected verbatim: "TP inicial 80; grilla 40–120". Added all eleven consumed buffer/shift observations
  and key=value refusal diagnostics. Meaningful regression RED: four failures/one pass; GREEN: five passed, Ruff
  clean; parent rerun five passed. Independent recheck confirms corrections by inspection but ran zero tests due
  to its commit-bound verification restriction (execution proof unavailable there, not a pass). Native lifecycle
  remains pending in T2. Current source SHA 0ec231a0210177e8db8a3155cfe7fa61f8b2c8de2fa4b59ba5996e06413435ef.
  Native preparation exit0: profile1 378e4c0c22125f2371e507a64b3982e5256db9faff534776f902a2d34bbaf09d,
  captured2026-11-17T21:01:45.839315Z, spread4points, swap-8/+0.9points; cost freeze unchanged. Prior measured_count0.
  Parent verified zero campaigns/candidates/backtests, rebound corrected source and script hashes, validated
  RunnerConfig; original authorization unchanged, expiry2026-11-18T21:01:48Z and budgets32/2/1/1/0/86400.
  Cost research retained in evidence/cost-research-before-evaluation.json: official commission example5EUR/lot
  roundtrip (converted to account currency), not fixed5USD; declared2.5 is technical reference only. Native baseline
  costs remain authoritative; incremental stress unchanged. Official time-page fetch returned footer only;
  approved modeled calendar is not independently verified historical coverage. Risk: item6 (native lifecycle proof
  pending; scoped structural tests and independent source inspection only).
- L6. Correction commit28bda047 closes offline T1. Started authorized canonical H1 shared runner as parent
  bash_background job-2; stdout/stderr under mission evidence/runner.{stdout,stderr}.log. Await completion event;
  no polling or automatic retries. T2 in progress; T3/T4 pending. Changes slice is only CSBB source/tests/task
  commits; the branch was created from existing feat/final-results-visual-redesign, so inherited commits in a
  comparison against origin/main are unrelated and must not be published as CSBB changes.
- L7. H1 runner job-2 exit0 after13m09s: native business REJECTED, job exit3 gate rejection, stderr empty.
  compile/static/smoke/semantic/mint/generation passed; semantic six examples VERIFIED over23875 records with no
  structural violations. IS net-2355.63USD, PF0.88,602trades/1204deals, DD4065.11USD/35.71%, return/DD-0.579475,
  balance stagnation1108.695days, expectancy-3.91, win15.1163%, avgwin186.9609/avgloss-48.3637, final7644.37USD.
  Actual trades2022-01-03T13:00:00..2025-10-30T23:59:59. Five grid points all unprofitable (min30trades).
  Candidate CANDIDATE_REJECTED; zero OOS rows, no Model4 attempt. Cumulative table from mission DB via tools script;
  initial stdout encoding failure corrected with -X utf8 (no research rerun). H1 closure delivered here. T3 next:
  publish/qualify once then T4 exact-version M15, without changing rules/costs after H1 outcomes.
- L8. job-3 exit1 after6m19s. T3 publication/qualification succeeded: v-98d56a8ff3c77734a72a7f297cdb8142,
  manifest879b23bc5e88b9702b328b0b23d20964c30548ceeb54d44e9161d7a630c93dcd. M15 DB/profile1/cost freeze exist;
  zero campaigns, no bundle/authorization/runner config or backtests. Finalization failed at public reuse preview:
  bears_period,bulls_period,cci_period,stoch_d,stoch_k,stoch_slowing absent from supported_inputs publication.
  Read-only explorer confirms native materialization permits omitted original pinned values, but the shared runner
  demands requested_inputs equal ALL target design parameters (unattended_client.py:758-760). Removing target
  parameters would break original/target signature equality. Needs separately authorized narrow runner fix or a
  different explicitly chosen publication, not silent immutable metadata edits/new authoring. T4 waits human;
  no M15 RUN authority/budget consumed, no automatic native retry. Table derived from both mission DBs shows M15
  en curso (preparation stopped, not active evaluation). Existing EA source/rules/defaults/costs remain unchanged.
- L9. User decision verbatim: "Corregir el runner y continuar M15". Authorized bounded runner correction with
  tests and independent review, then M15 continuation; same source/version/criteria and limits. Native execution
  has not started in M15; do not repeat profile capture or renew existing authority. T5 added before T4.
- L10. T5 candidate50aa0d9a: subset requested_inputs accepted/forwarded unchanged; no native materialization
  changes; full target design retained. Worker RED observed, focused124tests passed; native pin/source-byte guards
  separately passed (successful client flow uses fake materialization, not operational proof). Independent
  verifier mwl8jkx4-b-58bz inspected source; test execution unavailable before collection (scratch missing py.py),
  no retry. Its diagnostic-compatibility concern corrected: unknown-input refusal retains exact previous wording,
  with regression test. Parent single differential script compared previous module28bda047 and current behavior:
  authored/full-map library/unknown-input all matched stdout,stderr,exit0. Parent full client/runner/materialization
  suites + Ruff launched as job-4; pending completion. M15 preparation script now derives supported overrides from
  the original publication request, leaving all target parameters and original source unchanged. No M15 launch
  before checks finish. Risk:item3(shared runner validation); independent test execution unavailable, not a pass.
- L11. Parent job-4 exit0:386tests passed/client+runner+materialization suites, Ruff clean; one pre-existing
  Starlette/httpx deprecation warning. Independent execution remains unavailable as L10; no extra verifier retry.
  Correction commits50aa0d9a and8c5a838b preserve source/version/native validation. T5 scoped implementation done
  with this explicitly limited proof; no claim of an independently executed suite. M15 preconditions rechecked:
  zero campaigns/candidates/backtests, no bundle/authorization/runner artifacts, original freeze digest intact.
  Launched only corrected finalization as job-5 (not native profile recapture, no research dispatched yet).
- L12. Corrected finalize job-5 exit0: LONG/SHORT reuse previews compatible and executable, complete target design
  retained, six configurable overrides; parent load_config passed. Canonical M15 runner job-6 exit0 after17m08s;
  native business REJECTED sensitivity, jobexit3 gate rejection, stderr empty. Compile/static/smoke/semantic/mint/
  generation/IS/optimization passed. Six semantic examples VERIFIED over95492records, no structural violations.
  Mint linked original versionv-98d56a8ff3c77734a72a7f297cdb8142 under
  reuse-20261117-eurusd-m15-csbb-run-001-candidate-20261117-eurusd-m15-csbb-c001; no new authored EA.
  Initial IS defaults(tp80): net-294.41USD,PF0.99,1241trades/2482deals,DD3153.03USD/28.45%,returnDD-0.0933737,
  balance stagnation1282.2697days,expectancy-0.24,win18.8558%,avgwin158.7415/avgloss-47.4640,final9705.59USD.
  Actual trades2022-01-03T01:15:00..2025-10-30T23:59:59. Sensitivity recorded profitable_neighbor_fraction0.5<0.8,
  median_neighbor_net_profit-586.05<189.14,p25_neighbor_net_profit-927.28<0. NoModel4/OOS,zeroOOSrows.
  Both mission DBs read mode=ro through canonical _window and cumulative_table.py; final table H1 andM15 rejected.
  No tuning from cross-RUN table. All operational tasks concluded by native economic outcomes, not demo approval.
  Software proof limits unchanged:386parenttests/Ruff and differential passed; independent execution unavailable,
  independent source review recorded. No full repository suite/live broker trading test, no remote publishing.
- L13. User request verbatim: "run XAUUSD,  XTIUSD  GBPUSD USDJPY 1h". Continue exact same published CSBB
  version sequentially at H1, no source modification or parameter selection from previous results. Explorer maps
  newest four-asset factory (20261117-eurusd-h1-bulldozer-001) and asset cost helpers. DATA-COVERAGE.md lacks current
  tables for these four assets; fresh Doctor profile/dataset captures must establish actual coverage. CSBB pip
  remains ten points on3/5digits, otherwise one point; no automatic rescaling for metals/oil. Any unobservable
  exit claim or unsupported currency/cost evidence remains a real technical stop, not permission to rewrite EA.
- L14. T6 worker wrote mission-only prepare_multi_asset_runs.py and freeze_costs_asset.py in CSBB H1 preparation;
  bound to exact original version/manifest, inherit newest four-asset template via checked in-memory adaptations.
  Three compilations and artifact-free declaration checks passed. Parent create exit0; four target folders
  20261117-{xauusd,xtiusd,gbpusd,usdjpy}-h1-csbb-001: twelve params/six examples, no DBs or cost_stress copied,
  supported-overrides derived from publication, source unchanged0ec231a...35ef. Parent launched XAUUSD-only
  prepare_native.sh as job-7, output evidence/prepare.{stdout,stderr}.txt. No strategy evaluation yet.
  Pre-evaluation official cost research retained in evidence/four-assets-cost-research.json: execution-costs
  page fetched, no per-side commission doubling; oil page footer-only and market table redirect failure disclosed.
  Prior per-asset methods preserved, fresh captures still required. No historical cost calibration claimed.
- L15. XAUUSD preparation job-7 exit0 after10m41s: profile1 sha93a20fb76fd2fbf01736950d5e71ba76af6f7ec0640fa431bf5c8d92a4eeb3b1,
  capture2026-11-17T23:00:59.631442Z, spread81points, swaps-55.4/+30.3points; structural facts USD/USD,mode2,
  contract100,point0.01,swapmode1,Wednesdaytriple verified. Approved method halfspread rounded up/prior maximum
  freezes spreadextra0..41points and swapextra0..57.3USD/lot/weightednight; not historical calibration.
  LONG/SHORTnativepreviews compatible/executable; zero campaigns/candidates/backtests beforelaunch; RunnerConfig
  valid. Authority expiry2026-11-18T23:01:01Z,budgets32/2/1/1/0/86400. Parent launched canonical runner job-8,
  stdout/stderr under XAUUSD evidence/runner.{stdout,stderr}.log. Awaitevent,no polling/retry.
- L16. XAUUSD runner job-8 exit1 after1m42s: technical mint refusal, not an economic rejection. Native compile/
  static/smoke passed;22666semanticrecords verified five examples but checked-exit NOT_OBSERVED (zero matches).
  freeze_and_mint error: "every declared expected_exit claim must be observed before mint"; unobserved_exit_example_ids
  ['checked-exit']. Persisted1campaign/0candidates/0backtests; no measurement/Model4/OOS. No source/claim removal or
  automatic XAU retry. Closure and six-mission cumulative table delivered in chat. Parent launched independent
  authorized XTIUSD native preparation job-9; stdout/stderr target evidence/prepare.{stdout,stderr}.txt. T7 done
  denotes this final operational stop, never completed strategy evaluation. No assumption about why exit absent.
- L17. XTIUSD preparation job-9 exit0 after2m46s: profile1sha2809b51a2dc613d60a3ecebb78aca99f79c25a071ad8add5664e5254d4adcd89,
  native spread6points, swaps+60.8/-108.4USD/lot(mode3),contract1000,point0.01,USD/USD,calc2. Approved method freezes
  extra spread0..3points,swap0..64.85USD/lot/night,equal weekdays[0,1,1,1,1,1,0]. Bothnativepreviews compatible;
  freezehash valid,zero campaigns/candidates/backtests,RunnerConfig valid. Expiry2026-11-18T23:06:40Z,
  budgets32/2/1/1/0/86400. Parent launched canonical XTIUSD runner job-10; awaitevent,no polling/retry.
- L18. XTIUSD runnerjob-10exit1 after1m39s: technicalmintrefusal, same exact message "every declared expected_exit
  claim must be observed before mint". Five semanticexamplesVERIFIED but checked-exitNOT_OBSERVED zero matches
  over22660records; structuralviolations empty. Compile/static/smokepassed, stderr empty;1campaign0candidates/
  0backtests. No measurement/Model4/OOS, no economic verdict. No retry or claim removal. Closure and DB-derived
  cumulative table delivered. Parent launched GBPUSD nativepreparejob-11, output targetevidence/prepare.{stdout,stderr}.txt.
- L19. GBPUSD nativepreparejob-11exit0 after6m39s: profile1shacef812d717473495090c03c26463457f1beac6a21db81905b77c85f2aef7663d,
  nativespread8points,swaps-3.9/-3.4points; USD/USDcalc5point1e-5contract100000swapmode1Wednesdaytriple verified.
  Approvedmethod freezesextra spread0..4.5points/swap0..3.9USDlotnightcalendar[0,1,1,3,1,1,0]. Parentverified
  freezedigest,bothnativepreviewscompatible,zero campaigns/candidates/backtests,RunnerConfigvalid.
  Expiry2026-11-18T23:15:44Zbudgets32/2/1/1/0/86400. CanonicalGBPUSD runnerjob-12launched;awaitevent.
- L20. GBPUSD runnerjob-12exit1 after2m: technicalmintrefusal, checked-exitNOT_OBSERVED0matches/23860records;
  fiveotherexamplesVERIFIED,structuralviolationsnone,compile/static/smokepassed,stderrblank. Exactmintmessage:
  "every declared expected_exit claim must be observed before mint".1campaign0candidates0backtests,noIS/OOS/Model4.
  Closure and database cumulative table delivered; no retry/sourcechange/claimremoval. Parent started independent
  USDJPY nativepreparejob-13, targetevidence/prepare.{stdout,stderr}.txt; freshcurrencyconversionguard remains.
- L21. USDJPY nativepreparejob-13exit0 after7m56s: profile1sha8a93e49c2a158a3ee04566abca91e6b02206f567db0558db9908737a6731ad6e,
  capture2026-11-17T23:26:22.072052Z,nativespread7points/swaps+6.9/-16.7points,USDaccount/JPYprofit,
  calc5,point0.001,contract100000,swapmode1Wedtriple. Halfadverse835JPYlot within approved1650JPY priorconvertedbound;
  no new FXrate invented. Freezeextra0..8points/0..10.43USDlotnightcalendar[0,1,1,3,1,1,0]. NativeLONG/SHORT
  previewscompatible/executable,freezedigestintact,zero campaigns/candidates/backtests,RunnerConfigvalid.
  Expiry2026-11-18T23:26:24Zbudgets32/2/1/1/0/86400. CanonicalUSDJPY runnerjob-14launched;awaitevent.
- L22. USDJPY runnerjob-14exit1 after1m56s: technicalmintrefusal, checked-exitNOT_OBSERVED0matches/23875records;
  fiveotherexamplesVERIFIED,structuralviolationsnone,compile/static/smokepassed,stderrblank. Exactmessage:
  "every declared expected_exit claim must be observed before mint".1campaign0candidates0backtests; noIS/OOS/Model4.
  AllfournewH1RUNs reached this same evidence stop, not economic rejections. HistoricalEURUSDoutcomes unchanged;
  source/version/parameters/costs not rewritten; no retries or missing-claim removal. Final six-RUN table recomputed
  from each mission DB via canonical cumulative_table.py. All authorized attempts concluded; no active background
  execution remains. A separate investigation of unobserved exits would be next work, not automatic reevaluation.
- L23. User requested git fetch origin/git merge origin/main; both succeeded, merge201cccf1 without conflicts.
  User then requested verbatim "comot push lerge sincronizado todo y limpieza. demos por terminado". Delivery scope
  is committed CSBB changes only; preserve six unrelated untracked entries and other branches/worktree. No source
  changes or new research authorized by closure. Post-merge scoped checks launched as job-15 before main push.
- L24. Final post-merge job-15exit0:391tests passed, Ruffclean, gitdiff--checkclean. One existing Starlette/httpx
  deprecationwarning; fullrepositorysuite not run. Independent verifier execution remains unavailable as L10,
  not retroactively a pass. Fresh origin fetchjob-16 started before main integration. Risk:item3(shared runner
  contract); delivery explicitly authorized in S11, not inferred from review.
- L25. Fresh fetch exposed five additional frontendE2E/docs commits on origin/main612a6e74. Integrated without
  conflicts in8c3ffbb0; comparison201cccf1..HEAD confirms no backend source/test/MQL drift from the checked tree.
  Main fast-forwarded and pushed successfully. Independent ls-remote confirms origin/main exactly
  8c3ffbb00ba51ccc836a797a1cef62460598d8a1, matching localmain/remote-trackingmain. Taskbranch deleted locally;
  remoteCSBBbranch absent (never published). Six unrelated untracked paths and all other branches/worktrees and
  operational evidence preserved. This closure record is a documentation-only follow-up to that verified delivery.
  Topic closed by human request; no new RUN/retry, technical mint stops remain unresolved evidence outcomes.
