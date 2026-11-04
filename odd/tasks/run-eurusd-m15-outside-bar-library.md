# Outside Bar EMA9 — EURUSD M15 library RUN (last of the predeclared limit)
Operations only: exact published version `v-9ad75ce5aadd7384be058dd2089c0647` on EURUSD M15; no re-authoring.
Evidence: `backend/var/missions/20261103-eurusd-m15-outside-bar-001`.

## Specs

- S1: "vamos prueba M15" — EURUSD M15 (the strategy text's original timeframe), same EA/version, IS/OOS, risk and MC policy as odd/tasks/run-eurusd-h1-outside-bar-unattended.md S2-S5.
- S2: Consent as requested in the M30 closure: same three external targets for this RUN; reuse the H1-approved cost scenario only if M15 native facts are unchanged. Predeclared limit: if M15 also fails, close the family.

## Tasks

- T1 [S1,S2] inline, done (L2): M15 profile capture, conditional cost freeze, previews, mission freeze; commit: n/a.
- T2 [S1] inline, done (L3): single runner launch and canonical closure; commit: n/a.

## Log

### L1 — request and preparation

User: "vamos prueba M15" after the M30 closure stated it needs the same access and conditional cost reuse. Copied the M30 prepare/finalize helpers with M30→M15 only (grep verified; consent text updated). prepare_profile_declarations: design M15, library spec, cost_stress removed, criterion kept, prior measured 0. Isolated DB rtb.api --init-db schema 97, 0 campaigns/profiles, 0 running targets. Launching Doctor M15 profile capture.

### L2 — M15 profile READY, frozen, single runner launch

Job8 Doctor exit0/5m47s, stderr empty; profile1 completed, all seven windows covered, no missing ranges. Finalizer: M15 selectable with windows, USD/Darwinex-Demo/10000, native swaps -7.9/+0.8, triple3, profit USD calc5 unchanged → H1 scenario reused and frozen; cost compatibility + distribution-v1 passed. Previews LONG/SHORT compatible/executable, all criteria compatible. Stored profile `77163317e489a732d938ee5d04ecc94ea733f6077924118c9c3d0ba710102f61`. Prelaunch hashes match, 0 campaigns, 0 running targets. Launched job9 shared runner (library mode), candidate `20261103-eurusd-m15-outside-bar-candidate-001`.

### L3 — M15 terminal native economic rejection; family closed per predeclared limit

Job9 exit0/3m35s, stderr empty. Mission REJECTED (native economic); candidate CANDIDATE_REJECTED; driver exit3. Library link recorded; compile/static/smoke (125)/semantic (VERIFIED, 95505 records, 0 violations, 0 refuted)/mint passed. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`.
Canonical IS: net -5989.20, gross 7204.58/-13193.78, PF 0.55, return/DD -0.97, 432 trades/864 deals, DD 6183.57/60.66%, stagnation 1321.54 d, expectancy -13.86, win 30.32%, avg win 57.06/loss -39.34, final 4010.80; traded 2022-01-03 17:30..2025-10-29 10:13:40; USD source-evidenced. 0 OOS/MC; 6 MODEL1 + 1 drive. Reports HTTP 200. `evidence/final-closure.json`. H1, M30, M15 all rejected: predeclared limit reached, family closed. No program code changed. Risk: none.

### L4 — revision 1 closed; publication verified

User: "si dale aprobado vamoa con revisión . cierra la revi1 y mira que rodo este publicado" after the XAUUSD warning (2-digit gold makes the pip-based 5-pip distance and 30° slope filters void). Revision 1 family closed (H1/M30/M15 rejected, 0 OOS spent). GET /strategy-library?name=The Outside Bar (EMA9): one library strategy `strategy-20261103-eurusd-h1-outside-bar-001`, one version `v-9ad75ce5aadd7384be058dd2089c0647`; durable row qualified (4 checks passed), H1 origin qualified (historical pending registration resolved to that version), M30/M15 origin rows carry their reuse run links with checks "missing" (source proof belongs to the version, same pattern as Holy Grail). No duplicate entry. Runs' final_verdict projection is null (existing projection). /strategies HTTP 200. Revision 2 (ATR-normalized) requires its own intent approval before authoring.
