# Guía de uso de RTB-MT5 mediante un asistente LLM

Esta guía permite conducir una investigación completa sin conocimientos de
programación. La persona conversa con un modelo LLM desde una TUI (interfaz
conversacional en la terminal); el modelo ejecuta las herramientas y comandos.
RTB-MT5 valida y conserva la evidencia, MetaTrader 5 realiza las pruebas y React
permite observar el estado.

> **Idea principal:** usted aporta la hipótesis, los datos reales y las
> decisiones. El LLM prepara y secuencia el trabajo. React y FastAPI muestran y
> coordinan acciones cerradas, pero no son el autor de la estrategia.

> **Fidelidad de ejecución:** toda campaña nueva fija atómicamente la política
> canónica `execution_fidelity` `funnel-v1`, incluso sin `screening_opt_in`.
> Omitir el campo usa esa política; `null`, una forma inválida o un perfil en
> conflicto se rechazan. Una campaña histórica sin pin no se migra ni se repinea:
> una unidad posterior se detiene antes de lanzar el tester.

## Salvaguarda portable para investigación y mantenimiento

### Etapa actual: estabilización del programa

La salvaguarda local de edición de Pi está pausada explícitamente en este proyecto
mediante `.pi/settings.json`:

```json
{
  "extensions": ["-extensions/rtb-boundary.ts"]
}
```

Durante esta etapa, Pi normal puede editar el programa y ejecutar las comprobaciones
existentes necesarias para las correcciones solicitadas sin pedir autorización por cada
archivo o respuesta. Esto no habilita refactorizaciones ajenas, cambios indiscriminados
ni criterios económicos más permisivos. Model1 continúa reservado para exploración y
Model4 para revalidación decisiva y OOS final. Tampoco concede autoridad adicional sobre
campañas, operaciones reales, datos históricos, procesos ajenos, publicaciones,
servicios ni configuración global, de Windows o del sistema operativo.

La pausa no se revierte automáticamente ni depende de prometer cero errores. Para
reactivar la salvaguarda cuando la persona lo decida, eliminá **únicamente** la entrada
`-extensions/rtb-boundary.ts` del arreglo `extensions`, conservá el resto de
`.pi/settings.json` y ejecutá `/reload`. Los launchers opcionales que cargan la extensión
con `-e` no corresponden a esta etapa.

El comportamiento descrito a continuación queda conservado para una futura
reactivación. El borrador de operaciones protegidas registrado en Engram #8617/#8618
permanece diferido y pendiente de verificación; no está probado, terminado ni aprobado.

Abrí Pi normalmente dentro del proyecto y describí lo que querés hacer. Tras la única
confirmación nativa de confianza del proyecto, `.pi/extensions/rtb-boundary.ts` inicia
silenciosamente en **RTB: research**. La investigación autorizada y desatendida sigue
operando, mientras `write`/`edit` integrados quedan limitados al binding
`config/active-research.json` y a `config/strategy-*.json` de primer nivel.

Para un cambio que la persona pidió explícitamente en código de aplicación, tests,
políticas o documentación, el modelo puede solicitar una única aprobación de
mantenimiento acotada. Pi muestra la tarea y los scopes mínimos normalizados; al
aprobar, permite escrituras sólo allí sin prompts por archivo. Rechazo, modo headless,
evidencia insuficiente o un fallo de ejecución nunca otorgan autoridad. Cancelar o
terminar el agente vuelve automáticamente a investigación; reload, nueva sesión,
resume y fork arrancan sin autoridad anterior. `bash`, `powershell` y `!`/`!!` siguen
bloqueados.

La extensión registra dos operaciones cerradas adicionales:

- `rtb_prepare_professional_profile` reutiliza la composición pública de
  `rtb.doctor --prepare-professional-profile`. Acepta sólo declaraciones
  `config/strategy-*.json`, un pipeline `config/pipeline-*`, el registro canónico y
  una base `.db` bajo `backend/var`; exige confirmación interactiva, puede abrir la
  captura MT5 propiedad de Doctor, pero no crea campañas ni modifica el binding.
- `rtb_run_scoped_verification` está disponible sólo después de una aprobación de
  mantenimiento vigente. No recibe comandos ni argumentos libres: elige una receta
  fija (`boundary-tests`, `boundary-ruff` o `boundary-node-check`), comprueba que sus
  archivos estén cubiertos por los scopes aprobados y ejecuta binario más argumentos
  directamente, sin shell.

Después de modificar la extensión, ejecutá `/reload` en Pi. El reload destruye la
instancia anterior y **no transfiere** su aprobación: la nueva instancia vuelve a
**RTB: research**. Para correr las verificaciones, solicitá otra autorización de
mantenimiento con los scopes exactos y recién entonces llamá las tres recetas. Un
resultado fallido o una receta desconocida no amplía autoridad.

La protección es cooperativa, no aislamiento del SO: MCP/backend nativos conservan su
propia autoridad y extensiones confiables o procesos externos quedan fuera del guard.
Detecta drift de aplicación, tests, políticas, dependencias, launchers, extensión y
config existente, lo informa y bloquea; nunca restaura, resetea, borra ni hace commit.

Los launchers son sólo troubleshooting opcional: `python -I
scripts/research_session.py` compone Pi con la misma extensión canónica; `python -I
scripts/maintenance_session.py --task "Actualizar guía" --scope docs` conserva su
confirmación explícita por sesión. `-I` es higiene de arranque de Python, no aislamiento
del SO.

## Ruta rápida: de una idea a una conclusión

1. Abra Pi normalmente dentro del proyecto y describa la tarea; la extensión cooperativa inicia en investigación. Use herramientas MCP/nativas, no un shell sin restricciones.
2. Pídale que compruebe instalación, MCP, base, MetaTrader 5 y servicios.
3. Describa el comportamiento de mercado que desea investigar.
4. Pídale que revise la memoria y los intentos registrados en RTB-MT5.
5. Revise hipótesis, ventanas, límites y pruebas. No autorice OOS todavía.
6. Autorice la preparación del pipeline, el perfil real y la campaña. El LLM
   crea los archivos, los valida y ejecuta Doctor.
7. Abra en React la campaña creada y pulse **Work on this campaign**.
8. En la sesión MCP abierta, pida al LLM que llame a `bind_campaign` y confirme
   el binding de esa campaña.
9. Confirme la interpretación exacta de la estrategia (identificador y revisión)
   y luego pida al LLM un candidato `GENERATED`, sin consumir OOS.
10. Revise la evidencia previa y decida si autoriza el único uso de OOS.
11. El LLM conduce el pipeline hasta rechazo, inconclusión o aprobación.
12. Cierre la investigación con un resumen auditable.

## 1. Qué puede y qué no puede hacer

RTB-MT5 investiga estrategias para MetaTrader 5. Intenta responder:

> ¿Esta hipótesis tiene evidencia suficiente para merecer una evaluación
> controlada en una cuenta demo?

Puede precisar una hipótesis, generar y compilar un Expert Advisor (EA), ejecutar
pruebas históricas, optimizar, medir robustez y conservar un expediente.

RTB-MT5 **no descubre edge de forma mágica**. Un posible *edge* es una ventaja
estadística plausible y repetible después de costos y riesgo. La persona o el
LLM formulan hipótesis; RTB-MT5 organiza la búsqueda y trata de refutarlas. Un
buen proceso puede terminar sin estrategias aprobadas.

El LLM puede proponer familias de hipótesis, pero son puntos de partida, no
hallazgos. Deben declarar qué comportamiento capturan, por qué podría persistir
y qué evidencia las refutaría.

## 2. Quién hace cada cosa

| Participante | Responsabilidad |
|---|---|
| Persona | Define el objetivo, aporta datos reales, resuelve ambigüedades, aprueba la interpretación antes de la autoría y autoriza decisiones irreversibles. |
| LLM en la TUI | Interpreta, revisa memoria, prepara artefactos, llama MCP, ejecuta comandos y explica evidencia. |
| RTB-MT5 | Valida contratos, limita intentos, protege OOS y conserva evidencia. No invoca otro modelo. |
| MetaTrader 5 | Compila el EA y ejecuta Strategy Tester. |
| React y FastAPI | Proyectan estado y ofrecen binding, readiness, drive, exportación y auditoría. React no escribe el EA. |

```text
Persona <-> TUI con LLM -> MCP/herramientas -> RTB-MT5 -> MetaTrader 5
                              |
                              +-> base e informes -> FastAPI/React
```

El servidor no encadena decisiones del LLM. En modo automático, el agente sigue
la `next_action` devuelta por MCP; en modo por etapas, se detiene después de
cada checkpoint.

## 3. Preparar la primera sesión

La persona no tiene que copiar comandos de esta guía. Debe abrir la TUI en el
proyecto y permitir que el LLM inspeccione y prepare el entorno.

Tenga disponibles:

- ubicaciones de las instalaciones de MetaTrader 5 para investigación;
- símbolo, broker, cuenta y condiciones que se medirán;
- acceso normal a su usuario de Windows;
- permiso para iniciar o cerrar las instancias de MT5 involucradas;
- período histórico deseado.

`config/terminals.yaml` solo contiene identificador, ruta y modo; nunca
credenciales. Las terminales `research` compilan y prueban. Las terminales
`audit_readonly` solo leen cuenta, historial y mercado. RTB-MT5 no construye
herramientas para enviar, modificar o cerrar órdenes.

