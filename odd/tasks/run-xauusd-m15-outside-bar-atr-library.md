# Outside Bar EMA9 revision 2 — publish, then XAUUSD M15 library RUN
Operations only: publish `strategy-20261103-xauusd-h1-outside-bar-atr-001`, qualify it, run the exact version on XAUUSD M15.
Evidence: `backend/var/missions/20261103-xauusd-h1-outside-bar-atr-001` (publication) and `backend/var/missions/20261103-xauusd-m15-outside-bar-atr-001` (RUN).

## Specs

- S1: "si publica y vamos a correr en 15 minitos!!! XAUUSD" — publish rev2 with the displayed metadata (name `The Outside Bar (EMA9, ATR)`, inputs EMA 5–21, ATR 7–28, distance 0.5–2.0, slope 15–60, scale 0.1–0.5) and run XAUUSD M15, same IS/OOS/risk/MC.
- S2: "si aprobado" — same three external targets for publication qualification and the M15 RUN; reuse the approved XAUUSD scenario (+0..26.5 points, +0..27.35 USD/lot/night) only if M15 native facts are unchanged. Disclosed: M15 breaks rev2's predeclared single-attempt limit; read as a second attempt.

## Tasks

- T1 [S1,S2] inline, done (L2): register version, post-mint qualification, readback; commit: n/a.
- T2 [S1,S2] inline, done (L3-L7): M15 profile, conditional cost freeze, previews, freeze, runner, closure; commit: n/a.

## Log

### L1 — approvals

User approved publication metadata and M15 ("si publica y vamos a correr en 15 minitos!!! XAUUSD"), then "si aprobado" to access and conditional cost reuse after the limit-breach warning. Publication script `tools/publish_v1.py` derived from the EURUSD v1b script (identity/metadata/inputs only).

### L2 — rev2 published and qualified; M15 prepared

Job14 exit0/16s: published `strategy-20261103-xauusd-h1-outside-bar-atr-001` version `v-e132e2093ea410d2279ac3975c958186`, manifest `1513cea8cc82f93aaef5c52e129edd62f60bdbf04615422adcf369b6d9a5d570`; initial smoke stale, post-mint grant `pmv-b8ab59ed...` + native smoke passed (96 trades), re-register linked, qualified True. GET /strategy-library?name=The Outside Bar (EMA9, ATR): durable row and H1 origin row qualified. Version source digest `2c6b192c...316b` = LF-normalized bytes of the authored file (the file on disk is CRLF, raw `114916da...`); content identical.
M15 mission prepared from the EURUSD M15 helpers by asserted literal edits (origin, symbol, facts -54.7/+29.3 calc2, bounds 26.5/27.35, rev2 texts, version ids); design M15, prior measured 0; isolated DB schema 97, 0 campaigns/profiles, 0 running targets; pipeline has no cost_stress. Launching Doctor M15 capture.

### L3 — M15 profile READY, frozen, single runner launch

Job15 Doctor exit0/10m50s, stderr empty; profile1 completed, all seven windows covered without missing ranges. Finalizer: M15 selectable with windows, USD/Darwinex-Demo/10000, native swaps -54.7/+29.3, triple3, profit USD calc2 unchanged → XAUUSD H1 scenario reused and frozen; cost compatibility + distribution-v1 passed. Previews LONG/SHORT compatible/executable (all criteria compatible) for `v-e132e209...`. Stored profile `79ef287d61950e7a87c081f99f1dee142ab2fa5eb261fa946ea48aaa0a2d1804`. Prelaunch hashes match, 0 campaigns, 0 running targets. Launched job16 shared runner (library), candidate `20261103-xauusd-m15-outside-bar-atr-candidate-001`.

### L4 — technical stop at mint (tester log rotated)

