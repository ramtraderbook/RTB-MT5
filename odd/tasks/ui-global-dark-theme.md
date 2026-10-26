Global dark theme for the React operator shell, slice 1 (global foundation) only. Worktree `RTB-MT5-ui-dark-theme`, branch `feat/ui-global-dark-theme` from `main` @ `af75dd5f`. Brief (read-only, main checkout): `.rtb-oos-visual-check/ui-global-dark-theme/brief.md`.

## Specs

S0. Rules (brief section 1, verbatim):
> ## 1. Where to work and the rules
> 
> - Worktree: `C:/Users/Administrator/Desktop/RTB-MT5-ui-dark-theme`, branch `feat/ui-global-dark-theme`,
>   created from `main` at `af75dd5f`. Work ONLY there. Never touch the main checkout
>   (`C:/Users/Administrator/Desktop/RTB-MT5`) and never touch the operator's servers
>   (vite on `[::1]:5183`, `rtb.api` on `127.0.0.1:8010`). Never kill processes by image name.
> - No `git stash`, no `git reset`, no rebase. Conventional commits only, no AI attribution,
>   no `Co-Authored-By`. Do not push, do not merge: the orchestrator integrates.
> - Run `npm ci` once in `<worktree>/frontend` before anything else.
> - Every artifact (code, CSS, tests, commit messages, ODD document) is in English.
> - Scope boundary: only files under `frontend/src/`, `frontend/e2e/`, `frontend/index.html`
>   and the ODD document. `frontend/report/` is OUT of scope (it is the static report kit with
>   its own one-look rule). Backend is out of scope. The known readiness bug
>   (`screening_opt_in` arrives as an integer, the guard requires a boolean) is OUT of scope.
> - One theme only. No light/dark toggle, no `prefers-color-scheme` branch, no `data-theme`
>   attribute. The whole shell becomes dark, consistently with `/strategies`.
> - Class names that existing tests or e2e locators use must keep their names (section 6).

S0b. Operator request (brief section 2, verbatim):
> ## 2. What the operator asked, verbatim (Spanish)
> 
> > porque este cambio tan brusco de tonalidad d color? la tabla oscura y lo demas del react
> > blnavo? porque no todo puede tener tema oscuro o semejante?
> 
> Approved scope (orchestrator proposal, accepted with "si aprobado"): four slices, one
> delegation each, in this order. Do not start a slice before the orchestrator authorizes it.

S1 (G1, verbatim):
> G1. `app.css` `:root` declares the global tokens as custom properties and sets
>     `color-scheme: dark`. Required names and values (these exact names, other slices read them):
>     `--rtb-bg: #171b20; --rtb-panel: #20262c; --rtb-line: #3c474f; --rtb-text: #edf1f2;
>     --rtb-muted: #b3bec4; --rtb-accent: #83ded0; --rtb-accent-hover: #bcf3e9;
>     --rtb-amber: #efc781; --rtb-warning-bg: #302a20; --rtb-warning-text: #f5d9a8;
>     --rtb-on-accent: #10201d`. Add `--rtb-inset` (a tile background one step above panel, e.g.
>     `#262d34`), `--rtb-header-bg` (one step below bg, e.g. `#111419`), `--rtb-danger-bg` and
>     `--rtb-danger-text` (a readable red pair on dark, e.g. `#3a2224` / `#f5b5b5`), and
>     `--rtb-focus: var(--rtb-amber)`. Every pair used as text-on-background must reach WCAG AA
>     (4.5:1 normal text, 3:1 large text and UI borders). Verify with axe (section 7), not by eye.

S2 (G2, verbatim):
> G2. `:root` color and background use the tokens. `body` keeps `margin: 0`. No light literal
>     remains in `app.css` lines 1-96 and 131-177 (the chart block 98-129 is slice 3 and stays
>     untouched in this slice). Specifically replace: `#f4f7fb`, `#162234`, `#102a43`, `#9fb3c8`,
>     `#e0f2fe`, `white` backgrounds, `#d9e2ec`, `#52667a` (outside the chart block), `#075985`,
>     `#0369a1`, `#0c4a6e`, `#fbbf24`, the `rgb(16 42 67 / 8%)` shadows (drop the shadow, flat
>     panels like the islands). Light panels become `var(--rtb-panel)` with `1px solid
>     var(--rtb-line)` and a `.25rem` radius (the islands use `.2rem` to `.25rem`; pick one and use
>     it everywhere in this file). Inset tiles (`.request-summary div`, `.decision-summary dl div`,
>     `.evidence-overview dl div`) become `var(--rtb-inset)`.

S3 (G3, verbatim):
> G3. Header: `.app-header` background `var(--rtb-header-bg)`, bottom border `1px solid
>     var(--rtb-line)`, title `var(--rtb-text)`, subtitle `var(--rtb-muted)`, nav links
>     `var(--rtb-accent)` with hover `var(--rtb-accent-hover)`. `.skip-link` uses panel/text tokens.

S4 (G4, verbatim):
> G4. Global focus ring: every `:focus-visible` rule in `app.css` uses `2px solid var(--rtb-focus)`
>     with `outline-offset: 3px` (the islands use 2px/4px; the global rule wins on consistency and
>     the islands align in slice 2). Keep the exact selector lists so no element loses its ring.

