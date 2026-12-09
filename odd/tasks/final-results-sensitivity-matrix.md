# Final results · Sensitivity stability matrix

Implements the chosen gentle-design artboard `design/sensitivity-pro/02-matriz-estabilidad.html` (main checkout) in the final-results report sensitivity stage.
Worktree `.worktrees/final-results-sensitivity`, branch `feat/final-results-sensitivity-panel` (from `main` 9f0e4ff3). Presentation only: no calculation, API or evidence change.

## Specs

- S1. "LA TABLA LA VAMOS A CONSERVAR: Referencia de sensibilidad, ESO SI LA puedes mejorar!!" — the Referencia de sensibilidad table stays (Métrica / Original / Mediana / % del original, "Cómo leer"), improved as in the artboard: metric groups (Rentabilidad / Riesgo / Consistencia), unit under each metric, direction-aware reading (✓ Favorable / ! Adverso / — Neutral by metric direction, not raw ▲▼), inline bar glyph, tabular numerals.
- S2. Sensitivity stage header as in the artboard: verdict badge, KPI strip (Fracción robusta with "Umbral: no declarado" when not persisted, Beneficio base, Menor variante · punto N with % of base, Mayor variante · punto N with % of base), using only persisted values.
- S3. "Matriz de estabilidad": rows = per-point persisted metrics, columns = P0 · base and each variant "Pn · variante" with the changed parameter "Param base → variante" (display-rounded, exact value in title); cell = point value ÷ base × 100 with the raw value; ✓/!/— text mark plus color whose intensity is graduated by |deviation| (<5, 5–<15, ≥15 points); Operaciones neutral; footer row "Balance de métricas" with favorable/adverse counts per point (excluding neutral).
- S4. User comment (verbatim): "esta opcion es la que mas me gusta, pero no entiendo como interpetar la matriz de esetabilidad" — visible "Cómo leer la matriz" block above the matrix with a worked example built from a real cell, graduated intensity legend, and a line stating the matrix is descriptive and does not replace the persisted robustness criterion.
- S5. "Configuración común", "Detalle de puntos", "Detalle técnico", "Evidencia original" remain available as organized collapsible sections.
- S6. No float noise in displayed parameter values (2.0799999999999996 → 2,08), es-AR formatting; missing or non-finite values shown as unavailable, never zero; no color-only encoding.

## Tasks

- T1 [S2,S3,S4,S5,S6] sensitivity stage panel (presentation.mjs + CSS + tests) — writer — commits: e354a16f, e96caebd, f9a077f7, cfb7e311 — done
- T2 [S1,S6] Referencia de sensibilidad table improvement (edge-reference.mjs + CSS + tests) — writer — commits: 3e59a8d6, f9a077f7, cfb7e311 — done

## Log

- L1 (user request): "http://localhost:5183/api/reports/final-results.html?source=discovered-41f6b0a53e3c5eb610ba71754c54f0b51879d13d444e99f80aab2a8625495c62&candidate=20261108-usdjpy-h1-sqx-1103-mom-stoch-002#etapa-sensitivity SENSIBILIDAD [screenshot] LA TABLA LA VAMOS A CONSERVAR: Referencia de sensibilidad, ESO SI LA puedes mejorar!! mejora desde un punto de vista profesional, completo, funcional, utiliza todas las herramientas que tiene rtb-financial-ui-design, no me des un re diseno novato. quiero algo bien hechoho a partir de la informacion que disponemos.. podria hacer hasta graficas de mesetas o cosas semejantes y calro que se entienda la informacion, que no sea un desorden ni confusion.... por favor que el diseno sea profesional, de alto valor y nivel, para esto tienes herramientas completas Trabaja en workter para no interferir con otra ramas"
- L2: Three artboards produced (design/sensitivity-pro); user comment qy9dohcv on 02 (S4) applied to the artboard; user chose 02-matriz-estabilidad.html for implementation.
- L4: Independent verify + rtb-financial-ui-audit: round 1 81/100 (S3/S4/S6 blockers), round 2 82/100 (S1 mobile overlap, S6 point-detail locale), final on cfb7e311: S1-S6 met, 90/100 provisional, no remaining findings. Gates: `cd frontend && npm test -- report/final-results` 874 passed; e2e 390px test passed; backend test_api_final_results_report.py 61 passed; ruff clean. Risk: item 2 (served-asset allowlist +1 entry), verified no widening.
- L3: Persisted data gaps: sensitivity criterion threshold and stage currency not persisted ("no declarado"); the 10 reference metrics have only original + median (no per-neighbor values).