Job16 runner exit1/58s, stderr empty. Outcome `error`: compile/static/smoke (90574 SIGNAL_EVAL records)/semantic (9 VERIFIED, 0 violations) passed; `freeze_and_mint` refused with `GenerationConfigError: diagnostic capture refused: incomplete or changed log`. Cause observed: the tester agent log `C:\MT5\Research-01\Tester\Agent-127.0.0.1-3000\logs\20261103.log` was 892,650,076 bytes before the smoke and is 123,531,456 bytes after (rewritten by MT5 during the mint's diagnostic run), so the bounded capture correctly failed closed. Technical stop, not an economic verdict: no candidate minted, no IS/OOS measurement, OOS untouched. No retry performed (retry budget 0; never replay automatically). Next requires an operator decision (fresh mission -002).

### L5 — fresh mission -002 approved and prepared

User: "si" to a fresh mission `20261103-xauusd-m15-outside-bar-atr-002` with identical preparation (failed -001 retained as evidence, not reused or deleted). Copied -001 helpers; only CANDIDATE_ID changed to `...-candidate-002`. prepare_profile_declarations passed (prior measured 0); isolated DB schema 97, 0 campaigns/profiles, 0 running targets; agent log at 123,531,456 bytes (headroom). Launched Doctor M15 capture (job17).

### L6 — -002 profile READY, frozen, single runner launch

Job17 Doctor exit0/10m53s, stderr empty; profile1 completed, all seven windows covered. Finalizer: unchanged native facts, approved scenario reused and frozen; previews LONG/SHORT compatible/executable. Stored profile `5b5c841dc66985f3ad474e63a645f3b0f00dbb1088b46943f80301c890694d33`. Prelaunch hashes match, 0 campaigns, 0 running targets; agent log still 123,531,456 bytes. Launched job18 shared runner (library), candidate `20261103-xauusd-m15-outside-bar-atr-candidate-002`.

### L7 — -002 native economic rejection at sensitivity

Job18 exit0/7m11s, stderr empty; agent log grew to 511,937,830 bytes without rotation. Mission REJECTED (native economic); candidate `20261103-xauusd-m15-outside-bar-atr-candidate-002` CANDIDATE_REJECTED; driver exit3. Compile/static/smoke (102)/semantic (VERIFIED, 90574 records)/mint passed; library link recorded. BACKTESTED→OPTIMIZED (`funnel-selection:model1:pass=1`), then `sensitivity:rejected:robust_point_fraction:value=0.5:threshold=1.0`.
Canonical IS: net +906.47, gross 12201.53/-11295.06, PF 1.08, return/DD 0.83, 398 trades/796 deals, DD 1090.01/9.36%, stagnation 920.81 d, expectancy 2.28, win 32.41%, avg win 96.18/loss -39.15, final 10906.47; traded 2022-01-05 16:45..2025-10-28 10:15; USD source-evidenced.
Sensitivity (16 OAT neighbours, persisted row): EMA period 7/8/10/11 all losing (-1098.83/-493.98/-459.06/-818.87); ATR period 11/13/15/17 +24.22/+483.93/+1077.79/+857.39; distance ATR +760.84/+261.66/+346.19/+261.65; slope 24–34° identical to base (3 of 4), 36° +832.79. 12/16 profitable; fraction within 50% degradation 0.5 vs required 1.0 (the distribution-v1 view also fails: 75% profitable < 80%, median ≈ 46% of baseline < 50%). 0 OOS/WF/MC; 23 MODEL1 + 1 drive. Reports (smoke, in-sample, optimization, sensitivity) HTTP 200. Second rev2 attempt (limit breach disclosed). No program code changed. Risk: none.

### L8 — evidence label correction (no behavior impact)

While deriving the GBPUSD helper, found that the XAUUSD M15 finalizers (-001/-002) wrote `native_facts_confirmed` in `evidence/cost-policy-freeze.json` with the EURUSD literals (swap -7.9/+0.8, calc 5) inherited from the EURUSD helper. The enforced check in the same script used the correct XAUUSD tuple (-54.7/+29.3, calc 2) and passed against the stored profile; only that descriptive field is wrong. Frozen files are not rewritten; this entry is the correction.
