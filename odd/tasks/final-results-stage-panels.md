# Final results — stage panels and compact notes

Bring the canvas design `design/final-results-review/01-current-desktop.html` (main checkout, untracked) into the real report page `frontend/report/final-results/`.
Frontend only; no backend, DTO or data changes. Branch `feat/final-results-stage-panels`, worktree `.worktrees/final-results-stage-panels`.

## Specs

- S1 (stage selector, comment qhejq9lt): "Eso es un tipo selector de secciones, quiero que este a la derecha, de arriba hacia abajo, tipo filas.... cuando yo seleccione un cajon, pues los datos correspondientes de ese cajon salen en la pagina we.b.. asi evitamos tener una sola pagina web infinita hacia abajo...... para cumplir esto arregla, todo lo qu debas arreglar en la pagina web....."
- S2 (rail side, comment mdy25c3o, supersedes "a la derecha" in S1): "a la izquierda!! me equivoque de direccion!!!"
- S3 (verdict note and OOS advisory, comments vkp21dn4 / 24dpw732): "son comentarios! arregla el formato, sugiero que sea mas peqna la letra, que no robe tanta antencion ,espacio...."
- S4 (always-visible notes, comments 3j08xjif / y11uxo2y): "estos comentarios van a permanecer visibles siempres ya que cambiamos la presentacion de la pagina a modo cajones hacia abajo (filas).... entonces estos comentarios que siempre se vana  ver deben tener la mejor presentacion del mundo, para que no ocupen espacio inneceario y sean comentarios conalidez importantec, sino deberiamos quitarlos...."
- S5 (chart attribution and reading hint, comments saddvjsx / atdlgjqa): "roba demasiado espacio!! mas pequeno, menos visble, arrelga el formato!!"
- S6 (chart side panel, comment sizuutac): "la presentacion es horrible!! todo esta desalineado, sin logica en los tamanos de la letras, no se cual es el dato mas importante....."
- Accepted design (owner reviewed on canvas): left sticky rail "Etapas registradas", one row per recorded stage plus "Cómo opera" and "Evidencia técnica"; one panel visible at a time, OOS final selected by default; verdict disclaimer as a caption under the verdict badge; OOS advisory as a compact chip with the explanation in a popover; chart attribution and reading hint as one small footer line; chart stats as a row above the chart with the closing balance as the primary figure.

## Tasks

- T1 — S3, S4, S5, S6: header notes (badge caption, OOS chip + popover), chart footer line, chart stat row. Route: gentle-ai-worker. Commit: see git log (feat(report): compact final-results notes and chart stats).
- T2 — S1, S2: left stage rail, panel switching, hash deep links, narrow-screen fallback; remove section tab nav. Route: gentle-ai-worker after T1. Commit: pending.

## Log

- L1 (user, original request): "VAMOS A TRABAJAR, A MEJORAR EL DISENO GENERAL DE http://localhost:5183/api/reports/final-results.html?source=discovered-28b4d9a12c5edb5ec6d7037d20c85eb7a7b238d6156d9f6fc4c335076b16fce7&candidate=20261102-xauusd-h1-macd-rsi-candidate-004 ES DECIR http://localhost:5183/api/reports/final-results.html"
- L2 (user): "te voy a indicar en que vamos a trabajar y mejorar... necesito que entres en modo canvas para poder indicarte que vamos a cambiar" → snapshot artboards created in design/final-results-review/ (01-current-desktop.html chosen and iterated; 02-current-mobile.html untouched baseline).
- L3: canvas comments S1–S6 applied to 01-current-desktop.html and resolved.
- L4 (user): "ok continua" → implement the accepted design in the real page.
- L5 (T1, S3–S6): Added compact verdict and sample notes, chart context row and combined attribution/inspection footer. RED: `cd frontend && timeout 600 npx vitest run report/final-results` failed the new OOS chip label assertion (637 passed, 1 failed, 8 skipped); earlier T1 DOM-contract RED had 635 passed, 3 failed, 8 skipped. GREEN: same command passed 638, skipped 8. `cd frontend && timeout 180 npm run lint` passed with three unrelated warnings; `cd frontend && timeout 180 npm run build` passed. `cd frontend && timeout 180 node report/final-results/.work-t1/visual.cjs` passed: live GET with worktree assets, 1440/390 light/dark screenshots with chip open, zero console/page errors. Screenshots: `frontend/report/final-results/.work-t1/{1440,390}-{light,dark}.png` and corresponding `-chart.png` files. Visual inspection led to compact header alignment and responsive stat wrapping corrections. The separate combined-view `.chart-note` remains because it explains independent baselines, not the removed inspection paragraph.
