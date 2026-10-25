Report pages UX/accessibility remediation for the vanilla report surfaces
(`frontend/report/final-results/`, `frontend/report/index/`). Branch
`fix/report-pages-ux-audit` from `main` @ `dec9d85a`; brief:
`.rtb-oos-visual-check/report-pages-ux-audit/brief.md` (main checkout, read-only).

## Specs

S0. Scope (verbatim):
> Alcance: solo las páginas de reportes vanilla
> - /reports/final-results.html  (frontend/report/final-results/)
> - /reports/index.html          (frontend/report/index/)
>
> No tocar la app React. No introducir lightweight-charts, Plotly ni AG Grid. La auditoría recomienda mejorar lo existente.

S1. Palette (verbatim):
> 1. Paleta IS/OOS (alta prioridad)
>    - Los colores actuales de IS y OOS tienen contraste insuficiente en ambos temas (ΔE ~5.7–6.2).
>    - Reelige colores que cumplan un contraste adecuado en tema claro y oscuro.
>    - Usa las variables CSS existentes en page.css.
>    - Valida con el script de paleta si existe.

Brief target: adjacent ΔE ≥ 15 normal, ≥ 8 CVD, chroma above floor, contrast ≥ 3:1;
IS and OOS two clearly different hues; drawdown stays warm.

S2. Dashed stroke (verbatim):
> 2. Significado del trazo discontinuo
>    - Actualmente el guion se usa para tres cosas distintas (OOS, capital inicial y reinicio).
>    - Reserva la línea discontinua solo para OOS.
>    - Dale un estilo diferente y claro al capital inicial y al marcador de reinicio.
>    - Actualiza la leyenda para que sea coherente.

S3. Heatmap (verbatim):
> 3. Heatmap de optimización
>    - La evidencia detallada solo aparece con foco (no con hover).
>    - Haz que la información de evidencia se muestre también con mouse (hover).
>    - Reduce la cantidad de tab stops (un solo tab stop por cuadrícula o navegación más razonable).
>    - Corrige la inconsistencia de texto: "★ Configuración elegida" vs "★ Seleccionada".
>    - Mejora la percepción de magnitud si es posible sin complicar demasiado.

S4. strategyTitle (verbatim):
> 4. Bug crítico en strategyTitle
>    - strategyTitle lanza TypeError cuando el nombre empieza o termina con separador.
>    - Corrígelo y añade un test para nombres con separadores en los bordes.
>    - Reemplaza el spread de Math.min(...array) por reduce para evitar RangeError con series muy largas.

S5. Catalogue and loading (verbatim):
> 5. Catálogo y carga
>    - Añade botón "Reintentar" cuando falla la carga.
>    - Cambia "Cargar más" para que agregue tarjetas sin reescribir todo el innerHTML (evitar reconstruir gráficas y perder foco).
>    - En estado vacío, ofrece opción de "Limpiar filtros".

S6. Index (verbatim):
> 6. Índice (index.html)
>    - Haz que la explicación de las columnas sea visible o accesible (no solo title en hover).
>    - Añade un filtro simple por etapa o veredicto si es viable sin complicar.

S7. Theme (verbatim):
> 7. Tema
>    - Respeta prefers-color-scheme en la primera visita.
>    - Añade <meta name="theme-color">.

S8. Constraints (verbatim):
> Restricciones importantes:
> - No cambies los textos de honestidad deliberados ("no equivale a pruebas fallidas", "no se fabrica una curva combinada", "no hay umbral ni veredicto", etc.). Están cubiertos por tests.
> - No inventes curvas combinadas ni dobles ejes.
> - Después de modificar JS de reportes hay que reiniciar rtb.api para que los cambios se sirvan.
> - Mantén los textos en español.
> - Prioriza cambios pequeños, verificables y que no rompan tests existentes.

S9. Operator addendum (verbatim):
> "aplica/implementa lo que consideres necesario para mejorar en todo sentido la web, sin obviar o perder información valiosa para los objetivos del proyecto"

Brief reading: every number, caveat and provenance text currently rendered must
survive; improve presentation, never remove information. No `frontend/src/` edits,
no new npm dependencies.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S1, S8 | inline | done | 41a29a20 |
| T2 | S2, S8 | inline | done | a8bef00c |
| T3 | S4 | inline | done | 06cc787f |
| T4 | S3, S8 | delegated (worker) + inline fix | done | b9dac84b |
| T5 | S5 | delegated (worker) | done | 7b1ccac4 |
| T6 | S6 | delegated (worker) | done | 46e14ab4 |
| T4b | S3, S8 | inline | done | 31bbb765 |
| T7 | S7 | inline | done | 72a03401 |
| T8 | all | inline | done | see git log (label-wrap fix) |

## Log

