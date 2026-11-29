# RTB-MT5 — ESPECIFICACIÓN FINAL PARA EL AGENTE CONSTRUCTOR
## Rediseño visual de `final-results.html` (solo frontend, sin cambiar el motor ni el backend)

**Versión:** 1.0 · **Fecha:** 17 de noviembre de 2026  
**Repositorio:** `https://github.com/ramtraderbook/RTB-MT5` · rama de referencia inspeccionada: `main`  
**Pantalla objetivo:** `http://localhost:5183/api/reports/final-results.html`  
**Ruta equivalente a través del servidor de informes:** `http://127.0.0.1:8010/reports/final-results.html`  
**Naturaleza del encargo:** IMPLEMENTAR, verificar y documentar un rediseño **exclusivamente visual/UX** de la pantalla indicada y su vista de detalle.  
**Estado de esta especificación:** instrucciones para ejecutar; **no** supone que las modificaciones ya estén hechas.  
**Origen de las decisiones:** conversación con el propietario y revisión estática del código del repositorio; no se ha hecho una auditoría visual con una sesión real de la aplicación.

---

# 0. ORDEN EJECUTIVA — LEER ANTES DE HACER CAMBIOS

**Tu trabajo consiste en elevar `final-results.html` a la calidad visual y de uso de un dashboard profesional de investigación cuantitativa, manteniendo intacta la semántica y la evidencia del sistema existente.** La página sirve para consultar los registros de evaluaciones finales de estrategias, incluyendo resultados aprobados para demo, rechazados y positivos no concluyentes cuando consten, así como los análisis registrados a lo largo del proceso.

**Esta iteración NO es una migración a React.** El navegador puede entrar por el puerto Vite 5183, pero `http://localhost:5183/api/reports/final-results.html` corresponde a la interfaz independiente de informes bajo `frontend/report/final-results/`, servida mediante el proxy del API. **No rediseñar como objetivo principal** `frontend/src/pages/FinalResultsPage.tsx` ni `frontend/src/pages/FinalResultDetailPage.tsx` (pantalla React `/final-results`), y **no reemplazar** la página HTML por React, Next.js, Streamlit, una SPA nueva u otro runtime.

## 0.1 Restricciones innegociables

1. **NO modificar** cálculos, resultados, motores, backtester, generadores de estrategias, pruebas de robustez, optimización, Monte Carlo, walk-forward, criterios/gates, OOS, estados del pipeline ni reglas de aprobación/rechazo.
2. **NO modificar** el backend, contratos/API, rutas HTTP, base de datos, esquemas, persistencia, auditoría, modelos, firmas, hashes, recibos, fuentes ni la lógica que determina qué evidencia se considera válida.
3. **NO inventar, extrapolar ni recalcular** métricas, curvas, simulaciones, percentiles, score global, confianza, probabilidades o indicadores para mejorar la presentación. La UI solo muestra valores existentes y explícitamente vinculados a su origen.
4. **NO alterar** las identidades de estrategias, claves `source`/`candidate`, campañas, enlaces profundos, filtros, ni la separación entre fuentes operativas y pilotos aislados.
5. **NO convertir** una prueba no ejecutada, no alcanzada, inconclusa, no documentada o sin autenticación en «fallida» o «aprobada» por inferencia visual.
6. **NO equiparar** balance realizado con equity flotante. **NO concatenar** curvas IS y OOS como si fueran una sola cuenta real; cuando la base temporal, moneda o capital no permita una visualización conjunta, respetar los paneles separados existentes.
7. **NO instalar** bibliotecas pesadas, CDN, fuentes externas, trackers o servicios de terceros por motivos meramente estéticos. Mantener el JavaScript y los gráficos actualmente usados. Una dependencia nueva solo puede proponerse si el caso de uso y la compatibilidad están demostrados; en esta implementación, la preferencia es **cero dependencias nuevas**.
8. **NO tocar** flujos operativos para desplegar EAs, copiar paquetes demo, enviar órdenes, conectar terminales ni acciones que no pertenezcan a la lectura del informe.
9. **NO eliminar** métricas, advertencias, limitaciones, recibos, parámetros o JSON originales del producto: pueden reubicarse en secciones desplegables, pero deben seguir siendo íntegramente consultables.
10. **NO usar** datos de pruebas diferentes para comparar el «antes» y el «después» del diseño. Las cifras e identidades deben ser exactamente las mismas.

**Al terminar:** entregar un resumen de cambios por archivo, capturas comparativas, pruebas ejecutadas y sus resultados, limitaciones conocidas y confirmación explícita de que el backend y los motores permanecieron intactos.

---

# 1. SISTEMA REAL Y ARCHIVOS EN ALCANCE

## 1.1 Arquitectura existente, verificada en GitHub

El repositorio tiene dos interfaces distintas:

- **Operador React**: `frontend/src/`, servido normalmente en `http://localhost:5183/`. Tiene su propia ruta `/final-results`, catálogo tabular, detalle y dossier.
- **Informes independientes**: `frontend/report/`, con el catálogo y detalle **`final-results.html`** que es el objetivo de esta orden. Se sirve mediante la API y, desde Vite, por el prefijo `/api`.

La interfaz objetivo **ya** ofrece: catálogo con tarjetas por activo, filtros, mini-curvas; vista individual con veredicto, motivo, selectores OOS/IS/combinada, curvas de balance/drawdown, métricas, información de estrategia, optimización, sensibilidad, walk-forward, Monte Carlo, cobertura, procedencia y evidencia técnica.

Por tanto, el trabajo **no es rehacer el producto**, sino mejorar jerarquía, diseño, navegación, legibilidad de gráficos, densidad informativa y coherencia visual sin cambiar los datos.

## 1.2 Archivos principales autorizados

| Prioridad | Archivo | Responsabilidad visual prevista |
|---|---|---|
| P0 | `frontend/report/final-results/page.css` | Sistema visual, composición, tipografía, espaciado, estados, gráficos y responsive |
| P0 | `frontend/report/final-results/page.js` | Composición del catálogo y la ficha: cabecera, veredicto, jerarquía, tarjetas y navegación |
| P0 | `frontend/report/final-results/index.html` | Estructura base, landmarks, controles y semántica de catálogo |
| P1 | `frontend/report/final-results/presentation.mjs` | Presentación de optimización, sensibilidad, walk-forward, Monte Carlo, reglas, parámetros y recorrido |
| P1, solo si es imprescindible | `frontend/report/final-results/charts.mjs` | Interacciones y estilo del balance/drawdown, sin tocar muestras, ejes de significado ni transformaciones de datos |
| P1, si afecta al catálogo | `frontend/report/final-results/catalogue.mjs` | Comportamiento de mini-curvas y clic de tarjeta sin romper navegación |
| P1, por validación | `frontend/report/final-results/*.test.mjs`, `*.test.js`; `frontend/e2e/final-results-report.spec.ts` | Aserciones y pruebas de regresión del informe |
| P1, si se requiere documentar | `frontend/report/README.md` u otro documento en el área de informes | Explicar las decisiones de presentación, sin cambiar contratos |

