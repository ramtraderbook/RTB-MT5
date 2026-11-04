# Holy Grail — AUDCAD H1 then GBPUSD H1 library RUNs
Two sequential exact-library RUNs of the same EA; preserve every closed earlier RUN.
Operations only: no application edits, Git delivery, historical rewrites or demo/live trading.

## Specs

- S1: "run pipeline para AUDCAD  y luego  GBPUSD tiemframe 1h (Holy Grail)" — first AUDCAD H1, then GBPUSD H1, same Holy Grail EA.
- S2: "Periodo IS 2022-01-01 a 2025-10-31, OOS 2025-11-01 a 2026-10-10"; "TimeFrame:  1 hora" — retained windows/timeframe.
- S3: "Riesgo: maximo de perdida aceptada 50$ por operacion (puede ser 50$ + comisiones+fees+swap..)" — retained projected initial price-stop risk before costs/gaps; previously confirmed context Research-01 / Darwinex-Demo / USD10000 (not a fresh observation per asset).
- S4: "Todo el flujo/pipeline, correlo de manera desantendida/automatica. Solo cuando el riesgo es grande pues te detienes a preguntar..."
- S5: "Antes de evaluar estrategias, investigá los costos del activo para el bróker y cuenta del RUN. Proponé variaciones justificadas, registrando fuentes, fecha y unidades. Aplicá únicamente criterios previamente autorizados; señalá cualquier dato faltante. No ajustes los costos después de conocer los resultados."
- S6: "Toda EA debe ser creada de una manera general para que puede ser utilizada en cualquier RUN, en cualquier rango de tiempo. Es decir no debe estar atada a ningun Activo o timeframe o rango de tiempo de evaluacion."
- S7: "Caída máxima aceptable: 25%"; "Beneficio mínimo del escenario pesimista: El beneficio neto del escenario pesimista P10 debe alcanzar al menos el porcentaje definido (1%)"; "Límite de ruina:  75% del capital inicial, 5% de las simulaciones."

## Tasks

- T1 [S1,S3,S6] inline, done: user extended exact native/signer scope; canonical get_version on HEAD 97b2d5f8 confirms the original version/source/manifest qualified with four passed checks; evidence L3; commit: n/a (operations).
- T2 [S2,S3,S5] inline, done: AUDCAD profile/route/coverage/own reference verified; exact approved scenario frozen and profile-compatible before any campaign; evidence L5-L6; commit: n/a.
- T3 [S1-S7] inline, done: AUDCAD native economic CANDIDATE_REJECTED at the unchanged one-point optimization; canonical IS, link, budget, zero OOS and frozen hashes verified, report HTTP200; evidence L7; commit: n/a.
- T4 [S2,S3,S5] inline, done: GBPUSD profile1 READY/all seven windows verified; approved scenario frozen with profile compatibility before any campaign; evidence L10; commit: n/a.
- T5 [S1-S7] inline, done: GBPUSD native economic CANDIDATE_REJECTED at the unchanged one-point optimization; canonical IS, link, budget, zero OOS and frozen hashes verified, report HTTP200; evidence L11; commit: n/a.

## Log

### L1 — original request

User: "run pipeline para AUDCAD  y luego  GBPUSD tiemframe 1h (Holy Grail)".

Sequential, not parallel: one research terminal, one native RUN at a time. Same chart-relative Holy Grail revision1 (EMA20/ADX14/levels15,30,50/two-bar stop/initial50USD risk/max1/no TP/both directions); previous losses on four assets authorize no rule change. Exact library version `v-6dc570c7c7c0d636e4462739b8063931`, manifest `c33e1604430fb02a2d03d0114e5f2aea8aac641cf4472a5fb6e7ecdd00520f80`, source `6b6192b57562c8841777e83ea45d37a753917741ca5c427d1ee665a6d9c19064` — must be re-read through the canonical resolver on the current code, never assumed still qualified.
Planned isolated mission roots `backend/var/missions/20261103-audcad-h1-holy-grail-001` and `backend/var/missions/20261103-gbpusd-h1-holy-grail-001`; empty databases, no seeding. An unrelated `20261030-audcad-h1-momentum-elder-001` mission (different EA) exists; its prices, profile and approvals are not reused.
Checkout HEAD is now `97b2d5f8` (peer session integrated maintenance: double-input attestation rendering, library cash-risk volume, native margin currency). Operational helpers from prior RUNs must be revalidated against this code before use. AUDCAD has profit currency CAD (needs observed FX route and own reference); GBPUSD expected profit USD — both to be observed, not assumed.

