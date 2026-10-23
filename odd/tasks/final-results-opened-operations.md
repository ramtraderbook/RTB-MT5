# Opened-operation counts in final results
Replace closing-deal headline counts with evidence-backed position openings in existing and future final-results views.
Worktree: `backend/var/worktrees/causal-broker-calendar`; branch: `fix/final-results-opened-operations`. No database, trading, gate or historical-artifact mutation.

## Specs
S1.
> tanto en OOS e ISS la web muestra: Deals de cierre informados
> 10
> Conteo del informe: cierres contabilizados.
>
> Necesto que muestre numero de operaciones abiertas!!!! asi que quita deals y coloca numero de operaciones para todos los resultados que esten cargados en la web, y que de aqui en adelante se presente de esta manera!!
> Imaginate, OOS fue rechazado por el tema de el numero de operaciones y ese dato no lo puedo ver con facilidad

S2. "si"

S3. "quee?? aplica la correcion sin cerrr la sesion pues... comitea, pushea y mergea!!"

## Tasks
T1 [S1,S2] DONE — Preserve and expose valid, same-run lifecycle evidence through historical and catalogue projections; derive openings only from admitted completed plus incomplete lifecycles. Route:inline; commit:5014d051e44a3ef3ca8809f145cf275da95bfc18.
T2 [S1,S2] DONE — Use one consistent opened-operation presentation for catalogue cards, IS/OOS principal summaries, phase counts and combined views; no closing/native count substitution. Route:inline; commit:49f304d322efea8790e3eb4cf82a83543d8c0dcf.
T3 [S1,S2] DONE — Verify current and historical/missing/partial cases through focused tests and public interfaces; document semantics and existing unchanged gate boundaries. Route:inline verification; commit:5014d051e44a3ef3ca8809f145cf275da95bfc18.

T4 [S1,S2,S3] IN_PROGRESS — Commit the authorized source registration separately, merge and push the verified correction, preserve the Pi session, replace only the positively identified same-project API and verify8010. Route:inline; commit:pending.

## Log
L1. Original user request, verbatim:
> fgC:\Users\ADMINI~1\AppData\Local\Temp\2\orca-paste-1792755241842-c3084ef4-a068-44d2-90c6-8d77c23be8f9.png tanto en OOS e ISS la web muestra: Deals de cierre informados
> 10
> Conteo del informe: cierres contabilizados.
>
> Necesto que muestre numero de operaciones abiertas!!!! asi que quita deals y coloca numero de operaciones para todos los resultados que esten cargados en la web, y que de aqui en adelante se presente de esta manera!!
> Imaginate, OOS fue rechazado por el tema de el numero de operaciones y ese dato no lo puedo ver con facilidad