**Archivos auxiliares que se deben inspeccionar antes de editar y preferentemente preservar:** `helpers.mjs`, `format.mjs`, `comparability.mjs`, `narrative.mjs`, `theme.js`, `vendor-lightweight-charts.mjs`. Sus funciones cubren contratos sensibles de navegación, formatos, comparabilidad, interpretación, temas y gráficos. No reescribirlos por estilo.

**Fuera de alcance:** `backend/`, `scripts/` del pipeline, `config/`, `strategies/`, contratos HTTP, artefactos persistidos, rutas de la app React y la generación de EA. Las pruebas de backend pueden **ejecutarse** como regresión, pero sus implementaciones y criterios no pueden modificarse.

## 1.3 Particularidad de empaquetado que NO debes confundir

- Los **informes de etapa generados** por los renderizadores de `frontend/report/` tienen un contrato de artefactos autocontenidos; sus archivos se incrustan en el HTML emitido y deben conservar su capacidad de apertura histórica fuera del servidor.
- La pantalla concreta **`final-results.html`** está basada en `frontend/report/final-results/index.html`, con `page.js` como módulo ES, hojas de estilo y recursos locales del subdirectorio `final-results/`; el catálogo usa API para leer resultados. **No afirmar ni exigir que esta página dinámica no pueda hacer `fetch`**: ya lo hace. No romper sus rutas ni su mecanismo de carga.
- El repositorio tiene reglas estrictas de CSP, provenance, integridad de curvas y ausencia de llamadas externas. Mantenerlas. **No mezclar** el diseño del catálogo dinámico con los HTML de etapa autocontenidos.

---

# 2. QUÉ DEBE COMUNICAR LA PANTALLA EN 10 SEGUNDOS

El operador debe poder contestar, en este orden:

1. **¿Qué estrategia estoy viendo?** Nombre identificable, símbolo, temporalidad, fuente/campaña y fecha registrada.
2. **¿Cuál fue el veredicto exacto?** Aprobada para demo, rechazada, positiva no concluyente u otro estado documentado; nunca inferido.
3. **¿Por qué?** Motivo registrado de la decisión y alertas de evidencia importantes, con el texto original íntegro accesible.
4. **¿En qué etapas hay evidencia?** Etapas ejecutadas, estado de cada una, y cuáles no se alcanzaron/no están disponibles.
5. **¿Cómo se comportó económicamente?** Balance, drawdown, beneficio, PF, rendimiento/DD, operaciones, ventanas y moneda **con ámbito IS/OOS inequívoco**.
6. **¿Qué dicen las pruebas de robustez?** Visualización de optimización, sensibilidad, walk-forward y Monte Carlo, sin falsos resúmenes ni estadística nueva.
7. **¿Qué puedo auditar?** Parámetros, recibos, límites, fuentes, definiciones y JSON originales, sin interferir con la lectura principal.

**Principio UX:** primero comprensión y comparación; después análisis detallado; finalmente trazabilidad técnica. No ocultar advertencias críticas en acordeones.

---

# 3. DIRECCIÓN DE DISEÑO

## 3.1 Identidad visual

**Estilo recomendado:** _Quant Research Terminal_ — interfaz profesional de investigación cuantitativa, de alta densidad útil, elegante y sobria. No estética de casino, app de apuestas, «dashboard cripto» saturado ni efecto de «señales de compra».

- Mantener **tema oscuro y claro** funcionales, guardado de preferencia y selección inicial conforme a `theme.js`.
- Usar el sistema cromático existente (`--ground`, `--paper`, `--surface`, `--heading`, `--text`, `--muted`, `--line`, `--balance`, `--comparison`, `--drawdown`, `--green`, `--red`, `--warning`, etc.) como punto de partida.
- Tipografía legible de sistema y números tabulares; jerarquía clara: título > veredicto > KPI > título de prueba > texto/nota > evidencia técnica.
- Colores reservados para significado respaldado: estados, riesgo y series. **No** pintar verde simplemente porque una cifra es positiva si una métrica de riesgo implica que mayor es peor.
- Márgenes y bordes compactos, paneles sin sombras excesivas; eliminar huecos muertos, duplicación visual de títulos y microtextos ilegibles.
- Encabezados y leyendas comprensibles en **español** en esta página; conservar códigos técnicos cuando den trazabilidad, pero no como único lenguaje del resumen.
- Contraste mínimo WCAG AA en texto normal (4.5:1), grande (3:1) y controles/objetos informativos (3:1 donde corresponda). Estado expresado también por texto/iconografía/forma, no solo color.

## 3.2 Variantes visuales antes del cierre

Diseñar con **la misma fixture real/persistida** dos alternativas de composición:

- **Variante A — Research Terminal (recomendada):** navegación por secciones, resumen ejecutivo compacto, KPI horizontales, gráfico grande y laboratorios analíticos en tarjetas expansibles.
- **Variante B — Analytical Report:** estética de informe más editorial, columna de conclusiones a la izquierda y evidencias/gráficos a la derecha, manteniendo la misma jerarquía y todas las cifras.

Crear capturas comparables de **ambas** sobre idéntico dato y viewport. Si no existe una decisión explícita de diseño del propietario, implementar **A** como versión candidata principal y conservar **B solo como comparación de prototipo**, sin mantener una opción de tema/diseño permanente ni duplicar rutas públicas o lógica de datos. No introducir un selector ficticio de una sola opción. Esta comparación es visual: no implica escoger por rentabilidad.

## 3.3 Layout de referencia (no es un DOM obligatorio)

