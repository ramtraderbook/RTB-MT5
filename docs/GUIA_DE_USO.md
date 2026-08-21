# Guía de uso de RTB-MT5

Esta guía explica cómo utilizar RTB-MT5 sin exigir conocimientos de programación.
La interfaz web es el camino principal del operador para crear campañas, revisar
preparación, conducir candidatos, exportar paquetes y ejecutar auditorías. Una
sesión con un agente compatible con MCP sigue siendo el único puesto de autoría:
allí se escribe, compila, verifica y acuña la estrategia.

> **Idea principal:** React conduce el flujo, MCP crea el candidato, MetaTrader 5
> ejecuta las pruebas y la persona conserva el control sobre los pasos
> irreversibles. Ninguna superficie envía órdenes.

## Recorrido rápido diario

> **Antes del primer uso:** prepare instalación, base, clave, pipeline y MCP (3–4), y el perfil real (6).

1. Cargue `RTB_PROFESSIONAL_EVIDENCE_KEY` desde el gestor de secretos.
2. Ejecute `.\.venv\Scripts\python.exe scripts\dev.py` y abra `http://localhost:5183`.
3. Declare la idea y ejecute `doctor --capture-professional`; Doctor crea la campaña y muestra su `campaign_id`.
4. Abra esa campaña en React, pulse **Work on this campaign** y abra una sesión nueva; el vínculo cambia al reiniciar MCP.
5. Pida un candidato `GENERATED` sin consumir todavía el período OOS.
6. En **Candidate detail**, seleccione el pipeline, compruebe readiness y resuelva bloqueos.
7. Pulse **Drive pipeline** y confirme el gasto OOS solo tras revisar la evidencia previa.
8. Consulte el expediente; si se aprueba, exporte y copie manualmente a demo. RTB nunca opera la cuenta.

## 1. Qué es RTB-MT5

RTB-MT5 es una fábrica de investigación de estrategias para MetaTrader 5. Su
objetivo es responder una pregunta concreta:

> ¿Esta idea tiene evidencia suficiente para merecer una evaluación controlada
> en una cuenta demo?

Para responderla, el sistema puede:

- convertir una idea en una definición precisa;
- generar un Expert Advisor (EA);
- compilarlo con MetaTrader 5;
- comprobar que sus reglas coincidan con la idea declarada;
- ejecutar backtests;
- evaluar diferentes parámetros;
- medir estabilidad y sensibilidad;
- aprobar o rechazar el candidato;
- conservar la evidencia y producir informes.

RTB-MT5 no garantiza rentabilidad y no debe utilizarse como una máquina destinada
a producir aprobaciones. Un rechazo honesto es un resultado útil: evita promover
una estrategia sin evidencia suficiente.

## 2. Qué hace cada participante

| Participante | Responsabilidad |
|---|---|
| Persona responsable | Propone la idea, aprueba decisiones importantes y decide qué hacer con el resultado. |
| Agente LLM | Traduce la intención, usa las herramientas, conduce la investigación y explica la evidencia. |
| RTB-MT5 | Ejecuta el proceso, aplica límites, conserva evidencia y determina los estados. |
| MetaTrader 5 | Compila el EA y ejecuta las pruebas históricas. |
| Interfaz web | Guía campaña, binding, readiness, drive, exportación y auditoría; presenta toda la evidencia. |

El flujo general es:

```text
Persona
  -> conversa con el agente LLM en la terminal
  -> el agente utiliza las herramientas de RTB-MT5
  -> MetaTrader 5 ejecuta compilaciones y pruebas
  -> RTB-MT5 guarda resultados e informes
  -> la interfaz web presenta la evidencia
```

## 3. Cómo se utiliza desde la terminal

### CLI

Una CLI es un programa controlado mediante comandos escritos en una terminal.
RTB-MT5 tiene comandos para iniciar servicios, ejecutar investigaciones, consultar
estados y exportar estrategias aprobadas.

La persona no necesita memorizar todos esos comandos: el agente puede ejecutarlos
y explicar sus resultados.

### TUI

Una TUI es una interfaz interactiva que funciona dentro de la terminal. Un cliente
como Codex o Claude Code puede cumplir ese papel: la persona conversa con el modelo
y el modelo opera el proyecto.

### MCP

MCP es el puente que conecta al agente con las herramientas de RTB-MT5. Mediante
ese puente, el agente puede registrar diseños, escribir archivos, compilar,
ejecutar comprobaciones y crear candidatos.

El cliente inicia el servidor stdio; el repositorio no incluye `.mcp.json` ni ese
archivo es universal. Desde el proyecto, sustituya `<repo>` y no añada la campaña:

```powershell
codex mcp add rtb-mt5 -- "<repo>\.venv\Scripts\python.exe" -m rtb.mcp `
  --terminal-id research_01 --db "<repo>\research.db" `
  --registry "<repo>\config\terminals.yaml"
codex mcp get rtb-mt5
claude mcp add --scope local rtb-mt5 -- "<repo>\.venv\Scripts\python.exe" -m rtb.mcp `
  --terminal-id research_01 --db "<repo>\research.db" `
  --registry "<repo>\config\terminals.yaml"
claude mcp get rtb-mt5
```
Codex guarda en `~/.codex/config.toml`; Claude local, en la entrada del proyecto de
`~/.claude.json` ([guía oficial](https://code.claude.com/docs/en/mcp)). **Work on
this campaign** escribe `config/active-research.json`: reconecte el cliente y deje
fijos solamente terminal, base y registro.

## 4. Preparar el entorno

### Abrir la terminal en el proyecto

```powershell
cd C:\Users\Administrator\Desktop\RTB-MT5
```

### Preparar una instalación nueva

El proyecto requiere Python 3.14 y Node.js 24 o posterior. En una copia nueva,
instale ambos grupos de dependencias antes de utilizar el lanzador conjunto:

```powershell
py -3.14 -m pip install uv==0.12.5
uv lock --check
uv sync --locked --all-extras
Push-Location frontend
npm ci
Pop-Location
```

`uv sync` crea o actualiza `.venv` desde `uv.lock`; no mezcle este entorno con
una instalación editable manual. Para una **base nueva**, ejecute una sola vez:

```powershell
.\.venv\Scripts\python.exe -m rtb.api --db research.db --init-db
```

Para una **base existente**, no use `--init-db` como procedimiento de upgrade.
Detenga API, agentes y MT5, confirme que no existen `research.db-wal` ni
`research.db-shm`, y utilice la herramienta offline autorizada:

```powershell
.\.venv\Scripts\python.exe -m rtb.storage.migration_cli migrate --db research.db
.\.venv\Scripts\python.exe -m rtb.storage.migration_cli verify --db research.db
```

El esquema actual es `PRAGMA user_version = 44`. `migrate` crea una copia hermana,
la verifica por SHA-256, migra una copia de trabajo y solo sustituye la base tras
validar versión, integridad, atestación y rowids. Conserve el archivo `backup-*` y
su `.sha256`; la restauración se explica en **Recuperación y migraciones**.

### Crear la configuración del pipeline

El checkout no trae pipeline: créelo y valídelo; `config/pipeline.json` en React es solo texto inicial.

Esta plantilla está validada estructuralmente, pero sus valores NO son productivos; mídalos antes de guardarla:

```json
{
  "walk_forward": {"n_folds": 4, "min_fold_days": 30},
  "sensitivity": {"perturbations": [{"name": "period", "step": 1, "n_steps": 2}]},
  "monte_carlo": {"n_simulations": 500, "per_trade_cost": 0, "dropout_rate": 0.1},
  "optimization": {"axes": [{"name": "period", "step": 1, "n_steps": 3}]},
  "smoke": {"window_days": 30, "min_smoke_trades": 1},
  "true_walk_forward": {"mode": "ROLLING", "n_windows": 2, "train_days": 120,
    "validation_days": 30, "step_days": 30}
}
```

El perfil profesional exige `true_walk_forward` (`ROLLING` o `ANCHORED`). Valídelo sin ejecutar MT5:

```powershell
.\.venv\Scripts\python.exe -c "from rtb.orchestrator.bootstrap import load_pipeline_config_file; load_pipeline_config_file(r'config/pipeline-h4.json'); print('pipeline válido')"
```

La ruta debe coincidir con el pin de la campaña. Sustituya el placeholder de
**Candidate detail** antes de **Check readiness** o **Drive pipeline**.

### Configurar la autoridad de evidencia profesional

Antes de iniciar la API o ejecutar el orquestador para una campaña con perfil
profesional, el proceso padre debe recibir `RTB_PROFESSIONAL_EVIDENCE_KEY`. El
valor debe usar hexadecimal en minúsculas (`0-9a-f`) y contener como mínimo 256
bits (64 caracteres).
Utilice preferentemente el generador criptográfico del gestor de secretos: cree
32 bytes aleatorios codificados como 64 caracteres hexadecimales en minúsculas y mantenga el
valor dentro del gestor. Si el gestor no permite generar valores hexadecimales,
genérelo una sola vez con el entorno Python bloqueado y guarde la salida de
inmediato:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Guarde inmediatamente el resultado en un gestor de contraseñas o secretos y
mantenga una copia de respaldo protegida por separado. Utilice la integración
del gestor para inyectarlo como variable del proceso que inicia `scripts/dev.py`
o `rtb.orchestrator`. No lo guarde en el repositorio, `.env`, argumentos de
comando ni en los scopes User/Machine de Windows: estos últimos quedan en el
registro y no son almacenamiento cifrado de secretos. Reinicie todos los
procesos de RTB después de inyectarlo. Los jobs del operador reciben la autoridad
de forma explícita y RTB la elimina antes de iniciar cualquier proceso MT5 o
tester.

La autoridad debe respaldarse junto con cada copia de la base de datos y debe
probarse su restauración sobre una copia aislada. No la rote de forma rutinaria:
cambiarla o perderla impide verificar la evidencia histórica. Hasta que los
registros incluyan una versión de clave y RTB admita un keyring, restaure la
misma clave respaldada. Ante una posible exposición, conserve la base y la clave
anteriores fuera de línea y trate esa evidencia como no confiable; una clave
nueva no vuelve a autorizar registros antiguos.

### Iniciar backend y frontend

```powershell
.\.venv\Scripts\python.exe scripts\dev.py
```

Servicios disponibles:

- interfaz web: `http://localhost:5183`;
- API: `http://127.0.0.1:8010`;
- documentación de la API: `http://127.0.0.1:8010/docs`.

Para consultar el estado sin reiniciar:

```powershell
.\.venv\Scripts\python.exe scripts\dev.py --status
```

El arranque normal no necesita proveedor, modelo, clave API ni una composición
de IA dentro del servidor. El modelo vive en el cliente de terminal/TUI y usa
MCP para entregar artefactos tipados a RTB-MT5. La API y React solo proyectan
el estado persistido de esas solicitudes; no existe un POST web para crearlas o
avanzarlas.

`scripts/dev.py` es el lanzador recomendado. Sustituye solamente procesos cuya
línea de comandos pertenece a esta copia del repositorio y nunca termina un
proceso ajeno por el solo hecho de ocupar 8010 o 5183. Si uno de esos puertos
está ocupado por otra aplicación, informa el PID y se niega a continuar.

La investigación se dirige desde el cliente LLM. El navegador puede permanecer
abierto para consultar resultados a medida que aparecen.

### Registro y seguridad de las terminales MT5

`config/terminals.yaml` contiene solamente identificador, ruta y modo; nunca
credenciales. Las terminales `research_01` y `research_02` tienen modo
`research`. `darwinex_demo` y `darwinex_real` tienen modo `audit_readonly`.

El modo determina las capacidades que el programa puede construir. RTB-MT5 no
define una capacidad para enviar, modificar o cerrar órdenes. Las terminales de
investigación ejecutan compilaciones y Strategy Tester; las de auditoría solo
leen cuenta, historial y mercado.

Antes de una prueba real, cierre las instancias de MT5 abiertas manualmente. El
guard considera ajena cualquier instancia que no haya iniciado el runner y se
niega a competir con ella. No cierre procesos de forma indiscriminada por su
nombre.

## 5. Proponer una idea

No es necesario escribir una especificación técnica. La idea puede expresarse en
lenguaje natural.

Ejemplo:

> Quiero investigar una estrategia para EURUSD en H4. Comprará cuando el precio
> supere el máximo de los últimos 20 períodos y venderá cuando pierda el mínimo de
> los últimos 10. Usará un stop basado en volatilidad, arriesgará 50 dólares por
> operación y mantendrá como máximo una posición abierta.

Una descripción útil responde, al menos, estas preguntas:

| Pregunta | Ejemplo |
|---|---|
| ¿Qué instrumento utilizará? | EURUSD |
| ¿En qué temporalidad? | H4 |
| ¿Cuándo entrará? | Al romper un máximo reciente |
| ¿Cuándo saldrá? | Stop, objetivo o señal contraria |
| ¿Cuánto arriesgará? | 50 USD por operación |
| ¿Cuántas posiciones podrá mantener? | Una |
| ¿Qué comportamiento pretende capturar? | Tendencias prolongadas |

El agente puede proponer valores secundarios cuando falten. Sin embargo, debe
distinguir entre completar un detalle y cambiar la hipótesis. Cambiar la lógica
central después de observar resultados produce una estrategia diferente.

### Mensaje recomendado

```text
Quiero investigar la siguiente estrategia:

[descripción de la estrategia]

Primero revisa si ya investigamos una familia similar. Después propón una
campaña completa con símbolo, temporalidad, entrenamiento, validación, período
OOS, límites y configuración de robustez.

No crees la campaña todavía. Explica las decisiones de forma sencilla y
verifica que el período OOS no haya sido utilizado anteriormente.
```

### Preparar la solicitud que se registrará mediante MCP

En este punto el agente puede interpretar la idea, detectar ambigüedades y
preparar el artefacto tipado, pero todavía no debe llamar a
`submit_research_request`: toda solicitud queda vinculada a una campaña
persistida y la sesión MCP debe abrirse con ese identificador. Primero cree la
campaña y complete el vínculo descrito en las secciones 6 y 7.

## 6. Diseñar la campaña

Una campaña representa un experimento completo. Contiene:

- la hipótesis;
- el instrumento y la temporalidad;
- las ventanas históricas;
- los parámetros que pueden ajustarse;
- las pruebas que debe superar la estrategia;
- el número máximo de intentos y otros límites.

Estos límites evitan probar variantes indefinidamente hasta encontrar por azar
una combinación favorable.

### Período de entrenamiento

Es el historial disponible para desarrollar y ajustar la estrategia. En esta zona
se pueden comparar parámetros, diagnosticar problemas y corregir el diseño.

### Período de validación

Es una separación adicional para organizar y comprobar la investigación antes de
la evaluación final.

### Período OOS

OOS significa *out of sample* o fuera de muestra. Es el historial reservado para
la prueba final.

Puede entenderse mediante esta comparación:

- entrenamiento: estudiar;
- validación: practicar;
- OOS: rendir el examen.

Si el período OOS se consulta mientras se desarrolla la estrategia, deja de ser
una evaluación independiente.

No debe utilizarse para:

- elegir parámetros;
- comparar temporalidades;
- seleccionar filtros;
- decidir stops u objetivos;
- realizar diagnósticos;
- comprobar rápidamente si una modificación funciona.

El OOS debe ser histórico, estar disponible en el momento de crear la campaña y
no haber sido explorado previamente. Esperar datos futuros corresponde a la
incubación en demo, no a la evaluación histórica OOS.

### Decisiones que quedan fijadas

Al crear la campaña se fijan sus fechas, límites y configuración de robustez. Si
esa configuración contiene un error importante, debe crearse una campaña nueva;
no debe modificarse silenciosamente después de conocer resultados.

También queda fijado un **perfil inmutable de ejecución del tester**. Debe
describir valores reales de la terminal y del símbolo: build y agente del tester,
broker/servidor/modo de cuenta, contrato del símbolo, volumen, spread, comisión,
swaps, deslizamiento, sesiones, zona horaria y snapshot exacto del dataset. El
`dataset_sha256` es el SHA-256 de los bytes UTF-8 exactos de
`dataset_snapshot_json`. No copie valores de fixtures o ejemplos sin medirlos:
un perfil incorrecto exige una campaña nueva y una desviación posterior se
rechaza antes de confiar en el resultado.

### Crear con Doctor y seleccionar desde React

Primero cree `declaraciones-perfil.json` con `symbol`, `base_symbol`, `model`,
`deposit`, `tester_agent`, `commission_per_lot`, `slippage_points`, `sessions`,
`timezone`. Los dos primeros eligen el contrato; declare el resto con mediciones
reales. Se exige `model: 4`; no use fixtures.

El modo profesional de Doctor construye el manifiesto automáticamente: deriva las
ventanas exactas de la campaña y del pipeline, abre la terminal registrada bajo
propiedad del proceso, lee los ticks reales con `CopyTicksRange` por bloques, valida
conteos y hashes, persiste el perfil inmutable y crea la campaña con su vínculo.
`dataset_snapshot_json` y `dataset_sha256` no se declaran manualmente en este modo.

Prepare `campana-profesional.json` con `campaign_id`, `spec`, `limits`, las seis
fechas, `symbol` y `period`. El pipeline debe incluir `true_walk_forward`. Con API y
MT5 cerrados, capture y vincule todo en una sola operación sancionada:

```powershell
.\.venv\Scripts\python.exe -m rtb.doctor `
  --database research.db --registry config/terminals.yaml `
  --pipeline config/pipeline-h4.json `
  --capture declaraciones-perfil.json `
  --capture-professional campana-profesional.json `
  --terminal-id research_01 --json
```

La clave `RTB_PROFESSIONAL_EVIDENCE_KEY` debe estar inyectada por el gestor de
secretos antes de iniciar el comando. La captura manual sin
`--capture-professional` sigue disponible para diagnóstico, pero sus declaraciones
de dataset no convierten un perfil en profesional ni en `READY`.

La salida JSON incluye el `profile_id`, el `campaign_id` público que debe buscar
en React y el `campaign_row_id` interno. Doctor ya creó y vinculó esa campaña:
no vuelva a crearla desde React ni reutilice el mismo identificador en el
formulario de creación.

Después ejecute doctor **sin** `--capture` para comprobar el estado final:

```powershell
.\.venv\Scripts\python.exe -m rtb.doctor `
  --database research.db --registry config/terminals.yaml `
  --pipeline config/pipeline-h4.json --json
```

Continúe solo con `"ready": true` y `"blockers": []`. `READY` acredita un
manifiesto v2 observado por la terminal, contrato, período, ventanas exactas y
cobertura no vacía. Sigue sin demostrar rentabilidad: solo confirma que la
infraestructura profesional está preparada.

Abra **Campaigns**, busque el `campaign_id` mostrado por Doctor y entre en su
detalle. Revise las fechas, límites, ejes, robustez y perfil inmutable ya
almacenados. React no escribe ni captura perfiles. Pulse **Work on this
campaign** y reinicie la sesión MCP/TUI; una sesión abierta conserva el vínculo
anterior.

```text
Aprobado. Abre en React la campaña <campaign-id> creada por Doctor. No crees otra. Actívala solo cuando revise su id.
```

## 7. Abrir una sesión nueva por campaña

Cada sesión del agente queda vinculada a una campaña cuando comienza. Una sesión
que ya estaba abierta puede continuar apuntando a la campaña anterior aunque se
haya creado otra.

El orden correcto es:

1. abrir la campaña que Doctor acaba de crear y pulsar **Work on this campaign**, o pulsarlo en una campaña anterior;
2. cerrar la sesión actual del cliente LLM;
3. abrir una sesión nueva desde el directorio del proyecto;
4. indicar el identificador de la campaña;
5. pedir al agente que confirme el vínculo antes de trabajar.

Mensaje recomendado:

```text
Trabaja exclusivamente sobre la campaña <campaign-id>. Verifica primero que la
sesión esté vinculada correctamente. Después lleva la idea hasta obtener un
candidato GENERATED, pero no consumas el período OOS sin mi autorización
explícita.
```

La confirmación de React significa “archivo listo para el próximo arranque”; no
significa que una sesión MCP abierta ya cambió. Terminar una campaña no exige
detener servicios ni cerrar MetaTrader. La sesión
nueva es necesaria para cargar la campaña correcta, no para limpiar procesos.

### Registrar la solicitud vinculada mediante MCP

Ya dentro de la sesión vinculada, el agente utiliza
`submit_research_request`, `get_research_request`, `list_research_requests` y
`advance_research_request`. RTB-MT5 valida y conserva la instrucción exacta, su
hash, las suposiciones, las ambigüedades, el modo y cada checkpoint; no vuelve a
interpretar el texto con otro modelo.

- **AUTOMATIC:** el agente externo sigue inmediatamente la siguiente acción MCP
  hasta llegar a un bloqueo, una aclaración necesaria o un resultado terminal.
- **STAGED:** el agente se detiene después de cada checkpoint durable y espera la
  indicación humana para efectuar la siguiente llamada.

Es comportamiento del agente TUI, no un proceso autónomo del backend. La página
**Research request monitoring** permite cargar una campaña y observar etapa,
resultado, ambigüedades, evidencia y linaje. Solo ejecuta consultas GET: no crea,
reanuda ni modifica solicitudes.

## 8. Construir el candidato

El agente utiliza las herramientas MCP para llevar la idea hasta un candidato
concreto.

### Revisar intentos anteriores

Busca estrategias parecidas para evitar repetir una familia que ya fue medida sin
introducir una diferencia real.

### Registrar el diseño

Convierte la explicación humana en reglas exactas de entrada, salida, riesgo,
parámetros y comportamiento esperado.

### Generar el EA

Crea el programa que MetaTrader 5 podrá compilar y ejecutar.

### Compilar

MetaTrader verifica que el código pueda convertirse en un EA ejecutable.

### Realizar comprobaciones

El sistema comprueba que el programa coincida con la estrategia declarada. Entre
otras cosas, revisa entradas, salidas, cálculo de riesgo y límites operativos.

### Ejecutar un smoke test

Es una prueba breve destinada a detectar errores básicos. Comprueba que el EA
pueda ejecutarse, producir operaciones y generar resultados válidos. No demuestra
rentabilidad.

### Crear el candidato

Cuando el diseño supera esas comprobaciones, se congela y se crea un candidato en
estado:

```text
GENERATED
```

En este punto el período OOS todavía puede permanecer sin utilizar.

### Conducir un candidato acuñado desde React

En **Candidate detail**, seleccione la terminal y escriba la ruta del pipeline
validado, por ejemplo `config/pipeline-h4.json`; el valor inicial
`config/pipeline.json` es solo un placeholder. Pulse **Check readiness** y
resuelva los blockers. La tabla de procesos es de solo lectura: si una
instancia bloquearía el launch guard, ciérrela usted. No existe kill por nombre
de imagen ni por PID descubierto.

**Drive pipeline** crea un job durable y muestra `queued`, `running`,
`succeeded`, `refused`, `failed` o `lost`. El polling confirma primero el estado
del job y después actualiza dossier y readiness; no publica terminalidad sobre
una proyección antigua. Antes del OOS, el servidor exige la confirmación además
del diálogo de React.

### Alternativa CLI

La CLI pública conduce exactamente un candidato `GENERATED` o reanuda uno que
ya avanzó. `--config` y `--tick-pin-terminal-dir` son obligatorios en cada
invocación, incluida una reanudación:

```powershell
.\.venv\Scripts\python.exe -m rtb.orchestrator `
  --candidate-id <candidate-id> `
  --db research.db `
  --registry config/terminals.yaml `
  --terminal-id research_01 `
  --config config/pipeline-h4.json `
  --symbol EURUSD `
  --period H4 `
  --tick-pin-terminal-dir C:/MT5/Research-01
```

El directorio declarado se utiliza para atestar el dataset de ticks de la
campaña. Si sus bytes cambian después de quedar fijados, el programa se niega a
continuar; no debe omitirse ni sustituirse para eludir esa comprobación.

La salida estándar contiene un único documento JSON, salvo los errores de forma
de argumentos de `argparse`. Los resultados de negocio son `APPROVED`,
`REJECTED_BY_GATE` e `INCONCLUSIVE`; los rechazos de precondición utilizan
`REFUSED` y las fallas reales, `FAILED`.

### Servicio autónomo completo

El código también ofrece
`rtb.orchestrator.autonomous.run_autonomous_design_pipeline()`. Este servicio
compone registro, generación acotada, verificación, minting y el mismo driver de
candidato, y puede reanudarse desde el estado persistido. Protege el handoff
para que dos invocaciones concurrentes no creen o despachen dos candidatos.

No existe una CLI pública para este servicio. El proceso que lo llama debe
aportar un diseño ya tipado y validado, identidades, límites, dependencias
deterministas de generación/verificación, una terminal de investigación
aprobada y el origen del pin de ticks. No interpreta lenguaje natural ni elige o
invoca un modelo; la autoría normal pertenece al agente TUI mediante MCP.

## 9. Qué debe informar el agente

La persona no necesita seguir cada comando. El agente debe resumir:

- qué diseño construyó;
- qué parámetros utiliza;
- qué comprobaciones ejecutó;
- si el EA compiló;
- si produjo operaciones;
- dónde quedaron los informes;
- cuál es el estado actual;
- qué decisión humana necesita para continuar.

Después de cada backtest debe presentar las mediciones, no solamente un veredicto.
Como mínimo:

- ganancia o pérdida;
- cantidad de operaciones;
- drawdown;
- factor de beneficio;
- porcentaje de operaciones ganadoras;
- ganancia y pérdida promedio;
- período máximo sin nuevos máximos;
- fechas reales de las operaciones.

### Recuperación de jobs heredados

Los jobs iniciados por la UI quedan contenidos en un Windows Job Object antes de
ejecutar el payload. Al cerrar la API, se termina únicamente ese árbol propio;
RTB nunca mata procesos por nombre de imagen ni señaliza un PID descubierto.
La comprobación cubre el árbol completo, no solo el proceso raíz: un puerto de
finalización registra cada miembro y conserva handles de observación. Al quedar
vacío, RTB contrasta todos los códigos de salida y el recuento total. Si una
terminación afectó incluso solo a un descendiente, el job queda `lost`. Cuando
se invocó la terminación, solo la cobertura completa de todos los miembros puede
demostrar `INVOKED_NO_EFFECT` y conservar el resultado real; cualquier hueco
queda `lost` con diagnóstico indeterminado. Si la terminación no llegó a
invocarse, una finalización natural conserva su resultado aunque exista un hueco
de telemetría, porque ese hueco no es evidencia de que RTB afectara el árbol.

Una base actualizada desde el esquema 31 puede contener jobs activos heredados.
La migración conserva esas filas y su evidencia, incluso si se solapan. Con la
API detenida, el único procedimiento autorizado para liberar jobs cuyo proceso
ya no existe es:

```powershell
.\.venv\Scripts\python.exe -m rtb.api --db research.db --recover-operator-jobs
```

El comando realiza un preflight de solo lectura y no envía señales. Solo libera
un job heredado cuando el último reinicio verificado del sistema es posterior a
la identidad temporal registrada del proceso; la ausencia del PID raíz no basta
porque puede quedar un nieto huérfano. Si encuentra un job en cola, evidencia
incompleta, un proceso vivo o ambiguo, un terminal asociado u otra API para la
misma base física, rechaza toda la operación sin migrar ni modificar la base.
También rehúsa una base con hardlinks antes de abrir SQLite, para no crear un
segundo par `-wal`/`-shm` bajo otro nombre. La preparación de migration 032 queda
atada a `user_version` y al hash canónico del esquema; ambos se comparan otra
vez dentro de `BEGIN EXCLUSIVE` antes de ejecutar DDL o cambiar un job.

### Recuperación y migraciones de la base

El esquema actual es 44 y sus migraciones son únicamente hacia adelante. No copie
manualmente una base activa en modo WAL: el archivo principal sin sus sidecars
puede no contener la transacción más reciente. Detenga todos los procesos y use
`rtb.storage.migration_cli migrate` y `verify` como se indica en la sección 4.

Si debe volver a la copia creada por `migrate`, mantenga todo detenido y ejecute:

```powershell
.\.venv\Scripts\python.exe -m rtb.storage.migration_cli restore `
  --db research.db --backup <archivo-backup-verificado>
.\.venv\Scripts\python.exe -m rtb.storage.migration_cli verify --db research.db
```

`restore` exige el `.sha256` hermano y rechaza bases activas o sidecars WAL/SHM.
El rollback restaura la copia completa; nunca ejecuta una migración inversa.

## 10. Autorizar la evaluación OOS

Consumir el OOS es la decisión irreversible más importante de la campaña.

Antes de autorizarla, debe revisarse:

- el resultado del entrenamiento;
- la cantidad de operaciones;
- el drawdown;
- los parámetros seleccionados;
- el resultado de la optimización;
- las advertencias conocidas;
- la confirmación de que el OOS continúa sin utilizarse.

Mensaje de revisión:

```text
Muestra el resumen completo de la evidencia disponible antes del OOS. No lo
ejecutes todavía. Indica qué limitaciones o problemas podrían invalidar esta
investigación.
```

Mensaje de autorización:

```text
Autorizo consumir el período OOS de esta campaña una única vez. Continúa con el
pipeline completo y detente solamente cuando obtengas aprobación, rechazo o un
resultado inconcluso.
```

Una ejecución iniciada desde un candidato anterior al OOS puede continuar hasta
esa etapa en la misma operación. Por eso la autorización debe producirse antes de
iniciar el recorrido completo.

## 11. Pruebas de evaluación

### Backtest de entrenamiento

Mide cómo se comportó la estrategia en el historial permitido para desarrollo.
El estado `BACKTESTED` significa que la prueba fue ejecutada y registrada; no
significa que la estrategia sea rentable.

### Optimización

Prueba combinaciones dentro de los rangos definidos. También exige evidencia
utilizable y un número suficiente de operaciones. Si todas las combinaciones
medidas pierden dinero, el candidato se rechaza.

### OOS

Evalúa los parámetros seleccionados sobre el período reservado. Su valor depende
de que esos datos no hayan influido anteriormente en el diseño.

### Walk-forward

Comprueba el comportamiento en diferentes fragmentos históricos. Ayuda a detectar
estrategias cuyo beneficio depende de una sola etapa favorable.

### Sensibilidad

Modifica ligeramente los parámetros seleccionados. Una estrategia razonablemente
estable debería tolerar pequeños cambios sin derrumbarse.

### Monte Carlo

Somete los resultados a variaciones estadísticas para estudiar drawdowns, rachas
de pérdidas, orden de operaciones y escenarios de costos más adversos. No predice
el futuro; mide fragilidad.

Las evaluaciones nuevas también conservan un artefacto visual acotado producido
desde la matriz original: balance observado, bandas p05/p10/p25/p50/p75/p90/p95
y entre 20 y 25 trayectorias representativas deterministas. Esas trayectorias
son una muestra, no todas las simulaciones, y describen balance realizado por
operación, no equity intratrade.

## 12. Consultar resultados en la interfaz web

La interfaz se abre en `http://localhost:5183` y es la superficie operativa
principal, además de la superficie de observación.

| Sección | Uso |
|---|---|
| Campaigns | Consultar y crear campañas mediante el schema del backend. |
| Research request monitoring | Consultar solicitudes, checkpoints, ambigüedades, evidencia y linaje creados mediante MCP. |
| Campaign detail | Ver evidencia, preparar el binding y usar el checklist de autoría MCP. |
| Candidate detail | Revisar evidencia, readiness, procesos y progreso del drive. |
| Reports | Abrir informes detallados de las ejecuciones. |
| Approved packages | Consultar aprobados y preparar una carpeta confinada para copia manual. |
| Audit results | Ejecutar auditorías bajo demanda y revisar resultados anteriores. |

La excepción deliberada es la autoría: React ofrece checklist, brief y
proyecciones de solicitudes, pero no recibe instrucciones, crea o avanza
solicitudes, edita MQL5 ni duplica compile/smoke/semantic/mint. Esas capacidades
permanecen en MCP por diseño.

### Qué presenta el expediente del candidato

El dossier reúne el resultado y su motivo, la línea temporal de etapas, el
linaje diseño-generación-candidato, todos los intentos de optimización, las
métricas con unidades y umbrales, la procedencia de informes, comparaciones y
limitaciones. Distingue evidencia aprobada, fallida, inconclusa, no alcanzada,
heredada e indisponible; no convierte todas las ausencias en un mismo estado ni
utiliza JSON crudo como explicación principal.

### Costo de búsqueda y Deflated Sharpe

Los sidecars de backtest guardan el número de intentos, Sharpe por operación,
confianza sin corrección, barra de selección, Deflated Sharpe y la advertencia de
aproximación. El sidecar de aprobación reutiliza ese costo de búsqueda del
out-of-sample cuando está disponible, sin recalcularlo. Los sidecars de la grilla
de optimización contienen las métricas del punto seleccionado y su procedencia,
pero intencionalmente no incluyen `search_cost`; los informes de robustez y
comparación no generan sidecar de métricas. El índice y la API muestran la
corrección solamente cuando el conteo y ambas confianzas forman un conjunto
válido. Un sidecar antiguo o dañado no oculta el informe: el costo de búsqueda
queda marcado como no disponible.

### Dos superficies de Monte Carlo

El informe HTML estático de Monte Carlo presenta las escaleras agregadas de
drawdown, beneficio, rachas y expectativa. No dispone de la matriz ni reconstruye
un cono.

El dossier React consulta por separado el artefacto persistido por la migración
030 y muestra el fan chart completo, su procedencia y una tabla textual
equivalente. Para candidatos anteriores puede aparecer `legacy_absent`; también
puede informar `malformed` o `unsupported`. Ninguno de esos estados provoca una
nueva simulación durante la lectura, y las métricas agregadas permanecen
visibles.

## 13. Interpretar el resultado

### Rechazo antes del OOS

Puede producirse por un error real de compilación, un smoke test sin operaciones
suficientes o una optimización cuyos puntos medidos resultan improductivos.

Resultado:

```text
Candidato: CANDIDATE_REJECTED
Campaña: continúa ACTIVE
OOS: todavía no utilizado
```

Puede estudiarse otro diseño dentro de la misma campaña si todavía existe
presupuesto y la nueva variante representa la hipótesis original.

Mensaje recomendado:

```text
Explica por qué fue rechazado. Separa problemas del diseño, problemas técnicos y
falta de evidencia. No generes otra variante hasta que la causa esté clara.
```

### Rechazo en OOS o después

Puede ocurrir en OOS, walk-forward, sensibilidad o Monte Carlo.

Resultado:

```text
Candidato: CANDIDATE_REJECTED
Campaña: CAMPAIGN_REJECTED
OOS: consumido
```

La campaña queda cerrada porque su evaluación final ya fue observada. No debe
cambiarse un criterio o parámetro y repetirse el mismo período como si todavía
fuera desconocido.

Mensaje recomendado:

```text
Cierra la investigación. Resume qué aprendimos, qué etapa rechazó la estrategia y
qué evidencia justificaría, o no, crear una hipótesis nueva.
```

### Resultado inconcluso

`INCONCLUSIVE` significa que el sistema no pudo aprobar ni rechazar con evidencia
suficiente. Puede deberse a un problema de MetaTrader, un informe faltante, datos
insuficientes o una ejecución temporalmente fallida.

Antes de modificar la estrategia debe determinarse si falló el experimento, la
infraestructura o la calidad de los datos.

En la salida de la CLI, `REJECTED_BY_GATE` corresponde al rechazo normal del
candidato y `INCONCLUSIVE` conserva la etapa donde se detuvo, el mensaje de
falla, los intentos y un `retry_hint` orientativo. Este indicio no reemplaza el
diagnóstico: puede sugerir que repetir ayudaría sin conocer la causa externa.

### Aprobación para demo

`APPROVED_FOR_DEMO` significa que:

- el candidato superó las pruebas declaradas;
- existe evidencia completa;
- los parámetros finales quedaron congelados;
- se creó un paquete aprobado;
- merece una evaluación controlada en demo.

No significa:

- rentabilidad futura garantizada;
- autorización automática para operar en real;
- despliegue automático;
- ausencia de riesgo.

En la salida de la CLI, esta clasificación aparece como `APPROVED`; el estado
persistido del candidato es `APPROVED_FOR_DEMO`.

**Ruta profesional actual:** el driver estándar compone los perfiles, receipts
atestados, control de intentos, validación causal, true walk-forward, OOS final y
gate profesional sobre la misma identidad de candidato. Por eso una campaña
nueva vinculada a un perfil puede llegar por la ruta normal de React/CLI a
`APPROVED_FOR_DEMO` cuando supera todos los gates. Antes de iniciar la conducción,
configure `RTB_PROFESSIONAL_EVIDENCE_KEY` como se indica en la sección 4; la API
y la CLI la validan antes de cualquier mutación profesional o creación de
procesos. Si la evidencia falta, está mal formada o no coincide, el resultado
correcto sigue siendo rechazo o `INCONCLUSIVE`; nunca fuerce ni rellene
manualmente la aprobación.

## 14. Revisar y exportar una estrategia aprobada

Antes de exportarla:

```text
Revisa el expediente completo del candidato aprobado. Explica sus fortalezas,
debilidades, drawdown esperado, estabilidad, cantidad de operaciones y
limitaciones. No lo exportes todavía.
```

Después de la revisión:

```text
Exporta el paquete aprobado para demo y verifica su integridad. No instales ni
modifiques nada fuera del directorio de exportación.
```

En **Approved packages**, pulse **Prepare folder for terminal**. La API inicia
el composition root cerrado `rtb.approved` y devuelve una ruta confinada. Eso
no instala el EA ni lo copia a MT5. El comando siguiente es la alternativa CLI.

El comando interno es:

```powershell
.\.venv\Scripts\python.exe -m rtb.approved `
  --candidate-id <candidate-id> `
  --db research.db
```

El paquete queda en:

```text
backend\var\approved\<candidate-id>\
```

Incluye el EA, archivos auxiliares, parámetros aprobados, manifiesto,
comprobaciones de integridad e instrucciones.

## 15. Instalar manualmente en demo

RTB-MT5 no instala estrategias ni controla operaciones. Una persona debe:

1. revisar el README del paquete;
2. abrir la instalación demo de MetaTrader 5;
3. copiar los archivos a las carpetas indicadas;
4. abrir el gráfico del símbolo correcto;
5. seleccionar la temporalidad correcta;
6. cargar el EA;
7. utilizar exactamente los parámetros aprobados;
8. comprobar el identificador de la estrategia;
9. habilitar la operación desde MetaTrader.

Modificar reglas o parámetros significa que ya no se está evaluando exactamente
la estrategia aprobada.

## 16. Incubación en demo

La incubación observa la estrategia con datos actuales. No sustituye al OOS:

- OOS evalúa historial reservado;
- demo evalúa comportamiento operativo actual.

Durante la incubación debe observarse:

- apertura y cierre correctos de operaciones;
- riesgo real por operación;
- efecto de costos y deslizamientos;
- drawdown;
- cantidad de operaciones;
- errores operativos;
- correspondencia entre comportamiento y diseño.

La duración no debe evaluarse únicamente en días. Una estrategia de baja
frecuencia necesita suficientes operaciones y variedad de condiciones antes de
obtener una conclusión útil.

## 17. Ejecutar auditorías desde React

La superficie principal es **Run audit**. Ábrala desde el expediente del
candidato o desde la navegación, seleccione la terminal `audit_readonly`, indique
la ventana UTC y confirme **Run audit**. React envía la solicitud validada a
`POST /audits/run`; el resultado queda persistido y puede revisarse en **Audit
results** o desde el paquete aprobado. La auditoría solo lee cuenta, historial y
mercado: no abre, modifica ni cierra operaciones.

Para automatización avanzada se puede invocar directamente el mismo endpoint
HTTP con `terminal_id`, el identificador numérico `candidate_id`,
`window_start_utc` y `window_end_utc`. Un integrador Python también puede llamar
`rtb.audit.runner.run_audit()` con una conexión envuelta en
`ReadOnlyMT5Proxy`. Son alternativas de integración, no un segundo flujo de
operador; la UI sigue siendo el camino normal y conserva la misma validación del
servidor.

### PASS

El comportamiento observado permanece dentro de los límites permitidos durante
la ventana auditada. No garantiza resultados futuros.

### FAIL

La comparación pudo realizarse y detectó una desviación superior a la permitida.
El agente debe indicar qué métrica falló, cuánto se desvió, cuál era el límite y
qué evidencia se utilizó.

RTB-MT5 no detiene el EA. La decisión y la acción siguen siendo humanas.

### BLOCKED

No existe evidencia suficiente o confiable para decidir. No es una aprobación
implícita. Debe investigarse la causa o esperarse más evidencia antes de continuar.

## Reanudar y solucionar problemas

No existe una opción `--resume`. Para reanudar, ejecute otra vez la CLI con el
mismo candidato, la misma configuración y el mismo origen del pin de ticks. El
driver vuelve a leer el estado persistido y no repite las etapas write-once ya
confirmadas.

Antes de repetir un resultado `INCONCLUSIVE`, revise `failure`, `stopped_at`,
`attempts` y `retry_hint`; compruebe también terminal, base, registro, workspace,
configuración y dataset. Un candidato `APPROVED_FOR_DEMO` o
`CANDIDATE_REJECTED` ya es terminal y no debe redispatcharse.

| Problema | Comprobación |
|---|---|
| `ModuleNotFoundError: rtb` | Ejecute `uv sync --locked --all-extras` y verifique con `.\.venv\Scripts\python.exe -c "import rtb"`. |
| No existe `research.db` | Ejecute `.\.venv\Scripts\python.exe -m rtb.api --db research.db --init-db`. |
| Puerto 8010 o 5183 ocupado | Ejecute `.\.venv\Scripts\python.exe scripts\dev.py --status`; el lanzador no terminará un proceso ajeno. |
| La UI no conecta | Abra exactamente `http://localhost:5183` y confirme la API en `http://127.0.0.1:8010`. |
| MT5 es rechazado como proceso ajeno | Cierre la instancia iniciada manualmente y deje que el runner abra la suya. |
| El agente sigue en la campaña anterior | Vuelva a vincular la campaña y reinicie o reconecte el cliente MCP; el proceso no relee el archivo en caliente. |
| La configuración no coincide | Seleccione el JSON real creado y validado en la sección 4; `config/pipeline.json` es solo un placeholder de React. Confirme que incluye `true_walk_forward` y coincide con el pin de la campaña. No cambie el pin después de observar resultados. |
| Cambió el dataset de ticks | Investigue el origen de los bytes. No omita `--tick-pin-terminal-dir` ni fuerce la continuación. |
| No aparece el fan chart | Consulte `legacy_absent`, `malformed` o `unsupported`; la lectura no reconstruye evidencia faltante. |
| No aparece Deflated Sharpe | El sidecar puede ser heredado, inválido o carecer del conteo y las confidencias necesarias. |

## 18. Mensajes recomendados por etapa

### Comenzar una idea

```text
Quiero investigar esta estrategia: [descripción]. Revisa intentos anteriores y
propón una campaña. No ejecutes nada irreversible todavía.
```

### Seleccionar la campaña creada por Doctor

```text
Aprobado. Abre en React la campaña <campaign-id> creada por Doctor. No crees
otra. Pulsa Work on this campaign; después reiniciaré la sesión.
```

### Construir el candidato

En una sesión nueva:

```text
Trabaja exclusivamente sobre <campaign-id>. Lleva la estrategia hasta GENERATED.
No consumas el OOS.
```

### Revisar antes del OOS

```text
Muestra los resultados previos al OOS, los parámetros seleccionados y las
principales limitaciones. No ejecutes todavía la evaluación final.
```

### Autorizar el OOS

```text
Autorizo consumir una única vez el OOS de esta campaña. Continúa hasta un
resultado terminal o inconcluso.
```

### Analizar un rechazo

```text
Explica el rechazo en términos de negocio, no solamente mediante nombres
internos. Separa falta de rentabilidad, fragilidad, falta de operaciones y
problemas técnicos.
```

### Preparar demo

```text
Revisa el expediente aprobado y exporta el paquete para demo. Verifica que los
parámetros exportados sean exactamente los aprobados.
```

### Auditar demo

Abra **Run audit** en React desde el candidato aprobado, seleccione
`darwinex_demo`, indique la ventana y confirme. Revise después el veredicto y la
evidencia en **Audit results**.

## 19. Reglas operativas

1. Utilizar una sesión nueva del agente para cada campaña.
2. Reservar el OOS antes de explorar la estrategia.
3. No utilizar el OOS para corregir el diseño.
4. No cambiar criterios después de observar un rechazo.
5. No confundir `BACKTESTED` con rentable.
6. No confundir `APPROVED_FOR_DEMO` con apta para real.
7. Utilizar los parámetros congelados del paquete aprobado.
8. Mantener instalación y control de operaciones bajo responsabilidad humana.
9. Utilizar la UI como superficie operativa principal; la autoría permanece en MCP.
10. Exigir siempre mediciones, no solamente un veredicto.

## 20. Lista de comprobación diaria

- [ ] La terminal está abierta en el directorio correcto.
- [ ] `RTB_PROFESSIONAL_EVIDENCE_KEY` está cargada desde el gestor antes de iniciar los servicios.
- [ ] `scripts/dev.py --status` confirma que API y React pertenecen a este checkout.
- [ ] El cliente LLM cargó las instrucciones y herramientas del proyecto.
- [ ] La sesión está vinculada a la campaña correcta.
- [ ] La hipótesis y el riesgo están claramente declarados.
- [ ] El período OOS permanece sin explorar.
- [ ] El agente muestra métricas junto con cada veredicto.
- [ ] Las decisiones irreversibles requieren autorización humana.
- [ ] Los informes pueden consultarse desde la interfaz web.
- [ ] Un rechazo se registra y analiza sin manipular criterios.
- [ ] Un paquete aprobado se instala primero en demo y de forma manual.

## 21. Resumen final

El uso normal del programa es:

```text
Idea en lenguaje natural
  -> Doctor: capturar el perfil, crear la campaña y mostrar su campaign_id
  -> React: abrir esa campaña y revisar su pin write-once
  -> reabrir la sesión MCP con el binding de esa campaña
  -> TUI + MCP: registrar la solicitud y resolver sus checkpoints
  -> MCP: revisar intentos, diseñar, verificar y acuñar el candidato GENERATED
  -> React: comprobar readiness y procesos sin matar terminales
  -> React: confirmar el gasto OOS y conducir el pipeline
  -> React: revisar rechazo o resultado inconcluso; aprobación solo con evidencia profesional completa
  -> React: Prepare folder for terminal únicamente para un paquete realmente aprobado
  -> persona: copiar e instalar manualmente en demo
  -> React: Run audit y revisar auditorías de solo lectura
  -> decisión humana de continuar o detener
```

React conduce y observa el recorrido operativo; el agente TUI mediante MCP
conserva en exclusiva la interpretación, autoría y verificación del EA.
RTB-MT5 aplica las reglas y conserva la evidencia.
MetaTrader 5 ejecuta las pruebas. La persona responsable define el objetivo,
autoriza el gasto OOS, instala manualmente en demo y conserva el control sobre
toda decisión que pueda afectar una cuenta demo o real.

## 22. Expediente profesional de solo lectura

El expediente del candidato muestra primero el estado, la siguiente acción,
los bloqueos, el estado OOS, la identidad y procedencia del perfil, causalidad,
true walk-forward, costo total de búsqueda, intentos autenticados y checkpoints.
Abrir o refrescar este expediente solo ejecuta lecturas. Si una identidad,
receipt, checkpoint o resumen no puede revalidarse, la interfaz muestra
`INCONCLUSIVE`; nunca completa ni corrige evidencia desde React.

Para una campaña con perfil de ejecución, el archivo de pipeline debe declarar
`true_walk_forward` (`mode`, `n_windows`, `train_days`, `validation_days` y
`step_days`). La API rechaza el handoff antes de lanzar el driver si falta esa
sección. Los controles de conducción continúan siendo un handoff al driver
estándar; no son una ejecución MT5 embebida en la vista del expediente.