### L2 — external scope boundary

The last explicit native grant ("si") covered USDJPY H1. Request one extension naming `C:/MT5/Research-01`, `C:/Users/Administrator/AppData/Roaming/MetaQuotes/Terminal/Common` and `C:/Users/Administrator/AppData/Local/RTB-MT5/professional-evidence-authority-v1.json`, for both AUDCAD H1 and GBPUSD H1 RUNs, limited to native capture/compile/backtests and program signing; no demo/live trading, signer disclosure or foreign-process control. Cost scenarios for each asset still need their own approval. No native access yet.

### L3 — scope extended, version revalidated, current-code changes found

User: "si autorizo" — extends the three exact targets to AUDCAD H1 and GBPUSD H1 (capture/compile/backtests/program signing only; no trading, disclosure or foreign-process control; no cost approval).
Canonical SELECT-only `get_version` on HEAD `97b2d5f8` returns the same version/source/manifest, qualified, compile/static/smoke/semantic passed; retained `20261103-audcad-h1-holy-grail-001/evidence/canonical-existing-version.json`.
Code changes since the previous RUN that affect preparation (`git diff 3853b870..HEAD`):
- `policy_admission.require_declared_sensitivity_criterion`: creation, professional capture and mission authorization now REFUSE a new campaign whose sensitivity declaration lacks `"criterion": {"version": "distribution-v1"}`. Program defaults: at least 80% profitable neighbours, median neighbour keeps >= 50% of baseline profit, positive P25; worst neighbour disclosed, not a veto. This is the program's mandatory gate for new work, not a user-chosen tolerance; the earlier Holy Grail RUNs never reached sensitivity. Our percentage-OAT axes keep percent 20 (10 is only recommended) so the strategy declaration does not change.
- Profiles now record `currency_margin` as a native cost fact; preview checks the original cash-risk clamp against the broker volume grid.
Official Forex DOM (update 03/11/2026 17:36 UTC): AUDCAD spread 5.0 pips, 100000 AUD, pip 10 CAD, swaps +3.70/-8.90 CAD, commission 2.5 AUD/order; GBPUSD spread 4.2 pips, 100000 GBP, pip 10 USD, swaps -4.70/-2.70 USD, commission 2.5 GBP/order; Forex hours; daily 17:00 NY, Wednesday triple. Retained per mission as `evidence/official-cost-sources-20261103.json`.
Prepared AUDCAD bounded native observer (reviewed helper, symbol-only adaptation); py_compile and HEAD import check passed. Launched job16; awaiting completion. No profile, campaign or EA evaluation yet.

### L4 — AUDCAD native facts and profile-only preparation

Job16 exit0/25s, stderr empty, zero orders/trade deals. Native 2026-11-03T22:37:17Z Research01/Darwinex-Demo/USD hedging/build6230/leverage200: AUDCAD point 0.00001, digits5, contract100000, spread 41 points, calc_mode5, profit CAD, margin AUD, swap_mode1 (points) long +3.7/short -8.9 (= CAD/lot, matches official), triple weekday 3, volume 0.01..100 step 0.01. Terminal-observed route USDCAD (base USD/profit CAD, mode5) — metadata, not price evidence. Origin calendar Mon..Sun [1,1,3,1,1,0,0]. 1 point × 100000 = 1 CAD/point/lot, not USD.
Prepared `preparation/prepare_profile_declarations.py` (USDJPY helper adapted: AUDCAD facts/margin AUD/USDCAD route assertions, commission 2.5 AUD per lot per order, mandatory sensitivity `criterion: distribution-v1` added). py_compile, generator and typed pipeline passed; `require_declared_sensitivity_criterion` passes (DistributionPercentageOatConfig, defaults 0.8/0.5). Coverage-only prior check against main research.db before writing the design: 0 trials/0 measured. No EA source; cost_stress absent (profile-only).
Created the isolated DB through `rtb.api --init-db` (schema 97 on current code), SELECT-only 0 campaigns. Launched job17 Doctor `--prepare-professional-profile --json`; awaiting completion.

### L5 — AUDCAD profile, own USDCAD reference and proposal awaiting approval