```text
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ RTB · Resultados finales                [Buscar...] [Activo] [TF] [Veredicto] [Tema]       │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ CATÁLOGO: [Total] [Aprobadas] [Rechazadas] [otros registrados, si existen]               │
│ [Tarjeta estrategia]  [Tarjeta estrategia] ... cada una con mini balance OOS y contexto   │
└──────────────────────────────────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ ← Volver a resultados    Estrategia / Símbolo / Timeframe         [VEREDICTO REGISTRADO]  │
│ Fuente · Campaña · Fecha · Autenticación disponible               Motivo de la decisión   │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ RECORRIDO DE EVIDENCIA: [IS]─[OPT]─[WF]─[SENS]─[MC]─[M4]─[OOS] (según etapas registradas) │
│                               [avisos críticos visibles]                               │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ [Neto OOS] [PF OOS] [Neto/DD OOS] [DD max] [Operaciones documentadas]                     │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ Balance realizado / Drawdown    [ OOS final | IS seleccionado | Comparación ]             │
│ ┌───────────────────────────────────────────────────────┐  Contexto/ventana/divisa        │
│ │                  GRÁFICO ACTUAL AMPLIADO               │  Evidencia/limitación          │
│ └───────────────────────────────────────────────────────┘  No mezclar cuentas             │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ RESULTADOS POR PRUEBA: Optimización · Sensibilidad · Walk-forward · Monte Carlo          │
│ [resumen respaldado] [visualización principal] [detalle/documentos desplegables]         │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ Reglas y parámetros efectivos/documentados/seleccionados (procedencia explícita)         │
│ Evidencia técnica, versiones, hashes, limitaciones, JSON y recibos íntegros               │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

**No usar números ficticios ni colorear «pasado» una etapa que no lo indica su evidencia.** El esquema es distribución, no una simulación de resultados.

---

# 4. CAMBIOS FUNCIONALES DE PRESENTACIÓN — CATÁLOGO

**Objetivo específico:** que el operador compare estrategias finales sin abrir cada una, sin confundir una tarjeta con evidencia de aprobación de cualquier otra fuente.

### FR-CAT-01 — Cabecera y contexto

- Mantener `Resultados finales` y una descripción corta: «Evaluaciones finales registradas para decisión de demo».
- Presentar contadores persistidos: total, aprobadas, rechazadas. Mostrar otros estados solo si están expresamente soportados por el catálogo: **no deducir un cuarto contador a partir de diferencias**.
- Cobertura de fuentes visible cuando es parcial; fuentes sin disponibilidad no deben desaparecer silenciosamente.
- Mantener vínculo al mapa del pipeline. Presentarlo como **mapa explicativo**, no como evidencia ejecutada de una estrategia.

### FR-CAT-02 — Filtros

- Conservar filtros y comportamiento de URL existentes: búsqueda, activo, temporalidad y veredicto, con botones aplicar/limpiar. Añadir campaña/fuente solo si la API ya dispone de datos y no requiere cambiar contrato; si no, dejarlo como mejora futura.
- Mostrar estado sin resultados, carga, error/reintento y cobertura incompleta sin confundirlos.
- Mantener cantidad de resultados y «Cargar más», sin duplicación de tarjetas ni pérdida de filtro.
- Navegación accesible por teclado y foco preservado tras carga incremental; no hacer que un clic dentro de un gráfico/disclosure abra la tarjeta inadvertidamente.

### FR-CAT-03 — Tarjetas comparables

En cada tarjeta, priorizar:

1. Estrategia, símbolo/timeframe y estado documentado (texto + color).
2. Métricas OOS **que el endpoint realmente aporte**: beneficio neto, beneficio/DD, DD monetario y % asociado, y las poblaciones de operaciones que el registro distinga.
3. Mini-curva de **balance realizado OOS** únicamente cuando `mini_series.available` y sus muestras existan.
4. Fecha/fuente y enlace claro **Ver informe**.

Mejorar la rejilla en escritorio, evitar tarjetas de alturas arbitrariamente dispares y quitar el peso visual de metadatos técnicos repetidos. El recuento de «aperturas con evidencia de ciclo» **no es** intercambiable con «operaciones documentadas / deals», de modo que deben mantener sus etiquetas exactas.

### FR-CAT-04 — Comportamiento de tarjetas

- Orden/agrupamiento por activo actual no debe cambiar de significado.
- Si se implementa una vista de tabla compacta alternativa, debe derivarse **exactamente del mismo payload**, preservar estados, enlaces y fuente, y requerir un control real que cambie vista. **Opcional**: preferir concentrar el esfuerzo en mejorar las tarjetas existentes si hay riesgo de duplicación.
- Fecha, dinero, separadores decimales y moneda deben continuar usando funciones de formato existentes. **Nunca** asumir USD por el activo, por el nombre o por una cuenta de referencia distinta.

**Aceptación CAT:** al comparar tarjetas antes/después con la misma respuesta API, se conservan valor exacto, categoría de fuente, veredicto, identificadores, orden semántico y URL.

---

# 5. CAMBIOS FUNCIONALES DE PRESENTACIÓN — INFORME INDIVIDUAL

## FR-DET-01 — Cabecera de decisión

Arriba del todo, en un panel limpio:

- Nombre legible y enlace de retorno al catálogo **conservando filtros/querystring**.
- Símbolo, timeframe, fecha, fuente y campaña (solo cuando disponibles).
- Veredicto persistido muy visible, pero **no como señal de inversión**.
- **Motivo registrado** íntegro en bloque legible; si falta, «Motivo no documentado» o texto vigente, nunca un motivo reconstruido.
- Advertencias por OOS previamente explorado/contaminado, cobertura o integridad con alto nivel de visibilidad y texto claro.

**Semántica de decisión:** `approved`, `rejected`, `positive_inconclusive` y no documentado son **cuatro lecturas visualmente diferentes**. `positive_inconclusive` nunca debe representarse como aprobado ni forzarse a rechazado. «Aprobada para demo» indica el veredicto del proceso, **no la garantía de rentabilidad ni una recomendación de inversión**.

## FR-DET-02 — Resumen visual de recorrido del pipeline

Insertar después del veredicto un **resumen compacto de etapas**, con nombre, estado **registrado** y posibilidad de navegar al detalle existente.

- Etapas posibles respaldadas por la presentación actual: IS exploratorio M1, optimización, sensibilidad, walk-forward clásico, walk-forward con reoptimización (solo si consta), Monte Carlo, revalidación IS M4 autenticada cuando corresponda, OOS final, y verificaciones de ejecución/recibos como evidencia de procedencia (no confundir con un gate económico adicional).
- **No inventar un orden obligatorio nuevo** si el pipeline real/`journey` difiere; preservar el orden registrado y las distinciones del código.
- No inferir `passed/failed` por la ausencia de otra etapa ni por signo de una métrica.
- Cuando el registro no permita determinar estado, mostrar «Estado no documentado», «No ejecutada / no alcanzada» o la descripción ya existente que corresponda.
- Si un rechazo ocurrió antes del OOS, **no mostrar el OOS como fallido**: explicitar etapa no alcanzada.
- El componente visual NO debe ejecutar lógica de gates; reutilizar estados/textos persistidos.
- Evitar «score de robustez 93%» u otra agregación no proporcionada y no validada por el backend.

**Aceptación DET-02:** cada estado del resumen se puede rastrear a un campo de entrada ya existente; ninguna etapa «verde» por mera presencia de resultados positivos.

## FR-DET-03 — KPI principales por fase

Mostrar un resumen OOS al entrar al informe, con métricas **cuando estén disponibles**:

- Beneficio neto.
- Factor de beneficio (PF).
- Beneficio/Drawdown monetario máximo.
- DD monetario máximo y su porcentaje asociado.
- Operaciones documentadas y/o aperturas con ciclo documentado, con denominaciones distintas.
- Contexto: fase **OOS final**, divisa respaldada, ventana y autenticación/procedencia.

Si la pantalla está en **IS**, cambiar encabezados de fase y tomar solo los números de **ese IS**; en **Combinada**, presentar dos grupos de KPI independientes, no totalizarlos. Conservar `primarySummaryCards`, `admittedSummary`, `documentedOperationTile`, el estatus de medición y las tablas completas detrás de una sección consultable.

**Importante:** que una métrica sea `0` no equivale a que esté ausente; `null`, `available:false`, `NaN` y malformados deben seguir los comportamientos de ausencia actuales. Mantener la semántica de la población a la que pertenece cada cálculo.

## FR-DET-04 — Gráfico principal IS/OOS

El gráfico de balance y drawdown ya existe mediante `charts.mjs`, `renderRunChart`, `renderCombinedChart` y Lightweight Charts vendorizado. **No reemplazar la biblioteca por defecto**. Mejorarlo con:

- Área visual protagonista en escritorio, sin paneles laterales excesivamente anchos.
- Cabecera compacta con selector `OOS final` / `IS seleccionado` / `Vista del período (IS + OOS)`.
- Leyendas por fase, fecha, capital, divisa, base de tiempo; estética clara para drawdown.
- Tooltips legibles con puntero/touch/teclado, sin flotación fuera del viewport ni cubrir datos de manera persistente.
- Zoom, reajuste y estados existentes preservados; no agregar interacciones que provoquen cambio de cifras.
- En móvil, permitir scroll local del gráfico cuando corresponda, manteniendo textos legibles; nunca overflow horizontal del documento.
- Sin series de equity flotante ni extrapolaciones de puntos faltantes.
- Si IS/OOS no son comparables en moneda/reloj/capital, mantener **dos gráficos separados**; si son comparables, cualquier visualización en un marco temporal común debe seguir aclarando que **no representa una cuenta continua**.
- Preservar el marcador de inicio OOS y las líneas base que hoy acompañan el gráfico.
- Si faltan muestras, mostrar «Curva no disponible» y la causa documentada. **No generar sparkline sintética con net profit.**

**Aceptación DET-04:** para los mismos `balance.samples`, la serie conserva valores, orden, extremos, períodos, leyendas, unidades, relación de drawdown y límites de comparabilidad. Solo cambia la apariencia/interacción, no el significado.

## FR-DET-05 — Ejecuciones documentadas

Mantener las tarjetas/roles actuales: IS exploratorio M1, IS seleccionado / M4 revalidado y OOS final; los roles están diferenciados.

- Transformar las tarjetas en resúmenes comparables con ventana, estado de autenticación, neto y población de operaciones.
- Las curvas de IS histórico documentado y M4 autenticado no deben fundirse ni sustituirse.
- Parámetros pedidos, efectivos y elegidos deben conservar su origen y distinción.
- Cuando una fase no esté disponible, mostrar información de ausencia; nunca un KPI cero por defecto.
- El detalle completo de snapshots y métricas debe seguir accesible en su acordeón y sin recortes.

---

# 6. CAMBIOS VISUALES POR MÓDULO ANALÍTICO

## FR-ANA-01 — Optimización: superficie de parámetros

**Mantener el contrato actual de `presentation.mjs` (`optimization`).**

- Si hay **dos** parámetros realmente variables: mantener el heatmap bidimensional; mejorar tamaños de celda, jerarquía, escala, contraste, etiquetas de ejes, lectura de tooltip y selección del punto ganador.
- Si hay una dimensión, ninguna o varias dimensiones: mantener una vista adaptada de puntos/listado con información legible. **No fabricar un heatmap 2D de dimensiones que no existen.**
- Identificar de forma diferenciada: `scored`, `excluded`, `unscored`, `unmeasured` y `selected`. La celda excluida no equivale automáticamente a gate fallido.
- El vínculo punto/métrica por identificador único, manejo de duplicados y `best_index` por posición debe conservarse. No unir registros por posición cuando el contrato requiere identidad.
- Para una optimización «objective-only», mostrar puntuación y parámetros, **no inferir net profit, drawdown u operaciones ausentes**.
- El mapa debe mostrar el valor original del objetivo (incluyendo cero válido), y la leyenda debe diferenciar objetivo de beneficio monetario.
- Preservar navegación de teclado con flechas, Home/End, foco y atributos accesibles existentes.
- Mejorar el desplegable del conjunto de puntos y el resumen de pasadas de optimización, pero **sin nueva selección de ganadores**.

**Criterio:** que el usuario identifique la configuración seleccionada y si los resultados forman una región estable *visualmente*, sin añadir una conclusión computada nueva.

## FR-ANA-02 — Sensibilidad: base vs. perturbaciones

**Mantener `sensitivity()` y sus columnas de procedencia.**

- Priorizar un gráfico legible de la variación **medida** de beneficio/otra métrica disponible frente a la base.
- Mostrar claramente la configuración base (solo cuando haya una base única con `offset: 0`), puntos perturbados, parámetros que cambiaron y fracción robusta persistida.
- **El offset se muestra como desplazamiento declarado, NO porcentaje inferido.**
- Barras positivas/negativas centradas en cero cuando sea la misma escala/medida y corresponda; leyenda siempre precisa. No cambiar el signo de degradación, ni invertir su lectura en una posible escala de riesgo.
- Conservar la tabla detallada con columnas reales de parámetros, profit factor, esperanza matemática, DD, operaciones, vínculos, índices y motivos de indisponibilidad.
- Tabla horizontal desplazable y ordenable accesiblemente; **no** suponer que una fila sin métrica vale cero.
- Los puntos con identidad ambigua o no vinculados deben conservar su estado y explicación.

## FR-ANA-03 — Walk-forward: secuencia cronológica

**Mantener `walkForward()` y la distinción entre walk-forward clásico y con reoptimización.**

- Dibujar barras o paneles por ventana **en orden temporal real**. No reordenar las ventanas por beneficio ni por clasificación de desempeño.
- Mostrar ventana, resultado registrado, fracción rentable, mayor contribución y veredicto cuando estén presentes.
- Diferenciar en la etiqueta «clásico» de «reoptimización real»; si no existe registro de reoptimización por ventana, declararlo sin interpretaciones.
- Idealmente mostrar un encabezado de «ventanas» seguido de una serie de barras con valores y período; habilitar detalle de cada ventana cuando los datos existentes lo permitan.
- No crear nuevas medidas de «eficiencia WF» si no están guardadas.

## FR-ANA-04 — Monte Carlo: riesgo y percentiles

**Mantener `monteCarlo()`, `monteCarloDistribution()`, `mcLadder()` y sus datos persistidos.**

- Mejorar visualmente las **escalas de percentiles** y comparaciones de secuencia original frente a valores simulados. Los niveles, marcadores y lecturas numéricas deben provenir exactamente de los registros almacenados.
- Organizar claramente: distribución de métricas, drawdown, beneficio, rachas, expectativa por operación, riesgo de ruina, política de riesgo congelada y estrés de costos.
- Mostrar el número de simulaciones configuradas/evaluadas y datos no disponibles conforme al registro; no presentar percentiles como garantías futuras.
- Respetar la distinción entre riesgo de ruina **control aplicado** frente a frecuencia **descriptiva** cuando la política no impone límite.
- No interpretar los percentiles de columnas diferentes como una única trayectoria de simulación.
- No introducir histogramas, conos de equity ni bandas de confianza si la fuente del informe HTML solo conserva **cuantiles agregados**. El gráfico de abanico de Monte Carlo que existe en **React** usa un artefacto persistido separado: su existencia **no** autoriza sintetizar trayectorias en `final-results.html`.
- Si faltan las distribuciones en históricos, conservar la nota «no registrada; no se recalcula al mostrar».
- No cambiar significado de P90/P95 ni umbrales de política congelada.

## FR-ANA-05 — Comprensión de la estrategia y parámetros

- Mantener las descripciones de cuándo entra, cuándo sale y cómo controla riesgo derivadas del diseño **cuando se haya verificado la traducción**.
- Si una regla no tiene traducción validada, mostrar el texto de reserva y permitir abrir la regla original; **no deducir lógica de trading del nombre de la estrategia**.
- Hacer más agradable la tabla de parámetros, con secciones agrupadas visualmente y nombres humanos ya existentes.
- Diferenciar parámetros del OOS **efectivos autenticados**, parámetros **registrados** o configuración **elegida en optimización**. Nunca presentarlos como el mismo grado de evidencia.
- Conservar la descripción de riesgo y sus límites, sin cambiar decisiones de sizing.

## FR-ANA-06 — Evidencia técnica y limitaciones

- Presentar en un panel «Evidencia y trazabilidad», por defecto compacto, con secciones desplegables para hashes, receipts, JSON, identidades, snapshots y definiciones completas.
- **Excepción:** alertas críticas (OOS contaminado/explorado, integridad no verificada, ausencia de evidencia decisiva, veredicto inconcluso, incompatibilidad de fuente) **deben permanecer visibles en el resumen**, aunque su detalle completo sea desplegable.
- Preservar el texto original del motivo, cobertura y origen. No omitir filas técnicas ni truncar el contenido completo en los detalles.
- No presentar `available:false` como medición cero ni usar estilo verde para evidencia no autenticada.

---

# 7. NAVEGACIÓN, INTERACCIÓN Y ESTADOS

## FR-UX-01 — Arquitectura de información

El informe individual debe ofrecer navegación clara a:

1. **Resumen y veredicto** (nuevo bloque de orientación).
2. **Balance IS/OOS**.
3. **Ejecuciones documentadas**.
4. **Análisis de robustez** (optimización / sensibilidad / walk-forward / Monte Carlo).
5. **Estrategia y parámetros**.
6. **Evidencia y limitaciones**.

Se pueden usar anclas y tabs/accordions, **siempre** manteniendo enlaces profundos existentes (`#resultado`, `#ejecuciones`, `#como-opera`, `#recorrido`, `#evidencia`) y el comportamiento de navegación/retorno con filtros intacto. Si se renombran etiquetas visibles, **no cambiar IDs** sin una compatibilidad demostrada por tests.

