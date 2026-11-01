# Strategy library catalogue — one card per EA, usage summary, cleanup
Branch feat/strategy-library-catalogue in worktree .rtb-maintenance/strategy-library-catalogue (isolated from the other Pi session).
Presentation and read-only projections only; no write-once library/pending rows are deleted or rewritten.

## Specs
- S1: "deberiamos tener una version general bien construida que se pueda utilizar en cualquier activo y time frame" — one card per library strategy; identical versions merged; RUN copies listed inside.
- S2: "quisera que sea orden de fecha, es decir la ultima arriba y para abajo registras las antiguas" and "una tabla resumen incial o semejante donde detalle la fecha , el nombre de EA y ahi incluir las nuevas EA".
- S3: "detallar en el tabla el numero de en cuantas corridas/RUN de pipeline se utilizo la EA (sin especificar el activo..) y otra columna para detallar con link hacia http://127.0.0.1:8010/reports/final-results.html? que corresponda para detallar la corrida/run que logro atravezar todo el pipeline y alcanzo el punto de aprobado para demo o rechazado para demo... y claro si esta EA varias veces alcanzo recorrer todo el pipeline completo, pues en la columna se debe detallar sin entorpercer la tabla ni la pagina webb"
- S4: "si me gusta la idea de detallar en que activos se utilizo la EA para saber donde ya corrimos!! el tema de tiemframe no lo se, creo que si...." — markets shown as SYMBOL·TF chips.
- S5: "Acepto el tema de buscardor y filtros...."
- S6: Pending duplicates (byte-identical source to a published version) are labelled as duplicates and not counted as pending; published entries with identical source are grouped; nothing is deleted (write-once triggers).
- S7: "los 3 not qualified, pues resuelve el tema del smoke..." — one post-mint native smoke each for EMA5 LWMA75/85 MACD Cross, H1 BB-ATR r2, Gold Mine; qualified only on native PASS.
- S8: Remove the 5 stale origin registry files left by old pytest runs (backend/var/strategy-library/origins/{4621abd2,928c67d6,ccdc534a,d0ca01b4,f91053be}*.json), whose databases no longer exist.
- S9: "deseo que la web de estrategia detalle en algun lado la direccion de disco en la cual se guardan las EA (mql5 supongo) para cuando necesite la EA pueda tomar al archivo y llevarla a mi MT5 live... y claro todo debe estar bien hecho para que caudno descargo el repositorio en un nuevo PC, pues el link a la carpeta neuva funcione.. recuerda que no debemos estar atados a este VPS/PC"

## Tasks
- T1 [S1,S2] inline, done: grouping, newest-first order, summary table; commit 9114d918.
- T2 [S3,S4] inline, done: optional per-strategy runs in the federated catalogue + final-results source resolution + missions discovery; commit ce353cbb.
- T3 [S3,S4,S5,S6] inline, done: RUNs/Markets/Final verdict columns, search and filters, same-source merge, duplicate pending labels; commits 49a117f6, 9315f378.
- T4 [S7] inline, done: one post-mint native smoke each, all PASS, all three versions qualified; operational (backend/var/library-maintenance-20261101), no commit.
- T5 [S8] inline, done: 5 stale origin descriptors moved (reversible) to backend/var/strategy-library-stale-origins-20261101; catalogue partial=false; operational, no commit.
- T6 [S9] worker + inline, done: export module, scripts/export_strategy_library.py, zip route, git-history kernel recovery, .gitattributes -text, web export path + download; commits ff0a9c3e (code), 4c8d7ae9 (16 bundles).

## Log
### L1 — origin of this work
User approved (2026-11-01): grouping/order/table (S1-S2), then "Acepto todo lo anterior" and "si acepto.. trabaja en una rama/worktree... para no intervenir en los trabajos de la otra sesion PI..." for the 5-point plan (catalogue run summaries, table columns + search/filters, duplicate labelling, smokes for the 3 not-qualified EAs, deletion of 5 stale origin records), plus S9.
T1 changes were moved byte-identically from the main worktree (verified by CR-insensitive SHA-256) and removed there; main worktree no longer carries them.

### L2 — evidence
Explorer mvxt1oft-1-r9ko: final-results.html is the API-served report UI listing completed final evaluations (approved with passing OOS + package, or rejected with failing OOS; storage/evaluation_read_model.py:57-65,130-171), sources from config/final-results-sources.json; deep link ?source=<source_id>&candidate=<candidate_id> (frontend/report/final-results/helpers.mjs:18-34). Reuse RUNs record strategy_library_evaluation_links (symbol, timeframe, candidate); first authorship RUN does not. Catalogue list lacks run data; detail route has evaluation_links per origin.
Pending study: 4 of 6 pending have source byte-identical to a published version; 2 unique (Pivot R2 2026-09-28 draft; EMA LWMA H4 differs from published H1 only in PERIOD_H1->PERIOD_H4 dependency comment lines). Published EMA5 LWMA and MACD RSI are literal-timeframe (not portable); a portable v2 is out of scope.

### L3 — S9 decision
backend/var/ is gitignored, so library source blobs (backend/var/strategy-library/sources/<sha>) do not travel with a clone, have no .mq5 name and need the RTB kernel headers to compile. User: "si acepto y autorizo" to: versioned strategies/ folder filled by an explicit export command, repo-relative path in the web, zip download. Convention fixed: strategies/<library_strategy_id>/<version_id>/ and GET /strategy-library/{library_strategy_id}/versions/{version_id}/export.zip.

