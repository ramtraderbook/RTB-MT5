# Final results equity terminal

Implements artboard 04 on branch `feat/final-results-equity-terminal`.
The production report uses vanilla ES modules and Lightweight Charts v5.

## Specs

- S1: Workspace layout: header with snapshot/symbol; one-row toolbar with existing Muestra/Dirección/Eje X/Drawdown/Estancamiento/Tendencia controls and Máx. histórico, tooltip "High-water mark: máximo balance alcanzado hasta cada punto (balance − drawdown). Derivado para visualización."; left tool rail; five existing KPIs with sign colors; right Ventana de datos live from crosshair, last point when idle; Rango visible labelled Derivado para visualización; retain caption semantics.
- S2: Balance area with IS → OOS color and IS|OOS divider label, start-capital baseline tag "10.000 · inicio", last-value tag, DD pane with axis ticks and max-DD marker, and per-trade net P/L histogram pane from ledger values.
- S3: Y-axis drag scaling with restore.
- S4: Drawdown type Línea/Barras.
- S5: Stagnation labels in days, longest emphasized equal to KPI.
- S6: Stagnation selector No/Máximo/Top 3/Top 5/Todos, ranked list in panel, click to zoom.
- S7: Ruler measure (Δ USD, Δ %, days, trades), PNG export, fullscreen, keyboard.

## Tasks

- T1: S1,S2; route gentle-ai-worker; commit: 1ffbb175; visual verification pending.
- T2: S3,S4; route gentle-ai-worker; commit: b653cf9a; implementation and focused tests complete, visual verification pending.
- T3: S5,S6; route gentle-ai-worker; commit: 462407d9; implementation and focused tests complete, visual verification pending.
- T4: S7; route gentle-ai-worker; commit: 1a0f06b5; implementation and focused tests complete, browser verification blocked. The ~400-line review slice boundary was passed at this commit.

## Log

- Re-judge round 3 (S1): when the time-axis P/L pane is unavailable, visible trade P/L, operation count and winner count now read `No disponible`; endpoint balance change remains available. Index-axis trade counts remain available. Focused tests RED 1 failed / 73 passed; GREEN 74 passed.

- Re-judge round 2 (S1/S2): split the data window into separately timestamped chart-point and trade groups, including the trade's post-close balance; preserve actual intraday event identity alongside the daily point. Visible-range endpoint balance change and visible-trade net P/L are separate rows. Focused tests RED 2 failed / 71 passed; GREEN 73 passed. Browser script passed with zero console/page errors; inspected 1366/1440 light and dark screenshots. No ledger evidence changed.

- Independent re-audit correction (S1/S2/S5, linked S7): daily balance rows now use the plotted daily point while actual close rows use the hovered P/L event; visible-range delta uses the counted closes' balances. Opening-anchor ruler durations are unavailable, and theme changes preserve completed ruler measurements. Offscreen stagnation bands and overlapping lower-ranked labels are suppressed. The opening price reference is one canvas tag rather than separate axis and title tags. Focused tests RED 6 failed / 65 passed; GREEN 71 passed. Browser script passed with zero console/page errors; inspected 1366/1440 light and dark screenshots. No ledger evidence changed.

- Audit-fix continuation (S1/S2/S5): A04 compacts the toolbar, displays a compact legend, clamps stagnation text, and uses heading ink for the phase divider. B05 removes the hidden tooltip but retains the live announcement, labels the opening crosshair as `Saldo inicial` without inventing a date or trade, suppresses the opening axis tick to avoid overlap, and normalizes formatted negative zero. Removed equity-only stale `.seg` rules; shared `.seg` rules remain used by other panels. A05 gives catalogue strategy links a 24px minimum hit height. Focused tests RED 2 failed / 64 passed; GREEN 66 passed (after restoring trend details). Browser at 1280, 1366 and 1440, light and dark: one toolbar row, zero console/page errors; 1024 wraps to two rows. Inspected chart screenshots, DD index scales and phase colors. Four DD style/unit screenshots were captured; browser checks do not prove every zoom or percentage boundary.

