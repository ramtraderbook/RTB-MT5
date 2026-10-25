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

S11 (slice 2, brief section 9, verbatim):
> ## 9. Slice 2 specification: `/operator-jobs`
> 
> Source: `frontend/src/pages/OperatorJobsPage.tsx` (294 lines). Tests: `OperatorJobsPage.test.tsx` (~21 tests:
> polling every 5 s while active, cursor pagination `Load more`, filters, retry, a focusable NAMED table region).
> Audit (live): filter card, summary as plain `<p>` lines, 10-12 column table ~50 rows where the candidate id wraps
> fragment by fragment (rows 100-200 px tall), zero links, table 1983 px wide inside the focusable wrapper (contained),
> axe incomplete `aria-prohibited-attr` on `.job-table-wrap` (`aria-label` on a `div` without role).
> 
> J1. Summary (lines 232-242): the seven `<p>` become one `<dl>` of KPI tiles (term + value), same values, same order.
> J2. Candidate column (line 278): `<code>` becomes a link to `/candidates/:candidateId`, monospace, `white-space: nowrap`
>     (the id must not break per fragment); the table keeps horizontal scroll inside the wrapper.
> J3. Add a job id column (monospace) as the first column; it is the only identity of a row today missing from the table.
> J4. `.job-table-wrap`: add `role="region"` (keeps `aria-label` legal and the existing "focusable named region" test
>     green; verify the test's query, it may use `getByRole("region", { name })` already).
> J5. Filter toolbar (`.monitor-toolbar` div, line 200): same dark panel styling as slice 1, three selects and two
>     `datetime-local` inputs aligned on one row at >= 768, stacked below. Error with retry stays (this page may keep
>     its retry button; the `/retry/i` ban applies only to research-requests). `EmptyState` styled as in slice 1.
> J6. Visual idiom: root class `.operator-jobs`, `frontend/src/styles/operator-jobs.css`, prefix `jobs-*`, local tokens
>     copied from the slice-1 file (do not import across pages), eyebrow "Operations" kept, no overflow at the four widths
>     (the table scrolls inside its wrapper; the document must not).
> J7. New e2e `frontend/e2e/operator-jobs.spec.ts`: mock GET `/api/operator-jobs*`, four widths, document
>     `scrollWidth <= clientWidth`, wrapper focusable by keyboard, axe scoped to `main` zero violations (the previous
>     incomplete must be gone), screenshots.
> 

S12 (slice 3, brief section 10, verbatim):
> ## 10. Slice 3 specification: `/campaigns/:id` and `/designs/:id`
> 
> Sources: `frontend/src/pages/CampaignDetailPage.tsx` (78 lines; tests: 4), `frontend/src/pages/DesignDetailPage.tsx`
> (27 lines; tests: 2), `components/CampaignComparison.tsx` (comparison table with links), `components/KeyValueTable.tsx`,
> `components/ReportCatalogue.tsx`. Audit (live, campaign `20260827-gbpjpy-h1-r2-breakout-006`, design
> `20260827-gbpjpy-h1-r2-breakout-007`): campaign page has no eyebrow and no `page-stack`, `h2` is the raw id, a raw
> key/value table dumps `spec` and `limits` as JSON `<pre>` ~600 px tall, comparison rows ~550 px tall because the narrow
> "Reason" column breaks words, 17 links; at 390 px the DOCUMENT scrolls horizontally (scrollWidth 1030); axe incomplete
> `aria-prohibited-attr` on `.comparison-table-wrap`. Design page: bare `<article>`, `Outcome`/`Reason` as `<strong>`
> paragraphs, five of six lifecycle stages read "unavailable", two links.
> 
> C1. Campaign structure: `div.page-stack` + eyebrow "Campaign" + `h2` with the id in monospace, same panel idiom
>     (root `.campaign-detail`, `frontend/src/styles/campaign-detail.css`, prefix `campaign-*`).
> C2. `spec` and `limits` move inside `<details>` ("Declared spec", "Declared limits") with the JSON `<pre>` wrapped in
>     an `overflow-x: auto` container with `max-width: 100%` and `white-space: pre-wrap; word-break: break-word` so the
>     document never scrolls horizontally. The scalar rows of the key/value table stay visible.
> C3. Comparison table: `.comparison-table-wrap` gets `role="region"` + `tabindex="0"` (scroll inside the wrapper), the
>     "Reason" column gets `min-width: 18rem` and normal word breaking, identities monospace `nowrap`. Links to
>     `/designs/:id` and `/candidates/:id` stay (tests read them).
> C4. Buttons at lines 29, 42, 58 get explicit `type` (`type="button"` for non-submit actions); the two simultaneous
>     `Loading` at lines 69-71 collapse into one `role="status"`.
> C5. Design page: `div.page-stack` + eyebrow "Design" + `h2` monospace id; `Outcome`/`Reason` become a `<dl>`; the
>     lifecycle becomes a compact list where "unavailable" stages are visually muted and the verdict text is kept verbatim
>     (tests read it); campaign and candidate links kept, `No candidate was minted.` kept. Root `.design-detail`, same CSS
>     file as C1 or its own `design-detail.css` (prefix `design-*`).
> C6. Both pages: no overflow at 320/390/768/1440, axe clean, English copy, no changes to `CampaignGuidedConfig`,
>     `bindCampaign` or the brief-preparation logic (presentation only).
> C7. New e2e `frontend/e2e/campaign-detail.spec.ts` covering both routes with mocked GETs: four widths, document no
>     horizontal scroll, comparison wrapper focusable, axe scoped zero violations, screenshots.

S13 (slice 4, brief section 11, verbatim):
> ## 11. Slice 4 specification: `/candidates/:id` (containment only)
> 
> Source: `frontend/src/pages/CandidateDetailPage.tsx` (396 lines; ~22 tests, including the design-lineage link
> encoding and a focusable long-identity table region), `components/EvaluationDossier.tsx` (links at 163-164),
> `MetricTable`. Audit (live, candidate `20260827-gbpjpy-h1-r2-breakout-c007`): 9008 px dossier, five INCONCLUSIVE
> tiles, seven limitation `h3`, a ten-stage timeline each with a metric table, five links; at 390 px scrollWidth 685
> (metric tables overflow despite a wrapper); tables at lines 319 and 337 have no `caption`, no `scope`, no scroll
> wrapper; one Spanish heading `Contexto y extensión retenida por rol` among English ones.
> 
> D1. Every table gets a `<caption>` (visually hidden is acceptable) and `scope="col"` on header cells; the readiness
>     tables at lines 319 and 337 get a focusable `role="region"` scroll wrapper like the existing long-identity one.
> D2. Metric tables inside the timeline: wrapper `overflow-x: auto; max-width: 100%`, identities `nowrap` inside the
>     wrapper, so the document never scrolls horizontally at 320/390.
> D3. The Spanish heading becomes English (`Context and extent retained by role`) unless a test pins the Spanish text;
>     if a test pins it, leave it and report it.
> D4. Light visual alignment only: root `.candidate-detail`, a small `candidate-detail.css` (prefix `candidate-*`) for
>     panel/eyebrow/heading scale and table containment. Do NOT restyle or restructure the dossier sections, the
>     screening checkpoint form, calibration, divergence incidents, the drive button or its polling.
> D5. New e2e `frontend/e2e/candidate-detail.spec.ts` with mocked GETs: four widths with document
>     `scrollWidth <= clientWidth`, every table region reachable by keyboard, axe scoped zero violations, screenshots.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S1-S7, S10 | inline | done | 6def5e7a |
| T2 | S8, S10 | inline | done | 4a958a31 |
| T3 | S9, S10 | inline | done | f42dc5e9 |
| T4 | all | inline | done | closure (this document) |
| T5 | S11 J1 (as decided in L10) | inline | done | d3d6ff70 |
| T6 | S11 J2-J4 | inline | done | d3d6ff70 |
| T7 | S11 J5-J6 (CSS) | inline | done | b651b54f, 0e2e8159 |
| T8 | S11 J7 (e2e) | inline | done | f98d611a |
| T9 | S11 | inline | done | closure slice 2 (this document) |
| T10 | professional-workflow.spec.ts:43 maintenance (L15-L16) | inline | done | 3e749572 |
| T11 | S12 C1-C4 (campaign page logic) | inline | done | 74819046 |
| T12 | S12 C5 (design page logic) | inline | done | 74819046 |
| T13 | S12 C1/C5/C6 CSS | inline | done | d8856d5a, 188c9dd8 |
| T14 | S12 C7 e2e | inline | done | e9bb4bf2 |
| T15 | S12 | inline | done | closure slice 3 (this document) |
| T16 | S13 D1, D3 (captions, scope, readiness regions) | inline | done | 141ceb35 |
| T17 | S13 D2, D4 (containment CSS) | inline | done | 6666b555 |
| T18 | S13 D5 e2e | inline | done | 02a958a3 |
| T19 | S13 + whole branch | inline | done | closure (this document) |

## Log

L1 (user request, verbatim): "Nuevo encargo bajo ODD, por decisión del operador. Leé completo primero C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/ui-research-requests-redesign/brief.md: contiene el alcance aprobado en 4 entregas, la especificación R1-R9 de la entrega 1 (/research-requests en la app React), la evidencia de auditoría con archivo:línea, el patrón base de /strategies a imitar, los tests que deben seguir verdes con sus textos exactos, la receta de verificación y las restricciones. Trabajá exclusivamente en el worktree C:/Users/Administrator/Desktop/RTB-MT5-ui-research-requests (rama feat/ui-research-requests-redesign, creada desde main 7a8bf0a1); no toques el checkout principal ni los servidores del operador en 5183 y 8010, y nunca hagas stash ni reset en el worktree. Antes del primer cambio corré npm ci en frontend del worktree y creá odd/tasks/ui-research-requests-redesign.md citando la especificación textual. Solo la entrega 1 está autorizada; las entregas 2 a 4 quedan registradas como planificadas y las mando yo después de verificar. Usá las skills de diseño que nombra el brief si están en tu registro. Commits por unidad de trabajo, sin push ni merge, sin atribución de IA. Al cerrar devolvé el entregable que pide la sección 8 del brief."

L2: `npm ci` in worktree `frontend/` exit 0. None of the named design skills (`frontend-design`, `redesign-existing-projects`, `impeccable-design-polish`, `design-review`, `web-design-guidelines`, `ui-ux-pro-max`, `dataviz`, `d3-visualization`, `high-end-visual-design`) is in this session's skill registry; the approved `/strategies` idiom (`dc735cd3`) is the design reference.
L3: T1 RED (`ResearchRequestsPage.test.tsx` + `ErrorMessage.test.tsx`): 5 new tests failed for the right reasons — no campaign link (`Unable to find ... role "link" and name "20260814-eurusd-h1-natural-001"`), mode rendered twice (`expected [ <p class="eyebrow">, <dd> ] to have a length of 1 but got 2`), action printed raw, live region absent before load (`Unable to find ... role "region"`), `ErrorMessage` without `className`/`offerReload`. Pre-existing tests 1316 passed, 7 skipped. GREEN: 14/14 focused; full vitest 63 files, 1321 passed, 7 skipped; `oxlint` exit 0 (one pre-existing warning in `report/shared/snapshot-renderer.js:283`, untouched); `npm run build` clean. `ErrorMessage` gains opt-in `offerReload` (default true keeps every other page's "Reload page") and `className`; `EmptyState` gains opt-in `className`/`announce`. Decision: ambiguities fold into a `<details>` that opens by default (blocker stays visible, count in summary); empty lists render "<Title>: none recorded." instead of an empty disclosure. `label("")` guard has no public-interface test: the API validator rejects every value that could be empty.
L4: T2 (CSS) has no meaningful unit RED: a stylesheet's effect is layout and contrast, verified by the T3 e2e (four widths, scoped axe) and the live acceptance below. Local tokens `--requests-*` copy the `/strategies` values; stage tone uses `--stage-tone` from the accent/amber/muted tokens via `color-mix`, no per-stage hex.
L5: T3 `e2e/research-requests.spec.ts` (`PLAYWRIGHT_VITE_PORT=5184`): 5/5 passed (320/390/768/1440 with no overflow before and after opening both `Assumptions (4)` disclosures by keyboard, axe scoped to `main` zero violations, lineage links visible unexpanded, GET only; plus error/empty states). `professional-workflow.spec.ts`: 2 passed (including the required `:10` monitor test), 1 skipped, 1 failed at `:43` (`Evidence lineage` not found): that test routes with a regex bound to `127.0.0.1:5183` (`:77`), so on the brief-mandated 5184 its mock never applies. Environmental, outside this slice; not changed.
L6: Live acceptance (own vite on 5184 proxying read-only GETs to the operator API on 8010; stopped afterwards by PID after confirming its command line; operator `[::1]:5183` and `127.0.0.1:8010` untouched). Campaign `20260827-gbpjpy-h1-r2-breakout-006`, 3 requests: list height 1091 px at 1440 (was 2319), 1683 px at 390 (was 4722); scrollWidth equals the viewport at both; 9 links in `main`; dark background `rgb(23, 27, 32)`. Unknown id `20991231-unknown-campaign-000`: amber alert "Not found: campaign not found", typed id preserved, no "Reload page". No zero-request campaign was identified live; the empty state is covered by the mocked e2e. Observation for the orchestrator: as R5 requires, a failed load keeps the previous cards, including when the failed id is a different campaign, so stale cards from campaign A sit under an error about campaign B.
L7: Final: vitest 63 files, 1321 passed, 7 skipped; `oxlint` exit 0 (only pre-existing warning `report/shared/snapshot-renderer.js:283`, untouched by this branch); `npm run build` exit 0. Slice boundary: three code commits total about 590 authored lines, above the advisory 400; kept as three reviewable units (logic+tests, CSS, e2e) for the orchestrator's review.
L8 (user, verbatim): "Recibido el entregable de la entrega 1; lo estoy verificando aparte y sigue en revisión. Queda autorizada la entrega 2 (/operator-jobs). Releé la sección 9 del brief C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/ui-research-requests-redesign/brief.md, que ahora tiene J1-J7 detallados (y las secciones 10 y 11 con las entregas 3 y 4, todavía no autorizadas). Mismo worktree, misma rama, mismo documento ODD con nuevas filas T, mismas restricciones: tokens locales propios en frontend/src/styles/operator-jobs.css (no importes el CSS de research-requests), los ~21 tests de OperatorJobsPage.test.tsx deben seguir verdes con sus textos exactos, e2e nuevo frontend/e2e/operator-jobs.spec.ts con Playwright en 5184, aceptación en vivo con tu propio vite y servidores del operador intactos. Commits por unidad de trabajo, sin push ni merge. Al cerrar, mismo entregable de la sección 8."
L9: Conflict found before any change: J1 (term/value `<dl>`) cannot coexist with the pinned exact strings `getByText("Execution jobs: 7")` etc. (`OperatorJobsPage.test.tsx:153-159`): testing-library matches an element by its own text nodes, so a split `<dt>`/`<dd>` matches nothing, and a `<dt>OOS passed</dt>` would also make the pinned `getByText("OOS passed")` (`:160`) ambiguous. T5 is blocked on an operator decision; J2-J6 proceed. J3 avoids the analogous risk by making the job id a `<th scope="row">`, so the `getAllByRole("cell")` indices at `:135-136`, `:202-203` stay unchanged.
L10 (user decision, verbatim): "Decisión sobre J1: no cambies los strings de los tests. Usá la opción de tiles como lista (ul/li con el texto completo de cada KPI en un único nodo de texto, por ejemplo OOS passed 3), estilizada como tiles con el CSS; aceptamos perder el énfasis tipográfico del número. No dupliques texto con sr-only ni aria-hidden. Registrá la decisión en el log del ODD y seguí." Applied as: one `<ul>` of seven `<li>` tiles, each carrying the existing exact sentence (e.g. "OOS passed: 1 (N/A)") as its own text, same values and order; no `<dl>`, no sr-only/aria-hidden duplication.
L11: T5+T6 RED (3 new tests added; the 20 existing tests untouched and passing): no `listitem` in the summary, no region named "Operator job results" by role, root lacks `operator-jobs`. GREEN 23/23. J3 job id is a `<th scope="row">` so the pinned `getAllByRole("cell")` indices hold; a null candidate is plain muted "Unknown" (no code, no link). The error keeps "Retry request" (allowed on this page). Full vitest 63 files, 1324 passed, 7 skipped; oxlint exit 0 (same pre-existing warning); `tsc -b` exit 0. Committed with a CSS stub so that commit builds on its own.
L12: T7/T8. The first e2e run failed for three reasons, all fixed: (a) my error-state mock failed only the first read, but dev StrictMode aborts that duplicate request, so the mock now fails until "Retry request" is pressed; (b) forward Tab from a Chromium `datetime-local` walks its internal date segments, so keyboard reachability is proven with Shift+Tab from the region's first link; (c) a real axe finding: the new row header inherited the global `.job-table th { color: #52667a }` = 2.57:1 on the panel, fixed with `--jobs-text`. Final e2e: operator-jobs 5/5 + research-requests 5/5; `professional-workflow.spec.ts` 2 passed, 1 skipped, 1 failed at `:43` (same environmental 5183-bound route as L5). `aria-prohibited-attr` absent from axe incomplete.
L13: Live acceptance (own vite 5184, GET only, stopped by verified PID; operator `[::1]:5183` and `127.0.0.1:8010` untouched): 51 jobs, document scrollWidth == clientWidth at 1440 and 390, wrapper `role="region"` scrolls internally, 51 candidate links, first header "Job ID", seven KPI tiles with the live values. Screenshot review found word splitting ("Driv/e") from the root `overflow-wrap: anywhere` and rows up to 256 px; fixed in 0e2e8159 (table wraps at word boundaries; min widths on the reason, fingerprint and progress columns): max row 99 px, median 79 px. Rows carrying a 64-hex fingerprint wrap it to three lines inside 18rem by design; nowrap would add about 470 px of in-region scroll.
L14: Final on HEAD 0e2e8159: vitest 63 files, 1324 passed, 7 skipped; oxlint exit 0 (pre-existing warning only); `npm run build` exit 0. Cumulative branch now about 870 authored lines in 8 commits across two slices; each slice stays split into reviewable units (logic+tests, CSS, e2e, fix).
L15 (user, verbatim): "Recibido el entregable de la entrega 2; mi verificación independiente de la 1 dio verde y la de la 2 está corriendo aparte. La huella de 64 hex en tres líneas queda como está. Queda autorizada la entrega 3 (/campaigns/:id y /designs/:id): releé la sección 10 del brief C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/ui-research-requests-redesign/brief.md, C1-C7. Además, como primera unidad de esta entrega, corregí el hallazgo preexistente de frontend/e2e/professional-workflow.spec.ts línea 75: el regex de intercepción está fijo a 127.0.0.1:5183, por eso falla en 5184; anclalo al host como hacen los otros specs (^http://[^/]+/api/) sin cambiar ninguna otra aserción, y verificá que el spec completo pase en 5184 (commit test: propio). Mismo worktree, misma rama, mismo ODD con nuevas filas T, mismas restricciones: CSS propio con tokens locales por página, los 4 tests de CampaignDetailPage y los 2 de DesignDetailPage siguen verdes con sus textos exactos, e2e nuevo frontend/e2e/campaign-detail.spec.ts cubriendo ambas rutas con mocks, aceptación en vivo con tu vite en 5184 sobre campaña 20260827-gbpjpy-h1-r2-breakout-006 y diseño 20260827-gbpjpy-h1-r2-breakout-007, servidores del operador intactos. Commits por unidad, sin push ni merge. Al cerrar, mismo entregable de la sección 8."
L16: T10. Anchoring the route regex was necessary but not sufficient; the test at `:43` had three stacked pre-existing defects, each revealed after fixing the previous one at 5184: (1) the route regex was bound to `127.0.0.1:5183`; (2) the catch-all mock also answered the shell's later `/api/results-source` probe with the dossier body ("Results source probe failed: Invalid response body"), and the fixture lacked `screening` and `funnel_calibration`, now required (nullable) by `isCandidateDossierResponse` (`src/api/guards.ts:436`), so the dossier itself was "Invalid response body"; (3) stale assertions: commit `6a75dd6b` (feat(frontend): improve results interpretation) removed the "Evidence lineage" heading and moved attempts/checkpoints into the collapsed "Technical evidence and lineage" `<details>`. User decision (verbatim): "Opción B, autorizada: actualizá solo las aserciones de professional-workflow.spec.ts:43 contra lo que el dossier renderiza hoy (heading real del dossier, attempt id y checkpoint visibles), sin aflojar la intención del test (sigue exigiendo solo GETs y axe limpio si lo hacía). La prohibición de tocar strings de tests aplica a los tests de las páginas que rediseñamos; este era un test muerto desde 6a75dd6b y arreglarlo es mantenimiento legítimo. Mismo commit test: con los arreglos 1 y 2, verificado con el spec completo pasando en 5184, y registrá en el ODD la causa (6a75dd6b) y qué aserciones cambiaron. Después seguí con C1-C7." Assertions changed: `getByRole("heading", { name: "Evidence lineage" })` → open the "Technical evidence and lineage" disclosure, then `getByRole("heading", { name: "Authenticated attempts" })`. Unchanged: `pageErrors` empty, `attempt-final` visible, `VALIDATION fold 1 ordinal 1` visible, GET-only methods (this test never ran axe). Result at 5184: 3 passed, 1 skipped (`:96` requires `RTB_CONTROLLED_PROOF_CANDIDATE_ID` against the real API, by design).
L17: T11+T12 RED: 3 new tests failed for the right reasons (campaign: no `.campaign-detail`/eyebrow, spec/limits still table rows; comparison wrapper not a named region; design: `<strong>` paragraphs instead of `<dt>`, no lifecycle list); the 4 CampaignDetailPage and 2 DesignDetailPage tests stayed green with unchanged strings. GREEN 9/9; full vitest 63 files, 1327 passed, 7 skipped; oxlint 0; tsc 0. Notes: the C4 "two simultaneous Loading" collapse already held (the campaign Loading is an early return), so the new test pins exactly one `status` while the comparison loads but had no RED for that part; `<h2><code>id</code></h2>` keeps the pinned heading name; `<div><dt>Outcome:</dt><dd>…</dd></div>` keeps the pinned `getByText(/Outcome:/).parentElement` assertion; stage verdicts stay `<h4>` headings verbatim, `data-status` drives the muted tone. `CampaignComparison` (used only by this page) gains `role="region"` and a `campaign-reason` class on the Reason header.
L18: T13/T14. e2e `campaign-detail.spec.ts` 8/8 (both routes × 320/390/768/1440: no document scroll before and after opening both declared-JSON disclosures by keyboard, comparison region reachable by Shift+Tab from its first link, axe in `main` zero violations, `aria-prohibited-attr` absent from incomplete, GET only). With the earlier specs: 21 passed, 1 skipped (`professional-workflow.spec.ts:96`, env-gated real API).
L19: Live acceptance (own vite 5184, GET only, stopped by verified PID; operator `[::1]:5183` and `127.0.0.1:8010` untouched). Campaign `20260827-gbpjpy-h1-r2-breakout-006`: no document scroll at 1440 and 390 (was 1030 at 390), 17 links in `main` (same as the audit), 3 comparison rows. Two defects found in screenshots and fixed in 188c9dd8: (a) the Reports column collapsed to 120 px and stacked titles (max row 420 px), now min 24rem with one link per line (max row 145 px, audit ~550); (b) my `flex-basis: 14rem` on comparison filter labels beat the global <=720 px reset and became height in the column layout (390 px main 2686 px), removed (2380 px). Design `20260827-gbpjpy-h1-r2-breakout-007`: no document scroll, 2 links, lifecycle 5 x unavailable muted + 1 passed accent, verdict text verbatim.
L20: Final on HEAD 188c9dd8 recorded in the slice 3 deliverable. Branch total about 1420 authored lines in 14 code/doc commits across three slices; each slice stays split into reviewable units.
L21: Final on HEAD 188c9dd8: vitest 63 files, 1327 passed, 7 skipped; oxlint exit 0 (pre-existing warning only); `npm run build` exit 0.
L22 (user, verbatim): "Recibido el entregable de la entrega 3; la verificación independiente de la 2 dio verde y la de la 3 está corriendo aparte. Queda autorizada la entrega 4, la última: /candidates/:id solo contención, sección 11 del brief C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/ui-research-requests-redesign/brief.md, D1-D5. Recordá el límite: captions, scope, wrappers con role=region y scroll interno, overflow móvil (la auditoría midió scrollWidth 685 a 390 con candidato 20260827-gbpjpy-h1-r2-breakout-c007), alineación visual liviana con candidate-detail.css y tokens locales; no reestructures el dossier, el formulario de screening, calibración, incidentes de divergencia ni el botón de drive y su polling. Los ~22 tests de CandidateDetailPage y los del EvaluationDossier siguen verdes con sus textos exactos; e2e nuevo frontend/e2e/candidate-detail.spec.ts con mocks; aceptación en vivo con tu vite en 5184 sobre ese candidato, servidores del operador intactos. Commits por unidad, sin push ni merge. Al cerrar, mismo entregable de la sección 8 y además un resumen final de las 4 entregas (lista completa de commits de la rama y conteos finales), porque después de mi verificación integro a main."
L23: T16 RED: 2 new tests (page: every table captioned and column/row scoped, readiness tables in named focusable regions, root/eyebrow; MonteCarloFanChart: both value tables captioned and scoped) failed for the right reasons; the first fixture attempt failed earlier on an invalid process shape (`blocks_selected_terminal`/`registered_terminal_id` required), corrected before the real RED. GREEN: CandidateDetailPage + all components 111 passed, 1 skipped; full vitest 1329 passed, 7 skipped; oxlint 0; tsc 0. Decisions: (a) existing wrappers keep `role="group"` because tests pin `getByRole("group", …)` and the code documents why (repeated per stage, a landmark per table would flood the list); only the two new readiness wrappers use `role="region"` as D1 asks; the two Monte Carlo value wrappers gained `role="group"` (they carried `aria-label` on a role-less div). (b) Captions are visually hidden via a new shared `styles/table-captions.css` (`.table-caption-hidden`) because `EvaluationDossier` also renders on the final-results pages and `app.css` is out of scope. (c) D3: "Contexto y extensión retenida por rol" is not in the source; it is an API-supplied snapshot `label` pinned by test fixtures (`CandidateDetailPage.test.tsx:694`, `EvaluationDossier.test.tsx:401,494`, `RoleSnapshot.test.tsx:1428`), so it is left and reported. (d) The page stays light: a dark root would recolour every dossier section, which D4 forbids.
L24: T17 root cause of the 685 px at 390 (live): `.page-stack` is a grid whose implicit `auto` track grew to the widest `min-width: 38rem` table; fixed with `grid-template-columns: minmax(0, 1fr)` plus `min-width: 0` down the container chain. Two further live/e2e offenders: a stage reason carrying a whole digest (`compile:selected-generation:<sha256>`) -> `overflow-wrap: anywhere` on paragraphs only; the optimization-trials pagination row at 320 px -> `flex-wrap: wrap`. Process defect of my own: Playwright empties `test-results/` at the start of every run, which deleted my scratch copy of this CSS mid-task (restored from the written content before committing) and the live screenshots reported for slices 1-3 under `frontend/test-results/acceptance/`. Those were regenerated on 2026-10-25 into the durable, untracked `.acceptance-screenshots/` at the worktree root, with identical measurements (requests 1091/1683 px, 9 links; jobs max row 99 px, 51 links; campaign max row 145 px, 17 links; design 2 links; no document scroll anywhere).
L25: T18 e2e `candidate-detail.spec.ts` 4/4 (four widths, document scrollWidth <= clientWidth after readiness renders, every table wrapper reached by Tab, axe in `main` zero violations, GET only). Live acceptance on candidate `20260827-gbpjpy-h1-r2-breakout-c007` (own vite 5184, stopped by verified PID; operator servers untouched): document scroll 1440/1440 and 390/390 (audit 685 at 390), 4 tables, 0 uncaptioned, 0 unscoped, 0 unwrapped, 5 links. Pre-existing finding, not caused by this branch (`git diff 7a8bf0a1 -- frontend/src/api` is empty): the live readiness response returns `"screening_opt_in": 0` (SQLite integer) where the frontend guard requires a boolean, so "Check readiness" shows "Invalid response body" against the operator's API; backend changes are out of scope, so the readiness tables are proven by the mocked e2e only.
L26: Final branch verification on HEAD 02a958a3: vitest 63 files, 1329 passed, 7 skipped; oxlint exit 0 (pre-existing `report/shared/snapshot-renderer.js:283` warning only); `npm run build` exit 0; Playwright at 5184: candidate-detail 4, campaign-detail 8, operator-jobs 5, research-requests 5, professional-workflow 3 passed + 1 skipped (`:96`, env-gated real API) = 25 passed, 1 skipped. E2E screenshots in `.acceptance-screenshots/e2e/`, live ones in `.acceptance-screenshots/` (untracked, not committed).
