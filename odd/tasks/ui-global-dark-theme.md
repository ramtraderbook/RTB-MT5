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
| P3 | slice 3 candidate, dossier, charts | — | planned, NOT authorized | |
| P4 | slice 4 remaining pages and closure | — | planned, NOT authorized | |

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
