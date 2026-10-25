Redesign of the React `/research-requests` monitor (slice 1 of 4) following the approved
`/strategies` idiom. Worktree `RTB-MT5-ui-research-requests`, branch
`feat/ui-research-requests-redesign` from `main` @ `7a8bf0a1`. Brief (read-only, main checkout):
`.rtb-oos-visual-check/ui-research-requests-redesign/brief.md`.

## Specs

S0. Operator intent (verbatim):
> utiliza mcp - skill open desing y [dataviz, d3-visualization; design-review, redesign-existing-projects,
> impeccable-design-polish; frontend-design, high-end-visual-design, web-design-guidelines, ui-ux-pro-max] y lo
> necesario para mejorar la siguiente web y las paginas que derivan de: http://localhost:5183/research-requests.
> anteriormente ya mejoramos: http://localhost:5183/strategies, ahora vamos por las otras paginas/subpaginas que faltan.

> acepto el alcance propuesto!!! [...] continuemos trabajando en el worktree para no interferir con los trabajos de
> otras sesiones!!! [...] la sesion de PI tiene que trabajar utilizando ODD

Approved scope, four slices; only slice 1 is authorized (brief section 3, verbatim):
> 1. `/research-requests` (this brief, section 5).
> 2. `/operator-jobs`: KPI `dl` summary, candidate as link, job id column, monospace ids without per-fragment wrap,
>    `aria-label` on a `div` without role fixed, same visual idiom.
> 3. `/campaigns/:id` + `/designs/:id`: `page-stack` + eyebrow structure, spec/limits JSON inside `<details>`,
>    390 px overflow fixed (scrollWidth was 1030), "Reason" column minimum width, `dl` on design.
> 4. `/candidates/:id`: containment only (captions, `scope`, scroll wrappers) and the 390 px overflow (scrollWidth 685);
>    no change to dossier logic or decision forms.
>
> Out of scope for every slice: copy that existing tests pin, the global header/nav, `frontend/src/styles/app.css`
> (global tokens would be a separate change), any backend file, new npm dependencies.

Baseline idiom (brief section 4, verbatim):
> Commit `dc735cd3` introduced `frontend/src/styles/strategy-library.css`: a root class on the page (`.strategy-library`),
> LOCAL tokens on that root (`--library-bg #171b20`, `--library-panel #20262c`, `--library-line #3c474f`,
> `--library-text #edf1f2`, `--library-muted #b3bec4`, `--library-accent #83ded0`, `--library-amber #efc781`,
> `color-scheme: dark`), a `library-*` class prefix, one 600 px breakpoint, amber focus ring including a styled
> `<summary>` focus (2 px), monospace identities, right-aligned timestamps, teal eyebrow, count header, inline links,
> amber-bordered status banner. Its e2e, `frontend/e2e/strategy-library.spec.ts`, checks widths 320/390/768/1440 with
> no horizontal overflow, keyboard `<details>`, scoped axe, and takes screenshots. Mirror both files for the new page:
> `frontend/src/styles/research-requests.css` (root `.research-requests`, prefix `requests-*`) and
> `frontend/e2e/research-requests.spec.ts`.

S1 (R1, verbatim):
> R1. Lineage identities become links. `ResearchRequestsPage.tsx:106-111` prints campaign, design, candidate and
>     operator job ids as plain `<code>`; the loaded page has ZERO links inside `<main>`. Link campaign ->
>     `/campaigns/:campaignId`, design -> `/designs/:designId`, candidate -> `/candidates/:candidateId`, operator job ->
>     `/operator-jobs`. Keep the visible text prefixes exactly: `Candidate ID:`, `Design ID:`, `Action ID:`,
>     `Instruction SHA-256:`, `Operator job:` (the test reads them), and keep `Not attributed` for a null id, rendered as
>     plain muted text, not inside `<code>` and not a link.

S2 (R2, verbatim):
> R2. Deduplicate mode and stage. Today the mode appears twice (eyebrow and summary tile) and the stage twice
>     (badge and summary tile), lines 78-81 vs 85-86. Show each once. Give the stage badge a per-stage tone (token-based,
>     not new hex per stage); the visible stage label text stays as `label(stage)` produces it (tests read
>     `Ready for authoring`, `Checkpoint committed`, `Automatic`).

S3 (R3, verbatim):
> R3. Compact card with lineage visible. Three requests currently render 2319 px tall on desktop and 4722 px at 390 px
>     because every card repeats four identical tiles and four identical assumption bullets, while the lineage (the only
>     actionable content) is the only collapsed part. Invert it: lineage visible, ambiguities/assumptions inside a
>     `<details>` whose `<summary>` says how many items it holds ("Assumptions (4)"), with the styled amber focus ring.
>     Target: three requests fit in roughly one desktop viewport height per card or less.

S4 (R4, verbatim):
> R4. Count header above the list once loaded: number of requests plus the stage distribution, in the same style as the
>     `/strategies` count header. Pure projection of the loaded array, no new fetch.

