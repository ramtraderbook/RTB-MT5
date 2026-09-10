# Cobertura local de datos de mercado

Este documento registra mediciones de cobertura del almacén local de datos de terminales MT5. **No describe la cobertura del mercado ni una propiedad permanente del instrumento.** Una descarga de historia, un cambio de terminal, una actualización del terminal o un **cambio de broker** puede cambiar cualquier cifra publicada acá.

Los ticks se almacenan por servidor, en `bases/<Server>/ticks/<SÍMBOLO>/`. Por lo tanto la cobertura es del par **(instrumento, broker, terminal, build)**: una medición tomada en otro broker no vale para éste, aunque el símbolo se llame igual.

Cada medición debe leerse junto con su fecha, broker, terminal, build y configuración. Los valores son derivados; nunca son constantes para copiar a configuraciones o a otros documentos.

## Cómo usar este registro

**Antes de crear cualquier campaña, consultá este registro para el instrumento.**

1. Si existe una medición vigente para el **broker**, terminal y build que vas a usar, adoptá su inicio viable derivado.
2. Si no hay medición, o corresponde a otro broker, terminal o build, medir cobertura es parte de la misión de la campaña: ejecutá la auditoría y registrá fecha, broker, terminal y build. Medir no requiere juicio humano —la auditoría deriva la fecha de inicio viable por sí sola—, así que el comportamiento posterior depende del modo declarado:
   - **`acompañado`**: alertá al operador con los hallazgos y esperá su confirmación **ANTES** de crear nada.
   - **`desatendido`**: adoptá la fecha viable derivada, seguí, e informá el hallazgo en el reporte final. Detenerse acá anularía el modo por un dato que la máquina resuelve sola.
3. **En los dos modos**, si la medición revela que la ventana declarada es imposible para ese instrumento —por ejemplo, que no hay suficiente historia con ticks reales para la geometría pedida—, **detenete y reportá**. Eso no lo decide una máquina.
4. Elegí una fecha de inicio a medianoche posterior al último hueco conocido, de modo que el primer día sea completo.
5. Ejecutá la captura profesional con `real-ticks-only`; esa captura es la autoridad final para las ventanas concretas de la campaña.

La comparación se hace contra las barras M1 disponibles. Que una barra M1 esté ausente no demuestra de forma independiente que el mercado estuviera cerrado en ese minuto.

## EURUSD

### Medición del 2026-09-09

| Campo | Valor |
|---|---|
| Broker / Servidor | `Darwinex-Demo` |
| Terminal | `Research-01` |
| Build | `6182` |
| `maxbars` | `5000000` |
| Alcance | 2018-01-01 hasta 2026-09-08 |
| Último hueco conocido | termina en `2020-02-05T12:38:00Z` |
| Inicio viable derivado | `2020-02-06T00:00:00Z` |

| Año | Minutos M1 observados | Minutos cubiertos | Minutos faltantes | Ticks |
|---:|---:|---:|---:|---:|
| 2018 | 371,689 | 371,417 | 272 | 68,470,087 |
| 2019 | 371,252 | 371,252 | 0 | 42,422,826 |
| 2020 | 372,644 | 372,124 | 520 | 53,700,905 |
| 2021 | 369,627 | 369,627 | 0 | 22,695,221 |
| 2022 | 370,445 | 370,445 | 0 | 56,158,900 |
| 2023 | 368,279 | 368,279 | 0 | 29,966,494 |
| 2024 | 370,918 | 370,918 | 0 | 24,929,930 |
| 2025 | 370,903 | 370,903 | 0 | 36,616,330 |
| 2026 hasta el 8 de septiembre | 254,932 | 254,932 | 0 | 25,442,029 |
| **Total** | **3,220,689** | **3,219,897** | **792** | **360,402,722** |

El último hueco termina durante el 2020-02-05. Por eso el inicio viable no es ese instante sino la siguiente medianoche: **`2020-02-06T00:00:00Z`**.

### Cómo reproducir o refrescar la medición

La tabla proviene de una auditoría DB-free sobre el terminal poseído `Research-01`: se leyó por año el conjunto de barras M1 disponibles y los ticks crudos, y se repitió la lectura semanal para comprobar que ambas pasadas coincidieran campo por campo. La auditoría fue externa al repositorio; hoy no existe un comando versionado que regenere esta tabla completa. No inventes uno.

Para admitir una campaña concreta, usá el flujo soportado y versionado:

```powershell
./.venv/Scripts/python.exe -m rtb.doctor `
  --registry config/terminals.yaml `
  --database <isolated-database> `
  --pipeline <pipeline-config> `
  --capture <measured-profile-declaration.json> `
  --capture-professional <campaign-declaration.json> `
  --terminal-id research_01 `
  --json
```

La declaración de campaña debe fijar `real_tick_admission_policy` en `real-ticks-only`. Conservá el JSON de salida: sus `real_tick_coverage` y `missing_ranges` son la evidencia reproducible para las ventanas exactas solicitadas. Si la captura discrepa con esta tabla, manda la captura nueva y esta entrada debe actualizarse con fecha, terminal y build nuevos; no se debe elegir silenciosamente la cifra más conveniente.

## GBPJPY

### Estado actual

**No auditado por año.** Broker `Darwinex-Demo`, el único servidor con datos de ticks en esta máquina. Sólo se observó que los archivos `.tkc` locales comienzan en 2019-08 y que una campaña anterior utilizó `2020-02-06T00:00:00Z` como inicio.

Eso no alcanza para publicar una tabla anual, identificar el último hueco ni afirmar una fecha de inicio viable actual. Antes de crear una nueva campaña GBPJPY con `real-ticks-only`, ejecutá una medición específica y agregala con el mismo nivel de procedencia usado para EURUSD.

## Regla de mantenimiento

Al agregar o actualizar un instrumento, registrá:

- fecha de medición;
- broker/servidor, terminal, build y configuración relevante;
- tabla anual de minutos M1 observados, cubiertos y faltantes, y ticks;
- final del último hueco encontrado;
- fecha de inicio viable derivada, a medianoche y sobre un día completo;
- procedimiento y evidencia con los que otra persona puede verificar la medición.

No copies estas cifras a `CLAUDE.md`, configuraciones ni otros documentos como si fueran límites permanentes. Enlazá este archivo y volvé a medir.