S5 (G5, verbatim):
> G5. Links: `a { color: var(--rtb-accent); text-underline-offset: .2em }`, `a:hover` uses
>     `--rtb-accent-hover`. `.eyebrow` uses `--rtb-accent` and keeps its existing size/letter-spacing
>     behaviour (the islands restyle it; those overrides become no-ops in slice 2).

S6 (G6, verbatim):
> G6. Buttons and inputs: `button` default is `var(--rtb-on-accent)` on `var(--rtb-accent)` with a
>     matching border; `button:disabled` keeps opacity `.6`. `input, textarea, select` get
>     `background: var(--rtb-inset); color: var(--rtb-text); border: 1px solid var(--rtb-line)`.
>     `.metric-value-exact button` keeps its reset (no background, inherited color).

S7 (G7, verbatim):
> G7. `.status-badge`: `var(--rtb-on-accent)` on `var(--rtb-accent)`. `.job-table .last-progress`
>     and other strong values use `var(--rtb-text)`. `.results-source-banner` becomes the info
>     banner: `var(--rtb-panel)` background, `4px solid var(--rtb-accent)` left border, text token.

S8 (G8, verbatim):
> G8. New global state styles in `app.css`: `.app-alert` (warning: `--rtb-warning-bg`,
>     `--rtb-warning-text`, `3px solid var(--rtb-amber)` left border, `.75rem 1rem` padding) and
>     `.app-alert-danger` (danger pair, left border `--rtb-danger-text`), `.app-empty`
>     (`var(--rtb-muted)`, `.85rem 0` padding). Then make the shared components use them by default:
>     `ErrorMessage` root gets `app-alert app-alert-danger` plus the caller's `className`;
>     `EmptyState` root gets `app-empty` plus the caller's `className`; `Loading` gets a `role="status"`
>     paragraph with `var(--rtb-muted)` color via a class `app-loading`. Existing props and the
>     `offerReload`/`announce` behaviour stay as they are. Update their unit tests for the added
>     classes only; do not change their rendered text.

S9 (G9, verbatim):
> G9. The read-only viewer shell (`.results-viewer`, `.results-source-banner`,
>     `.results-stage-timeline li`) uses the tokens like every other panel.

S10 (G10, verbatim):
> G10. `index.html` gets `<meta name="theme-color" content="#171b20">`. (Listed here because it is
>     one line; slice 4 only verifies it.)

S11 (out of slice 1, verbatim):
> Out of this slice: the five island sheets (slice 2), `candidate-detail.css` and the chart block
> (slice 3), page-specific polish (slice 4). After slice 1 the islands will look like dark boxes on
> a dark page with a double frame; that is expected and slice 2 removes it.

S12 (must stay green, brief section 6, verbatim):
> ## 6. Must stay green, and the constraints behind them
> 
> - `src/components/RoleSnapshot.test.tsx:1303-1330` parses `app.css` SOURCE by regex. The rules for
>   `.decision-summary`, `.decision-summary > div`, `.decision-summary dd`, `.technical-evidence li`,
>   `.role-snapshot-time-context`, `.role-availability` must stay in `app.css`, each as a FLAT rule
>   whose selector starts a line or follows a `}`, with no nesting and no `{` inside the block.
>   Declarations are split on `:` and only two-part declarations survive, so `var(--x)` is fine but a
>   `url(data:...)` or a second colon in a value would drop that declaration.
> - Unit tests pin classes: `jobs-kpi`, `jobs-candidate`, `page-stack` + `operator-jobs`, `jobs-alert`,
>   `jobs-empty`, `requests-empty`, `requests-alert`, `campaign-reason`, `form-grid`, root
>   `page-stack` on campaign/design detail. Keep every one of them.
> - E2E locators pin: `.campaign-detail .eyebrow`, `.design-detail .eyebrow`, `.candidate-detail table`,
>   `.final-results-table`, `.jobs-alert`, `.requests-inventory`, `.research-requests summary`,
>   `.strategy-library`, `.decision-summary`, `.dossier-outcome p`, `.monte-carlo-legend`,
>   `.final-result-detail`.
> - Axe with default rules (color-contrast ON) must return `violations: []` in:
>   `e2e/campaign-detail.spec.ts`, `operator-jobs.spec.ts`, `research-requests.spec.ts`,
>   `candidate-detail.spec.ts`, `strategy-library.spec.ts`, `professional-workflow.spec.ts` (whole page,
>   header included), `results-interpretation.spec.ts` (routes `/`, `/campaigns/...`, `/final-results*`,
>   `/candidates/...`, `/operator-jobs`). This is the real contrast gate.
> - `e2e/final-results-report.spec.ts` is PRE-EXISTING red under the default config (it needs
>   `playwright.final-results.config.ts` and `RTB_FINAL_RESULTS_BASE_URL`); do not try to fix it and
>   do not count it. `professional-workflow.spec.ts:96` skips without
>   `RTB_CONTROLLED_PROOF_CANDIDATE_ID`; that skip is expected.
> - Vite warns about `report/final-results/index.html` importing a missing `page.js`: pre-existing,
>   ignore.