## FR-UX-02 — Qué abrir por defecto

- Al entrar: veredicto, motivo, advertencias y primeras cifras OOS visibles **sin clics**.
- El gráfico principal debe verse temprano en el scroll.
- Visualizaciones analíticas disponibles tras un resumen compacto; sus tablas técnicas se pueden desplegar.
- Acordeones de raw evidence cerrados por defecto.
- Un rechazo temprano no debe mostrar grandes bloques vacíos con apariencia de ensayos «fallidos»; conservar nota explicativa de no ejecución.

## FR-UX-03 — Estados de la interfaz

Implementar/retener una representación explícita y accesible para:

| Estado de datos o decisión | Presentación esperada | Prohibido |
|---|---|---|
| Aprobado para demo | Estado favorable **solo** según veredicto persistido | «Rentabilidad garantizada» |
| Rechazado | Estado de decisión negativa y su motivo registrado | Asumir que el OOS falló si no se ejecutó |
| Positivo no concluyente | Advertencia neutral/ámbar, etiqueta inequívoca | Convertirlo en aprobado o rechazado |
| Estado desconocido/no documentado | Texto neutro «No documentado» | Inferir por resultado neto |
| Etapa no alcanzada | «No ejecutada / no alcanzada» y contexto | Pintar «Falló» |
| Etapa ejecutada pero inconclusa | «Inconclusa» y evidencia | Pintar «Aprobó» |
| Métrica nula/no medible | Guion/explicación/unidad cuando proceda | Mostrar 0 |
| Métrica válida igual a cero | Mostrar **0** con su unidad | Mostrar guion |
| Curva no disponible | Nota y motivo; sin gráfico sintético | Dibujar curva inferida |
| Fuente parcialmente inaccesible | Cobertura parcial visible | Silenciar fuente perdida |
| Histórico documentado sin autenticación | Etiqueta explícita | Atribuir autenticación M4 |
| OOS contaminado/explorado | Aviso destacado | Diluir la advertencia en raw JSON |

