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
| Broker / Servidor | `Broker-Demo` |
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

## Medición multi-instrumento del 2026-12-28 (Darwinex-Demo)

### Alcance, método y límites

| Campo | Valor |
|---|---|
| Broker / Servidor | `Darwinex-Demo` |
| Terminal | `Research-01` (`C:\MT5\Research-01`) |
| Build | `6416` |
| `maxbars` | `5000000` |
| Alcance | 2020-01-01 hasta 2026-12-12 (último día observado; 84 meses por símbolo, con diciembre de 2026 parcial) |
| Fuente | `report.json` generado por `sync_data2.py` en `%LOCALAPPDATA%\Temp\rtb-datasync` |

La medición leyó las barras M1 con `copy_rates_range(..., TIMEFRAME_M1)` y los ticks con `copy_ticks_range(..., COPY_TICKS_ALL)` en ventanas semanales sobre `Research-01` conectado a `Darwinex-Demo`, para el intervalo 2020-01-01T00:00:00Z–2026-12-13T00:00:00Z (fin exclusivo). Por cada símbolo-mes se contaron: minutos M1 observados (instantes de barra únicos), ticks crudos, y minutos con barra M1 pero sin ningún tick en ese minuto (`m1_without_ticks`), junto con el primer y último minuto faltante. Las cifras de las tablas son agregados anuales de `report.json`; no se registraron errores de lectura en ningún símbolo-mes. Los 84 meses de EURUSD, XAUUSD, XTIUSD, GBPUSD, USDJPY y AUDCAD tienen `done: true`; en SP500 los 38 meses sin ticks (2020-01 a 2023-02) tienen `done: false` porque la condición de reintento no se cumple sin ticks, y el resto tiene `done: true`.

**Límites del método:** sólo detecta minutos en los que existe una barra M1; no mide minutos tranquilos sin barra M1. No evalúa calidad de ticks (spreads, duplicados, completitud dentro de un minuto con ticks ni otras propiedades). La cobertura es válida únicamente para este broker/servidor, terminal, build y rango; no dice nada sobre otros brokers, builds o terminales.

### EURUSD

| Campo | Valor |
|---|---|
| Último hueco conocido | último minuto M1 sin ticks `2020-02-05T12:37:00Z`; termina en `2020-02-05T12:38:00Z` |
| Inicio viable derivado | `2020-02-06T00:00:00Z` |

| Año | Minutos M1 observados | Minutos cubiertos | Minutos faltantes | Ticks |
|---:|---:|---:|---:|---:|
| 2020 | 372,644 | 372,124 | 520 | 53,700,905 |
| 2021 | 369,627 | 369,627 | 0 | 22,695,221 |
| 2022 | 370,445 | 370,445 | 0 | 56,158,900 |
| 2023 | 368,279 | 368,279 | 0 | 29,966,494 |
| 2024 | 370,918 | 370,918 | 0 | 24,929,930 |
| 2025 | 370,903 | 370,903 | 0 | 36,616,330 |
| 2026 hasta el 12 de diciembre | 352,373 | 352,373 | 0 | 35,751,979 |
| **Total** | **2,575,189** | **2,574,669** | **520** | **259,819,759** |

Los totales anuales 2020–2025 coinciden campo por campo con la medición histórica del 2026-09-09 (`Broker-Demo`, build `6182`) que se conserva arriba. Esta medición agrega 2026 hasta el 12 de diciembre y no volvió a medir 2018–2019; esas filas históricas no se reemplazan ni se eliminan.

### XAUUSD

| Campo | Valor |
|---|---|
| Último hueco conocido | último minuto M1 sin ticks `2020-02-05T12:37:00Z`; termina en `2020-02-05T12:38:00Z` |
| Inicio viable derivado | `2020-02-06T00:00:00Z` |