Job17 exit0/8m9s, stderr empty. Canonical SELECT-only get_selectable/runtime/manifest/complete-coverage checks passed for profile1 AUDCAD H1 across all seven windows (IS 1420289/1420289, OOS 347924/347924 M1 minutes, no missing ranges). Schema-v2 Model4 READY, Research01/Darwinex-Demo/USD10000, profit CAD, margin AUD, route USDCAD observed/research_01/verified. Stored `410345c2f0c7ffed8841be2bd76daa30b0b41576625df8a7892217c12ca53762`, runtime `2adc3cd40c2c1a51aa58a20f8c7fd133e39db6d46b7100212c5447bca3578ce5`. Doctor ready=false only because no campaign is bound. Evidence `evidence/profile-preparation-readback.json`.
Job18 (existing read_owned_conversion_quotes, one reference 2026-11-03T20:59:59Z, 90s) exit0/13s, stderr empty: USDCAD bid 1.39996/ask 1.40003 at 20:59:57.296Z, age 1.704s; identity/route/request SHA/profile verified (`evidence/fx-reference-validation.json`). Not a live quote, historical calibration or MC close evidence.
Proposal (Decimal, own inputs): 1 CAD/point/lot; half of 41-point spread = 20.5 points; half of max 8.9-point swap = 4.45 CAD; 4.45/1.39996 = 3.17866... USD rounded up to 3.18. Server 00:00 weights [0,1,1,3,1,1,0]. `preparation/proposed-cost-stress.json` status PROPOSED_NOT_APPROVED_NOT_ADMITTED; parse_cost_stress and SELECT-only require_cost_compatible_profile passed. Pipeline still has no cost_stress; 0 campaigns; no evaluation. Waiting for explicit approval.

### L6 — AUDCAD approval, freeze and single runner launch

User: "si apruebo" for the exact 0..20.5 spread points / 0..3.18 USD per lot-night / Wednesday-triple scenario. Exclusive `evidence/cost-policy-freeze.json`; provenance PROPOSED→Operator-confirmed only; SELECT-only require_cost_compatible_profile passed with the observed USDCAD route; pipeline reload and mandatory sensitivity criterion passed. Pipeline SHA `3e8021a7d8145b32d1fb9689c3004818e428107c663a6f302d82594a2fc320da`; 0 campaigns.
Canonical previews LONG and SHORT: compatible/qualified/executable, no blockers, exact source/version/manifest, AUDCAD H1/profile1/USD10000/all windows/original inputs (current preview now also checks the cash-risk volume grid). `evidence/library-reuse-previews.json`.
Finalizer adapted from the USDJPY one (profit CAD/calc5, commission 2.5 AUD, USDCAD MC-quote requirement). First run wrote drafts with a stale template candidate id `20261031-audcad-...`; before any dispatch (0 campaigns, no runner evidence) the finalizer was corrected to the creation date and only those four unsent drafts (bundle, authorization, runner-prepare, frozen-preparation) were removed and regenerated. Candidate `20261103-audcad-h1-holy-grail-candidate-001`. Prelaunch: all frozen hashes match, 0 target terminals, 0 campaigns, bundle carries criterion distribution-v1 and AUD commission. Launched job19 (canonical shared runner, library mode); awaiting completion, no polling/replay.

### L7 — AUDCAD terminal native economic rejection