- Audit-fix slice 2 partial (S1/S2): A02 disables marker autoscaling while retaining scale margins for both DD styles and units; browser proof remains pending. B05: the data panel identifies the opening anchor as undated `Saldo inicial` without a trade number, and monetary negative zero is normalized. B04: theme changes rebuild chart data and references while restoring the visible logical range; browser proof remains pending. Removed trailing whitespace. Focused tests: anchor/theme RED 2 failed / 61 passed, GREEN 63 passed; marker RED 1 failed / 63 passed, GREEN 64 passed. A04, A05 and the remaining B05 tooltip/legend, axis-label and negative-zero work remain open. No ledger data or formulas changed.

- Audit-fix slice (A01/B01, B02, A03/B03): resolve intraday close events without substituting the final trade, count visible closes, scope shortcuts to the visible terminal, and announce keyboard ruler measurements. Audit IDs A02, A04–A05 and B04–B05 were not described in this slice and are not claimed fixed here. Focused tests: RED 4 failed / 57 passed; GREEN 61 passed. No ledger data or formulas changed.

- S2 tick-scale correction: Lightweight Charts 5.2.1 exposes custom series `tickmarksFormatter`; balance alone suppresses ticks near its last value, while DD/P&L retain their own formatting and crosshair labels retain cents. Focused tests RED 2 failed / 55 passed, GREEN 58 passed, including overlapping balance/DD/P&L ranges. Browser at 1440×900: zero console/page errors; inspected `tick-scale.png`, with separated last-value tag, visible DD ticks and full-precision crosshair label.

- Crosshair correction: Lightweight Charts 5.2.1 typings define `tickmarksPriceFormatter` as a chart-localized array formatter, separate from price labels. Moved near-last tick blanking there and kept balance price labels at two decimals. Focused tests RED 1 failed / 56 passed, GREEN 57 passed. At 1440×900, browser canvas instrumentation observed crosshair label `12.669,46` near last `12.705,30` in both themes, with zero console/page errors; inspected `crosshair-light.png` and `crosshair-dark.png`. The tick formatter is chart-wide and does not receive pane identity, so overlapping numeric ranges between panes can make the scale heuristic ambiguous.

- S1/S2 axis follow-up: balance formatter displays the last value to cents and leaves nearby tick labels blank to avoid collision. Focused tests RED 1 failed / 56 passed, GREEN 57 passed. Inspected `polish-light.png` and `polish-dark.png` at 1440×900: last value and bottom tick readable, no axis overlap; browser script reported zero console/page errors. Earlier CSP errors coincided with concurrent `optimization-grid.mjs` markup containing inline styles; that separate worktree file was subsequently changed by another session, and no such markup remained there at verification. Equity's fake-chart rendered markup has no style attributes; real Lightweight Charts uses CSSOM styling.

- S1/S2 polish partial: compact icon rail, conditional Auto, visually hidden legacy tooltip and legend, signed data-window values, structured visible-range rows and balance scale margins. Focused tests RED 2 failed / 54 passed, GREEN 56 passed. Browser at 1440×900 initially reported zero console/page errors and a 36px rail; inspected light/dark screenshots show the bottom tick visible but the last-value tag still overlaps the 12.800 tick. Later browser reruns reported numerous inline-style CSP errors; investigate the serving environment and repeat the visual check. The axis collision and clean final browser verification remain open.

- Fix round 2 after `80f755aa`: restored data-window DD percentage, repositioned the P/L title when DD is off, and made Z zoom in without resetting. `cd frontend && npx vitest run report/final-results/equity-chart.test.mjs report/final-results/trade-ledger.test.mjs`: RED 3 failed / 51 passed; GREEN 54 passed. Browser 1440×900: no console errors, toolbar 1010/1010, DD `-18,36 USD (-0,14 %)`, ruler Δ 1.047,06 USD. Inspected `after-fix-default.png` and `after-fix-drawdown-off.png`; P/L title is at the pane top in both.

- DD marker correction: marker registration now follows P/L and daily-grid data, avoiding stale time-index resolution. RED: 1 failed / 884 passed; subsequent focused directory run: equity-chart 39 passed, full directory 2 failed / 886 passed (concurrently modified `optimization-grid.test.mjs`: missing heat cells and `no todas`). Browser at 1440×900: 0 console errors, toolbar 1010/1010, ruler Δ 1.047,06 USD; inspected `after-fix-default.png` and `after-fix-top3-barras.png`, both show the complete Máx. -265 marker below the actual trough.