## FR-UX-04 — Responsive

Verificar **320, 390, 768, 1024, 1440 y 1920 px**; tema claro y oscuro.

- **320–390:** una columna, KPI adaptados (2 columnas si legible, si no 1), controles grandes táctiles, paneles desplazables localmente y etiquetas visibles.
- **768:** composición intermedia de dos columnas donde quepa sin comprimir gráfico o leyendas.
- **1024–1920:** máximo aprovechamiento de espacio de trabajo, curva principal dominante y lectura lateral compacta; evitar grandes huecos y texto lineal excesivamente ancho.
- **Nunca** scroll horizontal de toda la página por un `table`, SVG, fórmula, identificador, nombre largo o tooltip; scroll dentro del panel si corresponde.
- No fijar las gráficas en alturas que hagan ilegibles los ejes o tapen la serie al cambiar tamaño.

## FR-UX-05 — Accesibilidad y tema

- Teclado, orden lógico de tabulación, focus visible, `aria-pressed` en selector de vista, labels/roles en controles y tablas.
- Contraste de texto y gráficos comprobado para light/dark; no depender del color como único diferenciador de series/estados (línea continua/punteada, formas y etiquetas).
- Respetar `prefers-reduced-motion`, `forced-colors` y guardado de tema; evitar flash de tema incorrecto.
- No alterar el comportamiento de navegación con clics dentro de gráficos o revelaciones técnicas.
- Los gráficos deben tener título/leyenda y texto de contexto suficiente para quien no pueda leer visualmente el trazo.