### Mensaje copiable

```text
Prepara RTB-MT5 para una primera investigación, pero no lances una campaña.

Comprueba la instalación bloqueada, la base y su esquema, la conexión MCP, el
registro de terminales, MetaTrader 5, FastAPI/React y la autoridad local de
evidencia. Confirma que el modo personal no requiere introducir una clave.

Ejecuta tú los comandos necesarios. Si falta algo, explícame qué dato o decisión
debo aportar. Termina cada punto como LISTO, BLOQUEADO o NECESITA MI DECISIÓN.
No uses OOS ni modifiques campañas existentes.
```

Antes de continuar:

- [ ] El LLM confirma la copia correcta del proyecto.
- [ ] La base existe y su esquema es compatible.
- [ ] MCP presenta las herramientas de investigación.
- [ ] La terminal está registrada en modo `research`.
- [ ] No existe una instancia ajena de MT5 compitiendo con el runner.
- [ ] El modo personal puede crear o reutilizar la autoridad sin pedir una clave.
- [ ] React muestra el estado en `http://localhost:5183`.

### Arranque automático al iniciar sesión

En Windows puede registrar una única tarea por usuario:

```powershell
python scripts/install_autostart.py
python scripts/install_autostart.py --status
python scripts/install_autostart.py --remove
```

Antes de iniciar la API, `scripts/dev.py` actualiza automáticamente las bases de
datos de las corridas aisladas (misiones y pilotos) que quedaron en un formato
anterior del programa, para que sus resultados sigan visibles en la página de
resultados finales. Primero guarda una copia de seguridad verificada en
`backend/var/db-backups/isolated-upgrade-<fecha>/`, actualiza una copia aparte y
solo reemplaza la original si nadie la está usando y no cambió mientras tanto;
la original queda guardada junto a la copia. Si algo falla, la original queda
sin cambios. Nunca toca una corrida en ejecución ni cambia resultados guardados,
y nunca impide que la API arranque. Después borra solo las carpetas
`isolated-upgrade-<fecha>` con más de 15 días (nunca otras copias, y nunca una
que guarde la única copia de una base: solo borra cuando comprueba que la base
actual contiene todos los datos de la original). Si una actualización se cortó
a mitad del reemplazo, cada reinicio lo avisa como **attention** e indica dónde
está la original intacta para devolverla a su lugar. Para hacerlo a mano:
`python -m rtb.api --db research.db --upgrade-isolated-databases`.

La tarea se ejecuta **al iniciar sesión**, cuando existe un escritorio capaz de
mostrar las ventanas de MetaTrader 5. Usa `scripts/dev.py --ensure-running`: la
identidad de los procesos sigue anclada a este repositorio y, si la API ya está
viva, no la detiene ni la reinicia. Esto protege los trabajos largos cuyos
procesos pertenecen al Job Object de la API.

El registro es idempotente y corrige cualquier tarea anterior con el mismo
nombre cuya acción no coincida exactamente con el modo seguro. `--status` solo
consulta —también advierte si la acción es obsoleta o insegura— y `--remove`
elimina la tarea sin detener los servicios que ya estén en ejecución.

### Avisos duraderos al terminar un trabajo

Los trabajos que llegan a `succeeded`, `failed` o `lost` escriben un resumen
JSON atómico en el directorio hermano de la base:

```text
research.db.operator-job-notifications/<job_id>.json
```

El aviso no necesita un agente ni un proceso de sondeo y permanece disponible
después de reiniciar la API. La fila terminal de la base se confirma antes de
escribirlo: si falla el disco del aviso, el estado verdadero del trabajo no se
revierte ni se altera.

### Autoridad de evidencia: modo personal automático

Para el uso personal normal no debe introducir ninguna clave. En la primera
operación profesional, RTB-MT5 genera automáticamente una autoridad aleatoria,
la protege con Windows DPAPI para su usuario y la conserva en:

```text
%LOCALAPPDATA%\RTB-MT5\professional-evidence-authority-v1.json
```

El archivo no contiene la clave en texto plano. Las sesiones y las TUI futuras
reutilizan esa autoridad sin pedir contraseñas. Si el archivo existe pero está
dañado o no puede descifrarse, RTB se detiene: no genera otra clave en silencio
porque eso volvería inverificable la evidencia anterior.

Respalde `research.db` y el archivo de autoridad como un mismo conjunto. La
protección DPAPI normalmente exige restaurarlos bajo el mismo usuario y equipo
de Windows.

#### Modo avanzado opcional

`RTB_PROFESSIONAL_EVIDENCE_KEY` queda disponible para quien necesite custodia
externa o automatización administrada. No es obligatoria para el uso personal.
Si se configura, debe ser hexadecimal minúscula y tener al menos 64 caracteres.
Esa autoridad firma la evidencia nueva, mientras RTB conserva la capacidad de
verificar el historial firmado con la autoridad local existente.

KeePassXC no es una dependencia de RTB-MT5. En este modo avanzado es solo una
opción para custodiar la clave externa; puede utilizar otro mecanismo administrado.
RTB no carga archivos `.env`. No guarde la clave externa en el repositorio,
argumentos de comandos ni variables persistentes User/Machine de Windows. RTB la
elimina antes de iniciar cualquier proceso hijo de MT5/tester.

La evidencia no guarda todavía un identificador de clave. Si activa el modo
externo y produce evidencia, debe conservar la clave original junto con la base:
reemplazarla no vuelve a autorizar registros anteriores.

## 4. Formular una investigación

Una hipótesis útil comienza con un comportamiento, no con indicadores al azar.

| Pregunta | Ejemplo |
|---|---|
| ¿Qué se intenta capturar? | Continuación después de una ruptura amplia. |
| ¿Dónde? | EURUSD, H4. |
| ¿Cuándo se entra y sale? | Confirmación de ruptura; stop, objetivo o señal contraria. |
| ¿Qué riesgo se admite? | 50 USD y una posición simultánea. |
| ¿Por qué podría persistir? | Reacción tardía alrededor de extremos. |
| ¿Qué la refutaría? | Pérdidas después de costos o dependencia de pocos períodos. |

### Si todavía no tiene estrategia

```text
Quiero investigar [mercado, temporalidad y comportamiento]. Propón como máximo
tres familias de hipótesis. Para cada una explica mecanismo esperado, reglas
comprobables, datos necesarios, riesgo de sobreajuste y evidencia que la
refutaría.

No afirmes que existe edge ni elijas parámetros por rentabilidad. Compara las
familias con la memoria y los intentos de RTB-MT5. Recomienda una, pero espera mi
decisión antes de crear la campaña.
```

### Si ya tiene una idea

```text
Quiero investigar esta hipótesis:

[descripción]

Aclara las reglas sin cambiar la lógica central. Separa hechos aportados,
suposiciones tuyas y ambigüedades que debo resolver. Define qué la refutaría.
No crees la campaña ni consultes OOS todavía.
```

## 5. Evitar repetir estrategias

El LLM debe revisar:

1. **Memoria del cliente**, si ofrece memoria persistente.
2. **Memoria estructural de RTB-MT5:** `check_prior_attempts` compara el diseño
   con intentos de todas las campañas.

`check_prior_attempts` ignora valores concretos a propósito: reoptimizar la
misma estructura cuenta como la misma familia. Informa cobertura, estados y
costo de búsqueda, pero no métricas de mercado anteriores. Una coincidencia no
bloquea por sí sola; si existen intentos medidos, la decisión vuelve a la
persona. `cross_source` informa además las fuentes configuradas y cualquier
fuente no verificada; una fuente no verificada no equivale a cero. La ruta
predeterminada es `config/final-results-sources.json`; MCP admite otra con
`--prior-sources`. Sin archivo, `configured: false` indica que solo se consultó
la base actual. Los conteos medidos se suman por fuente, incluso si dos bases
contienen los mismos identificadores públicos; cada fuente conserva sus propios
conteos. En ejecución desatendida, `prior_family_policy` decide si detenerse por
coincidencias medidas (`stop` por defecto o `allow`); el campo independiente
`prior_family_unverified_policy` decide sobre fuentes no verificadas (`stop` si
falta o es null, o `allow`). Permitir una condición no permite la otra. El runner
acepta `prior_sources` y `operational_db` en `server` o en `prepare.paths`,
confinados a `local_root`. La consulta retiene el bloqueo de dispatch mientras
copia y consulta las fuentes, por lo que numerosas fuentes pueden demorar otras
operaciones.

```text
Revisa la memoria disponible y llama a check_prior_attempts con el diseño
tipado. Resume qué ya intentamos, hasta dónde llegó, cuántos intentos medidos
existen, qué cambia realmente y si repetimos la misma búsqueda.

Si existen intentos medidos, detente y pídeme una decisión. No uses resultados
OOS anteriores para ajustar esta variante.
```

Cambiar solo un período, umbral o stop después de un rechazo suele ser retuning,
no una hipótesis nueva.

## 6. Preparar campaña, pipeline y perfil

Una campaña fija hipótesis, instrumento, temporalidad, ventanas, límites,
parámetros ajustables y pruebas de robustez. Esto evita probar variantes hasta
encontrar una combinación favorable por azar.

- **Entrenamiento:** permite desarrollar y ajustar.
- **Validación:** comprueba el trabajo antes del examen final.
- **OOS:** es el examen reservado y se consume una sola vez.