S5 (R5, verbatim):
> R5. States. Loading: render `<Loading />` (component exists, currently unused) with `role="status"`; the submit
>     button label `Loading persisted requests…` with `aria-busy` stays. Empty: `EmptyState` gets `role="status"` and a
>     distinct styled panel (today a bare `<p>` indistinguishable from the error). Error: keep `<ErrorMessage>` with
>     `role="alert"`, styled as an amber-bordered banner like `/strategies`, and keep the already loaded cards visible
>     beneath it (a test requires stale cards next to the `Network error` alert). Do NOT pass `onRetry` and do NOT add
>     any button whose name matches `/create|advance|resume|retry/i`: the existing `Refresh persisted requests` button
>     IS the retry, and the typed campaign id must survive an error (today the alert offers `Reload page`, which wipes it;
>     if `ErrorMessage` renders that only when `onRetry` is absent, adjust `ErrorMessage` so the research-requests page
>     can render without it, without changing other pages' behaviour).

S6 (R6, verbatim):
> R6. Live region mounted from the start: the `aria-live="polite"` container at line 63 is mounted only after the first
>     load, so the first result is never announced. Mount it with the page.

S7 (R7, verbatim):
> R7. Small defects: list keys use the item text (lines 95, 101) -> use index-stable keys; `label("")` at lines 7-10
>     would throw on an empty string -> guard; line 110 prints both `label(action)` and the raw action -> print the
>     label and keep the raw value in a `title` or `<code>` only once.

S8 (R8, verbatim):
> R8. Visual idiom as in section 4: dark panel, local tokens, `requests-*` prefix, monospace ids, eyebrow "Monitoring"
>     kept, h2 scale matching `/strategies`, no horizontal overflow at 320/390/768/1440, nav untouched.

S9 (R9, verbatim):
> R9. New e2e `frontend/e2e/research-requests.spec.ts` mirroring `strategy-library.spec.ts`: mock the two GETs with
>     `page.route`, assert no horizontal overflow at the four widths, keyboard-open `<details>`, axe scoped to `main`
>     with zero violations, at least one lineage link visible without expanding anything, screenshots.

S10 (must stay green, brief section 6, verbatim):
> - `frontend/src/pages/ResearchRequestsPage.test.tsx` (4 tests): heading `Research request monitoring`, label
>   `Campaign ID`, buttons named exactly `Load persisted requests` / `Refresh persisted requests`, NO button matching
>   `/create|advance|resume|retry/i`, heading `Request req-1`, the text prefixes in R1, `Operator job:` absent when the
>   job id is null, stale cards remain beside the `Network error` alert.
> - `frontend/e2e/professional-workflow.spec.ts:10-40`: nav `Research workflow`, same labels and buttons, no retry-like
>   buttons, text `Request req-e2e`, only GET requests, axe zero violations.
> - `frontend/src/App.test.tsx:183` (nav `Request monitoring` -> `/research-requests`),
>   `frontend/src/api/researchRequests.test.ts`.
> - Whole frontend suite: `npm test`, `npm run lint`, `npm run build` (tsc -b + vite build) all clean.
> - Any other page that shares `EmptyState`, `ErrorMessage` or `Loading` keeps its tests green.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S1-S7, S10 | inline | pending | |
| T2 | S8, S10 | inline | pending | |
| T3 | S9, S10 | inline | pending | |
| T4 | all | inline | pending | closure: suites, playwright, browser acceptance |
| P2 | slice 2 `/operator-jobs` | — | planned, NOT authorized | |
| P3 | slice 3 `/campaigns/:id` + `/designs/:id` | — | planned, NOT authorized | |
| P4 | slice 4 `/candidates/:id` | — | planned, NOT authorized | |

## Log

L1 (user request, verbatim): "Nuevo encargo bajo ODD, por decisión del operador. Leé completo primero C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/ui-research-requests-redesign/brief.md: contiene el alcance aprobado en 4 entregas, la especificación R1-R9 de la entrega 1 (/research-requests en la app React), la evidencia de auditoría con archivo:línea, el patrón base de /strategies a imitar, los tests que deben seguir verdes con sus textos exactos, la receta de verificación y las restricciones. Trabajá exclusivamente en el worktree C:/Users/Administrator/Desktop/RTB-MT5-ui-research-requests (rama feat/ui-research-requests-redesign, creada desde main 7a8bf0a1); no toques el checkout principal ni los servidores del operador en 5183 y 8010, y nunca hagas stash ni reset en el worktree. Antes del primer cambio corré npm ci en frontend del worktree y creá odd/tasks/ui-research-requests-redesign.md citando la especificación textual. Solo la entrega 1 está autorizada; las entregas 2 a 4 quedan registradas como planificadas y las mando yo después de verificar. Usá las skills de diseño que nombra el brief si están en tu registro. Commits por unidad de trabajo, sin push ni merge, sin atribución de IA. Al cerrar devolvé el entregable que pide la sección 8 del brief."

L2: `npm ci` in worktree `frontend/` exit 0. None of the named design skills (`frontend-design`, `redesign-existing-projects`, `impeccable-design-polish`, `design-review`, `web-design-guidelines`, `ui-ux-pro-max`, `dataviz`, `d3-visualization`, `high-end-visual-design`) is in this session's skill registry; the approved `/strategies` idiom (`dc735cd3`) is the design reference.