---

# 8. CONTRATOS DE INTEGRIDAD ESTADÍSTICA Y DE FUENTE

**El diseñador no es el motor de investigación.** Debe preservar estas reglas observadas en el código y documentadas en tests:

- `summaryMeasured(value, status)` distingue valor medido y no disponible: la condición de disponibilidad manda.
- No inferir divisa a partir de `XAUUSD`, `EURUSD` u otro símbolo; respetar `runCurrency`, `evidencedAccountCurrency` y procedencia.
- Respetar ventana, reloj, población de operaciones y capital; las unidades deben quedar cerca de la cifra.
- `selected_is`, `selected_model4_is` y `final_oos` son ejecuciones distintas, no una cartera continua.
- `historical_reported_oos` y `final_oos` no se reemplazan mutuamente.
- Las tablas de optimización solo enlazan puntuaciones y métricas cuando las identidades lo permiten. Mantener distinción `objectiveOnly`, score válido 0, point missing, excluded y duplicate.
- Sensibilidad: base real única, offset declarado, cambio de parámetros visible y filas sin evidencia neutrales.
- Walk-forward: orden de ventanas, no orden por resultado; clásico ≠ reoptimización.
- Monte Carlo: niveles registrados solamente; no trayectorias nuevas, histogramas falsos, pseudo-percentiles ni cambios de umbrales.
- Riesgo de ruina y estrés de costos: criterio aplicado ≠ estadística descriptiva.
- Estados de autenticación: «modelo no autenticado», «recibo autenticado M4», «histórico vinculado por identidad» deben seguir distinguibles.
- `source.id` diferencia base operativa y pilotos confinados; al navegar no usar por error el dossier operacional para un candidato de piloto.
- `OOS_IS_CONTAMINATED` debe permanecer como advertencia visible.
- Todo valor mostrado debe ser trazable al payload, no a una heurística añadida para embellecer.

**Comprobación exigida:** comparar instantáneas semánticas de DOM antes y después (valores, textos críticos, estados, hrefs, identificadores, filas/estados de puntos), no solo capturas de pantalla.

---

# 9. PLAN DE EJECUCIÓN DEL AGENTE — INCREMENTAL, REVERSIBLE

## Fase 0 — Inventario y línea base (obligatoria)

1. Abrir el repositorio y revisar rama/estado de trabajo actual; no sobrescribir cambios ajenos.
2. Leer íntegramente: `frontend/report/README.md`, `frontend/report/final-results/{index.html,page.js,page.css,presentation.mjs,charts.mjs,catalogue.mjs,helpers.mjs,theme.js}` y tests de estas piezas.
3. Identificar los puntos exactos de entrada de catálogo y detalle, fetch, cambio de ruta, render del selector IS/OOS, gráficos y evidencias.
4. Arrancar el entorno con el **procedimiento oficial** si el usuario dispone de sus datos locales. El README indica `scripts/dev.py` como lanzador y puertos Vite 5183, API 8010. No simular disponibilidad del backend.
5. Capturar **antes**: catálogo, detalle de aprobado, detalle rechazado, positivo inconcluso si está disponible, vista IS, vista OOS, vista combinada, heatmap, sensibilidad, WF, MC, panel técnico; tema claro/oscuro, escritorio/móvil.
6. Construir o reutilizar fixture inmutable existente y registrar sus condiciones; **nunca usar datos nuevos para hacer que el diseño parezca mejor**.
7. Identificar pruebas que fijan contenido/DOM, semántica y geometría. Documentar qué aserciones deberán mantenerse y cuáles solo pueden actualizarse por una reestructuración semánticamente equivalente.

**Salida F0:** capturas de línea base, fixture identificada y checklist de invariantes firmado por la propia revisión.

## Fase 1 — Sistema de diseño y catálogo (P0)

1. Consolidar tokens/overrides de `page.css` en torno a un sistema coherente, preservando los tokens de temas.
2. Mejorar header, contadores, filtros, rejilla, tamaños de tarjeta, mini-curvas y estados vacío/error.
3. Conservar fuente, fecha, criterio y enlace; no perder navegación ni consulta por URL.
4. Ejecutar pruebas de catálogo y responsive en ambos temas.

**Salida F1:** catálogo visualmente refinado, datos/URL idénticos y pruebas verdes.

## Fase 2 — Detalle ejecutivo y balance/drawdown (P0)

1. Añadir cabecera de decisión, motivo visible, resumen de etapas respaldadas y KPI OOS de primera lectura.
2. Reorganizar secciones existentes para que la curva sea prioritaria.
3. Refinar `charts.mjs` **solo cuando CSS/composición no basten**; no cambiar la transformación de datos.
4. Mantener modos IS/OOS/combinado, comparación segura y estados de curvas ausentes.
5. Revisar navegación por anclas, retorno, accesibilidad, enfoque móvil.

**Salida F2:** ficha inteligible en segundos, sin pérdida de contratos de ejecución y comparabilidad.

## Fase 3 — Laboratorios de pruebas (P1)