OOS no se usa para elegir parámetros, temporalidades, filtros, stops u objetivos.

### Archivos que prepara el LLM

El checkout actual **no incluye** `config/pipeline.json` ni
`config/pipeline-h4.json` como pipelines listos. El LLM debe crear uno para la
campaña, en una ruta acordada, y validarlo antes de usarlo.

También prepara:

- declaraciones reales del perfil: símbolo, modelo, depósito, tester, comisión,
  deslizamiento, sesiones y zona horaria;
- campaña profesional: identificador, especificación, límites, seis fechas,
  símbolo y período;
- optimización, walk-forward, sensibilidad, Monte Carlo, smoke y
  `true_walk_forward`.

Los valores proceden de mediciones y decisiones reales, no de fixtures. El modo
profesional exige `model: 4` y `true_walk_forward` en modo `ROLLING` o
`ANCHORED`.

Declare the server clock without approximation. Historical profiles use
`timezone` with an IANA zone. New profiles may use `broker_clock`: choose
`kind: "iana"` for a real IANA zone, or `kind: "dst_schedule"` with standard
and daylight offsets in minutes plus the IANA `daylight_schedule_timezone`
that selects the active offset. Never substitute a geographic zone whose
transition calendar differs from the broker rule.

El LLM debe validar fechas, aislamiento OOS, ejes acotados, costos, identidad de
terminal/símbolo, estructura del pipeline y coincidencia con el pin de campaña.

#### Tiempo máximo del tester M1 (opcional)

El documento JSON del pipeline puede declarar `m1_tester_timeout_seconds` en el
nivel superior. Es un límite operativo para cada ejecución ordinaria del tester
en Model1: smoke, in-sample completo, optimización heredada, sensibilidad y
walk-forward clásico.

- Valor por omisión: `300` segundos.
- Se aceptan valores numéricos, finitos, mayores que `0` y menores o iguales que
  `3600`. Se rechazan `null`, booleanos, texto, `0`, negativos, `NaN`, infinito y
  cualquier valor por encima del máximo; el rechazo ocurre al cargar el archivo,
  antes de despachar el tester.
- Ejemplo: `"m1_tester_timeout_seconds": 900`.

No altera criterios económicos, el código del EA ni ningún permiso, y no es
autoridad de ejecución. No aplica a la revalidación decisiva ni al OOS final en
Model4, ni a los tiempos de arranque, terminación o limpieza de los runners
profesionales, y no extiende un deadline de job o de misión ya fijado. Omitir el
campo conserva el valor anterior. En la selección exploratoria Model1 vinculada a
un perfil, con Job propio y registrador de progreso autenticado, rige el tiempo
restante autorizado del job o misión, fijado antes de preparar el tester. Además,
tras las líneas esperadas de inicio y fin, solo un archivo regular nuevo en la ruta
exacta de reporte generada para ese despacho permite observar la finalización.
Quince minutos sin crecimiento observable pueden indicar un posible atasco, no lo
prueban; sin archivo la fase es desconocida y rige solo el límite total. La
observación usa metadatos, no valida ni sella el reporte. El archivo y el journal
son evidencia cooperativa, no autenticación criptográfica: un actor con acceso al
mismo usuario o privilegiado podría falsificar ambos. No está probado que un
Print nativo con saltos de línea produzca esta suplantación. Durante el cálculo, la
falta de operaciones o de evidencia no demuestra inactividad; se mantiene el límite
total. Si la evidencia no es confiable, el estado es desconocido. La observación
conserva el símbolo exacto del INI, incluidos sufijos admitidos como `+`, `!` y `&`.
Al vencer un límite, el mensaje supervisado informa solo fase, lecturas pendientes
y presencia del reporte como estados acotados (`phase`, `backlog`, `report`);
`unknown` incluye observación no disponible o muestra desconocida y no implica atasco.
Se termina únicamente el Job propio, con limpieza acotada y sin sellar el reporte
parcial. Esto no protege todas las rutas M1: las rutas heredadas sin registrador y
la verificación de autoría conservan sus límites existentes. Model4 conserva su
supervisión anterior. No se reanuda ni repite una ejecución consumida.

```text
Prepara una campaña profesional. Genera archivos nuevos para perfil, campaña y
pipeline; no asumas que config/pipeline.json o config/pipeline-h4.json existen.
Muestra primero un resumen humano de ventanas, límites, ejes, costos y robustez.

Valida estructura, fechas, identidad y procedencia de los datos. No uses
fixtures. No ejecutes Doctor hasta mi aprobación y no consumas OOS.
```

Después de aprobar:

```text
Autorizo crear esta campaña. Ejecuta la captura profesional de Doctor. Debe
capturar ticks reales, crear y vincular la campaña y devolver profile_id,
campaign_id y campaign_row_id. Después comprueba Doctor otra vez.

Detente si ready no es true o existe cualquier blocker. No crees otra campaña
desde React.
```

Doctor captura el perfil, valida ticks, persiste el manifiesto inmutable y crea
la campaña. `READY` confirma infraestructura y dataset; no rentabilidad.

### Misión desatendida: ruta de producción

Para una misión desatendida, prepará primero **solo** el perfil profesional:

```powershell
./.venv/Scripts/python.exe -m rtb.doctor --prepare-professional-profile ...
```

Esa ruta no crea una campaña. La única escritora de campaña es
`authorize_unattended_mission`, después de un `preview_unattended_mission` de solo lectura.

| Paso | Qué verificar |
|---|---|
| 1. Preparar perfil | Perfil profesional válido; todavía no existe campaña creada por Doctor. |
| 2. Previsualizar y autorizar | La autorización compromete exactamente una campaña, la solicitud inmutable y la autoridad de misión. |
| 3. Vincular y crear | Vinculá la campaña; después creá, verificá y minteá con las operaciones MCP existentes. Antes de escribir MQL5 se confirma la interpretación exacta (identificador y revisión); el runner recibe el diseño y el código ya preparados y no verifica esa aprobación. |
| 4. Admitir y ejecutar | Esperá `PIPELINE_ADMITTED`; el drive ligado a la misión compromete binding del job, intención OOS y presupuesto de admisión antes del lanzamiento. |
| 5. Entregar y leer | Cuando el job nativo exacto esté terminal (`succeeded`, `failed`, `refused` o `lost`), obtené su digest desde `get_unattended_mission_progress` y entregalo. Mientras esté queued/running no hay digest entregable. No entregues textos de veredicto. |

La autorización puede congelar presupuestos explícitos para Model1, revalidación Model4, walk-forward verdadero Model4,
OOS final, admisión de drive, reintentos transitorios globales y tiempo total transcurrido. FINAL_OOS es intención de autoridad del driver, no una acción del coordinador: la reconciliación no la convierte en `NEEDS_DECISION`.
Para walk-forward verdadero optativo en `funnel-v1`, declare `true_walk_forward_model4_dispatches` suficiente para `n_windows * (tamaño de shortlist + 1)`; si no está disponible, el proceso pausa antes de OOS con `true-walk-forward-budget-unavailable`. Consulte `GET /walk-forward-policy` para recomendaciones basadas solo en temporalidad y geometría in-sample; las configuraciones explícitas válidas siguen admitidas. La etapa optativa usa Model4 después de la revalidación; FAIL rechaza e INCONCLUSIVE detiene técnicamente sin gastar OOS.

Cada reserva se consume antes del despacho, es durable y compartida entre la autoría MCP y
el driver nativo; sobrevive reinicios y concurrencia. Un trabajo incierto no libera su
reserva. Repetir una reserva **no** autoriza repetir ejecución externa: autoría y driver la
rechazan, salvo que una operación de nivel superior devuelva su resultado durable ya
comprometido.

Los hechos nativos de candidato, job y OOS determinan `REJECTED`,
`INSUFFICIENT_EVIDENCE`, `NEEDS_DECISION` o `APPROVED`. Las rutas sin misión siguen siendo
compatibles y sin límites; una misión histórica sin `execution_budget` no recibe límites
retroactivos. Esta ruta no agrega capacidad de trading en vivo ni mutación de órdenes.

## 7. Vincular la TUI a la campaña

1. Abra **Campaigns** y busque el `campaign_id` devuelto por Doctor.
2. Revise fechas, límites, ejes, robustez y perfil.
3. Pulse **Work on this campaign** para publicar el binding del próximo inicio.
4. En la sesión MCP abierta, pida al LLM que llame a `bind_campaign` con ese
   `campaign_id`.
5. Pida al LLM que confirme la campaña antes de trabajar.

`bind_campaign` cambia la campaña de una sesión MCP abierta sin reiniciarla. Si
no hay una sesión abierta, reinicie la TUI para aplicar el binding persistido del
próximo inicio.

```text
Trabaja exclusivamente sobre <campaign-id>. Verifica el binding antes de crear
artefactos. Si no coincide, detente. No consumas OOS sin mi autorización.
```

## 8. Registrar y construir el candidato

El LLM registra instrucción, solicitud tipada, diseño, suposiciones y
ambigüedades. RTB-MT5 valida y persiste; no reinterpreta el texto con otro modelo.

Recorrido real:

1. `check_prior_attempts`: primer acto de autoría. Compara el diseño con intentos
   de todas las campañas y, cuando esta ruta lo permite, ocurre antes de
   registrar la solicitud y el diseño. La confirmación de intención no lo
   reemplaza.
