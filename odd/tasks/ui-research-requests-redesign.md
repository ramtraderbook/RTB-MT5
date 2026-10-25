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
| T1 | S1-S7, S10 | inline | done | 6def5e7a |
| T2 | S8, S10 | inline | done | 4a958a31 |
| T3 | S9, S10 | inline | done | f42dc5e9 |
| T4 | all | inline | done | closure (this document) |
| P2 | slice 2 `/operator-jobs` | — | planned, NOT authorized | |
| P3 | slice 3 `/campaigns/:id` + `/designs/:id` | — | planned, NOT authorized | |
| P4 | slice 4 `/candidates/:id` | — | planned, NOT authorized | |

## Log

L1 (user request, verbatim): "Nuevo encargo bajo ODD, por decisión del operador. Leé completo primero C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/ui-research-requests-redesign/brief.md: contiene el alcance aprobado en 4 entregas, la especificación R1-R9 de la entrega 1 (/research-requests en la app React), la evidencia de auditoría con archivo:línea, el patrón base de /strategies a imitar, los tests que deben seguir verdes con sus textos exactos, la receta de verificación y las restricciones. Trabajá exclusivamente en el worktree C:/Users/Administrator/Desktop/RTB-MT5-ui-research-requests (rama feat/ui-research-requests-redesign, creada desde main 7a8bf0a1); no toques el checkout principal ni los servidores del operador en 5183 y 8010, y nunca hagas stash ni reset en el worktree. Antes del primer cambio corré npm ci en frontend del worktree y creá odd/tasks/ui-research-requests-redesign.md citando la especificación textual. Solo la entrega 1 está autorizada; las entregas 2 a 4 quedan registradas como planificadas y las mando yo después de verificar. Usá las skills de diseño que nombra el brief si están en tu registro. Commits por unidad de trabajo, sin push ni merge, sin atribución de IA. Al cerrar devolvé el entregable que pide la sección 8 del brief."

L2: `npm ci` in worktree `frontend/` exit 0. None of the named design skills (`frontend-design`, `redesign-existing-projects`, `impeccable-design-polish`, `design-review`, `web-design-guidelines`, `ui-ux-pro-max`, `dataviz`, `d3-visualization`, `high-end-visual-design`) is in this session's skill registry; the approved `/strategies` idiom (`dc735cd3`) is the design reference.
L3: T1 RED (`ResearchRequestsPage.test.tsx` + `ErrorMessage.test.tsx`): 5 new tests failed for the right reasons — no campaign link (`Unable to find ... role "link" and name "20260814-eurusd-h1-natural-001"`), mode rendered twice (`expected [ <p class="eyebrow">, <dd> ] to have a length of 1 but got 2`), action printed raw, live region absent before load (`Unable to find ... role "region"`), `ErrorMessage` without `className`/`offerReload`. Pre-existing tests 1316 passed, 7 skipped. GREEN: 14/14 focused; full vitest 63 files, 1321 passed, 7 skipped; `oxlint` exit 0 (one pre-existing warning in `report/shared/snapshot-renderer.js:283`, untouched); `npm run build` clean. `ErrorMessage` gains opt-in `offerReload` (default true keeps every other page's "Reload page") and `className`; `EmptyState` gains opt-in `className`/`announce`. Decision: ambiguities fold into a `<details>` that opens by default (blocker stays visible, count in summary); empty lists render "<Title>: none recorded." instead of an empty disclosure. `label("")` guard has no public-interface test: the API validator rejects every value that could be empty.
L4: T2 (CSS) has no meaningful unit RED: a stylesheet's effect is layout and contrast, verified by the T3 e2e (four widths, scoped axe) and the live acceptance below. Local tokens `--requests-*` copy the `/strategies` values; stage tone uses `--stage-tone` from the accent/amber/muted tokens via `color-mix`, no per-stage hex.
L5: T3 `e2e/research-requests.spec.ts` (`PLAYWRIGHT_VITE_PORT=5184`): 5/5 passed (320/390/768/1440 with no overflow before and after opening both `Assumptions (4)` disclosures by keyboard, axe scoped to `main` zero violations, lineage links visible unexpanded, GET only; plus error/empty states). `professional-workflow.spec.ts`: 2 passed (including the required `:10` monitor test), 1 skipped, 1 failed at `:43` (`Evidence lineage` not found): that test routes with a regex bound to `127.0.0.1:5183` (`:77`), so on the brief-mandated 5184 its mock never applies. Environmental, outside this slice; not changed.
L6: Live acceptance (own vite on 5184 proxying read-only GETs to the operator API on 8010; stopped afterwards by PID after confirming its command line; operator `[::1]:5183` and `127.0.0.1:8010` untouched). Campaign `20260827-gbpjpy-h1-r2-breakout-006`, 3 requests: list height 1091 px at 1440 (was 2319), 1683 px at 390 (was 4722); scrollWidth equals the viewport at both; 9 links in `main`; dark background `rgb(23, 27, 32)`. Unknown id `20991231-unknown-campaign-000`: amber alert "Not found: campaign not found", typed id preserved, no "Reload page". No zero-request campaign was identified live; the empty state is covered by the mocked e2e. Observation for the orchestrator: as R5 requires, a failed load keeps the previous cards, including when the failed id is a different campaign, so stale cards from campaign A sit under an error about campaign B.
L7: Final: vitest 63 files, 1321 passed, 7 skipped; `oxlint` exit 0 (only pre-existing warning `report/shared/snapshot-renderer.js:283`, untouched by this branch); `npm run build` exit 0. Slice boundary: three code commits total about 590 authored lines, above the advisory 400; kept as three reviewable units (logic+tests, CSS, e2e) for the orchestrator's review.