1. Optimización: realzar heatmap y punto seleccionado; preservar estados y accesibilidad.
2. Sensibilidad: jerarquía de base/variantes, barras y tabla completa con parámetros.
3. Walk-forward: lectura cronológica por ventanas y distinción entre métodos.
4. Monte Carlo: mejorar escalas de percentiles, distribuciones y estrés, sin fabricar trayectorias.
5. Estrategia: presentación de reglas y parámetros por procedencia.
6. Evidencia: reubicar tablas técnicas y JSON en disclosures accesibles; dejar avisos críticos visibles.

**Salida F3:** lectura visual significativamente mejor con el mismo contenido estadístico y de trazabilidad.

## Fase 4 — Verificación de regresión y comparación visual (P0)

1. Ejecutar unit tests y e2e pertinentes, contrastar fallos contra línea base, corregir regresiones.
2. Repetir capturas **después** con idénticas fixtures, zoom, viewport y tema.
3. Comparar alternativas visuales A/B antes de consolidar; seleccionar A si no hay decisión expresa.
4. Validar todas las dimensiones responsive y accesibilidad automatizada + teclado/manual donde sea posible.
5. Comprobar la generación/servicio del informe vía `/api/reports/final-results.html` y vía API 8010; el proxy **no** es una ruta de React.
6. Confirmar un diff limitado a archivos del frontend autorizado y tests/documentación relacionada.

**Salida F4:** pruebas, imágenes antes/después, explicación de cambios y verificación de límites.

**Regla de ejecución:** trabajar en cambios pequeños y reversibles, no hacer refactor masivo de la aplicación ni una reescritura de funcionalidad para ajustar los estilos. Si un «mejor» gráfico exige datos adicionales o cambiar el backend, **no implementarlo** en este encargo: documentar la propuesta como fuera de alcance.

---

# 10. MATRIZ DE PRUEBAS Y CRITERIOS DE ACEPTACIÓN

## 10.1 Pruebas ya existentes que el agente debe preservar y ejecutar

Desde `frontend/`, según los scripts actuales (`package.json`):

```bash
npm ci
npm run lint
npm test
npm run build
```

Pruebas Playwright (usar la configuración oficial, no inventar URL/fixture):

```bash
npx playwright test e2e/final-results-layout.spec.ts
```

El repositorio incluye además `frontend/playwright.final-results.config.ts`, que **requiere** las variables `RTB_FINAL_RESULTS_BASE_URL` y `RTB_FINAL_RESULTS_EVIDENCE_DIR` y un API aislado arrancado por separado. No ejecutar ese E2E sin satisfacer explícitamente sus prerequisitos ni señalarlo falsamente como aprobado:

```bash
npx playwright test -c playwright.final-results.config.ts
```

El entorno puede requerir instalar binarios de navegador/dependencias: documentar las limitaciones sin alterar código de producto. No ejecutar pipelines profesionales reales ni consumir el OOS por motivos de testing visual; usar fixtures o evidencias ya registradas.

**Ficheros de tests prioritarios a estudiar y mantener:**

- `frontend/report/final-results/page.test.mjs`
- `frontend/report/final-results/presentation.test.mjs`
- `frontend/report/final-results/refinement.test.mjs`
- `frontend/report/final-results/charts.test.mjs`
- `frontend/report/final-results/comparability.test.mjs`
- `frontend/report/final-results/heatmap.test.mjs`
- `frontend/report/final-results/palette.test.mjs`
- `frontend/report/final-results/theme.test.mjs`
- `frontend/e2e/final-results-report.spec.ts`
- `frontend/e2e/final-results-layout.spec.ts`
- `frontend/e2e/results-interpretation.spec.ts`

Los tests son una base, **no** licencia para corregir una regresión cambiando el test para que se adapte a un cálculo erróneo. Adaptar selectores solo si cambió la composición HTML sin alterar su significado. Los tests de regresión de gates de backend se pueden ejecutar de manera solo-lectura si el entorno lo permite, sin modificarlos.

## 10.2 Matriz obligatoria de comprobaciones

| ID | Escenario | Resultado exigido |
|---|---|---|
| QA-01 | Aprobado | Texto exacto de veredicto/motivo; no prometer ganancia |
| QA-02 | Rechazado antes de OOS | OOS no aparece como fallo ejecutado |
| QA-03 | Positivo no concluyente | No se pinta como aprobado ni rechazado |
| QA-04 | Valor numérico `0` válido | Se muestra 0, no «No disponible» |
| QA-05 | Valor `null`/no medible | Se muestra ausencia y motivo, no 0 |
| QA-06 | Fuente piloto | ID de fuente preservado; no usar datos de fuente operativa |
| QA-07 | Fuente indisponible | Cobertura parcial visible |
| QA-08 | OOS explorado/contaminado | Advertencia prominente, no solo en JSON |
| QA-09 | IS y OOS comparables | Marcador/separación y nota «no cuenta continua» |
| QA-10 | IS y OOS no comparables | Paneles separados; no mezclar escalas |
| QA-11 | Curva no disponible | No generar puntos, rellenos ni sparkline inferida |
| QA-12 | Autenticación histórica vs. M4 | Distinción textual y visual inequívoca |
| QA-13 | Optimización 2D | Heatmap legible, estado y punto seleccionado conservados |
| QA-14 | Optimización 1D/0D/multidimensional | Listado válido; sin heatmap fabricado |
| QA-15 | Optimización objective-only | No se muestran finanzas no registradas |
| QA-16 | Sensibilidad sin base única | No se inventan diferencias porcentuales |
| QA-17 | Walk-forward | Orden real de ventanas conservado |
| QA-18 | MC agregado | Percentiles originales exactos, sin histogramas/conos falsos |
| QA-19 | MC sin distribución histórica | Nota explícita; sin recálculo |
| QA-20 | Política de ruina no aplicada | «Descriptivo» distinto de «control aplicado» |
| QA-21 | Clic en tarjeta / mini-chart / disclosure | Navegación correcta sin clics accidentales |
| QA-22 | Retorno con filtros / enlaces | Query preservada, anclas funcionan y no refetch innecesario |
| QA-23 | Tema dark/light guardado | Selección y contraste correctos, sin flash incorrecto |
| QA-24 | Teclado | Todos los controles, heatmap y detalles son operables |
| QA-25 | Responsive 320/390/768/1024/1440/1920 | Sin overflow horizontal del documento ni labels truncados |
| QA-26 | Cifras antes/después | Identidad, estado, texto crítico, unidad y valores coinciden |
| QA-27 | Red/API | Sin nuevas rutas, peticiones externas, CDN o servicios |
| QA-28 | Diff | Cero cambios de backend/contratos/motores/persistencia |