2. `submit_research_request`: registra la instrucción, el modo y el diseño
   validado.
3. Resolución humana de ambigüedades.
4. `advance_research_request`: valida el checkpoint inmutable (la solicitud y el
   diseño deben coincidir) y habilita la autoría. **No es aprobación humana de la
   intención**: es una comprobación nativa y no recibe ni registra una
   confirmación de la persona.
5. **Confirmación de intención:** antes de escribir MQL5, el LLM presenta la
   interpretación exacta (identificador y revisión, con ejemplos concretos de
   acción y de ausencia de operación) y espera una aprobación explícita. Sin
   aprobación no se prepara código fuente ni se lanza un runner.
6. `register_strategy_design` y `write_project_file`: registran y escriben.
7. `compile_project`, `run_static_checks`, `run_smoke` y `run_semantic`.
8. `freeze_and_mint`: crea el candidato `GENERATED`.

Smoke confirma ejecución básica, no rentabilidad. `GENERATED` significa que
existe un candidato verificable, no que tenga edge.

La confirmación es un protocolo cooperativo documentado, no un gate del backend:
ningún campo, tabla o argumento del programa la exige. Ver
`docs/AUTHOR_INTENT_CONFIRMATION.md`. No autoriza ejecución, OOS, campaña ni
trading; esos permisos siguen siendo decisiones separadas, y las etapas nativas
continúan después de la aprobación sin preguntas rutinarias.

```text
Registre esta solicitud en modo AUTOMATIC y siga cada next_action de MCP.
Resuelva conmigo las ambigüedades materiales, una por vez.
Llame a check_prior_attempts antes del diseño.

Antes de escribir MQL5, presénteme la interpretación exacta con identificador y
revisión, más al menos un ejemplo de acción y uno de ausencia de operación.
Espere mi aprobación explícita de esa revisión; sin ella no prepare código ni
lance el runner.

Construya, compile, verifique y congele un único candidato GENERATED.
No conduzca la evaluación ni consuma OOS. Resuma reglas, parámetros,
verificaciones, candidate_id y evidencia.
```

Nota sobre el orden: `check_prior_attempts` es el primer acto de autoría y, cuando
esta ruta lo permite, se ejecuta antes de `submit_research_request`. La secuencia
nativa de la solicitud (`submit_research_request` → ambigüedades →
`advance_research_request`) conserva ese orden porque el programa lo exige, y
validar el checkpoint inmutable no es aprobación de intención. Si la solicitud o
el diseño ya están registrados, no reescriba registros inmutables para simular
una aprobación ni para reordenar el chequeo previo: confirme la interpretación y
autorice solo lo aprobado.

### Ejemplo de autoría nueva

Ejemplo hipotético —el identificador no está registrado— de la aprobación que
precede a cualquier escritura MQL5:

```text
Interpretación: 20260917-eurusd-h1-range-breakout-001
Revisión: v1
Regla: entrar en la dirección de la ruptura al cierre H1; respetar el filtro de sesión declarado.
Acción: cierre H1 confirma la ruptura y la sesión está habilitada -> aplicar la entrada.
Sin operación: la misma ruptura ocurre en sesión bloqueada -> no entrar.

¿Aprueba exactamente 20260917-eurusd-h1-range-breakout-001 / v1 para preparar el código?
Persona: Sí, apruebo exactamente esa interpretación / v1 para preparar el código.
```

Solo una respuesta afirmativa inequívoca para ese identificador y revisión permite
preparar el código. Después, el flujo nativo registra el diseño y ejecuta compilación, controles
estáticos, smoke y verificación semántica; `freeze_and_mint` aplica sus propios
gates nativos. Un mint exitoso **no acredita por sí solo un smoke PASS**: la
calificación técnica de una versión exige la evidencia de smoke vinculada a esa
fuente y binario. La publicación en el catálogo, cuando está conectada, sucede
después del mint nativo exitoso; no se publica por adelantado.
Esto no aprueba la campaña ni autoriza el drive o OOS.

### Ejemplo de reutilización con identidad fijada

Para evaluar una estrategia cuyo origen es XAUUSD/H1 en AUDCAD/H1, abra la vista
**Strategy library** en `/strategies`, elija la versión inmutable, revise su detalle
y complete la vista previa con los valores reales del objetivo: AUDCAD, H1, dirección
admitida, perfil, capital, inputs y ventanas declaradas. La lista, el detalle y la
vista previa son de solo lectura. Si la compatibilidad resulta ejecutable, copie la
instrucción de preparación que presenta la vista; no descarga código ni EX5.

### Catálogo automático de orígenes

El catálogo de `/strategies` reúne el origen primario y los catálogos externos
registrados, cada uno consultado en modo de solo lectura. No se copian filas entre
bases de datos ni se ejecutan migraciones sobre ellas.

El listado inicial usa `GET /strategy-library?include_sources=true` y muestra la
calificación técnica sin abrir cada EA. Esta calificación es distinta del
veredicto de demo de una corrida. El resumen `GET /strategy-library/summary`
sigue disponible para otros clientes.

La página muestra **una tarjeta por estrategia de biblioteca**, aunque varios
catálogos (el primario y la base aislada de cada RUN) contengan la misma versión.
Una versión con el mismo identificador, manifiesto y fuente se muestra una sola vez
y su enlace apunta a la copia del catálogo primario; si no existe, a una copia
calificada de un RUN. Las copias de cada catálogo siguen disponibles en
**Catalogues and RUNs**, cada una con su propio estado técnico. Si dos catálogos
informan el mismo identificador con contenido distinto, las versiones se muestran
por separado. Un registro pendiente que el backend ya resolvió a una versión
visible deja de listarse; los registros siguen intactos en sus bases.

Las estrategias se ordenan por fecha, la más reciente arriba. La fecha es la más
nueva registrada entre la estrategia, sus versiones y sus registros pendientes, en
cualquier catálogo; una estrategia sin ninguna fecha registrada va al final y no
recibe una fecha inventada. Arriba de las tarjetas, la tabla **Strategy summary**
lista cada estrategia con fecha, nombre, estado técnico y cantidad de versiones, y
enlaza a su tarjeta. En qué bases (catálogo principal y bases de cada RUN) figura cada
EA se ve dentro de su tarjeta, en **Catalogues and RUNs**. El estado es técnico, no una aprobación de mercado.

La tabla también muestra en cuántos RUN del pipeline se usó cada EA (**RUNs**), en qué
mercados (**Markets**, como `XTIUSD·H1`) y, en **Final verdict**, los RUN que completaron
la evaluación final (OOS registrado), cada uno enlazado a `/reports/final-results.html`
con su fuente y candidato. No se muestran cifras de rendimiento: el reporte final es la
autoridad. Un RUN rechazado antes del OOS cuenta en RUNs y Markets, pero no tiene
veredicto final. `—` significa desconocido (un catálogo que no pudo informarlo), no cero.
El buscador y los filtros de estado y mercado aplican a la tabla y a las tarjetas.

Las entradas que publican exactamente el mismo código, o que comparten el mismo nombre
confirmado (por ejemplo una revisión portable publicada desde otro diseño), se muestran
en una sola tarjeta con todas sus versiones ("Also registered as"), y un registro pendiente cuyo código ya está publicado se cuenta
como duplicado y no como pendiente. Ningún registro se borra: las tablas de la biblioteca
son de escritura única.

Cada versión indica su carpeta de exportación `strategies/<library_strategy_id>/<version_id>/`
y ofrece **Download EA (.zip)**. La carpeta está versionada en git, así que viaja con el
repositorio; se llena con `scripts/export_strategy_library.py` (ver `strategies/README.md`).

`config/final-results-sources.json` descubre las bases aisladas de `backend/var/missions`
además de `backend/var/pilots`, para que esos enlaces funcionen con cualquier misión.

Una versión pendiente de publicación aparece como registro pendiente: es
visibilidad del trámite y no constituye aprobación técnica ni económica.

La API también puede mostrar `authored_draft` antes del mint si existe un archivo
MQ5 local no vacío y el origen tiene una asociación validada con su workspace.
Esto no demuestra que el código compile ni que cumpla la estrategia declarada. Un diseño sin
fuente no crea ese registro. `workspace_directory` solo informa la carpeta original
validada; si falta la autoridad o la carpeta no es utilizable, permanece desconocida.
Esto no publica ni califica la EA. La reserva persistida de reutilización evita
registrarla de nuevo como autoría. La sesión MCP de investigación actualizada
registra esa asociación después de escribir la fuente, sin compilar ni ejecutar
backtests adicionales. Si falla la indexación posterior, informa
`source_written=true` y `catalogue_visibility=unavailable`: la fuente ya existe,
no hubo rollback. Debe revisarse la autoridad del catálogo; repetir evaluaciones
nativas no repara ese metadato. Esto no habilita ejecución de estrategias ni
sustituye la publicación o calificación.

La lista y el detalle muestran **Original EA folder** como referencia de texto,
no como descarga ni acción para abrir carpetas del sistema. Una referencia ausente
se indica como no registrada; no se deduce de la ubicación de la base de datos.
**Refresh catalogue** y **Refresh version** vuelven a consultar los datos, también
al recuperar el foco de la ventana. No hace falta reiniciar la API por cada EA
nueva. Cargar una modificación del código de una API que ya estaba en ejecución
puede requerir un reinicio puntual: el agente debe pedir autorización explícita
antes de hacerlo. El refresco del detalle invalida vistas previas de compatibilidad
anteriores; una calificación antigua no autoriza una preparación nueva.

