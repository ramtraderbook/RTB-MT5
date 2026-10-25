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
| T1 | S1, S8 | inline | pending | |
| T2 | S2, S8 | inline | pending | |
| T3 | S4 | inline | pending | |
| T4 | S3, S8 | inline | pending | |
| T5 | S5 | inline | pending | |
| T6 | S6 | inline | pending | |
| T7 | S7 | inline | pending | |
| T8 | all | inline | pending | (closure: full suites, browser acceptance) |

## Log

L1 (user request, verbatim): "Trabajá con ODD el encargo descripto en C:/Users/Administrator/Desktop/RTB-MT5/.rtb-oos-visual-check/report-pages-ux-audit/brief.md. Leelo completo primero: contiene la especificación del operador textual, la evidencia de auditoría con archivo:línea, el comando del validador de paleta, la receta de verificación y las restricciones. Trabajá exclusivamente en el worktree C:/Users/Administrator/Desktop/RTB-MT5-report-pages-ux (rama fix/report-pages-ux-audit, creado desde main dec9d85a); no toques el checkout principal, donde hay otras sesiones activas. Antes del primer cambio corré npm ci en frontend del worktree y creá el documento odd/tasks/ citando la especificación textual. Empezá por los puntos 1, 2 y 4 (paleta IS/OOS, trazo discontinuo, bug de strategyTitle), después 3, 5, 6 y 7. Commits por unidad de trabajo en esa rama, sin push ni merge. Al cerrar, devolvé el entregable que pide la sección final del brief: archivos tocados, evidencia RED/GREEN por tarea, conteos finales de tests, salida del validador de paleta en ambos temas, nota de aceptación en navegador y la lista de commits."

L2: `npm ci` in worktree `frontend/` succeeded (exit 0).