S13 (verification, brief section 7, verbatim):
> ## 7. Verification recipe (run from `<worktree>/frontend`)
> 
> ```
> npm ci
> RTB_U4B_REOPEN_PROOF_CORE=C:/Users/Administrator/Desktop/RTB-MT5-ui-dark-theme/backend/tests/fixtures/reopen_proof/u4b-reopen-proof-core.json npm test
> npm run lint
> npm run build
> PLAYWRIGHT_VITE_PORT=5184 npx playwright test e2e/<spec>.spec.ts
> ```
> 
> `RTB_U4B_REOPEN_PROOF_CORE` must be that FILE PATH; `=1` makes 18 tests fail. The vitest baseline
> on main is 1329 passed / 7 skipped. Lint has one known warning in
> `report/shared/snapshot-renderer.js:283`. Playwright ports: Pi uses 5184 for specs and 5185 for a
> live acceptance vite (`npm run dev -- --host 127.0.0.1 --port 5185`, which proxies `/api` to the
> operator's real API on 8010: GET only, never POST through it). The orchestrator verifies on 5186+.
> 
> Live acceptance per slice: open every affected route at 320, 390, 768 and 1440 px, assert
> `document.documentElement.scrollWidth <= clientWidth`, run axe on the whole document, and save
> screenshots under `<worktree>/.acceptance-screenshots/<slice>/` (untracked, do not commit).

S14 (ODD and deliverable, brief section 8, verbatim):
> ## 8. ODD document and deliverable
> 
> `odd/tasks/ui-global-dark-theme.md` with S-items quoting this brief's spec lines verbatim, the task
> table (ID | specs | route | status | commit) and a log L1..Ln with RED/GREEN evidence per task.
> Commit granularity per slice: `feat(<area>)`, `style(<area>)`, `test(e2e)`, `docs(odd)`, plus
> `fix(...)` when live acceptance finds something. Report back to the orchestrator with: commits,
> test counts, axe result, screenshots path, and anything you could not verify.

S15 (slice 2, brief section 9, verbatim):
> ## 9. Slice 2 spec: collapse the islands (I1-I7)
> 
> I1. In each of `strategy-library.css`, `research-requests.css`, `operator-jobs.css`,
>     `campaign-detail.css`, `design-detail.css`: the local token block is replaced by aliases to the
>     global ones (`--library-bg: var(--rtb-bg)` etc., or the local names are dropped and every
>     `var(--library-*)` becomes `var(--rtb-*)`; choose one approach and apply it to all five).
>     The root rule loses `background`, `border`, `border-radius`, `padding` and `color-scheme`;
>     the page sits directly on the themed shell like every other page. Keep `min-width: 0`,
>     `overflow-wrap: anywhere` and the grid track.
> I2. Loose literals `#bcf3e9`, `#302a20`, `#f5d9a8`, `#10201d` are replaced by the global tokens in
>     all five sheets. Warning blocks (`.library-warning`, `.requests-alert`, `.jobs-alert`,
>     `.campaign-alert` or equivalents) reuse `.app-alert` semantics: either add the global class in
>     the TSX beside the existing local class, or make the local rule read the same tokens. The local
>     class names stay because tests pin them.
> I3. Focus rings in the five sheets match the global rule (`2px solid var(--rtb-focus)`,
>     `outline-offset: 3px`).
> I4. Island overrides of `.eyebrow`, `.status-badge`, `.last-progress`, `.campaign-list`,
>     `.comparison-*`, `.campaign-comparison` are removed when the global rule now produces the same
>     result, and kept only where the island genuinely differs in layout (not color).
> I5. StrategyLibraryPage, CampaignDetailPage and DesignDetailPage no longer return `<Loading />` or
>     `<ErrorMessage />` outside their root: wrap those early returns in the same root element and
>     class (`page-stack <root>`), so the state is themed and announced inside the page region.
>     ResearchRequestsPage and OperatorJobsPage already do this; keep them as they are.
> I6. Page-local `h2`/heading sizes, monospace identities, the 600 px breakpoints and every layout
>     rule stay unchanged. This slice changes colors and the root frame, nothing else.
> I7. All five existing page e2e specs and unit tests pass unchanged, except assertions that
>     explicitly measured the removed border/padding (adjust only those, and say so in the ODD log).

S16 (slice 3, brief section 10, verbatim):
> ## 10. Slice 3 spec: candidate detail, dossier and charts (C1-C8)
> 
> C1. `candidate-detail.css` tokens become aliases of the global ones: accent to `--rtb-accent`,
>     line to `--rtb-line`, focus to `--rtb-focus`. No light literal remains in that file.
> C2. `EvaluationDossier`, `RoleSnapshot`, `KeyValueTable`, `JsonBlock`, `ResultsStageTimeline`,
>     `MetricValue` render correctly on the themed shell: `pre`/`code` blocks get
>     `var(--rtb-inset)` background and `var(--rtb-text)`; tables use `var(--rtb-line)` rules and
>     `var(--rtb-muted)` headers. Add rules in `app.css` (flat, see section 6) rather than new
>     sheets, unless a component already owns a sheet.
> C3. Chart block in `app.css` (lines 98-129 on main) is re-expressed with chart tokens declared on
>     `:root`: `--rtb-chart-axis` (muted), `--rtb-chart-band-outer`, `--rtb-chart-band-middle`,
>     `--rtb-chart-band-inner` (three steps of one hue readable on `--rtb-panel`, lightest outer),
>     `--rtb-chart-median` (accent), `--rtb-chart-observed` (amber), `--rtb-chart-path` (muted at
>     `.6` opacity). Legend swatches use the same tokens so the legend and the SVG cannot disagree.
> C4. `MonteCarloDrawdownChart.tsx:105` and `:113` stop hardcoding `stroke="#2563eb"` /
>     `stroke="#b45309"`: give those elements classes (`monte-carlo-drawdown-projection`,
>     `monte-carlo-drawdown-observed` or names consistent with the fan chart) styled from the chart
>     tokens. Geometry, values and markers are untouched; a unit test asserts the classes exist and
>     no `stroke="#` literal remains in the component.
> C5. `MonteCarloFanChart.tsx` keeps its `currentColor` patterns; the band classes feed them the
>     new tokens. The aggregate drawdown ladder stays visible; nothing is recomputed.
> C6. `/candidates/:id` and `/final-results/:source/:candidate` (both render the dossier) pass axe
>     at the four widths with no overflow. The candidate "Check readiness" live error is a backend
>     shape issue (out of scope); verify that state only through the existing mocked e2e.
> C7. `table-captions.css` stays as is (no colors).
> C8. `e2e/candidate-detail.spec.ts` gains a check that the fan chart legend swatches and the SVG
>     paths resolve to the same computed colors for median and observed.

S17 (slice 4, brief section 11, verbatim):
> ## 11. Slice 4 spec: remaining pages and closure (P1-P8)
> 
> P1. CampaignsListPage: toolbar, table, pagination read the tokens (they already use global
>     classes; verify and add only what is missing). Table header row `var(--rtb-muted)`, row rules
>     `var(--rtb-line)`.
> P2. CampaignCreatePage and AuditRunPage forms: `.form-grid`, labels, inputs, selects, textareas,
>     fieldsets/legends of `CampaignGuidedConfig`, helper text and validation messages are legible on
>     dark; the submit button uses the global button style. The pre-existing create-page mobile
>     overflow is NOT in scope unless it is caused by this theme work.
> P3. StrategyVersionDetailPage, ApprovedPackagesPage, AuditResultsPage, PackageAuditsPage,
>     NotFoundPage: every bare element (`table`, `pre`, `dl`, `p`) is legible; add minimal flat rules in
>     `app.css` for bare `table`, `th`, `td`, `pre`, `hr`, `fieldset`, `legend` so a page with no classes
>     still reads as the theme.
> P4. FinalResultsPage and FinalResultDetailPage: KPI tiles (`.final-result-kpis div`,
>     `.asset-counts li`), the responsive card table at 720 px (`.final-results-table tr` border and
>     `td::before` label color) use the tokens.
> P5. `index.html` `theme-color` equals `--rtb-bg` (verify, set in slice 1).
> P6. New `e2e/theme-shell.spec.ts`: for each route `/`, `/create-campaign`, `/research-requests`,
>     `/operator-jobs`, `/strategies`, `/packages`, `/audit-results`, `/audits/run`, `/final-results`,
>     `/does-not-exist`, with GET-only mocks like the other specs, at 320/390/768/1440: computed
>     `background-color` of `html` equals the token value, `scrollWidth <= clientWidth`, axe on the
>     whole document returns no violations, and a screenshot is saved.
> P7. Grep gate as a unit test (`src/styles/theme.test.ts`): no file under `src/styles/` contains a
>     light literal from the baseline list (`#f4f7fb`, `#162234`, `#102a43`, `#9fb3c8`, `#e0f2fe`,
>     `#d9e2ec`, `#52667a`, `#075985`, `#0369a1`, `#0c4a6e`, `#fbbf24`, `white` as a background,
>     `#dbeafe`, `#bfdbfe`, `#93c5fd`, `#1d4ed8`, `#2563eb`, `#b45309`), and no `.tsx` under `src/`
>     contains `stroke="#` or `fill="#`.
> P8. Whole-branch closure in the ODD log: vitest, lint, build, every e2e spec in `frontend/e2e`
>     except the pre-existing `final-results-report.spec.ts`, and the live route sweep with
>     screenshots.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S8 (G8 shared state components) | inline | done | 91425e81 |
| T2 | S1-S7, S9 (app.css tokens and foundation) | inline | done | 4c520432 |
| T3 | S10 (theme-color meta) | inline | done | 4c520432 |
| T4 | S12-S13 (e2e, axe, live acceptance) | inline | done | adab8fcf |
| T5 | S14 closure | inline | done | (this commit) |
| T6 | S15 I5 (early returns inside the page root) | inline | done | 8f7cec08 |
| T7 | S15 I1-I4, I6 (collapse five island sheets) | inline | done | c8dbd0ea |
| T8 | S15 I7 + S12-S13 (e2e, axe, live acceptance) | inline | done | (verification only) |
| T9 | S15 closure | inline | done | (this commit) |
| T10 | S16 C4, C2 (drawdown classes, key-value table class) | inline | done | db1a15bd |
| T11 | S16 C1-C3, C5, C7 + remnants (a) and (b) | inline | done | dd2211ed |
| T12 | S16 C8 (legend and lines share colors) | inline | done | 09bdcb6e |
| T13 | S16 C6 (final-result detail overflow) | inline | done | 09b21fa0 |
| T14 | S16 closure | inline | done | (this commit) |
| T15 | S17 P1-P4 (bare elements, forms, KPI tiles, key-value tables, overflows) | inline | done | 08d82c5f |
| T16 | S17 P7 (light literal gate) | inline | done | 868ee512 |
| T17 | S17 P5-P6 (theme-color verified, theme-shell e2e) | inline | done | a57bd324 |
| T18 | S17 P8 + slice 4 closure | inline | done | (this commit) |

## Log

L1 (user request, verbatim): "Nuevo encargo bajo ODD, aprobado por el operador. Lee primero, completo y sin editarlo, el brief C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/ui-global-dark-theme/brief.md. Trabaja SOLO en el worktree C:/Users/Administrator/Desktop/RTB-MT5-ui-dark-theme (rama feat/ui-global-dark-theme, base af75dd5f). Autorizo unicamente la slice 1 (seccion 5, G1-G10) con las reglas de secciones 1, 6, 7 y 8. Crea odd/tasks/ui-global-dark-theme.md, implementa, verifica (vitest con RTB_U4B_REOPEN_PROOF_CORE como ruta de archivo, lint, build, los e2e de la seccion 6 en el puerto 5184, aceptacion en vivo en 5185 solo GET), commitea con conventional commits sin atribucion de IA, cierra con docs(odd) y reportame commits, conteos, resultado de axe y ruta de capturas. No hagas push ni merge. No arranques slices 2-4 hasta mi autorizacion."
L2: `npm ci` exit 0. T1 RED: 4 new tests (ErrorMessage classes on all three branches; EmptyState class/announce; Loading class) failed for the missing classes; T2/T3 RED: 6 new source tests in `src/styles/app-tokens.test.ts` (exact tokens and `color-scheme`, WCAG AA token pairs, no light literal or shadow outside the chart block, focus rings, global state rules, `theme-color`) failed against the base file. GREEN: components + styles 97 passed, 1 skipped; full vitest 65 files, 1339 passed, 7 skipped (base 1329 + 10 new); lint exit 0 (only the known `report/shared/snapshot-renderer.js:283` warning); build exit 0. The chart block (`.monte-carlo-fan-chart { margin: 0; }` through its 720 px media rule) is byte-identical to base. Commits: 91425e81 (T1), 4c520432 (T2+T3).
L3: Section 6 axe gate. The first "baseline" run overlapped my edits and is discarded. Clean baseline (base `app.css` swapped in temporarily, then the slice-1 file restored byte-identical from a copy): `candidate-detail.spec.ts` + `results-interpretation.spec.ts` 10/10. With slice 1: 5 failures (`candidate-detail.spec.ts` at all four widths, `results-interpretation.spec.ts:214`), all from ONE axe `color-contrast` violation: `<p class="eyebrow">Candidate</p>` styled by `candidate-detail.css` (`--candidate-accent: #0f766e`) at 3.16:1 on the new `#171b20` background. That sheet is slice 3 scope (brief C1), so it was not touched; operator decision requested.
L4 (user decision, verbatim): "Autorizado: dentro de la slice 1 cambia solo --candidate-accent: #0f766e por var(--rtb-accent) en candidate-detail.css, como adelanto minimo de C1 registrado en el ODD. Luego completa la slice 1: e2e de la seccion 6 en verde en 5184, aceptacion en vivo en 5185 solo GET con capturas a cuatro anchos, commit fix o style segun corresponda, y cierra con docs(odd). Reportame commits, conteos, axe y ruta de capturas. Sin push ni merge." Applied in adab8fcf as a minimal advance of C1: only `--candidate-accent` changed; `--candidate-line` and `--candidate-focus` stay for slice 3.
L5: Section 6 e2e at 5184 (output `.acceptance-screenshots/slice-1/e2e/`): campaign-detail, operator-jobs, research-requests, candidate-detail, strategy-library, professional-workflow, results-interpretation = 35 passed, 1 skipped (`professional-workflow.spec.ts:96`, needs `RTB_CONTROLLED_PROOF_CANDIDATE_ID`, expected). Axe (default rules, color-contrast on) zero violations in every spec.
L6: Live acceptance at 5185 (own vite proxying GET-only to the operator API; stopped by verified PID; operator `[::1]:5183` and `127.0.0.1:8010` untouched). 13 routes x 320/390/768/1440 = 52 combinations, screenshots in `.acceptance-screenshots/slice-1/live/`: `html` background `rgb(23, 27, 32)` everywhere, axe on the whole document zero violations everywhere, only GET requests. Two overflows, both measured identical with the base `app.css` swapped in (then restored byte-identical), so pre-existing and not caused by the theme: `/create-campaign` at all widths (scrollWidth 7323-7483; the brief already flags it, P2 scope) and `/final-results` at 320 (346; the "4 rejected" KPI tile, P4 scope). Not fixed here.
L7: Process notes: the first live script failed on my side (AxeBuilder requires `browser.newContext()`), fixed and rerun; the island sheets still draw their own bordered dark box on the dark page (double frame), expected until slice 2.
L8: Final on HEAD adab8fcf: vitest 65 files, 1339 passed, 7 skipped (base 1329 + 10 new); lint exit 0 (only the known `report/shared/snapshot-renderer.js:283` warning); build exit 0. Slices 2-4 not started (planned, not authorized).
L9 (user, verbatim): "Recibido el cierre de la slice 1; la verifico en paralelo por mi cuenta. Autorizo la slice 2: seccion 9 del brief, I1-I7, mismas reglas de secciones 1, 6, 7 y 8. Colapsa las cinco islas sobre los tokens globales, unifica literales sueltos y focos, elimina overrides redundantes, y envuelve los early returns de Loading y ErrorMessage dentro de la raiz en StrategyLibrary, CampaignDetail y DesignDetail. Verifica igual que en la slice 1 (vitest, lint, build, e2e de seccion 6 en 5184, aceptacion en vivo en 5185 solo GET a cuatro anchos con capturas) y cierra con docs(odd). Reportame commits, conteos, axe y capturas. Sin push ni merge; no arranques la slice 3."
L10: T6/T7 RED: 3 page tests (loading status and error alert must sit inside `.page-stack.<root>` for StrategyLibrary, CampaignDetail, DesignDetail) and 21 source tests in `src/styles/islands.test.ts` (per sheet: no local token prefix, no color literal, root without background/border/border-radius/padding/color-scheme, focus rings `2px solid var(--rtb-focus)` + `3px`, no duplicate eyebrow color; operator-jobs without badge/progress color overrides) all failed: 24 failed, 18 passed. I1 approach: local token names dropped in all five sheets and every `var(--<prefix>-x)` rewritten to `var(--rtb-x)` (same suffixes). I2: `#bcf3e9`, `#302a20`, `#f5d9a8`, `#10201d` replaced by `--rtb-accent-hover`, `--rtb-warning-bg`, `--rtb-warning-text`, `--rtb-on-accent`. Decision: `.requests-alert`, `.jobs-alert`, `.campaign-alert` only ever wrap `ErrorMessage`, which since slice 1 renders `app-alert app-alert-danger`; their local warning colors (higher specificity) were overriding the global danger pair, so they now keep layout only and errors read as danger everywhere; `.library-warning` is a real warning (partial catalogue) and keeps the warning tokens. I4: removed color-only duplicates of global rules (operator-jobs toolbar/input/table-wrap/caption/header colors, `.last-progress`, badge colors keeping `font-size`, `.jobs-more`, alert buttons; campaign-detail buttons, inputs, `.comparison-toolbar`, comparison wrap/caption/th/td/small colors; research-requests toolbar/input/button colors); kept layout overrides (`.campaign-list` grid, `.campaign-comparison` gap, comparison font sizes and widths, eyebrow size/letter-spacing, tbody `th` text color in the jobs table because the global `.job-table th` muted color targets column labels). Unit tests needed no adjustment (I7: no test measured the removed frame). GREEN: styles + five page suites 79 passed.
L11: Slice 2 verification on HEAD c8dbd0ea: vitest 66 files, 1363 passed, 7 skipped (1339 + 24 new); lint exit 0 (only the known `report/shared/snapshot-renderer.js:283` warning); build exit 0. Section 6 e2e at 5184 (`.acceptance-screenshots/slice-2/e2e/`): 35 passed, 1 skipped (`professional-workflow.spec.ts:96`, expected), axe zero violations in every spec; no e2e or unit assertion needed adjusting (I7).
L12: Live acceptance at 5185 (own vite, GET only, stopped by verified PID; operator `[::1]:5183` and `127.0.0.1:8010` untouched): 13 routes x 320/390/768/1440 = 52 combinations in `.acceptance-screenshots/slice-2/live/`; axe on the whole document zero violations everywhere; `html` background `rgb(23, 27, 32)` everywhere; the double frame from slice 1 is gone (the five pages sit directly on the shell). Only the two pre-existing overflows from L6 remain, unchanged (`/create-campaign` 7323-7483, `/final-results` 346 at 320). No fix commit was needed. Slices 3-4 not started.
L13 (user, verbatim): "Recibido el cierre de la slice 2 en 8694e6f2; la verifico en paralelo. La slice 1 ya quedo verificada en verde por mi cuenta. Autorizo la slice 3: seccion 10 del brief, C1-C8, mismas reglas de secciones 1, 6, 7 y 8. Incluye dos restos detectados en mi verificacion de la slice 1: (a) los focus-visible del bloque .monte-carlo-* en app.css todavia usan 3px solid #fbbf24, pasalos a 2px solid var(--rtb-focus) con offset 3px; (b) candidate-detail.css conserva --candidate-line #d9e2ec y --candidate-focus #b45309 claros, que C1 debe convertir en alias de --rtb-line y --rtb-focus. Verifica igual que antes (vitest, lint, build, e2e de seccion 6 en 5184, aceptacion en vivo en 5185 solo GET a cuatro anchos con capturas, incluyendo un candidato real y un detalle de resultados finales reales) y cierra con docs(odd). Reportame commits, conteos, axe y capturas. Sin push ni merge; no arranques la slice 4."
L14: RED: 8 new tests failed for the right reasons (`src/styles/chart-theme.test.ts`: chart tokens on :root, chart block without literals and with themed focus rings, legend swatches reading the same token as their SVG marks, dossier `pre` and `.key-value-table` rules, candidate-detail aliases and no literal, no `stroke="#` in the drawdown component; `MonteCarloDrawdownChart.test.tsx`: themed marker classes; `KeyValueTable.test.tsx`: `key-value-table` class). GREEN after implementation. Interpretation recorded: C3 says the three bands are "readable on --rtb-panel, lightest outer"; on a dark shell a light, full-width filled outer band would drown every line, so "lightest" is read as least emphasis: outer `#22364a`, middle `#4f86b6`, inner `#93c2ea`, one blue hue with emphasis rising toward the median band. Remnants: (a) both Monte Carlo `:focus-visible` rules are now `2px solid var(--rtb-focus)` + `3px`; (b) `--candidate-line` and `--candidate-focus` alias `--rtb-line`/`--rtb-focus`, and the candidate table focus ring went from 3px to 2px to match the global rule. SVG text in the drawdown chart painted black by default; it now reads `--rtb-text` (markers, values and geometry untouched). C8: the new e2e passes; on base its legend assertions would also have passed (the old literals were shared), the drawdown-versus-line assertions would not (`#2563eb` vs `#1d4ed8`).
L15: C6 live finding: `/final-results/<candidate>` overflowed at 320/390 (680 and 732 px). Identical with the base `app.css` and `candidate-detail.css` swapped in (then restored byte-identical), so pre-existing, but C6 requires no overflow: the `.final-result-detail` grid's implicit auto track grew to the widest dossier table and long unbroken tokens in `dd`/`li` spilled. Fixed in 09b21fa0 with a flat rule (`grid-template-columns: minmax(0, 1fr); overflow-wrap: anywhere`, children `min-width: 0`), RED/GREEN via a source test (the first insertion lost its regex backslashes through `node -e`; corrected with the edit tool).
L16: Live acceptance at 5185 (own vite, GET only, stopped by verified PID; operator `[::1]:5183` and `127.0.0.1:8010` untouched): 17 routes x 4 widths = 68 combinations in `.acceptance-screenshots/slice-3/live/`, including two real candidates with a persisted fan chart (`20260928-xtiusd-h1-pivot-r2-c002`, `20260908-gbpjpy-h1-r2-corrected-reader-001-c001`) and their real final-result details. Axe on the whole document: zero violations in all 68; `html` background `rgb(23, 27, 32)` everywhere; legend swatch and SVG line computed colors equal for median and observed in all 16 combinations that render a fan chart. Remaining overflows: only the two pre-existing ones (`/create-campaign`, `/final-results` list at 320), P2/P4 scope.
L17: Final on HEAD 09b21fa0: vitest 67 files, 1372 passed, 7 skipped (1363 + 9 new); lint exit 0 (only the known `report/shared/snapshot-renderer.js:283` warning); build exit 0; section 6 e2e at 5184 (`.acceptance-screenshots/slice-3/e2e/`, including the new fan-chart color test and element shots of both charts) 36 passed, 1 skipped (`professional-workflow.spec.ts:96`, expected), axe zero violations in every spec. Slice 4 not started.
L18 (user, verbatim): "Recibido el cierre de la slice 3 en c0b37f5d; la verifico en paralelo. Acepto tu lectura de C3: en fondo oscuro la banda exterior va con menor enfasis, no mas clara; dejalo documentado en el ODD. La slice 2 ya quedo verificada en verde por mi cuenta. Autorizo la slice 4, la ultima: seccion 11 del brief, P1-P8, mismas reglas de secciones 1, 6, 7 y 8. Incluye: paginas restantes legibles con reglas planas para elementos sin clase, formulario de creacion y audit run, KPIs y tabla responsive de resultados finales (resuelve el overflow de /final-results a 320 si es causa de tema o layout de esa tabla), el spec e2e/theme-shell.spec.ts de todas las rutas a cuatro anchos, el gate de literales claros src/styles/theme.test.ts, y el cierre de rama completo P8 con todos los e2e de frontend/e2e salvo final-results-report.spec.ts. El overflow de /create-campaign es preexistente: resolvelo solo si la causa esta en el layout del formulario y es acotada, y si no, documentalo en el ODD con la causa medida. Cierra con docs(odd) de slice y de rama completa. Reportame commits, conteos, axe y capturas. Sin push ni merge."
L19: Decision recorded (C3, accepted by the operator in L18): on the dark shell the outer Monte Carlo band carries the LEAST emphasis rather than being the lightest color; the three bands are one blue hue whose emphasis rises toward the median band (`--rtb-chart-band-outer #22364a`, `--rtb-chart-band-middle #4f86b6`, `--rtb-chart-band-inner #93c2ea`).
L20: Overflow causes, measured on the live API before any change. `/create-campaign` (7323-7483 px at every width): (1) at <=720 px `.form-grid` used `grid-template-columns: 1fr` and the guided-configuration `<fieldset>` keeps the browser default `min-inline-size: min-content`, so a one-line JSON `<pre>` (~7290 px) widened the whole grid; (2) after bounding that, each `.form-grid label` grid track grew to its input's intrinsic width (291-459 px at 320) and a one-line `dataset_snapshot_json` in a `<dd>` of the stored execution profile spilled the form at 1440 (1606 px). Both causes sit in the form layout and are bounded, so they are fixed (fieldset `min-width: 0`, `.form-grid` tracks `minmax(0, 1fr)` and `overflow-wrap: anywhere`, label tracks `minmax(0, 1fr)`, inputs `max-width: 100%`). `/final-results` at 320 (346 px): the three KPI tiles in `repeat(3, 1fr)` with padding and the word "rejected" needed 346 px; now `repeat(auto-fit, minmax(min(100%, 6rem), 1fr))`. New finding from the theme-shell spec: `/audit-results` overflowed at 320/390/768 (854 px) because `KeyValueTable` cells held 64-hex hashes and JSON `<pre>`; values now wrap (`overflow-wrap: anywhere`, `pre-wrap`) while keys stay whole (a first attempt let keys break mid-word, e.g. "approve/d_packa/ge_id"; corrected by keeping `overflow-wrap: normal` on the key column).
L21: T15-T17 RED/GREEN: `e2e/theme-shell.spec.ts` (10 routes x 320/390/768/1440, GET-only mocks from the repo fixtures, `html` background equals the token, `theme-color` meta equals `#171b20`, no document overflow, axe on the whole document) first failed 5/40 (create-campaign 320: 373; audit-results 320/390/768: 854; final-results 320: 346). `src/styles/bare-elements.test.ts` (flat rules for `th, td`, `thead th`, `pre`, `hr`, `fieldset`, `legend`; form, key-value and KPI containment) failed 4/4 before the CSS. A second e2e run then exposed a regression of my own: the new global `pre { overflow-x: auto }` made a non-focusable `<pre>` scrollable (axe `scrollable-region-focusable`); code blocks now wrap (`pre-wrap`, no horizontal scroll) in the global, dossier and key-value rules, pinned by the source test. GREEN: theme-shell 40/40. `src/styles/theme.test.ts` (P7 gate: no baseline light literal in any `src/styles` sheet, no white background, no `stroke="#`/`fill="#` in a component) passed on first run because slices 1-3 had already removed every literal: it is a guard with no RED, by design.
L22: Slice 4 verification on HEAD a57bd324: vitest 69 files, 1396 passed, 7 skipped (1372 + 24 new); lint exit 0 (only the known `report/shared/snapshot-renderer.js:283` warning); build exit 0. P8 e2e at 5184, every spec in `frontend/e2e` except the pre-existing `final-results-report.spec.ts` (campaign-detail, candidate-detail, final-results-layout, operator-jobs, professional-workflow, research-requests, results-interpretation, strategy-library, theme-shell): 78 passed, 1 skipped (`professional-workflow.spec.ts:96`, needs `RTB_CONTROLLED_PROOF_CANDIDATE_ID`, expected); output `.acceptance-screenshots/branch-e2e/` and `slice-4/theme-shell/`. Live sweep at 5185 (own vite, GET only, stopped by verified PID; operator `[::1]:5183` and `127.0.0.1:8010` untouched): 17 routes x 4 widths = 68 combinations in `.acceptance-screenshots/slice-4/live/`: zero overflow (both pre-existing overflows are gone), zero axe violations on the whole document, `html` background `rgb(23, 27, 32)` everywhere, legend and line colors equal in all 16 fan-chart combinations. P5: `index.html` `theme-color` equals `--rtb-bg`, asserted by both `app-tokens.test.ts` and the theme-shell spec.

## Branch closure

L23: Whole-branch closure for `feat/ui-global-dark-theme` (base `main` @ `af75dd5f`), four slices, all authorized by the orchestrator and closed. Final evidence on HEAD a0ce4f20 (CSS/TS unchanged since a57bd324): vitest 69 files, 1396 passed, 7 skipped (base 1329 + 67 new); lint exit 0 with only the pre-existing `report/shared/snapshot-renderer.js:283` warning; build exit 0; every e2e in `frontend/e2e` except the pre-existing `final-results-report.spec.ts`: 78 passed, 1 skipped (`professional-workflow.spec.ts:96`, env-gated); live sweep 17 routes x 4 widths with zero overflow and zero axe violations. Out of scope and unchanged: `frontend/report/`, backend, the readiness `screening_opt_in` integer/boolean mismatch. Commits (oldest first):

- `91425e81` feat(ui): render shared error, empty and loading states with global theme classes
- `4c520432` style(ui): declare global dark theme tokens and theme the shell foundation
- `adab8fcf` fix(candidate-detail): read the global accent token so the eyebrow stays legible on the dark shell
- `f4ab0226` docs(odd): record global dark theme slice 1 evidence
- `8f7cec08` feat(ui): render loading and failure states inside the themed page roots
- `c8dbd0ea` style(ui): collapse the page islands onto the global theme tokens
- `8694e6f2` docs(odd): record global dark theme slice 2 evidence
- `db1a15bd` feat(ui): style drawdown markers and key-value tables through theme classes
- `dd2211ed` style(ui): theme the candidate dossier and Monte Carlo charts with chart tokens
- `09bdcb6e` test(e2e): assert the fan chart legend and lines share themed colors
- `09b21fa0` fix(final-results): bound the detail grid and wrap long tokens so the dossier never widens the page
- `c0b37f5d` docs(odd): record global dark theme slice 3 evidence
- `08d82c5f` fix(ui): theme unclassed elements and contain forms, key-value tables and KPI tiles on narrow screens
- `868ee512` test(ui): gate stylesheets and components against light palette literals
- `a57bd324` test(e2e): check every shell route on the dark theme at four widths
- `a0ce4f20` docs(odd): record global dark theme slice 4 evidence
- `fd56f42b` docs(odd): close the global dark theme branch
- (follow-up) docs(odd): list the global dark theme branch commits