Si el servidor informa orígenes ilegibles, la lista advierte que puede estar
incompleta y evita afirmar que no existen estrategias. Si no informa estado de
origen alguno, la completitud del catálogo es desconocida, no completa.

El detalle de una versión de origen externo es de solo lectura y no consulta los
perfiles locales: la reutilización desde ese origen no está soportada. El detalle
muestra únicamente digests; la fuente original y el binario EX5 no se sirven ni se
descargan.

La autorización debe confirmar la interpretación exacta del objetivo AUDCAD/H1
(identificador y revisión) antes de cualquier preparación o ejecución. Se conserva
el mismo algoritmo y los bytes originales de la fuente: no se reescribe ni adapta
la lógica para el nuevo símbolo. El objetivo conserva su propio diseño, campaña,
perfil de ejecución y magic number; no hereda los del origen. Un smoke del origen
no es prueba para el objetivo, y ni una vista compatible ni un smoke demuestran
rentabilidad.

### Cierre del pipeline

`EA reference` distingue fuente escrita, publicación pendiente/publicada y versión
de biblioteca materializada o vinculada al candidato. Una versión solicitada sin
confirmación se informa como no disponible: no demuestra uso, calificación ni
aprobación. Si la fuente se escribió pero falló la indexación, se conserva esa
distinción; no se supone rollback. `EA catalogue: /strategies` apunta a la vista
existente, donde aparece la carpeta validada cuando está registrada. La referencia
no sustituye la atribución de ejecución del driver ni modifica la evidencia JSON.

El runner compartido imprime automáticamente en stdout un resumen del estado al
finalizar o ante una detención controlada. El JSON de evidencia, los códigos de
salida y los diagnósticos de stderr mantienen su contrato. IS y OOS muestran
solo mediciones disponibles; la ausencia o lectura fallida no es cero. La moneda
sin procedencia exacta se muestra como no disponible. Los smoke y diagnósticos
son verificación, no estimaciones de rendimiento. El resumen no cambia ni
recalcula gates; muestra el enlace al índice si lo retuvo el progreso del job.
Una terminación abrupta puede impedir este resumen:
inspeccioná el estado persistido antes de continuar. Un límite de sondeos no
prueba que el trabajo externo se haya detenido.

Antes de M4/OOS se registra un aviso de muestra: operaciones OOS esperadas (IS ×
días OOS / días IS) frente a las necesarias para un resultado concluyente con la
ventaja medida en el IS. También aparece en el cierre y en las fichas. Como el IS
es el período optimizado, la estimación es optimista. Es solo informativa: nunca
detiene, pregunta ni cambia un veredicto.

El resumen también debe llegar a la conversación: la sesión que lanzó la corrida
lee su salida al recibir el evento de finalización y presenta aquí la tabla de
etapas, IS/OOS disponibles, motivo concreto y siguiente paso. No espere otra
pregunta de estado ni sustituya esos datos por un enlace web. La CLI escribe en
stdout; enviar ese contenido al chat sigue siendo responsabilidad de la sesión
que la invoca, no del servidor web.

Para recuperar una salida perdida o truncada, sin repetir investigación:

```bash
./.venv/Scripts/python.exe scripts/run_unattended_mission.py --config <misma-config.json> --summary-only
```

`--summary-only` requiere la configuración original válida y el JSON de evidencia
final existente. Solo imprime la proyección canónica: no abre MCP, no despacha
backtests, no reconcilia jobs ni modifica evidencia. Devuelve 0 si pudo realizar
la inspección (no significa aprobación), o 1 si falta o es inválida la evidencia.
No es un monitor de una corrida activa ni reconstruye eventos ausentes.
Un fallo IPC con pérdida de identidad del terminal se explica solo si el job
fallido exacto del candidato conserva esos hechos; los diagnósticos arbitrarios
no se copian al resumen. Los casos no reconocidos conservan el motivo registrado.
El driver termina con código 3 ante un rechazo de gate y el registro de jobs lo
guarda como `failed`; el resumen lo muestra como `job | finished` con la aclaración
de que es un rechazo y no un fallo técnico. El dato almacenado no cambia.

Un rechazo de Monte Carlo bajo la política de riesgo congelada (`montecarlo:policy-v1`)
muestra cada control fallido con su valor medido y su límite, leídos del resultado
persistido y de la política fijada en la campaña (por ejemplo, P10 como % del
capital inicial frente al mínimo exigido). Es solo presentación: el veredicto sigue
siendo el del gate y no se recalcula nada; si esa evidencia falta o es ilegible, el
cierre muestra solo los nombres de los controles. Un motivo con varios términos
`valor/umbral` separados por `;` se muestra término por término.

Para `scripts/run_unattended_mission.py`, la forma de reutilización usa
`source_mode: "library"` y todos los campos siguientes. Este fragmento es solo
ilustrativo y **no es ejecutable**: cada marcador debe sustituirse por datos
reales confirmados, las ventanas deben pertenecer al horizonte de la campaña y
`requested_inputs` contiene solo los parámetros del diseño objetivo que se desean
configurar; puede ser un subconjunto o `{}`. El diseño objetivo debe conservar
la firma completa de parámetros. La autoridad nativa valida todos los valores
efectivos: los inputs que la versión no expone solo se admiten con el mismo tipo
y valor fijados en el diseño original. Una negativa detiene la materialización;
el runner no inventa valores ni reemplaza esa comprobación. No invente un profile
ID, capital, dirección, inputs ni fechas.

```json
{
  "source_mode": "library",
  "library_declaration": {
    "version_id": "<version_inmutable>",
    "expected_manifest_sha256": "<sha256_del_manifest>",
    "symbol": "AUDCAD",
    "timeframe": "H1",
    "direction": "<LONG_o_SHORT_declarado_por_el_objetivo>",
    "profile_id": "<profile_id_del_objetivo>",
    "requested_capital": "<capital_declarado_para_el_objetivo>",
    "requested_inputs": {
      "<nombre_de_input_del_objetivo>": "<valor_confirmado>"
    },
    "evaluation_windows": [
      ["<inicio_UTC_confirmado>", "<fin_UTC_confirmado>"]
    ]
  }
}
```

El runner compacto también exige el bundle completo de campaña/solicitud/diseño,
la autorización, el perfil de pipeline y los demás datos de preparación; este
fragmento no es una configuración completa ni debe ejecutarse. No use esa ruta
hasta obtener la confirmación de intención explícita para el identificador y la
revisión del objetivo y la autorización de misión correspondiente. El runner
exige `drive_arguments.oos_spend_confirmed` como booleano explícito: declare
`false` si no hay autorización específica para gastar OOS; no existe una
confirmación implícita.

Si falta o está alterado el blob o un perfil fijado, o la dirección no está
admitida por el diseño objetivo, el flujo debe detenerse de forma cerrada. No pida
al LLM que reescriba o reconstruya la fuente. Si el mint de **la autoría original**
ya tuvo éxito pero falló la publicación del catálogo, conserve el resultado mint
y reintente solo el registro/proyección idempotente (`register_strategy_version`);
no vuelva a mintear ni a ejecutar backtests para reparar el catálogo. Si la
evidencia de smoke original quedó obsoleta por la instrumentación del mint ligado
al perfil y ya existen el binario recién minteado y su receipt válidos, use
**ese sujeto original exacto**, sin recompilar, para el smoke post-mint por la vía
nativa sancionada y luego reintente su publicación. Si falta o está alterado un
artefacto, deténgase: no lo reconstruya. Una misión vencida o con presupuesto
agotado requiere una autorización independiente y limitada para un único smoke;
no modifica el presupuesto anterior ni autoriza compilar, mintear, Model4 u OOS.
La creación de esa autorización y su ejecución requieren permiso operativo
explícito; esta guía no lo concede. Consulte
[la guía de validación post-mint](POST_MINT_VALIDATION.md). La evaluación
reutilizada tiene verificaciones propias y un enlace a la versión, no publica
otra versión ni hereda esa evidencia. Un paquete solo puede estar disponible
tras `APPROVED_FOR_DEMO` de ese objetivo y la exportación existente; `/packages`
es la lista general y no implica elegibilidad de este candidato.

`STAGED` permite detenerse en cada checkpoint si se desea mayor control.

## 9. Revisar antes de gastar OOS

En **Candidate detail**, React muestra expediente, readiness y jobs. El LLM puede
usar esas superficies en nombre de la persona. Debe usar el pipeline realmente
creado y validado.

Exija ganancia/pérdida, operaciones y fechas, drawdown, factor de beneficio,
porcentaje ganador, promedios, parámetros, costo de búsqueda, advertencias y
confirmación de que OOS sigue intacto.

```text
Comprueba readiness con el pipeline validado y conduce solo etapas anteriores a
OOS. Presenta métricas, parámetros, costo de búsqueda, advertencias y estado OOS.
No confirmes oos_spend_confirmed ni ejecutes la evaluación final.
```

Si la operación propuesta no puede detenerse antes de OOS, el LLM debe detenerse
antes de iniciarla y explicarlo.