- Browser check at 1440×900 after hard reload: served module HTTP 200 contains native-select code; 0 console/page errors; toolbar 1010/1010 px, all eight groups on one row; DD ticks visible in inspected screenshots; index ruler #56→#163 Δ 1.047,06 USD. Screenshots: `.rtb-oos-visual-check/equity-terminal/after-fix-{default,top3-barras,ruler}.png`. Added spacing to data-window rows. Visual inspection still finds the maximum-DD marker clipped at the top of the DD pane in time-axis line and bar views; index-axis bar marker is visible. This remains unresolved.

- Toolbar/band follow-up in progress: `cd frontend && npx vitest run report/final-results` RED 2 failed / 882 passed. Band label rendering changed after RED; GREEN and browser verification remain pending. Toolbar has not yet been converted.

- Visual correction follow-up partial: data-window rows, left DD scale and P/L heading, fullscreen toggle, R/Z/F shortcuts and ruler disclosure implemented. `cd frontend && npx vitest run report/final-results`: RED 3 failed / 879 passed, GREEN 882 passed. Toolbar and stagnation-band corrections remain; browser verification intentionally skipped.

- Visual correction partial: S6 same-day zoom, S7 ruler left-axis offset, and empty percentage drawdown fixed. `cd frontend && npx vitest run report/final-results`: RED 3 failed / 876 passed; GREEN 879 passed. Remaining visual corrections and real-browser verification are pending.

- Browser verification retry: Playwright again refused launch because its profile was already in use; no browser session was acquired and no services were restarted.

- T4 S7: `cd frontend && npx vitest run report/final-results` RED 3 failed / 873 passed; GREEN 876 passed. Playwright browser launch refused: profile already in use; no services restarted and visual verification remains pending.

- T3 S5/S6: `cd frontend && npx vitest run report/final-results` RED ledger 1 failed / 872 passed; selector RED 6 failed / 868 passed; GREEN 874 passed. Shared stagnation definition and ranking implemented; visual verification pending.

- T2 S3/S4: `cd frontend && npx vitest run report/final-results` RED 2 failed / 870 passed, GREEN 872 passed. Auto remains visible and restores price autoscaling without resetting time zoom.

- T1 partial verification: `cd frontend && npx vitest run report/final-results` passed 866 tests for the existing data window. Visible-range test RED: 1 failed / 866 passed; GREEN: 867 passed. Gate artifacts written under `.rtb-oos-visual-check/`.
- T1 S1 toolbar/rail/HWM slice: `cd frontend && npx vitest run report/final-results` RED 1 failed / 867 passed; GREEN 868 passed.
- T1 S2: snapshot date added; `cd frontend && npx vitest run report/final-results` RED 1 failed / 868 passed at missing phase color; GREEN 869 passed, then 870 passed including time-collision and unavailable-ledger coverage. Tiempo P/L hides on duplicate or nonascending close seconds rather than aggregating.

- L1: "Implement the design artboard design/final-results-equity-curve/04-pro-terminal.html … apply each comment"
- L2: "que es hvm?" (on "HWM No Sí")
- L3: "eje y podriamos modificar la escala arrastando con el mouse? o es muy complicado?"
- L4: "quisiera tener una opcion para cambiar el tipo de grafico de DD de la linea/curva a barras!!"
- L5: "cuando seleccionamos estancamiento SI, en la grafica sin ser invasivos quisera observar los dias de estancamiento, dias maximo!!  osea la zona roja corresponde a cuantos dias!!"
- L6: "ademas, podemos agregar la seleccion para agergar varios peridos de estancamientos? los representivos, los de mas dias..... que sea seleccion... pero claro, si estan uno encima del otro no tiene sentido.."
- Earlier feedback: "ninguna es mejor o mas profesional o tiene mas cosas funcionales, interactivas, ninguna representa una plataforma de alto nivel.... ninguna es mejor que lo que ya tenemos".
