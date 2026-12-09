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
- T4: S7; route gentle-ai-worker; commit: pending; implementation and focused tests complete, browser verification blocked.

## Log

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