Esto no es prudencia opcional: una misma invocación puede ejecutar la robustez
Model1, la revalidación decisiva Model4 de la lista corta y el despacho OOS.
Puede rechazar antes de gastar el examen, pero no existe un checkpoint de
operador entre un PASS decisivo y el OOS. Por eso la autorización se pide
**antes** de la invocación.

## 10. Autorizar la evaluación final

```text
He revisado la evidencia previa. Autorizo consumir una única vez el OOS de esta
campaña. Conduce el pipeline con candidato y configuración ya fijados. No cambies
parámetros, ventanas, gates ni perfil. Detente con APPROVED_FOR_DEMO,
CANDIDATE_REJECTED o INCONCLUSIVE y explica la evidencia.
```

Un job puede estar `queued`, `running`, `succeeded`, `refused`, `failed`
o `lost`. Son estados del trabajo, no el veredicto estadístico. El LLM debe
consultar el expediente actualizado antes de afirmar el resultado.

### Pausa por divergencia de mercado

Una divergencia válida solo puede diferirse cuando `evaluate_on=closed_bar`. Si el
análisis conservador no encuentra operaciones potencialmente expuestas, RTB-MT5
registra y notifica el incidente y continúa automáticamente. Si las encuentra, el
drive se pausa: en **Candidate detail** revise el incidente y registre `continue`
o `reject` con justificación. El POST
`/candidates/{candidate_id}/tick-divergences/{incident_id}/decision` solo conserva
esa decisión auditada; el siguiente drive autorizado reanuda el intento ya
confirmado, sin repetirlo.

#### Configurar la decisión autenticada

Antes de iniciar la API, configure el principal auditado y un secreto bearer en el
entorno del proceso (no en argumentos):

```powershell
$env:RTB_OPERATOR_DECISION_ACTOR = "nombre-auditado-del-operador"
$env:RTB_OPERATOR_DECISION_TOKEN = "secreto-aleatorio-largo"
python -m rtb.api --db <ruta-a-research.db> --registry <ruta-a-terminals.yaml>
```

Ambas variables deben estar definidas y no vacías, o ninguna; una configuración
parcial detiene el inicio. En **Candidate detail**, introduzca ese token al registrar
la decisión. El navegador lo conserva solo en memoria mientras la página está abierta;
no se guarda en almacenamiento del navegador. El actor se toma exclusivamente del
entorno del servidor, nunca del cuerpo de la solicitud.

«Potencialmente expuesta» es una cota superior conservadora, no prueba de que haya
cambiado una operación o el resultado. Los pesos no-OOS son fracciones de beneficio
neto, beneficio bruto y pérdida bruta; no cuentan operaciones. Si la evidencia es
inválida o incompleta, el bloqueo sigue siendo duro. Con `evaluate_on=tick` la
divergencia sigue siendo estricta, sin aplazamiento. Mientras se espera una decisión
final OOS, el servidor oculta las derivaciones de rendimiento para proteger la única
lectura write-once.

## 11. Comprender las pruebas

| Etapa | Pregunta | No demuestra |
|---|---|---|
| Smoke | ¿El EA llega a operar? | No mide rentabilidad. Cuenta operaciones. |
| Entrenamiento | ¿Existe comportamiento medible? | `BACKTESTED` no significa rentable. |
| Optimización | ¿Hay una región acotada con evidencia utilizable? | El mejor punto no prueba estabilidad. |
| Walk-forward verdadero | ¿Los parámetros elegidos en una ventana sirven en la siguiente? | No elimina cambios de régimen. |
| Sensibilidad | ¿Tolera pequeños cambios de parámetros? | No fortalece una hipótesis débil. |
| Walk-forward clásico | ¿Se sostiene en varios fragmentos del entrenamiento? | No es evidencia fuera de muestra. |
| Monte Carlo | ¿Tolera reordenamientos, drawdown y costos adversos? | No predice el futuro. |
| Causalidad | ¿El EA mira solamente el pasado? | No juzga rentabilidad, solo validez temporal. |
| OOS | ¿Los parámetros fijados sobreviven al período reservado? | No garantiza el futuro. |

### El orden de los estados no es el orden de las mediciones

Esta distinción evita un malentendido frecuente. Los estados que el
expediente muestra son:

```text
BACKTESTED -> OPTIMIZED -> OUT_OF_SAMPLE_PASSED -> WALK_FORWARD_PASSED
-> SENSITIVITY_PASSED -> MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO
```

Leído así parece que walk-forward, sensibilidad y Monte Carlo se miden
**después** de OOS. No es así. En `funnel-v1`, la grilla se explora con Model1
y queda congelada una lista corta ordenada de dos parámetros. Después, el paso
`OPTIMIZED` ejecuta robustez Model1, Monte Carlo sobre operaciones persistidas y
la revalidación decisiva Model4. Prueba primero el parámetro mejor ordenado y,
solo si falla, el segundo ya predeclarado. El primer PASS también aporta la
evidencia causal; si fallan ambos, el candidato se rechaza sin gastar OOS. Los
tres estados posteriores solo releen evidencia previa y avanzan.

Esto es deliberado y es una protección, no un detalle de implementación:
el OOS pertenece a la **campaña**, no al candidato. Si un candidato lo
gastara y después fallara en sensibilidad, se llevaría consigo la única
oportunidad de todos los candidatos siguientes de esa campaña. Por eso
las pruebas baratas van primero y cualquiera de ellas puede rechazar al
candidato **dejando el OOS intacto**.

### Qué datos de MetaTrader 5 usa cada etapa

MT5 puede reproducir una prueba de dos maneras distintas, y RTB-MT5 usa
las dos a propósito:

- **Barras de 1 minuto (M1 OHLC).** Rápido y reproducible. Sirve para
  **descartar**. RTB-MT5 marca esta evidencia como **no decisiva**: no
  puede aprobar nada por sí sola.
- **Ticks reales.** Caro y fiel. Sirve para **aprobar**. Es la única
  evidencia que RTB-MT5 acepta como decisiva, y el perfil profesional lo
  exige (`model: 4`).

| Etapa | Datos |
|---|---|
| Smoke | M1 OHLC |
| Verificación semántica | M1 OHLC |
| Backtest de entrenamiento | M1 OHLC |
| Optimización — barrido de toda la grilla | M1 OHLC |
| Revalidación decisiva — lista corta ordenada de dos | **ticks reales** |
| Sensibilidad | M1 OHLC |
| Walk-forward clásico | M1 OHLC |
| Campaña histórica sin `execution_fidelity` persistida | no se despacha; requiere una campaña nueva |
| Causalidad del embudo | **la misma corrida de revalidación decisiva** |
| **OOS final** | **ticks reales** |
| Monte Carlo | ninguno: remuestrea las operaciones ya medidas |

La optimización es el caso más claro: barre la grilla completa con barras M1 y
congela dos puntos ordenados promovidos por estabilidad, no el simple máximo.
Model4 prueba el primero y conserva una única segunda oportunidad predeclarada.
Ambos intentos cuentan como costo de búsqueda; el segundo no puede agregarse ni
reordenarse después de ver el resultado. La evidencia M1 sirve para seleccionar
o descartar, nunca para aprobar.

Además, la campaña **fija (pin) el caché de precios del símbolo**. Si MT5
vuelve a descargar o corregir esos datos entre dos ejecuciones, RTB-MT5 lo
detecta y se detiene. Es detección, no impedimento: nadie puede volver
inmutable el caché del terminal, pero sí se puede probar que cambió.

### Punto de control opcional antes de Model4

Al crear la campaña, **Pre-Model4 screening** queda apagado por defecto. Si se activa, el orden es: in-sample M1 completo, punto de optimización seleccionado, sensibilidad/walk-forward/Monte Carlo M1, decisión autenticada `continue` o `reject`, y recién entonces la lista corta Model4. La repetición de robustez es persistida e idempotente: el siguiente drive autorizado reutiliza la evidencia, no la recalcula. `continue` solo registra permiso y el siguiente drive reanuda; `reject` no despacha Model4 ni crea fila de calibración.

La calibración es GLOBAL entre campañas con el mismo `policy_sha256`. Tiene sesgo de selección del operador y compara M1 con Model4 bajo posible deriva del swap actual; durante `CALIBRATING` se leen conteos, no porcentajes inventados. La evidencia M1 sirve para seleccionar o descartar, nunca para aprobar.

### Cuánto tarda

Medido con ventanas equivalentes a la campaña 15, el recorrido secuencial
anterior costaba aproximadamente 43 horas. El embudo actual tarda unas 7 horas
cuando el primer parámetro de la lista corta supera la revalidación. Si falla,
el segundo parámetro predeclarado agrega otra corrida Model4 de ventana completa.

Todavía no hay suficientes observaciones operativas para publicar un promedio
esperado honesto. Tampoco se conserva aquí una cantidad manual de backtests:
debe derivarse del perfil activo y de las ramas de ejecución del driver.

La fase de autoría (registrar, escribir, compilar, verificar) no entra en
ese cálculo y no está acotada: depende de cuántas iteraciones necesite la
idea. El pipeline es la parte predecible; llegar al candidato, no.

Estas cifras son una estimación operativa del equipo y sus ventanas medidas, no
una promesa de duración para otro símbolo, período o máquina.

### Log diario de MT5 cerca de 1 GB