| Año | Minutos M1 observados | Minutos cubiertos | Minutos faltantes | Ticks |
|---:|---:|---:|---:|---:|
| 2020 | 354,540 | 354,016 | 524 | 127,391,385 |
| 2021 | 353,295 | 353,295 | 0 | 44,888,711 |
| 2022 | 353,467 | 353,467 | 0 | 63,430,055 |
| 2023 | 352,278 | 352,278 | 0 | 59,668,758 |
| 2024 | 354,956 | 354,956 | 0 | 72,296,277 |
| 2025 | 353,378 | 353,378 | 0 | 92,898,372 |
| 2026 hasta el 12 de diciembre | 335,800 | 335,800 | 0 | 143,183,308 |
| **Total** | **2,457,714** | **2,457,190** | **524** | **603,756,866** |

### XTIUSD

| Campo | Valor |
|---|---|
| Último hueco conocido | último minuto M1 sin ticks `2020-02-05T12:37:00Z`; termina en `2020-02-05T12:38:00Z` |
| Inicio viable derivado | `2020-02-06T00:00:00Z` |

| Año | Minutos M1 observados | Minutos cubiertos | Minutos faltantes | Ticks |
|---:|---:|---:|---:|---:|
| 2020 | 349,744 | 349,252 | 492 | 8,035,261 |
| 2021 | 346,589 | 346,589 | 0 | 10,100,448 |
| 2022 | 353,725 | 353,725 | 0 | 33,087,608 |
| 2023 | 351,764 | 351,764 | 0 | 14,306,862 |
| 2024 | 352,341 | 352,341 | 0 | 9,613,813 |
| 2025 | 336,173 | 336,173 | 0 | 7,674,371 |
| 2026 hasta el 12 de diciembre | 334,322 | 334,322 | 0 | 21,233,605 |
| **Total** | **2,424,658** | **2,424,166** | **492** | **104,051,968** |

### GBPUSD

| Campo | Valor |
|---|---|
| Último hueco conocido | último minuto M1 sin ticks `2020-02-05T12:37:00Z`; termina en `2020-02-05T12:38:00Z` |
| Inicio viable derivado | `2020-02-06T00:00:00Z` |

| Año | Minutos M1 observados | Minutos cubiertos | Minutos faltantes | Ticks |
|---:|---:|---:|---:|---:|
| 2020 | 372,290 | 371,760 | 530 | 60,722,188 |
| 2021 | 369,226 | 369,226 | 0 | 25,173,859 |
| 2022 | 369,041 | 369,041 | 0 | 66,950,723 |
| 2023 | 369,016 | 369,016 | 0 | 35,321,319 |
| 2024 | 371,135 | 371,135 | 0 | 33,426,080 |
| 2025 | 370,458 | 370,458 | 0 | 48,928,410 |
| 2026 hasta el 12 de diciembre | 352,222 | 352,222 | 0 | 52,426,180 |
| **Total** | **2,573,388** | **2,572,858** | **530** | **322,948,759** |

### USDJPY

| Campo | Valor |
|---|---|
| Último hueco conocido | último minuto M1 sin ticks `2020-02-05T12:37:00Z`; termina en `2020-02-05T12:38:00Z` |
| Inicio viable derivado | `2020-02-06T00:00:00Z` |

| Año | Minutos M1 observados | Minutos cubiertos | Minutos faltantes | Ticks |
|---:|---:|---:|---:|---:|
| 2020 | 372,139 | 371,607 | 532 | 42,495,361 |
| 2021 | 370,915 | 370,915 | 0 | 21,213,311 |
| 2022 | 370,213 | 370,213 | 0 | 66,977,791 |
| 2023 | 368,553 | 368,553 | 0 | 48,844,200 |
| 2024 | 369,966 | 369,966 | 0 | 45,243,681 |
| 2025 | 370,723 | 370,723 | 0 | 58,602,158 |
| 2026 hasta el 12 de diciembre | 351,182 | 351,182 | 0 | 50,118,069 |
| **Total** | **2,573,691** | **2,573,159** | **532** | **333,494,571** |

