# Guía de operación de RTB-MT5

Esta guía cubre el recorrido operativo actual: preparar el entorno, iniciar la
interfaz, vincular terminales de investigación, conducir un candidato y leer su
expediente. Los comandos están pensados para PowerShell en Windows.

## Ruta rápida

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Push-Location frontend
npm ci
Pop-Location
python -m rtb.api --db research.db --init-db
python scripts/dev.py
```

Luego abra:

| Superficie | URL |
|---|---|
| Interfaz React | <http://localhost:5183/> |
| API local | <http://127.0.0.1:8010/> |
| Índice de informes | <http://127.0.0.1:8010/reports/index.html> |

La diferencia de host es intencional: la API escucha en IPv4 loopback y Vite
en `localhost`/IPv6. El puerto 8010 y el proxy de Vite forman un único contrato.

## 1. Prerrequisitos

- Windows y Python 3.14 (`.python-version` y `pyproject.toml` lo fijan).
- Node.js 24 o posterior (`frontend/.nvmrc` y `package.json`).
- Una instalación de MT5 por terminal que vaya a utilizarse.
- MetaEditor y datos históricos disponibles para las pruebas reales.
- Ninguna credencial dentro del repositorio.

Instale las dependencias una vez:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Push-Location frontend
npm ci
Pop-Location
```

Use siempre el intérprete del entorno virtual. Un `python` del sistema que no
tenga `rtb` instalado produce un `ModuleNotFoundError` que no indica un problema
de rutas del proyecto.

## 2. Inicializar la base de datos

```powershell
.\.venv\Scripts\python.exe -m rtb.api --db research.db --init-db
```

`--init-db` crea o migra la base y termina sin iniciar el servidor. Es la vía
operativa sancionada para crearla. La ejecución normal de la API exige que el
archivo ya exista. El esquema actual es `PRAGMA user_version = 30`.

Para verificar o migrar explícitamente una base existente:

```powershell
python -m rtb.storage.migration_cli verify --db research.db
python -m rtb.storage.migration_cli migrate --db research.db
```

`migrate` genera una copia de seguridad antes de modificar el archivo. No use
una base de producción ni una base ajena para pruebas.

## 3. Iniciar y detener el entorno local

El lanzador preferido inicia la API y la interfaz:

```powershell
python scripts/dev.py
python scripts/dev.py --status
python scripts/dev.py --only api
python scripts/dev.py --only web
```

Sin opciones, detiene únicamente instancias de RTB-MT5 pertenecientes a este
checkout y vuelve a iniciarlas. No mata procesos por puerto. Si 8010 o 5183
pertenece a otro proceso, informa el PID y se niega a reemplazarlo.

Para iniciar los procesos manualmente:

```powershell
python -m rtb.api --db research.db --registry config/terminals.yaml
Push-Location frontend
npm run dev
Pop-Location
```

## 4. Registro y seguridad de terminales

`config/terminals.yaml` declara identificador, ruta y modo, pero nunca login,
servidor, contraseña ni secreto.

| Terminal declarada | Modo | Uso permitido |
|---|---|---|
| `research_01`, `research_02` | `research` | compilar y ejecutar Strategy Tester para System A |
| `darwinex_demo`, `darwinex_real` | `audit_readonly` | leer cuenta, historial y mercado para System B |

El modo no es una etiqueta decorativa: determina el conjunto de capacidades
que se construye. El código no contiene una capacidad para enviar, modificar o
cerrar órdenes. Un terminal `audit_readonly` es rechazado por el orquestador de
investigación antes de abrir trabajo.

Antes de una prueba real, cierre cualquier terminal MT5 que no haya sido
iniciado por el runner. El guard de procesos trata una instancia externa como
ajena y se niega a competir con ella. No la mate por nombre de proceso.

## 5. Operación interactiva de diseño

El servidor MCP expone las herramientas de autoría y verificación que utiliza
un cliente de investigación. Para la operación habitual, mantenga la
configuración MCP estable y vincule la campaña activa desde el repositorio:

```powershell
python scripts/dev.py --bind-campaign <campaign-id-publico>
```

Esto escribe el archivo local y no versionado
`config/active-research.json`. Reinicie o reconecte el cliente MCP para que el
nuevo proceso lo lea; editar el archivo no modifica un proceso ya iniciado.

El servidor también puede iniciarse de forma completamente explícita:

```powershell
python -m rtb.mcp `
  --terminal-id research_01 `
  --db research.db `
  --registry config/terminals.yaml `
  --campaign-id <campaign-id-publico> `
  --symbol EURUSD `
  --period M15 `
  --from-date 2023-01-01 `
  --to-date 2023-06-30 `
  --min-trades 30 `
  --staging-root C:/MT5/Research-01/MQL5/Experts
```

La ventana de autoría debe ser disjunta del período OOS cerrado de la campaña.
El flujo interactivo registra el diseño, itera de forma acotada sobre
generación/compilación/estática/smoke/semántica y utiliza
`freeze_and_mint` como única vía para crear el candidato `GENERATED`.

## 6. Conducir un candidato desde la CLI

La CLI pública conduce **un candidato ya acuñado**. Todos los argumentos
siguientes existen en el parser actual; `--tick-pin-terminal-dir` es
obligatorio tanto al iniciar como al reanudar:

```powershell
python -m rtb.orchestrator `
  --candidate-id <candidate-id-publico> `
  --db research.db `
  --registry config/terminals.yaml `
  --terminal-id research_01 `
  --config pipeline.json `
  --symbol EURUSD `
  --period M15 `
  --tick-pin-terminal-dir C:/MT5/Research-01
```

`pipeline.json` aporta las secciones `smoke`, `optimization`,
`walk_forward`, `sensitivity` y `monte_carlo`. Debe corresponder con la
configuración canónica e inmutable ya fijada por la campaña, cuando exista. No
copie una configuración de otra campaña sin verificar parámetros y geometría
de ventanas.

Opciones relevantes:

- `--tracking-root <ruta>` activa MLflow; omitida, la observabilidad MLflow
  permanece desactivada.
- `--no-report` desactiva la escritura de informes HTML.
- `--report-base-url` cambia únicamente la URL que se imprime para informes.
- `--workspace-root`, `--strategy-version` y `--magic-number` controlan la
  resolución explícita de artefactos e identidad.

La salida estándar contiene un único documento JSON. Los códigos son: `0`
aprobado, `3` rechazado por una compuerta normal, `4` inconcluso, `5` rechazo
de precondición, `1` fallo real y `2` error de argumentos.

### Servicio autónomo completo

`rtb.orchestrator.autonomous.run_autonomous_design_pipeline()` compone
registro, generación, verificación, minting y el mismo driver de candidato.
Es reanudable y protege el handoff concurrente. **No existe una CLI autónoma**:
el llamador debe construir `AutonomousRequest` y `AutonomousDeps`, incluyendo
proveedor/generador, dependencias de verificación, terminal aprobado, límites y
origen del pin de ticks. Esto evita que el programa elija silenciosamente un
modelo, proveedor o perfil de razonamiento.

## 7. Interpretar resultados en la UI

El expediente de candidato reúne la evidencia persistida; no vuelve a ejecutar
una compuerta para llenar una vista.

### Estado final

| Resultado | Interpretación |
|---|---|
| `APPROVED` / `APPROVED_FOR_DEMO` | Todas las compuertas pasaron y existe un paquete congelado. Habilita revisión humana para demo; no autoriza trading automático. |
| `REJECTED_BY_GATE` / `CANDIDATE_REJECTED` | El programa funcionó y la evidencia no cumplió un criterio. Es un resultado de negocio normal. |
| `INCONCLUSIVE` | Una ejecución o evidencia no permitió decidir. Revise `failure`, `stopped_at`, intentos y el indicio de reintento antes de repetir. |

### Expediente y coste de búsqueda

- La línea temporal distingue etapas aprobadas, fallidas, inconclusas, no
  alcanzadas y evidencia heredada/no disponible.