## 10.3 Criterios medibles de aprobación visual

- En escritorio de 1440 px: veredicto, motivo, métricas principales y acceso al gráfico deben encontrarse sin recorrer varias páginas largas de texto técnico.
- El primer gráfico de balance/drawdown debe tener más superficie útil que en la línea base sin empeorar lectura móvil ni leyenda.
- Una persona debe identificar visualmente en menos de 10 segundos (evaluación manual): **qué estrategia**, **qué veredicto**, **qué evidencia falta**, **qué riesgo muestra OOS**.
- Contraste objetivo WCAG AA, foco visible, `axe` sin nuevas violaciones de accesibilidad relevantes.
- No hay error nuevo de consola de navegador ni error de recurso en navegación principal.
- Los datos preservan las aserciones semánticas; **no** basta con que la página «se vea bonita».

---

# 11. ENTREGABLES FINALES DEL AGENTE

Al concluir, entregar:

1. **Implementación frontend** en archivos autorizados, lista para ejecutarse desde el flujo oficial.
2. **Resumen de modificaciones** por archivo: qué se reorganizó y qué quedó deliberadamente igual.
3. **Capturas de comparación antes/después**, mínimo: catálogo y detalle (escritorio/móvil, claro/oscuro), optimización, sensibilidad, WF, MC e IS/OOS.
4. **Resultado de pruebas** con comando, fecha/entorno, aprobadas, fallidas y no ejecutadas; no afirmar «todo verde» sin ejecución.
5. **Lista de invariantes confirmadas:** veredictos, métricas, fuentes, poblaciones, ventanas, curvas, percentiles, enlaces, integridad y ausencia de backend diff.
6. **Limitaciones y asuntos fuera de alcance** (por ejemplo, histogramas o conos de MC si faltan datos, unificación de React, nuevas rutas, nuevos indicadores).
7. **Notas técnicas de mantenimiento** que expliquen tokens, composición de la cabecera/timeline, criterios de colores y cómo ejecutar el E2E aislado.

**No desplegar a real/demo ni modificar decisiones de trading.** No publicar datos privados de usuarios ni incluir recibos/hashes sensibles en capturas compartidas fuera del proyecto. No fusionar cambios automáticamente en ramas protegidas sin el flujo habitual de revisión.

---

# 12. REFERENCIAS DEL REPOSITORIO QUE SUSTENTAN ESTA ESPECIFICACIÓN

**Fuente principal (inspeccionada):** `ramtraderbook/RTB-MT5` (`main`), código y pruebas de:

- [`frontend/report/final-results/index.html`](https://github.com/ramtraderbook/RTB-MT5/blob/main/frontend/report/final-results/index.html)
- [`frontend/report/final-results/page.js`](https://github.com/ramtraderbook/RTB-MT5/blob/main/frontend/report/final-results/page.js)
- [`frontend/report/final-results/presentation.mjs`](https://github.com/ramtraderbook/RTB-MT5/blob/main/frontend/report/final-results/presentation.mjs)
- [`frontend/report/final-results/charts.mjs`](https://github.com/ramtraderbook/RTB-MT5/blob/main/frontend/report/final-results/charts.mjs)
- [`frontend/report/final-results/page.css`](https://github.com/ramtraderbook/RTB-MT5/blob/main/frontend/report/final-results/page.css)
- [`frontend/report/README.md`](https://github.com/ramtraderbook/RTB-MT5/blob/main/frontend/report/README.md)
- [`frontend/e2e/final-results-report.spec.ts`](https://github.com/ramtraderbook/RTB-MT5/blob/main/frontend/e2e/final-results-report.spec.ts)
- [`frontend/report/final-results/refinement.test.mjs`](https://github.com/ramtraderbook/RTB-MT5/blob/main/frontend/report/final-results/refinement.test.mjs)
- [`frontend/package.json`](https://github.com/ramtraderbook/RTB-MT5/blob/main/frontend/package.json)

**Referencias de diseño, no dependencias obligatorias:** TradingView Lightweight Charts, Apache ECharts, Perspective y Optuna Dashboard (repositorios investigados previamente). **No integrarlos automáticamente** en esta intervención: el producto ya tiene una biblioteca de gráficos y contratos estrictos de evidencia.

---

# 13. PROMPT DE INICIO — COPIAR AL AGENTE CONSTRUCTOR

> Actúa como desarrollador frontend senior especializado en visualización de resultados financieros y análisis cuantitativo. Vas a implementar la especificación **`RTB_MT5_ESPECIFICACION_FINAL_REDISENO_FINAL_RESULTS.md`** para el repositorio privado `ramtraderbook/RTB-MT5`.
>
> La **única superficie de producto prioritaria** es `http://localhost:5183/api/reports/final-results.html`, cuyo código está en `frontend/report/final-results/`. **No** es la ruta React `/final-results` y **no** debes convertirla a React.
>
> Lee primero el código, README y tests reales; define una fixture de comparación y toma capturas de línea base. Implementa en fases F0–F4 la mejora visual integral: catálogo, cabecera de veredicto, pipeline registrado, KPI, balance/drawdown, optimización, sensibilidad, walk-forward, Monte Carlo, reglas/parámetros y evidencia técnica. Prioriza una estética _Quant Research Terminal_ profesional, en temas claro y oscuro, responsive y accesible.
>
> **Prohibido modificar backend, motores, API, resultados, gates, decisiones de demo, fuentes, autenticación, Monte Carlo persistido o reglas de interpretación.** No agregues datos ni simulaciones inexistentes; `0` no es `null`, OOS no ejecutado no es OOS fallido, y las curvas IS/OOS no son una cuenta continua. Conserva todos los textos críticos, valores, unidades, hashes consultables, enlaces y query params.
>
> Crea dos conceptos visuales comparables A/B sobre **la misma** evaluación. Implementa A como opción principal si no hay decisión adicional, sin generar maquinaria de selección innecesaria. Ejecuta las pruebas existentes y E2E aislado cuando su entorno esté disponible. Entrega diff, capturas antes/después, resultados de tests y lista de invariantes intactas. No des por terminado el trabajo si el resultado es solo CSS bonito sin una lectura estadística mejor.

---

## Resultado esperado

Una pantalla de resultados finales que siga siendo **la fuente de verdad visual de evaluaciones ya registradas**, pero que permita explorar, contrastar y comprender rápidamente las métricas y pruebas de cada estrategia. Más clara, más visual y más profesional; **exactamente el mismo sistema cuantitativo debajo**.