### AUDCAD

| Campo | Valor |
|---|---|
| Último hueco conocido | último minuto M1 sin ticks `2020-02-05T12:37:00Z`; termina en `2020-02-05T12:38:00Z` |
| Inicio viable derivado | `2020-02-06T00:00:00Z` |

| Año | Minutos M1 observados | Minutos cubiertos | Minutos faltantes | Ticks |
|---:|---:|---:|---:|---:|
| 2020 | 371,949 | 371,419 | 530 | 49,715,466 |
| 2021 | 370,490 | 370,490 | 0 | 24,091,749 |
| 2022 | 369,574 | 369,574 | 0 | 49,310,256 |
| 2023 | 369,729 | 369,729 | 0 | 50,575,601 |
| 2024 | 371,517 | 371,517 | 0 | 54,371,277 |
| 2025 | 371,070 | 371,070 | 0 | 56,092,054 |
| 2026 hasta el 12 de diciembre | 352,242 | 352,242 | 0 | 70,092,386 |
| **Total** | **2,576,571** | **2,576,041** | **530** | **354,248,789** |

Los seis instrumentos anteriores comparten un único hueco de ticks en todo el rango medido: últimos minutos M1 sin ticks desde `2020-02-04T22:25:00Z` hasta `2020-02-05T12:37:00Z`. La causa no fue confirmada por esta medición. El último hueco termina en `2020-02-05T12:38:00Z`, por lo que el inicio viable derivado es la medianoche siguiente, **`2020-02-06T00:00:00Z`**.

### SP500

El símbolo exacto medido es `SP500`.

| Campo | Valor |
|---|---|
| Meses con M1 y cero ticks | 2020-01 hasta 2023-02 (38 meses) |
| Hueco en 2023-03 | últimos minutos M1 sin ticks desde `2023-03-01T01:00:00Z` hasta `2023-03-24T23:54:00Z` |
| Primer mes completo con ticks | 2023-04 |
| Último hueco conocido | termina en `2023-03-24T23:55:00Z` |
| Inicio viable derivado | `2023-03-25T00:00:00Z` |

| Año | Minutos M1 observados | Minutos cubiertos | Minutos faltantes | Ticks |
|---:|---:|---:|---:|---:|
| 2020 | 348,908 | 0 | 348,908 | 0 |
| 2021 | 352,270 | 0 | 352,270 | 0 |
| 2022 | 353,589 | 0 | 353,589 | 0 |
| 2023 | 344,823 | 264,306 | 80,517 | 14,493,612 |
| 2024 | 346,403 | 346,403 | 0 | 26,936,927 |
| 2025 | 350,831 | 350,831 | 0 | 50,538,932 |
| 2026 hasta el 12 de diciembre | 336,789 | 336,789 | 0 | 44,547,619 |
| **Total** | **2,433,613** | **1,298,329** | **1,135,284** | **136,517,090** |

En 2023-03 hay 24,737 de los 31,602 minutos M1 observados sin ticks; el resto del mes y todos los meses desde 2023-04 tienen ticks. El inicio viable derivado es la medianoche posterior al último hueco (`2023-03-25T00:00:00Z`); el primer mes completo es 2023-04.

## GBPJPY

### Estado actual

**No auditado por año.** La observación histórica corresponde a `Broker-Demo`: sólo se observó que los archivos `.tkc` locales comienzan en 2019-08 y que una campaña anterior utilizó `2020-02-06T00:00:00Z` como inicio. La medición del 2026-12-28 muestra ticks en `Darwinex-Demo` para EURUSD, XAUUSD, XTIUSD, GBPUSD, USDJPY, AUDCAD y SP500, pero GBPJPY no fue medido en `Darwinex-Demo` ni en `Broker-Demo` con ese método.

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