L1 (user request, verbatim): "Trabajá con ODD el encargo descripto en C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/report-pages-ux-audit/brief.md. Leelo completo primero: contiene la especificación del operador textual, la evidencia de auditoría con archivo:línea, el comando del validador de paleta, la receta de verificación y las restricciones. Trabajá exclusivamente en el worktree C:/Users/Administrator/Desktop/RTB-MT5-report-pages-ux (rama fix/report-pages-ux-audit, creado desde main dec9d85a); no toques el checkout principal, donde hay otras sesiones activas. Antes del primer cambio corré npm ci en frontend del worktree y creá el documento odd/tasks/ citando la especificación textual. Empezá por los puntos 1, 2 y 4 (paleta IS/OOS, trazo discontinuo, bug de strategyTitle), después 3, 5, 6 y 7. Commits por unidad de trabajo en esa rama, sin push ni merge. Al cerrar, devolvé el entregable que pide la sección final del brief: archivos tocados, evidencia RED/GREEN por tarea, conteos finales de tests, salida del validador de paleta en ambos temas, nota de aceptación en navegador y la lista de commits."

L2: `npm ci` in worktree `frontend/` succeeded (exit 0).
L3: Baseline (worktree, main dec9d85a): `report/final-results` + `report/index` = 390 passed, 3 skipped. Vitest needs `RTB_U4B_REOPEN_PROOF_CORE` set; without it the global setup spawns the worktree `.venv` python (absent) and aborts.
L4: T1 RED `palette.test.mjs` "separates IS, OOS and drawdown": dark ΔE 5.72, light 6.20 (< 15). New tokens dark `#00a8a8/#9c72de/#da6f54`, light `#00866e/#7a4aba/#c13e2e` (OKLCH-derived); validator ALL PASS both themes. Form submit button moved from `--balance` to `--link` background (light `#00866e` vs ground text was 3.97:1; `--link` keeps the previous look). Pin `page.test.mjs:1560` updated deliberately. GREEN 392 passed, 3 skipped.
L5: T2 RED: `.legend-line.reset` (capital legend) still dashed. Dashes now only on `.balance-path.oos-path`, `.drawdown-path.oos-path`, `.legend-line.oos`; capital baseline, drawdown zero and crosshair are solid; reset marker is a solid labelled bar "Inicio OOS"; legend gains capital/reset entries in the combined view; pane titles say "línea fina continua". `page.test.mjs:1097` pin updated for the S2 wording. GREEN 393 passed, 3 skipped; mutation of the legend text fails the new assertion.
L6: Session 01a1698a adopts the feature by operator decision, replacing stopped Pi session 01a169a7. Re-verified T1/T2: palette validator ALL PASS on every real surface (dark ground/paper/surface #0c1520/#142131/#1a2b3e, light #eef0f2/#ffffff/#f4f7fa); suites 392 passed, 3 skipped plus the inherited T3 RED; lint clean. Not redone.
L7: Leftovers from 01a169a7 reviewed: kept the uncommitted strategyTitle RED tests in presentation.test.mjs (correct; reproduce the brief TypeError) and the L3-L5 log entries; deleted untracked .rtb-oos-visual-check/delivery-commits-01/ (two vitest JSON captures with 0 tests run, no evidence value).
L8: T3 RED: strategyTitle edge separators -> TypeError (reading toUpperCase); new charts.test.mjs 300k-sample mini chart -> RangeError: Maximum call stack size exceeded. Fix: drop empty words; minOf/maxOf reduce helpers in helpers.mjs replace every production Math.min/max spread (charts.mjs, helpers.mjs, presentation.mjs). GREEN 394 passed, 3 skipped; lint clean.
L9: T4 (worker mvn3hi3d): RED 7/7 in new heatmap.test.mjs (no :hover rule; 6 tab stops; bindHeatmapNavigation missing; legend "★ Configuración elegida"; no --magnitude). Implemented hover+focus evidence, roving tabindex (selected else first) with arrows/Home/End/Ctrl+Home/End bound from page.js, legend "★ Seleccionada: configuración elegida por el objetivo" + keyboard hint, scored-only single-hue tint 8%-28% via --magnitude (worst text contrast 7.44:1 dark, 7.89:1 light). Parent review RED 2 more: pointer focus did not move the tab stop; a duplicated configuration sharing a grid square was unreachable by keyboard (previously every cell was a tab stop). Fixed with focusin sync and per-square cell lists. GREEN final-results 354 passed, 3 skipped; lint clean.
L10: Incident 19:37:43: T6 worker ran git stash / pytest / git stash pop in the shared worktree for a baseline comparison; a parent test run inside that window saw a clean tree. Verified no loss: working tree byte-identical to dangling stash 789dea34 (all six files). Local ref backup/report-pages-ux-wip-1937 kept until closure. Workers told never to stash/reset; baselines via git show into a temp dir.
L11: T6 (worker mvn3hiia/mvn3plp4): RED 7 in index/page.test.js (TypeError null: no #metric-definitions, no #filter-stage). Implemented visible "Qué mide cada columna" definition list from the same copy keys as the heads, aria-describedby on heads (title kept), legend no longer hover-only (optimization disclosure verbatim, incl. its original "una guión" pinned by fixtures); stage/origin filter selects ("Todas" default, summary line, empty result says it is a filter result + "Limpiar filtros"); no verdict filter because index rows carry no verdict field. New frontend/report/index/page.css via the existing optional per-page hook (assets.py _PAGE_STYLE); copy in index_page.py _INDEX_ACCESSIBILITY_COPY. GREEN vitest final-results+index 411 passed, 3 skipped (with T5 WIP present); lint clean; ruff check clean; Python index modules 262 passed, 2 failed — both (test_reporting_variant_wiring row_and_the_response_agree_field_for_field, test_report_metrics_sidecar embedded_row_has_the_api_response_shape, extra monte_carlo key) fail identically on a git-archive copy of base 06cc787f: pre-existing, not from this branch.
L12: Review slices: slice 1 = 41a29a20..b9dac84b (palette, dashes, strategyTitle/extents, heatmap; 388 authored lines). Slice 2 starts at 46e14ab4 (index definitions/filter, catalogue, theme).
L13: T5 (worker mvn3plmc): RED 5 in page.test.mjs (no Reintentar for catalogue and detail: TypeError null; first card not the same DOM object after "Cargar más"; no "Limpiar filtros"; card still aria-label) plus one passing guard (new filter still fully re-renders). Implemented lazily created #retry "Reintentar" re-issuing the failed catalogue page or detail; appendCards() merges new cards into existing groups and binds charts/navigation only for new nodes, focus to the first new card; empty state "Limpiar filtros" calls the form reset path; card aria-labelledby its h3. GREEN final-results+index 417 passed, 3 skipped; lint clean.
L14 (orchestrator review of b9dac84b, verbatim summary): production defect invisible to jsdom — final-results.html is served with CSP style-src self without unsafe-inline (backend/src/rtb/api/routes/reports.py:230-234); the heatmap tint was injected as style="--magnitude:..." via innerHTML, the browser drops it but the [style*=--magnitude] selector still matched, var(--magnitude) was undefined, background invalid at computed-value time -> scored cells TRANSPARENT, losing even --scored-ground. Requested T4b: data-magnitude in markup; CSSOM setProperty in the binder; CSS without [style*] and with var(--magnitude, .25); test pinning no style= in optimization HTML. General rule for T5/T6/T7: no inline style attributes in final-results markup; classes or CSSOM.
L15: T4b verified the CSP at reports.py:230-234 (index route sends none). RED: "emits no inline style attribute" (markup contained style="--magnitude:0"...) and "falls back to the plain scored ground" (CSS had [style*=--magnitude]). Fix: data-magnitude + cell.style.setProperty in bindHeatmapNavigation; .heatmap-cell[data-state=scored] background uses var(--magnitude, .25) (= 13%, the previous scored ground). Scan: no style= / setAttribute("style") left in final-results production files. GREEN final-results+index 423 passed, 3 skipped (with T7 WIP); lint clean.
L16: T7 RED: new theme.test.mjs (real theme.js in jsdom) — first visit ignored prefers-color-scheme ("dark" vs "light"), no theme-color metas, chrome not following the applied theme; stored-choice-wins passed before (guard). Python: test_the_index_declares_a_theme_color_for_each_color_scheme failed. Fix: theme.js reads matchMedia("(prefers-color-scheme: light)") when nothing is stored (stored choice still wins; html keeps data-theme="dark" as pre-script default pinned by refinement.test.mjs) and sets every meta[name=theme-color] to the header --paper (#ffffff/#142131) on load and on change; final-results/index.html declares both metas with media; index_page.py skeleton declares theme-color #eef0f2/#0e1013 (tokens.css --ground; the index already follows prefers-color-scheme via tokens.css). refinement.test.mjs theme fake gained querySelectorAll: () => [] (incomplete double, not a behaviour change). GREEN vitest 423 passed, 3 skipped; lint clean; ruff clean; Python index modules 263 passed, 2 failed (the pre-existing monte_carlo-key pair, L11).
L17: T8 browser acceptance (Playwright, real CSP): rtb.api from the worktree code on port 8011 against a read-only sqlite backup of research.db in a temp dir (never the live DB), reports root of the main checkout read-only; index HTML regenerated with the branch code from 1512 real reports and served via route.fulfill (the on-disk index.html is the old generated file). Findings: first visit with OS light -> data-theme light, theme-color #ffffff x2, console 0 warnings; 5 catalogue cards ("Cargar más" not reachable with 5 items; covered by tests); 3 heatmaps: 1 tab stop each, 0 transparent scored cells, distinct CSSOM tints, hover reveals evidence, ArrowRight 13->14 keeps one stop, Tab leaves the grid; dashed strokes only on balance/drawdown oos-path, capital legend solid; index 1512 live rows, stage filter approved-for-demo -> "Mostrando 4 de 1512 informes.", 5 definitions, aria-describedby on 20 heads, theme-color x2. Light/dark at 1280 and 390 inspected.
L18: Acceptance found one defect: at 390 the "Origen" label wrapped away from its select (label and select were flex siblings). RED new index test "keeps each filter label and its select together" (expected null not to be null); fix nests the select in its label + inline-flex label CSS. Verified in browser at 390 dark. Final GREEN: vitest final-results+index 424 passed, 3 skipped; lint clean; ruff clean; Python index modules 263 passed + the 2 pre-existing failures (L11). Temp DB snapshot, API job and browser closed; backup ref removed.