Job19 exit0/3m18s, stderr empty. Mission REJECTED/native_economic_rejection; candidate `20261103-audcad-h1-holy-grail-candidate-001` CANDIDATE_REJECTED; driver REJECTED_BY_GATE exit3, stopped BACKTESTED, failure null. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`. Compile/static/smoke/semantic (9 VERIFIED, no violations, 23860 records)/mint passed; mint linked exact version (`reuse-20261103-audcad-h1-holy-grail-001-candidate-20261103-audcad-h1-holy-grail-candidate-001`), durable_authority unavailable warning retained.
Canonical IS (CandidateBacktestRepository + reporting.approval._window): net -728.60, gross 1246.43/-1975.03, PF 0.63, return/DD -0.678, 49 trades/98 deals, DD 1073.96/10.51%, balance stagnation 1145.61 days, expectancy -14.87, win 20.41%, avg win 125.85/loss -48.74, final balance 9271.40; traded 2022-02-16 04:00 .. 2025-08-11 04:37. Currency not retained by the closure projection (configured USD not substituted). 0 OOS rows, budget 6 MODEL1 + 1 drive, no Model4; MC and its FX conversion not exercised. Frozen hashes unchanged. Report `backend/var/reports/20261103-audcad-h1-holy-grail-candidate-001/in-sample-20261103-180215.html`, HTTP 200. `evidence/final-closure.json`. The current runner additionally prints an OOS sample advisory (no_in_sample_edge, ~12 expected OOS trades) that never changes a verdict.

### L8 — GBPUSD native facts, profile-only preparation and draft proposal

Job20 exit0/26s, stderr empty, zero orders/deals. Native 2026-11-03T23:05:38Z: GBPUSD point 0.00001, contract 100000, spread 6 points, calc5, profit USD, margin GBP, swap_mode1 long -4.7/short -2.7 (= USD/lot, matches official), triple weekday 3, volume 0.01..100 step 0.01, no conversion route (profit equals account currency). Calendar [1,1,3,1,1,0,0].
Declarations adapted from the AUDCAD helper (GBPUSD facts, margin GBP, route must be absent, commission 2.5 GBP/lot/order, mandatory distribution-v1 criterion); generator/typed pipeline passed; coverage-only prior check 0 trials/0 measured; isolated DB via rtb.api --init-db (schema 97), 0 campaigns. Launched job21 Doctor profile-only capture.
Draft proposal `preparation/proposed-cost-stress.json` (PROPOSED_NOT_APPROVED): extra 0..3 spread points (half of native 6) and 0..2.35 USD/lot/weighted night (half of max 4.70), server 00:00 [0,1,1,3,1,1,0]; schema parse passed. Disclosure: the official table showed 4.2 pips at 17:36 UTC, much wider than the native 6 points at 23:05 UTC; kept the consistent native-half method used for the other assets and disclosed the gap rather than silently choosing either.

### L9 — GBPUSD approval received

User: "si apruebo" for extra 0..3 spread points / 0..2.35 USD per lot-night / Wednesday triple, current scenario (disclosed 4.2-pip table snapshot vs native 6 points). Freeze waits only for job21's canonical profile so compatibility can be checked against the stored profile before any campaign.

### L10 — GBPUSD profile verified, frozen, single runner launch

Job21 exit0/7m12s, stderr empty; Doctor completed (ready=false only: no bound campaign). Canonical SELECT-only get_selectable/runtime/manifest/complete coverage passed for profile1 GBPUSD H1 across all seven windows (IS 1418077/1418077, OOS 347924/347924, no missing ranges); profit USD, margin GBP, no route. Stored `ce4f7cd7d37ff95e4f1fd68d8675229a5f12ec9222b164130fced2d88e686fd1`, runtime `90441839180e3f60c9b354e1ff9f7737909b8c97bcf85151da5d22895bc8ae6e`. `evidence/profile-preparation-readback.json`.
Approved scenario frozen (`evidence/cost-policy-freeze.json`), require_cost_compatible_profile and sensitivity criterion passed; pipeline SHA `d2716f04fdf1b8d0f550a8072d86a1a9279b91e13f1327cc7642f8a828a0cb5c`; 0 campaigns. Previews LONG/SHORT compatible/qualified/executable, no blockers. Finalizer adapted from AUDCAD (profit USD, commission 2.5 GBP, no FX route); grep confirmed no AUD/CAD or stale-date remnants; candidate `20261103-gbpusd-h1-holy-grail-candidate-001`. Prelaunch: all frozen hashes match, 0 target terminals, 0 campaigns. Launched job22; awaiting completion.

### L11 — GBPUSD terminal native economic rejection; both RUNs closed

Job22 exit0/3m12s, stderr empty. Mission REJECTED/native_economic_rejection; candidate `20261103-gbpusd-h1-holy-grail-candidate-001` CANDIDATE_REJECTED; driver REJECTED_BY_GATE exit3, failure null. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`. Compile/static/smoke/semantic (9 VERIFIED, 23860 records)/mint passed; mint linked exact version; durable_authority unavailable retained.
Canonical IS: net -134.33, gross 3517.51/-3651.84, PF 0.96, return/DD -0.096, 88 trades/176 deals, DD 1403.87/12.56%, balance stagnation 834.0 days, expectancy -1.53, win 18.18%, avg win 222.65/loss -48.29, final balance 9865.67; traded 2022-01-28 07:00 .. 2025-09-24 21:00. Currency not retained by the closure projection. 0 OOS, 6 MODEL1 + 1 drive, no Model4/MC. Frozen hashes unchanged. Report `backend/var/reports/20261103-gbpusd-h1-holy-grail-candidate-001/in-sample-20261103-181528.html`, HTTP 200. `evidence/final-closure.json`.
All five tasks closed on the requested sequential outcomes. No application code changed; operational helper compile/typed/native/readback checks passed; no app-wide suite or native review claimed. Risk: none for the operational helper diff (no shared program code changed); not a financial-risk or demo-approval claim.