- Los intentos de optimización se muestran completos; no se inventa un “mejor”
  punto cuando ninguno fue seleccionable.
- El índice separa informes del pipeline de ejecuciones exploratorias.
- El coste de búsqueda proviene del sidecar del informe: número de intentos,
  Sharpe por operación, confianza sin corrección y Deflated Sharpe. La cifra
  corregida solo aparece junto con el conteo, la cifra no corregida y la
  advertencia de aproximación. Un sidecar antiguo o corrupto no oculta las
  demás métricas.

### Gráfico de Monte Carlo

El fan chart utiliza el artefacto persistido por la evaluación original:

- balance observado;
- bandas p05, p10, p25, p50, p75, p90 y p95;
- entre 20 y 25 trayectorias representativas deterministas;
- semilla, configuración, hash de entrada y versiones del motor/NumPy;
- tabla textual equivalente.

Es una curva de **balance realizado por operación**, no equity intratrade. Las
trayectorias representativas son una muestra persistida, no todas las
simulaciones. Para candidatos anteriores a la migración 030, la UI muestra
`legacy_absent` y conserva la escalera agregada. `malformed` y `unsupported`
también son estados de indisponibilidad; nunca provocan interpolación o una
nueva simulación durante la lectura.

## 8. Reanudar de forma segura

No existe un indicador `--resume`. Vuelva a ejecutar el mismo comando con el
mismo candidato y la misma configuración. El driver vuelve a leer el estado
persistido y omite etapas write-once ya confirmadas.

Un `INCONCLUSIVE` no equivale a rechazo. Antes de repetir:

1. lea `failure`, `stopped_at`, `attempts` y `retry_hint`;
2. confirme que no quedó un MT5 ajeno abierto;
3. confirme base, registro, workspace, configuración y pin de ticks;
4. repita el comando sin cambiar la identidad del candidato.

El `retry_hint` es orientativo, no un diagnóstico. Un candidato rechazado o
aprobado ya es terminal y la CLI de candidato lo rechazará como estado de
entrada.

## 9. Solución de problemas

| Síntoma | Verificación y acción |
|---|---|
| `ModuleNotFoundError: rtb` | Active `.venv` o invoque `.\.venv\Scripts\python.exe`. |
| Falta `research.db` | Ejecute `python -m rtb.api --db research.db --init-db`. |
| Puerto 8010/5183 ocupado | Ejecute `python scripts/dev.py --status`; el lanzador no tocará un proceso ajeno. |
| La UI no conecta | Use exactamente `http://localhost:5183/`; confirme que la API está en `127.0.0.1:8010`. |
| El terminal es rechazado como ajeno | Cierre manualmente la instancia MT5 externa y deje que el runner inicie la suya. |
| MCP sigue en la campaña anterior | Reconecte o reinicie el cliente después de `--bind-campaign`; el proceso no relee el archivo en caliente. |
| El orquestador rechaza la configuración | Compare `pipeline.json` con el pin canónico de la campaña y revise ejes/ventanas antes de volver a intentar. |
| Cambió el dataset de ticks | No fuerce la ejecución: el pin es una atestación write-once. Investigue el origen de los bytes o cree una campaña nueva según corresponda. |
| No aparece fan chart | Consulte el estado: `legacy_absent`, `malformed` o `unsupported` no se reparan mediante un GET; la evidencia agregada sigue disponible. |
| No aparece Deflated Sharpe en el índice | El sidecar puede ser heredado, inválido o carecer del conjunto completo de conteo/confianzas/caveat. Abra el informe individual sin atribuir una corrección inexistente. |

## 10. Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check backend/src backend/tests
Push-Location frontend
npm test
npm run lint
npm run build
Pop-Location
```

La suite predeterminada excluye `mt5live` y `real_terminal`. Existen nueve
pruebas gated que requieren una terminal real; no las convierta en una prueba
cotidiana ni suponga que el equipo de otra máquina puede ejecutarlas sin la
instalación y las variables de opt-in correspondientes.
