# Outside Bar EMA9 revision 2 — GBPUSD H1 library RUN
Operations only: exact published version `v-e132e2093ea410d2279ac3975c958186` on GBPUSD H1; no re-authoring.
Evidence: `backend/var/missions/20261103-gbpusd-h1-outside-bar-atr-001`.

## Specs

- S1: "ahora RUN en GBPUSD. 1 hora" — GBPUSD H1, same IS/OOS/USD10000/USD50 risk/MC policy.
- S2: "si" — revision 2 (recommended), same three external targets for this RUN, reuse the 2026-11-03 GBPUSD scenario (+0..3 points, +0..2.35 USD/lot/night, Wednesday triple) only if native facts are unchanged. Disclosed: third attempt of rev2 (multiple testing).

## Tasks

- T1 [S1,S2] inline, done (L2-L3): profile capture, conditional cost freeze, previews, freeze, single runner launch, canonical closure; commit: n/a.

## Log

### L1 — preparation

Helpers derived from the XAUUSD M15 -002 ones by asserted literal edits: design symbol/timeframe GBPUSD H1, forex profile declaration and GBP commission declaration from `20261103-gbpusd-h1-holy-grail-001`, cost freeze source from that mission (bounds 3.0/2.35), native facts -4.7/-2.7 USD calc5, candidate `20261103-gbpusd-h1-outside-bar-atr-candidate-001`; native_facts_confirmed label fixed. Prior measured 0; isolated DB schema 97, 0 campaigns/profiles, 0 running targets; agent log 511,937,830 bytes. Launched Doctor capture (job19).

### L2 — profile READY, frozen, single runner launch

Job19 Doctor exit0/6m58s, stderr empty; profile1 completed, all seven windows covered without missing ranges (IS 1418077/1418077, OOS 347924/347924). Finalizer: native facts unchanged (-4.7/-2.7 USD, triple3, profit USD, calc5) → 2026-11-03 GBPUSD scenario reused and frozen; cost compatibility + distribution-v1 passed; previews LONG/SHORT compatible/executable. Stored profile `d39bba4d3104ae4afe85aee892cadaa87cc4d01f9af3e54b84879210603561a9`. Prelaunch hashes match, 0 campaigns, 0 running targets; agent log 511,937,830 bytes. Launched job20 shared runner (library), candidate `20261103-gbpusd-h1-outside-bar-atr-candidate-001`.

### L3 — native economic rejection; RUN closed

Job20 exit0/3m16s, stderr empty. Mission REJECTED (native economic); candidate CANDIDATE_REJECTED; driver exit3. Library link recorded; compile/static/smoke (25)/semantic (VERIFIED, 23860 records, 0 violations)/mint passed. Reason `optimization:rejected:all_points_unprofitable:points=1:min_trades=30`.
Canonical IS: net -563.01, gross 2499.11/-3062.12, PF 0.82, return/DD -0.52, 104 trades/208 deals, DD 1086.42/10.32%, stagnation 960.29 d, expectancy -5.41, win 27.88%, avg win 87.51/loss -38.40, final 9436.99; traded 2022-01-12 22:00..2025-10-23 08:00; USD source-evidenced. 0 OOS/MC; 6 MODEL1 + 1 drive. Reports HTTP 200. `evidence/final-closure.json`. Third rev2 attempt. No program code changed. Risk: none.