MT5 escribe un log del agente del Strategy Tester por día local. Cuando ese archivo
se acerca a 1 GB, MetaTester lo reemplaza por uno nuevo; si eso ocurre en medio de
una captura de diagnóstico, el RUN se detiene con `log identity changed`. No hace
falta esperar a la medianoche:

- Cada drive (`python -m rtb.orchestrator`), con el terminal quieto, renombra el log
  del día que alcance o supere 512 MiB a `AAAAMMDD-rtb-rotated-<hora>.log`, en la misma
  carpeta. MT5 abre un archivo nuevo. Un drive posterior borra el renombrado cuando su
  fecha ya es anterior a hoy menos dos días, salvo que sea el log más reciente de su
  carpeta.
- Fuera de un drive se puede hacer a mano: sin `terminal64.exe` ni
  `metatester64.exe` en ejecución y sin un RUN en curso, mueva el log del día a
  `Tester/Agent-127.0.0.1-3000/logs/archive/` y continúe de inmediato.

Nunca borre ni mueva el log mientras un RUN está corriendo.

### Detalle de métricas y comparación IS/OOS

El manual [BACKTESTING.md](BACKTESTING.md) es la referencia detallada del módulo
de resultados: qué ejecuta MetaTrader 5 y qué interpreta RTB-MT5, qué significa
cada métrica persistida con su unidad, su base y su población, cómo se cuenta una
operación completada frente a los recuentos nativos de MT5, y qué puede y qué no
puede afirmarse a partir de la comparación descriptiva entre IS seleccionado y OOS
final. Las fórmulas no se repiten aquí.

## 12. Interpretar el resultado

### `CANDIDATE_REJECTED` antes de OOS

La campaña puede continuar `ACTIVE` y OOS permanece intacto. Determine si hubo
defecto técnico, falta de operaciones o evidencia contraria antes de iterar.

### `CANDIDATE_REJECTED` en OOS o después

La campaña pasa a `CAMPAIGN_REJECTED` y OOS queda consumido. No cambie criterios
para repetir el mismo período como si fuera desconocido.

### `CANDIDATE_POSITIVE_INCONCLUSIVE` (Positivo no concluyente)

Solo en campañas nuevas, que fijan la política profesional de promoción v4. El OOS
final ganó dinero y cumplió todas las condiciones de promoción salvo la
significancia estadística: el intervalo del 95 % del acierto neto incluye el acierto
de equilibrio. No es aprobación ni rechazo. El OOS queda consumido y la campaña
sigue `ACTIVE`, pero cerrada a nuevos candidatos. No se crea paquete aprobado ni se
exporta. El motivo muestra el acierto observado y el de equilibrio, el intervalo,
las operaciones y una estimación de las operaciones necesarias. La misión queda en
`INSUFFICIENT_EVIDENCE` (`native_positive_inconclusive`) y el launcher sale con 3.
Observarlo en demo es una decisión del operador. Para reevaluarlo con más historia,
cree una campaña nueva. Las campañas con política v3 siguen rechazando este caso.

### `INCONCLUSIVE`

No hay evidencia suficiente para aprobar o rechazar. Puede deberse a MT5, datos,
informe faltante, identidad o interrupción. No es rechazo estadístico ni
aprobación. Revise `failure`, `stopped_at`, `attempts` y `retry_hint`.

### `APPROVED_FOR_DEMO`

Superó los gates, tiene evidencia completa, parámetros congelados y paquete
aprobado. Solo merece incubación controlada en demo. No garantiza rentabilidad,
no autoriza real y no instala automáticamente.

La ficha del resultado en la página de resultados finales muestra la sección
**Demo package**: la carpeta del paquete (`backend/var/approved/<candidato>/`) o,
si todavía no se exportó, el comando exacto para crearlo. El paquete trae la EA
(`.mq5` y `.ex5`), las 5 piezas auditadas del kernel (`.mqh`),
`Presets/<estrategia>.set` con los parámetros aprobados, `params.json`,
`MANIFEST.json` y `README.md`. Copie `Experts`, `Include` y `Presets` dentro de
la carpeta `MQL5` de la terminal demo y, en la pestaña de entradas de la EA, use
**Cargar** con ese `.set`: los valores compilados por defecto no son los
aprobados.

## 13. Iterar sin contaminar OOS

Antes de OOS puede existir presupuesto para otro candidato si corrige un defecto
sin cambiar oportunistamente la hipótesis. Después de OOS:

- no se retocan parámetros para repetir el período;
- no se rebautiza la misma estructura;
- no se usan métricas OOS en el siguiente diseño;
- una investigación futura necesita hipótesis y OOS independientes.

```text
Declara si OOS fue consumido. Si no, explica qué defecto corrige la variante y
por qué no es retuning. Si fue consumido, cierra la campaña y propone únicamente
una investigación nueva con razón causal y OOS independiente. Revisa memoria y
check_prior_attempts otra vez.
```

## 14. Observar, exportar y auditar

| Vista React | Uso |
|---|---|
| **Campaigns** | Revisar campañas y preparar binding. |
| **Campaign detail** | Ver ventanas, límites, pin de robustez y perfil de una campaña. |
| **Research request monitoring** | Consultar solicitudes y checkpoints MCP. |
| **Design detail** | Revisar un diseño registrado y su linaje. |
| **Candidate detail** | Revisar dossier, readiness, procesos, drive e incidentes de divergencia; registrar una decisión auditada si corresponde. |
| **Reports** | Abrir el índice histórico de informes. |
| **Resultados finales** | Comparar evaluaciones completas y abrir su informe visual por estrategia. |
| **Approved packages** | Preparar carpeta confinada para copia manual. |
| **Package audits** | Consultar auditorías asociadas a un paquete aprobado. |
| **Audit results** | Ejecutar auditorías autorizadas de solo lectura. |

### Informe visual de resultados finales

Con el API habitual en ejecución, abra:

```text
http://127.0.0.1:8010/reports/final-results.html
```

La página funciona sin Vite y consulta la misma base configurada para el API.
Incluye únicamente evaluaciones completas con veredicto económico final: **Aprobada
para demo**, **Rechazada para demo** o **Positiva no concluyente**. Permite filtrar el catálogo,
abrir enlaces directos y revisar el recorrido persistido de cada estrategia.

Además de las fuentes declaradas manualmente, el registro puede descubrir bases
aisladas bajo los roots explícitos de `config/final-results-sources.json`. La
descubierta está confinada: solo revisa `pilot.db` directamente dentro de cada
subdirectorio inmediato del root configurado; no recorre árboles ni archivos
arbitrarios y rechaza escapes de repositorio o de root, incluidos symlinks. La
base aislada sigue siendo la autoridad: no se importa ni se copia ninguna fila a
`research.db`, y el catálogo no modifica la configuración seguida por Git. Una
base descubierta aparece recién cuando su propia evidencia terminal califica;
una campaña incompleta no agrega un resultado.

Las curvas muestran **balance realizado**, no equity flotante. La comparación
IS/OOS conserva ejecuciones y capitales independientes: no une las curvas ni
calcula un rendimiento global ficticio. Cuando un histórico no permite probar
la relación exacta entre un intento Model4 y su backtest, la página declara esa
limitación y no inventa una curva o etiqueta de modelo. La ausencia de un
gráfico opcional tampoco invalida un veredicto final registrado.

El riel de etapas permite abrir **Resumen**, curva de capital, análisis de
resultados, operaciones, IS exploratorio y las etapas registradas. Resumen ofrece
pestañas IS, OOS, Comparativo, Sensibilidad y Monte Carlo; las flechas, Inicio y
Fin navegan entre ellas. Las referencias muestran su procedencia y son
lecturas descriptivas, no criterios de aprobación. IS y OOS conservan sus propios
capitales y períodos; una diferencia no constituye un resultado global.

La curva de capital muestra balance realizado y, cuando hay evidencia, paneles
de drawdown y resultado por operación. Puede elegir muestra, dirección, eje de
tiempo u operación, drawdown en dinero o porcentaje y línea o barras, tendencia
y máximo histórico. El ranking de estancamientos permite acercar un período.
La regla mide variación, días y operaciones cuando están disponibles; también
hay exportación PNG y pantalla completa. Con foco en el gráfico, las flechas
recorren puntos, +/− ajusta el zoom, R activa la regla, Enter marca sus puntos,
Escape la limpia, Z acerca y F alterna pantalla completa. Arrastre el eje vertical
para ajustar la escala y use Auto para restaurarla. El rango visible es una
lectura derivada para visualización, no otra prueba.

Optimización presenta la superficie de puntos medidos, perfiles por parámetro y
el dossier de decisión; sensibilidad reúne indicadores, matriz de estabilidad y
tabla de referencia Original/Mediana. Walk-forward clásico muestra tablas por
ventana, consistencia y curva acumulada; Monte Carlo muestra bandas percentiles
cuando están disponibles. El análisis desglosa resultados y la lista permite
revisar operaciones. En pantallas estrechas los paneles se apilan y las tablas
anchas se desplazan dentro de su región. La ausencia de evidencia no equivale a
cero ni a un rechazo.

Cada ejecución conserva su propio detalle ampliado de evidencia —métricas
agrupadas, unidades, bases, poblaciones y motivo de no disponibilidad—, y la
comparación por métrica no produce un resultado global. El manual
[BACKTESTING.md](BACKTESTING.md) describe el significado de cada métrica, los
límites de una diferencia entre ejecuciones y la lectura de las tres tarjetas de
rol: IS exploratorio, IS revalidado y OOS final.