### L4 — verification and operations
Backend: 485 passed (library, API, permissions, MCP authoring, final-results sources/report, run usage, export); ruff clean. Frontend: tsc/oxlint 0, page+islands 44 passed; full vitest earlier 1758 passed with one islands color-literal failure, fixed (token only).
Real data (worktree code, main paths, read-only): 79 final-results sources with missions discovery, 0 unavailable origins; Kumo 2 RUNs EURUSD/XTIUSD H1; Momentum Elder 12 RUNs; 3 completed final verdicts resolve to operational, discovered-d522d396..., mission-20261023-xauusd-h4-macd-rsi-003.
T4: requalify_smoke.py, grants per mission, smoke passed for v-7823fde8 (EMA5 LWMA), v-29315003 (BB-ATR r2), v-96e03240 (Gold Mine); checks all passed, qualified.
T5: main API now partial=false, unavailable_origins [].
T6: 16 qualified versions exported, 0 refused; 5 September versions recover kernel fd98e7a6 bytes from git (LF->CRLF form matches pinned digest). Committed blobs byte-identical to export (96 files); git archive of HEAD re-checked by the exporter: unchanged=16.
Browser (isolated preview: DB copy, worktree API 8020, vite 5190, temporary junction; all removed afterwards, main backend/var untouched, 8010/5183 untouched): desktop 1440 and mobile 390, 0 console errors, 0 page overflow, 16 rows, filters/search, export path, real zip download, Pivot merged with aliases and duplicate label. Preview partial=true and missing report links were junction artifacts (paths resolve outside the worktree); confirmed by real-path run. Final-results deep link verified on 8010 (Pivot R2 XTIUSD H1, rejected for demo).
Not done: merge to main and restart of 8010/5183 (user decision); main config/final-results-sources.json still lacks missions discovery until merged.

### L5 — integration and live verification
User: "si" (integrate and restart), then "b" (integrate into the live checkout's branch). main fast-forwarded in its clean worktree; the live checkout branch feat/pipeline-closure-report-06 (other session) fast-forwarded to main. Its four overlapping uncommitted files (frontend/report/README.md, index/page.css, page.js, page.test.js) were byte-identical to main; backed up, reverted, fast-forwarded and verified byte-identical afterwards. All other uncommitted files of that session unchanged. Combined-tree check: 317 backend + 44 frontend tests passed. Restarted via scripts/dev.py.
Live browser check found a real defect: two final-verdict links opened "Resultado final no disponible" because the final-results report refuses schema-incompatible sources (incompatible_schema) that the catalogue still reads. Fixed in abc4ef29: each link is validated with get_source_final_evaluation, the report's own typed lookup; unservable verdicts stay as text. Tests 10 run-usage + 255 related passed. Live after API restart: 16 rows, no warning, 1 servable link opening the rejected-for-demo report, 0 console errors, 0 overflow at 1440 and 390.
Not pushed (user decision).

### L6 — pending items closed
Push: origin/main 8a0f3515..26667149 (user "vamos con los pendientes!!! trabaja y soluciona").
MACD RSI portable: already resolved by the other session (rev3 v-192a1caf, 6 PERIOD_CURRENT dependencies, fixed D1 filter, qualified).
Old-schema report sources: the final-results report correctly refuses schema != latest, and its import graph references tables from migrations 94-96, so the guard was kept. User "ok autorizo" to migrate old mission databases with backups. Dry run on copies first (v93/v95: version 96, rows unchanged, attestation verified, report renders). Run 1 migrated 20261014-xauusd-h1-bb-atr-native-001 then stopped (verification connection lacked rtb SQLite functions); verified manually. Run 2 migrated the other 28 (15 from v93, 13 from v95): integrity ok, attestation verified, every table count unchanged except schema_migrations (+1 per applied migration), CREATE-only new tables. All 56 mission databases now at schema 96. Backups: backend/var/db-backups-20261101-pre-migration (29). Evidence: backend/var/library-maintenance-20261101/migration-evidence-run1.json, -run2.json.
Live: 3 final-verdict links render and open their reports (rejected for demo); final-results report lists 7 evaluations with no unavailable sources.
Remaining: EMA5 LWMA portable technical revision (needs its own interpretation approval and a native authoring RUN).

### L7 — EMA5 portable revision 2 and Judgment Day
User: "entonces quiero la EA EMA5 LWMA portable!! y luego vamos con skill dia del juicio".
Revision 2 (backend/mql5/strategies/Ema5Lwma7585MacdCross.mq5, sha 03a194cf, commit 2ac3b5f2): revision 1 trading program unchanged except the tf alias; 9 dependencies PERIOD_CURRENT; 6 offline tests, static 0 findings H1/H4. Authoring-only mission 20261101-eurusd-h4-ema-lwma-macd-portable-001 (0 drive/M4/OOS): compile/static/smoke (127 trades H4) passed; semantic refused by the agent finish-line parser because MT5 wrote 'on  thread finished' (empty context) for H4; user-authorized read of 20261101.log confirmed it; fixed e28edcfd (2209 authoring tests). Semantic retry (new idempotency key) VERIFIED, minted, published v-b419f156 qualified (4 checks), exported 9de24846. UI groups by confirmed name (60d0d7d7): EMA and MACD one card each.
Judgment Day on bee863cd..9de24846 code (frozen diff sha 38e02624): judges A/B. Severe corroborated: JD-A-001 (export followed links / '..', also JD-B-004) fixed in 06eeb6df (round 1 of 2), re-judged verified by both. Warnings A-002, A-003/B-001, B-002, B-003, B-005 fixed in 71bc38af; suggestions B-006/B-007 informational. Final verification: ruff clean, 593 backend tests, tsc/oxlint 0, 1763 frontend tests. JUDGMENT: APPROVED.