L2. Confirmation question, verbatim: "¿Confirmás este criterio: una operación por apertura de posición, sin sumar cierres parciales como operaciones nuevas, y mostrar «No documentado» cuando el histórico no permita demostrar el número?" User answered "si". An opening during the execution window is not a currently open position. Ambiguous scale-in/reversal/hedging evidence retains the existing authority's refusal; do not invent an identifier or reinterpret native total_trades/entry rows as position births.
L3. Read-only assumption challenge mvkwbd90-6-ehyr identified existing lifecycle authority in backtest_snapshot.py and contract definitions: completed_trade_count plus incomplete_trade_count from the SAME admitted snapshot. Mission003 proves109baseIS/127selectedIS/10OOS openings. Its archived report embeds role_snapshot.entry.snapshot.groups but historical projection drops that evidence. Older reports lacking it must remain explicitly undocumented; their closing rows cannot substitute.
L4. Preserve root main's previously authorized local config/final-results-sources.json change (+7lines adding mission003); it is unrelated to implementation and must not be overwritten, staged or committed in this feature. Native OOS rejection remains significance_crosses_breakeven, not a new minimum-operation gate. No backend trade/permission/migration/economic calculations change.
L5. One behavior spans backend projections and frontend presentation, so implementation stays inline; no independent writer units apply. Work is tracked because the source/provenance decisions and cross-surface legacy contract must survive resumption. Test-first covers the requested rule and touched previous behavior; API/browser checks use only read-only evidence and isolated verification state where needed.
L6. T1 verification:19 expected missing-field RED failures;3 defensive RED failures caught absent run IDs, boolean versions and malformed metric containers. GREEN77 focused tests; one initial pytest scratch-parent setup error corrected before behavioral RED. Additive projections preserve original metrics and recorded-only authentication. Commit evidence pending work-unit capture.
L7. T1 integration had122 passing checks and one exact captured-DTO comparison failure after adding opened_operations. The comparison now separately checks absent opening proof and strips only the new additive field; the immutable captured artifact and its digest remain byte-identical. Corrected focused comparison passed. UI initially had3 setup failures (helper scope), then3 behavioral RED failures; five stale expectation/fixture regressions were corrected, then102 UI regression tests passed.
L8. Risk:item3 — shared historical_report readers also consume unrelated metrics. Native ASSESS was off/unmanaged and unassessable because intended-untracked declaration was absent; its required independent verification ran once. Verifier mvkz97tf-7-vz12 found S1/S2 met, no blockers/advisories, isolated21 tests green,13 baseline differential cases preserving old metrics/provenance, and synthetic HTTP200/200 with durable inputs unchanged. Its initial short-path and broad file-set probe assertions failed before corrected probes; no native MT5 run was performed.
L9. Final parent checks:615 backend tests passed (2 warnings); full frontend1229 passed, build passed, lint exit0 with one unchanged snapshot-renderer.js unused-catch warning. Ruff and diff checks passed. Candidate API used explicit verification-only binding to the existing canonical registry/root, no startup reconciliation or mutations; detail/catalogueHTTP200/200 showed109 baseIS,127 selectedIS,10OOS and catalogue10. DB/config hashes unchanged. A first probe used a nonexistent /catalogue suffix and correctly returned404; the actual declared /final-results-report route passed. Browser confirmed current phase/main/combined counts, six catalogue rows (one10 and five No documentado), historical missing-proof IS/OOS, and mobile390px without overflow. Evidence: backend/var/maintenance-checks/opened-operations/actual-api.json, browser-*.json and logs. Full12k-backend suite and native/live backtests were not run for this display-only change.
L10. Activation is blocked, not delivered: the real8010 API still has the old DTO. scripts/dev.py --status identifies its PID464576 as NOT replaceable under the sanctioned own-process contract; do not kill it, widen the selector or bypass that refusal. Root checkout remains main at c796ef0d with the original sole tracked config/final-results-sources.json edit; registry SHA25631a4df632f8ef6368d3ae5f18d8f11bea2bc4ca4e7860f0899350fc1b90f20f2. Global operator-job projection reported active0. Wait for the operator to close that API instance, then activate this feature branch locally without merge/push, use the existing dev launcher for the own API and verify8010. Do not repeat pipeline/OOS work.
L11. Code work units committed locally: backend5014d051, presentation49f304d3. No push, merge, root checkout switch or process-control bypass occurred. Temporary candidate server job26 stopped after browser verification; browser restored to the unchanged real8010 page. T4 remains blocked on the operator closing the unrecognized API instance.
L12. User correction/authorization, verbatim: "quee?? aplica la correcion sin cerrr la sesion pues... comitea, pushea y mergea!!" S3 authorizes merge/push and application without closing Pi. This supersedes the earlier no-publication/operator-close continuation in L10-L11; preserve the evidence and original source registration, but commit that separately as part of the explicitly requested publication.
L13. Read-only CIM/Windows argv inspection positively identifies both PID464576 and parent407452 as the root venv's serving -m rtb.api command, with exact root research.db, config/terminals.yaml, backend/var/reports and port8010. The executable of the child is the venv redirector's Python3.14 host, not a different repository. The launcher rejection is due to noncanonical absolute-path/extra-flag argv, not foreign ownership. No selector/source guard is widened. psutil is absent, so no dependency was installed. Only the exact authenticated same-project API process may be replaced; Pi, MT5 and other projects remain untouched.