El índice histórico existente continúa disponible en:

```text
http://127.0.0.1:8010/reports/index.html
```

Leer el dossier no ejecuta MT5 ni repara evidencia. Solo
`APPROVED_FOR_DEMO` puede exportarse. Preparar la carpeta no instala el EA; la
persona controla la instalación manual en demo y conserva los parámetros.

Las auditorías `audit_readonly` concluyen `PASS`, `FAIL` o `BLOCKED` y
nunca envían órdenes.

## 15. Cerrar de forma auditable

```text
Cierra la investigación <campaign-id>. Consulta campaña, solicitud, candidato,
dossier e informes persistidos. Resume hipótesis y cambios, familia e intentos,
ventanas y consumo OOS, etapas y métricas, gate decisivo, estado final,
artefactos, limitaciones y decisión humana siguiente.

No presentes una conclusión que no pueda vincularse con evidencia de RTB-MT5.
```

- [ ] El estado procede del expediente actualizado.
- [ ] Se registró si OOS fue consumido.
- [ ] Rechazo e inconclusión se distinguen.
- [ ] La aprobación se limita a demo.
- [ ] Decisiones y lecciones quedan disponibles para revisar memoria.
- [ ] Base, evidencia y autoridad de verificación están respaldadas.

## 16. Cuando algo se bloquea

```text
Diagnostica sin cambiar estrategia ni consumir OOS. Distingue precondición,
configuración, identidad, datos, MT5, job perdido, evidencia inconclusa y rechazo
normal. Indica qué observaste, la acción segura, el riesgo y mi decisión
necesaria. No reconstruyas evidencia para ocultar el problema.
```

| Señal | Acción segura |
|---|---|
| Campaña equivocada | Pulse **Work on this campaign**, llame a `bind_campaign` en la sesión MCP abierta y confirme el binding; reinicie la TUI solo si debe aplicar el binding persistido del próximo inicio. |
| Pipeline inexistente | Crear y validar uno real; no usar un nombre de ejemplo. |
| Perfil o ticks cambiaron | Investigar; no omitir el pin ni forzar. |
| MT5 es un proceso ajeno | Cerrar la instancia y dejar que el runner abra la suya. |
| Job `refused` | Resolver la precondición; no es rechazo del candidato. |
| Job `failed` o `lost` | Diagnosticar estado persistido antes de reanudar. |
| Dossier `INCONCLUSIVE` | Verificar identidad e integridad; leer no repara. |

## 17. Referencia interna para el LLM

- MCP arranca con terminal, base y registro; la campaña se toma de
  `config/active-research.json` en el siguiente arranque.
- Doctor posee la captura profesional y crea campaña y perfil atómicamente.
- El pipeline no viene creado; debe generarse, validarse con el cargador de
  `rtb.orchestrator.bootstrap` y coincidir con el pin.
- La autoría usa MCP. FastAPI/React no la reemplazan.
- El drive exige candidato, base, registro, terminal, símbolo, período, pipeline
  y origen del pin de ticks; campañas con perfil exigen `true_walk_forward`.
- `oos_spend_confirmed` es obligatorio antes de tocar OOS.
- Con `--oos-spend-confirmed false`, el drive ejecuta el trabajo pre-OOS permitido
  y se detiene antes de reservar o ejecutar el examen. La pausa devuelve
  `OPERATOR_DECISION_REQUIRED` y `retry_hint: confirm-oos-spend`, sin rechazar al
  candidato. Después de revisar la evidencia, el operador puede autorizar una
  nueva invocación con `--oos-spend-confirmed true`; se reutiliza la evidencia
  persistida, sin cambiar parámetros, ventanas, umbrales ni perfil.
- El checkpoint de screening y las decisiones de divergencia siguen siendo
  independientes. Continuar screening autoriza Model4, **no** el gasto de OOS.
  La GUI inicia sin autorización OOS y ofrece **Authorize OOS and resume** al
  observar la pausa correspondiente. Si se recarga la página, un drive con
  `false` vuelve a exponer la pausa mediante la evidencia persistida.
- La evidencia decisiva y el OOS exigen `model: 4` (ticks reales). Exploración
  y robustez corren en M1 OHLC y son **no decisivas**: no pueden aprobar nada por
  sí solas. La lista corta tiene dos posiciones ordenadas y predeclaradas; si
  fallan ambas, el candidato se rechaza sin OOS.
- La confirmación de intención precede a la escritura de MQL5 y a cualquier
  lanzamiento del runner; es un protocolo cooperativo documentado, no un gate
  del backend. `advance_research_request` valida el checkpoint inmutable, no la
  intención humana. Ver `docs/AUTHOR_INTENT_CONFIRMATION.md`.
- Los estados posteriores a OOS releen evidencia previa; no miden nada
  nuevo. Nunca informe un walk-forward o una sensibilidad como si se
  hubieran ejecutado después del examen.
- Los estados terminales persistidos son `APPROVED_FOR_DEMO` y
  `CANDIDATE_REJECTED`; `INCONCLUSIVE` indica orquestación o evidencia
  insuficiente.
- La exportación solo acepta aprobados y nunca instala el EA.
- Investigación y auditoría carecen de capacidad de mutación de órdenes.

## Resumen

**Ruta de misión desatendida:**

```text
Perfil profesional -> preview/autorización de una campaña -> bind
-> crear/verificar/mintear -> PIPELINE_ADMITTED -> drive ligado a misión
-> evidencia nativa -> progreso: rechazo, evidencia insuficiente,
decisión necesaria o aprobación limitada a demo
```

La ruta histórica sin misión sigue disponible: campaña/perfil/pipeline -> Doctor -> binding
-> MCP crea candidato -> revisión humana -> autorización OOS -> gates.

La persona dirige el propósito. El LLM realiza el trabajo técnico. RTB-MT5
protege el experimento y la evidencia. MetaTrader 5 ejecuta las pruebas. React
permite observar y autorizar acciones cerradas. Ninguna pieza garantiza edge:
la calidad nace de hipótesis claras, límites previos y una lectura honesta de la
evidencia.

Antes de la autoría, la persona confirma la interpretación exacta (identificador
y revisión) y esa aprobación no cambia los gates nativos, no autoriza OOS y no
agrega una quinta decisión operativa.

## Estrategias fijas y parametrizadas

La optimización representa una estrategia fija con `optimization.axes: []`.
Esa declaración mide un único punto Model1 con los parámetros base intactos; no
inventa un eje para satisfacer el embudo. Una estrategia parametrizada usa la
misma ruta con el producto cartesiano de sus ejes y los límites declarados.
Ambas atraviesan los mismos gates económicos, de promoción y fidelidad. Cuando
el plan fijo produce un único finalista, como máximo ese miembro puede llegar a
la revalidación Model4.

Las pruebas de humo, semántica y congelación de autoría escriben explícitamente
los valores persistidos del `StrategyDesign` en los inputs del tester. Así, un
valor cacheado por MT5 no puede sustituir silenciosamente la declaración
registrada. Las incompatibilidades de ejes, parámetros, robustez, perfil,
capacidad o cobertura se rechazan en construcción, readiness o admisión cuando
esas superficies pueden conocerlas, antes del drive costoso. En cambio, si una
etapa ya medida no alcanza su piso de evidencia, el resultado honesto es
`INCONCLUSIVE`: no es una excepción especial de configuración ni un PASS.

## Visor aislado de resultados

Para abrir una copia o una base histórica sin iniciar la API operativa, MT5,
trabajos ni migraciones, primero construya el frontend existente y luego ejecute:

```powershell
cd frontend; npm run build; cd ..
./.venv/Scripts/python.exe (Resolve-Path scripts/results_viewer.py) `
  --db C:/evidencia/resultados.db `
  --reports-root C:/evidencia/reports `
  --source-id archivo-20260916 `
  --campaign-id 20260916-eurusd-h1-viewer-001
```

El visor exige los cuatro valores, abre SQLite con `mode=ro` y `query_only`,
exige que la base ya tenga exactamente la versión de esquema del checkout sin
migrarla, verifica que la campaña exista en esa misma base y publica una URL
`127.0.0.1` con puerto efímero solo después de reservar su listener. No usa
`research.db` como alternativa, no copia base/WAL y no abre un listener frontend
adicional.
Si falta `frontend/dist`, falla y muestra exactamente `cd frontend && npm run build`;
no instala dependencias.

Estado y detención usan una identidad positiva (ruta de este script y binding de
instancia), nunca el puerto. Por eso jamás detienen un proceso ajeno:

```powershell
./.venv/Scripts/python.exe (Resolve-Path scripts/results_viewer.py) --db C:/evidencia/resultados.db --reports-root C:/evidencia/reports --source-id archivo-20260916 --campaign-id 20260916-eurusd-h1-viewer-001 --status
./.venv/Scripts/python.exe (Resolve-Path scripts/results_viewer.py) --db C:/evidencia/resultados.db --reports-root C:/evidencia/reports --source-id archivo-20260916 --campaign-id 20260916-eurusd-h1-viewer-001 --stop
```

El shell muestra explícitamente que es de solo lectura y conserva navegación,
dossiers y enlaces a informes. No muestra controles operativos ni acepta métodos
de mutación.
