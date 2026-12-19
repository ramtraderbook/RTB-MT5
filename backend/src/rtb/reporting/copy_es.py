"""The ONE Spanish copy dictionary for every generated report page.

Every user-visible string on the web pages lives here and nowhere else.
The JavaScript under `frontend/report/` writes no Spanish at all -- it
looks each label up by key against the copy block this module ships
inside the page's embedded payload. Localising the reports later is
therefore editing one Python dict, not five JavaScript files, and no
rendering logic changes.

WHY THE COPY IS SPANISH WHILE EVERYTHING ELSE IS ENGLISH. This
repository's code, identifiers, comments, docstrings and tests are
English by convention. The pages are read by one operator, in Spanish.
Those are different audiences, and this module is the seam between them:
it is the only file in `backend/src/rtb/` whose string VALUES are
Spanish, and its keys and its own documentation stay English so the
seam itself remains reviewable by the same convention as the rest.

PLACEHOLDERS are `{name}` and are substituted by the page script with a
plain string replace, never by `str.format()`. That is deliberate: a
label carrying a stray brace would raise from `format()` at generation
time and take down the whole report, while an unsubstituted `{name}`
merely shows up in the page, where it is obvious and harmless. The keys
each label accepts are listed beside it.
"""

from __future__ import annotations

__all__ = [
    "COPY",
    "MONTE_CARLO_COST_COPY",
    "MONTE_CARLO_DISTRIBUTION_COPY",
    "MONTE_CARLO_POLICY_COPY",
]

COPY: dict[str, object] = {
    # Persisted profile descriptions; no UI verdict or receipt authority.
    "pe_title": "Perfil de evidencia persistida",
    "pe_unknown": "No disponible",
    "pe_unavailable": "Evidencia de perfil no disponible: el informe original sigue accesible.",
    "pe_oat": (
        "OAT separado: integridad de entradas, no autoridad de ejecución completa "
        "ni interacción conjunta."
    ),
    "pe_joint": "Población conjunta de esta etapa; no combinar Model1 con shortlist Model4 u OAT.",
    "pe_population": "Etapa · modelo observado · ventana · moneda · base de drawdown",
    "pe_selection": "Selección",
    "pe_execution": "Ejecución",
    "pe_count": "Cantidad",
    "pe_value": "Valor observado",
    "pe_N": "N · espacio teórico de esta etapa",
    "pe_P": "P · puntos planificados",
    "pe_A": "A · identidades admitidas",
    "pe_C": "C · identidades completadas",
    "pe_coverage": "Cobertura exacta",
    "pe_planned": "Planificados",
    "pe_completed": "Completados",
    "pe_source_N": "N del plan fuente (no denominador escalar OAT)",
    "pe_raw": "Lanzamientos / reintentos / reutilización / fallos: null significa desconocido",
    "pe_descriptive": (
        "Descripciones empíricas, sin umbral PASS/FAIL ni garantía de robustez o beneficio."
    ),
    "pe_loss_zero": "Pérdida / cero: valores observados, no ausencia",
    "pe_baseline_selected": "Base / seleccionado: identidad, no garantía",
    "pe_excluded": "Excluido por objetivo: no excluye otras métricas válidas",
    "pe_unmeasured": "Sin medición completada",
    "pe_metrics": "Disponibilidad y distribución por métrica",
    "pe_denominator": "Denominador · planned = plan; measured_rows_only = filas medidas",
    "pe_state": "Estado",
    "pe_valid": "Válidos",
    "pe_missing": "Ausentes",
    "pe_nonfinite": "No finitos",
    "pe_n": "n válido",
    "pe_reasons": "Motivos persistidos",
    "pe_statistic": "Estadístico",
    "pe_distribution": "Distribución persistida",
    "pe_availability": "Disponibilidad",
    "pe_cdf": "CDF empírica · fracciones exactas",
    "pe_fraction": "Acumulados / n",
    "pe_singleton": (
        "Una observación: dispersión y cuartiles no disponibles, no estabilidad."
    ),
    "pe_point_availability": "Disponibilidad por identidad",
    "pe_point": "Identidad",
    "pe_neighbours": "Vecinos inmediatos · diagnóstico descriptivo",
    "pe_support": "Soporte",
    "pe_gaps": "Diferencias centro–vecinos",
    "pe_support_order": (
        "Soporte: esperados / planificados / válidos completados; "
        "insuficiente no significa fallo."
    ),
    "pe_axes": "Todos los ejes y niveles efectivos",
    "pe_level": "Nivel efectivo",
    "pe_unvisited": "Índices de niveles sin visitas completadas",
    "pe_source_planned": "Plan fuente OAT · geometría, no ejecución",
    "pe_legend_unavailable": "Métrica no disponible",
    "pe_hit_range": "Visitas mínimas / máximas",
    "pe_constant": "Eje constante conservado; no aporta vecinos.",
    "pe_context": "Método, semilla, versiones y contexto fuente (metadatos no otorgan autoridad)",
    # ---- calendar -----------------------------------------------------
    "months_short": [
        "Ene", "Feb", "Mar", "Abr", "May", "Jun",
        "Jul", "Ago", "Sep", "Oct", "Nov", "Dic",
    ],
    "weekday_0": "Lunes",
    "weekday_1": "Martes",
    "weekday_2": "Miércoles",
    "weekday_3": "Jueves",
    "weekday_4": "Viernes",
    "weekday_5": "Sábado",
    "weekday_6": "Domingo",
    # ---- shared fragments ---------------------------------------------
    "trade_abbrev": "ops",
    "won_abbrev": "ganadas",
    "trade_one": "operación",
    "trade_many": "operaciones",
    "range_join": "a",
    "range_arrow": "→",
    "truncated_suffix": "…",
    "unknown_bound": "?",
    "chart_empty_bucket": "sin operaciones",
    "side_long": "largo",
    "side_short": "corto",
    "op_buy": "compra",
    "op_sell": "venta",
    "kind_entry": "entrada",
    "kind_exit": "salida",
    "tag_orphan": "huérfana",
    "tag_exit": "salida",
    "tag_selected": "elegido",
    # ---- masthead ------------------------------------------------------
    "page_eyebrow": "Informe de backtest · System A · RTB-MT5",
    "page_title": "Resultado del backtest",
    "page_deck": (
        "Este informe separa deliberadamente dos cosas que se confunden con "
        "facilidad: lo que la estrategia midió, y hasta qué punto lo medido "
        "corresponde a la regla que la estrategia declara. Un backtest puede "
        "producir una tabla de métricas impecable sobre una ventana que una "
        "regla de salida rota pasó la mitad del tiempo bloqueando."
    ),
    "id_symbol": "Símbolo",
    "id_period": "Timeframe",
    "id_in_sample": "Ventana in-sample",
    "id_out_of_sample": "Out-of-sample reservado",
    "id_campaign": "Campaña",
    "id_candidate": "Candidato",
    "id_tick_model": "Modelo de ticks",
    "id_history_quality": "Calidad de historia",
    "id_deposit": "Depósito",
    "id_leverage": "Apalancamiento",
    # ---- integrity panel -----------------------------------------------
    "sec_integrity": "Integridad de la medición",
    "integrity_flag_critical": "Integridad de la medición · crítico",
    "integrity_flag_warning": "Integridad de la medición · advertencia",
    "integrity_clean_flag": "Integridad de la medición · sin hallazgos",
    "integrity_partial_flag": "Integridad de la medición · verificación parcial",
    "integrity_partial_headline": (
        "No se encontró nada, pero no todas las verificaciones pudieron correr"
    ),
    "integrity_no_journal": "Sin journal del tester",
    "integrity_no_journal_body": (
        "No se entregó el journal del tester, así que no se pudo saber si el bróker "
        "rechazó alguna orden. Se declara la ausencia: un journal que no se miró no "
        "es lo mismo que un journal sin rechazos."
    ),
    "integrity_clean_headline": "No se encontró nada que invalide la lectura",
    "integrity_clean_body": (
        "Ninguna posición quedó abierta más allá de lo que su regla de salida "
        "permite, el log de decisiones cierra contra las operaciones del reporte, "
        "el bróker no rechazó ninguna orden y todos los deals emparejaron sin "
        "ambigüedad. Eso no dice que la estrategia sea buena: dice que los "
        "números de abajo miden lo que la estrategia declara medir."
    ),
    # {count} {share}
    "integrity_orphans_headline": (
        "{count} posición(es) huérfana(s) ocuparon el {share} de la ventana"
    ),
    # {longest} {threshold} {basis}
    "integrity_orphans_body": (
        "Una posición huérfana es la que quedó abierta mucho más allá de lo que "
        "su regla de salida permite; la más larga acá duró {longest} días contra "
        "un umbral de {threshold} días ({basis}). Mientras estuvieron abiertas "
        "bloquearon toda entrada nueva si el diseño declara una sola posición "
        "simultánea, así que su costo no es sólo el resultado propio: también "
        "son todas las operaciones que la ventana no pudo contener."
    ),
    "integrity_orphans_unavailable": "El análisis de posiciones huérfanas no pudo correr",
    # How the orphan threshold was reached. The analysis layer emits a
    # KIND plus its numbers; these render it. {threshold} {multiple} {median}
    "orphan_basis_declared": "declarado por la regla de salida del diseño: {threshold} d",
    "orphan_basis_robust_median": (
        "{multiple}x la duración mediana de {median} d, a falta de un máximo declarado"
    ),
    # {count} {minimum}
    "orphan_unavailable_too_few_trades": (
        "Sólo hay {count} operación(es) y no se declaró una duración máxima. El criterio "
        "de reserva se apoya en la mediana, que con menos de {minimum} observaciones la "
        "domina una sola operación. Se declara el análisis como no disponible en lugar de "
        "informar que no hay huérfanas: no es lo mismo no encontrar nada que no haber buscado."
    ),
    # {median}
    "orphan_unavailable_degenerate_median": (
        "La duración mediana es {median} d, así que un múltiplo de ella no puede separar "
        "una duración desproporcionada de una normal. Declará el máximo que permite la "
        "regla de salida del diseño para que el análisis pueda correr."
    ),
    # {missing}
    "integrity_missing_trades_headline": (
        "{missing} decisión(es) de entrada no llegaron a ser una operación"
    ),
    "integrity_surplus_trades_headline": (
        "Hay {missing} operación(es) más que decisiones registradas"
    ),
    # {decisions} {trades}
    "integrity_reconciliation_body": (
        "El log diagnóstico registró {decisions} decisiones de entrada y el "
        "reporte contiene {trades} operaciones. Cuando el log dice que hubo "
        "entrada y el reporte no la tiene, la orden se envió y no se ejecutó: "
        "el apéndice de órdenes rechazadas de abajo suele explicar la diferencia. "
        "Este cotejo es el detector, porque cada mitad por separado se ve sana."
    ),
    "integrity_no_diagnostic_log": "Sin log diagnóstico",
    "integrity_no_diagnostic_log_body": (
        "No se entregó log diagnóstico para esta corrida, así que las decisiones "
        "de la estrategia no se pudieron cotejar contra las operaciones del "
        "reporte. La ausencia se declara en lugar de omitirse: una corrida sin "
        "log no es lo mismo que una corrida cuyas decisiones cerraron bien."
    ),
    # The OTHER way the cotejo goes missing, and the one that used to
    # borrow the message above. `reconciliation` is None whenever no
    # PARSED `signal_evals` sequence was supplied -- which is a different
    # fact from "no log was supplied", and the two were reported with the
    # same words. A run that hands `emit_backtest()` a `journal_text` and
    # no `signal_evals` got told its log was missing while the rejected-
    # orders appendix ON THE SAME PAGE was harvested from that very log:
    # one page, two contradictory statements about the same input. Only
    # the parse is missing here, so only the parse is what this says.
    "integrity_decisions_not_parsed": "Decisiones del log sin interpretar",
    "integrity_decisions_not_parsed_body": (
        "El log diagnóstico SÍ llegó -- el apéndice de órdenes rechazadas de esta "
        "misma página sale de él -- pero no se entregaron sus registros de decisión "
        "ya interpretados, así que el cotejo contra las operaciones del reporte no "
        "se pudo hacer. Es una limitación de cómo se emitió este reporte, no una "
        "falla de la corrida: quien lo genera puede pasar los registros y el cotejo "
        "aparece. Se distingue de 'sin log diagnóstico' a propósito, porque la "
        "acción que lo corrige es otra."
    ),
    # {count} {exits}
    "integrity_rejected_headline": "El bróker rechazó {count} orden(es), {exits} de salida",
    "integrity_rejected_body": (
        "Extraídas del journal del tester. Una entrada rechazada es una operación "
        "que nunca ocurrió; una salida rechazada es peor, porque deja la posición "
        "abierta pasada la señal que debía cerrarla, así que la operación que sí "
        "figura en el reporte tampoco es la que la regla declaró."
    ),
    "integrity_pairing_headline": "El emparejado de deals quedó degradado",
    # {count}
    "integrity_overlap_headline": (
        "{count} cierre(s) ocurrieron con más de una posición abierta del mismo lado"
    ),
    "integrity_overlap_body": (
        "El reporte del Strategy Tester no trae el identificador de posición de MT5, "
        "así que cuando hay varias posiciones abiertas del mismo lado el emparejado "
        "asigna cada cierre a la MÁS VIEJA. Si el cierre apuntaba a otra, la operación "
        "que ves tiene el precio, la hora y la duración de entrada equivocados. No es "
        "que el emparejado haya fallado: es que no se puede demostrar que acertó. Con "
        "cero de estos cierres la lista es exacta, porque con una sola posición por "
        "lado no hay dos candidatas entre las que elegir."
    ),
    # {count}
    "integrity_pairing_body": (
        "{count} deal(s) no se pudieron emparejar sin ambigüedad, así que la lista "
        "de operaciones es parcial y toda métrica por operación quedó degradada. "
        "El emparejador nunca adivina una correspondencia: prefiere declararse "
        "incompleto antes que producir una lista de operaciones verosímil y falsa."
    ),
    "fact_orphan_days": "Días con huérfana",
    # {window} {share}
    "fact_of_window": "de {window} · el {share}",
    "fact_orphan_count": "Posiciones afectadas",
    # {total}
    "fact_of_trades": "de {total} operaciones",
    "fact_orphan_net": "Resultado atribuible",
    # {share}
    "fact_share_of_net": "el {share} del neto",
    "fact_net_excluding": "Neto sin huérfanas",
    # {count}
    "fact_trades_excluding": "{count} operaciones",
    "fact_rejected": "Órdenes rechazadas",
    # {entries} {exits}
    "fact_rejected_split": "{entries} entrada · {exits} salida",
    "fact_real_exposure": "Exposición real",
    # {nominal}
    "fact_nominal_exposure": "frente a {nominal} nominal",
    # ---- metric table ---------------------------------------------------
    "sec_metrics": "Medición · ventana completa",
    "sec_metrics_note": (
        "Todas las cifras salen de "
        "rtb.tester.performance.summarize_backtest_report() sobre el reporte del "
        "Strategy Tester, sin recálculo manual. El estancamiento se mide sobre la "
        "curva de balance, no de equity: es la única serie corrida que traen las "
        "filas de deals de un reporte MT5, así que una posición abierta y perdedora "
        "muestra menos estancamiento del que su curva de equity justificaría."
    ),
    "m_net_profit": "Beneficio neto",
    "m_net_profit_sub": "resultado de la ventana",
    "m_profit_factor": "Factor de beneficio",
    "m_profit_factor_sub": "bruto ganado / bruto perdido",
    "m_return_dd": "Retorno / drawdown",
    "m_return_dd_sub": "factor de recuperación",
    "m_trades": "Operaciones",
    # {deals}
    "m_trades_sub": "{deals} deals",
    "m_max_dd": "Drawdown máximo",
    # {pct}
    "m_max_dd_sub": "{pct} de la cuenta",
    "m_stagnation": "Estancamiento",
    "m_stagnation_sub": "días sin un nuevo máximo",
    "m_expectancy": "Expectativa",
    "m_expectancy_sub": "por operación",
    "m_win_rate": "Aciertos",
    "m_win_rate_sub": "sobre operaciones cerradas",
    "m_avg_win": "Ganancia media",
    "m_avg_win_sub": "por operación ganadora",
    "m_avg_loss": "Pérdida media",
    "m_avg_loss_sub": "por operación perdedora",
    "m_final_balance": "Balance final",
    "m_final_balance_sub": "último punto de la serie",
    "m_traded_range": "Primera operación",
    # {last}
    "m_traded_range_sub": "última: {last}",
    "m_gross_profit": "Bruto ganado",
    "m_gross_profit_sub": "suma de las ganadoras",
    "m_gross_loss": "Bruto perdido",
    "m_gross_loss_sub": "suma de las perdedoras",
    "m_balance_range": "Serie de balance",
    # {end}
    "m_balance_range_sub": "hasta {end}",
    # ---- charts ----------------------------------------------------------
    "sec_equity": "Curva de balance",
    "sec_equity_note": (
        "Un punto por operación cerrada, sobre escala temporal real. Las bandas "
        "rayadas marcan los tramos en que una posición huérfana estuvo abierta."
    ),
    "sec_dd": "Drawdown bajo el agua",
    "sec_dd_note": "Distancia al máximo previo de balance, en unidades de cuenta.",
    "sec_year": "Resultado por año",
    "sec_year_note": (
        "Todos los años de la ventana, incluidos los que no registran ninguna "
        "operación. Omitir un año vacío sugeriría una serie continua que no existe."
    ),
    "sec_weekday": "Resultado por día de apertura",
    "sec_weekday_note": "Día de la semana en que se abrió la posición.",
    "sec_duration": "Resultado por duración",
    "sec_duration_note": (
        "Suele ser la lectura más informativa para una regla de reversión a la "
        "media: si el rebote no llega rápido, no llega."
    ),
    "sec_hist": "Distribución de resultados",
    "sec_hist_note": "Un tramo por rango de resultado neto por operación.",
    "hist_caption": "resultado neto por operación",
    "sec_sides": "Largos contra cortos, y el ratio que explica el resultado",
    "sec_month": "Matriz mensual",
    "sec_month_note": (
        "Resultado neto por mes de apertura. Las celdas con borde y sin relleno "
        "no registraron operaciones."
    ),
    "tip_balance": "Balance",
    "tip_drawdown": "Drawdown",
    # {n}
    "tip_orphan_open": "huérfana #{n} abierta",
    "legend_balance": "Balance",
    "legend_orphan": "Posición huérfana abierta",
    "legend_deposit": "Depósito inicial",
    "legend_loss_large": "pérdida mayor",
    "legend_loss_small": "pérdida menor",
    "legend_gain_small": "ganancia menor",
    "legend_gain_large": "ganancia mayor",
    "legend_no_trades": "sin operaciones",
    "absent_curve": (
        "No hay suficientes operaciones cerradas para dibujar una curva de balance: "
        "hace falta más de un punto. Se declara la ausencia en lugar de mostrar un "
        "gráfico vacío."
    ),
    # ---- duration bands ---------------------------------------------------
    "band_<=1d": "hasta 1 día",
    "band_1-2d": "1 a 2 días",
    "band_2-3d": "2 a 3 días",
    "band_3-5d": "3 a 5 días",
    "band_5-10d": "5 a 10 días",
    "band_10-30d": "10 a 30 días",
    "band_>30d": "más de 30 días",
    # ---- sides / payoff ---------------------------------------------------
    "s_long": "Largos · neto",
    "s_short": "Cortos · neto",
    "s_no_trades": "sin operaciones",
    "s_payoff": "Ratio de pago",
    "s_payoff_sub": "media neta ganada / perdida",
    "s_breakeven": "Aciertos necesarios",
    # {actual}
    "s_breakeven_sub": "para empatar · logra {actual} neto",
    "s_avg_net_win": "Ganancia media neta",
    "s_avg_net_win_sub": "con comisión y swap",
    "s_avg_net_loss": "Pérdida media neta",
    "s_avg_net_loss_sub": "con comisión y swap",
    "s_net_win_rate": "Aciertos sobre neto",
    # {gross}
    "s_net_win_rate_sub": "sobre bruto: {gross}",
    "s_largest_win": "Mayor ganancia",
    "s_largest_win_sub": "una sola operación",
    "s_largest_loss": "Mayor pérdida",
    "s_largest_loss_sub": "una sola operación",
    "s_win_streak": "Racha ganadora",
    "s_loss_streak": "Racha perdedora",
    "s_streak_sub": "operaciones seguidas",
    "s_median_hold": "Duración mediana",
    # {mean}
    "s_median_hold_sub": "frente a {mean} d de media",
    # {payoff} {breakeven} {actual} {gross}
    "payoff_note": (
        "El ratio de pago —ganancia media sobre pérdida media, ambas NETAS— es "
        "{payoff}. Con ese ratio la estrategia necesita acertar el {breakeven} de las "
        "veces para empatar; acierta el {actual}. La brecha entre esos dos números ES "
        "la expectativa, expresada en una unidad sobre la que se puede actuar: si el "
        "ratio lo produce la regla de salida, no hay parámetro que cierre la brecha "
        "sin tocar esa regla. Los dos lados de esa comparación se miden sobre NETO a "
        "propósito. La tabla de métricas de arriba reporta un porcentaje de aciertos "
        "de {gross}, que sale del bruto de cada deal de cierre, como lo publica el "
        "Strategy Tester. Contrastar un umbral calculado sobre neto contra un acierto "
        "medido sobre bruto compara dos bases distintas y achica la brecha."
    ),
    "payoff_note_unavailable": (
        "El ratio de pago no es medible en esta corrida: hace falta al menos una "
        "operación ganadora y una perdedora. Se declara como no medible en lugar de "
        "sustituirse por un cero, que se leería como un ratio real."
    ),
    # ---- trade table --------------------------------------------------------
    "sec_trades": "Lista de operaciones",
    "sec_trades_note": (
        "Cada posición cerrada, emparejada entrada con salida. El neto incluye "
        "comisión y swap de las dos patas, así que difiere de la columna de "
        "resultado bruto del tester. La duración es tiempo de calendario entre "
        "la ejecución de entrada y la de salida."
    ),
    # {n}
    "trades_count": "{n} operaciones cerradas",
    "col_side": "Lado",
    "col_open": "Apertura",
    "col_close": "Cierre",
    "col_days": "Días",
    "col_volume": "Vol.",
    "col_entry_price": "P. entrada",
    "col_exit_price": "P. salida",
    "col_gross": "Bruto",
    "col_commission": "Comisión",
    "col_swap": "Swap",
    "col_net": "Neto",
    "col_balance": "Balance",
    # ---- rejected orders -----------------------------------------------------
    "sec_rejected": "Órdenes rechazadas",
    "sec_rejected_note": (
        "Extraídas del journal del tester. Cada línea es una orden que la estrategia "
        "decidió y el servidor no ejecutó."
    ),
    # {n} {entries} {exits}
    "rejected_count": "{n} rechazos · {entries} de entrada · {exits} de salida",
    "col_when": "Fecha y hora",
    "col_operation": "Operación",
    "col_kind": "Tipo",
    "col_reason": "Motivo",
    # ---- footer ---------------------------------------------------------------
    "cli_traded_range": "Rango operado",
    "cli_deals": "deals",
    "cli_days_unit": "d",
    "cli_achieves": "logra",
    "cli_window_observed": (
        "ventana observada (primera entrada a última salida); no se declaró una "
        "ventana medida, así que la exposición se mide contra un denominador más "
        "corto y se lee más alta"
    ),
    "cli_mean_hold": "Duración media",
    "cli_gross_win_rate": "Aciertos sobre bruto",
    "cli_sides": "Largos / cortos",
    "cli_web_report": "Informe web",
    "cli_no_findings": (
        "Sin hallazgos. Los números de arriba miden lo que la estrategia declara."
    ),
    "cli_orphans_found": "{count} posición(es) huérfana(s) de {total} operaciones",
    "cli_orphan_threshold": "umbral {threshold} d ({basis}); la más larga {longest} d",
    "cli_orphan_days": "ocupan {days} d de {window} ({share})",
    "cli_orphan_net": (
        "explican {net} ({share} del neto); sin ellas {clean} en {count} ops"
    ),
    "cli_orphan_exposure": "exposición real {real} contra {nominal} nominal",
    "cli_reconciliation_unavailable": "cotejo de decisiones no disponible",
    "cli_reconciliation_unparsed": (
        "cotejo no disponible: el log llegó, sus decisiones no vinieron interpretadas"
    ),
    "cli_reconciliation_gap": (
        "{decisions} decisiones de entrada contra {trades} operaciones "
        "(diferencia {missing})"
    ),
    "cli_reconciliation_ok": (
        "{decisions} decisiones de entrada cierran contra las operaciones del reporte"
    ),
    "cli_rejected": (
        "{count} órdenes rechazadas por el bróker ({entries} entrada · {exits} salida)"
    ),
    "cli_rejected_reasons": "motivos: {reasons}",
    "sec_integrity_overlap": "Atribución de entradas no demostrable",
    "cli_overlap": (
        "{count} cierre(s) con más de una posición abierta del mismo lado; la entrada "
        "de esas operaciones puede estar mal atribuida"
    ),
    "cli_pairing_degraded": (
        "emparejado degradado: {count} deal(s) ambiguos; la lista de operaciones "
        "es parcial"
    ),
    "cli_grid_point": "punto",
    "cli_grid_net": "neto",
    "cli_grid_pf": "PF",
    "cli_grid_ops": "ops",
    "cli_grid_score": "score",
    # ---- report index --------------------------------------------------------
    "index_eyebrow": "Informes generados · System A · RTB-MT5",
    "index_title": "Informes de backtest",
    "index_deck": (
        "Todos los informes que el programa escribió, agrupados por candidato. "
        "Cada uno es un archivo autocontenido: se abre sin servidor y sin red, "
        "y sigue mostrando los mismos números dentro de un año."
    ),
    "index_root": "Directorio",
    "index_foot_note": (
        "Esta página es la única de la superficie de informes que consulta la red: "
        "servida por rtb.api se refresca contra el directorio real; abierta desde "
        "el disco muestra la instantánea del momento en que se escribió."
    ),
    "index_live": "lista en vivo",
    "index_snapshot": "instantánea del momento de generación",
    # {n}
    "index_count_one": "{n} informe",
    "index_count_many": "{n} informes",
    "index_group_count": "{n} corrida(s)",
    "index_empty": (
        "Todavía no se generó ningún informe. Corré un backtest: el programa escribe "
        "uno por cada etapa que mide una corrida completa."
    ),
    "index_block_pipeline": "Del pipeline",
    "index_block_pipeline_note": (
        "Etapas del flujo de campaña: cada una pasó por su gate y quedó "
        "registrada como evidencia. Son las únicas corridas que pueden hacer "
        "avanzar un candidato."
    ),
    "index_block_exploratory": "Exploración",
    "index_block_exploratory_note": (
        "Corridas a mano, con nombre elegido por vos. Sirven para encontrar una "
        "hipótesis y no gatean nada: ninguna de éstas aprueba ni rechaza un "
        "candidato."
    ),
    # {n} {best} {median} {above} {measured}
    #
    # CADA CLAVE APARECE UNA SOLA VEZ. El script sustituye con un replace
    # de texto plano, que reemplaza únicamente la PRIMERA ocurrencia --
    # una primera versión de esta frase usaba {n} tres veces y las dos
    # últimas llegaron a la página sin sustituir.
    "index_search_cost": (
        "{n} corridas a mano. Mejor factor de ganancia {best}, MEDIANO {median}, "
        "{above} de {measured} por encima de 1. Un mejor-de-N es un máximo sobre "
        "N tiradas y sube con la cantidad de intentos: el mediano dice cómo es el "
        "vecindario, y sin él un máximo alto no distingue una estrategia de una "
        "búsqueda larga."
    ),
    "index_col_stage": "Etapa",
    "index_col_variant": "Variante",
    "index_col_search_cost": "Costo de b\u00fasqueda",
    # {n}
    "index_search_trials": "{n} intentos.",
    # {undeflated} {deflated}
    "index_search_confidence_pair": (
        "Confianza sin ajustar {undeflated}%; ajustada por b\u00fasqueda {deflated}%."
    ),
    "index_search_approximation": (
        "Aproximaci\u00f3n basada en intentos comparables; no es una garant\u00eda."
    ),
    # Las dos fases de una idea. Existen como etiqueta porque los dos
    # directorios se llaman casi igual -- difieren en una sola `c` -- y
    # sin esto el índice los mostraba como si fueran lo mismo dos veces.
    "index_phase_design": "Diseño",
    "index_phase_design_full": (
        "El nombre del directorio NO lleva id de candidato, así que lo normal "
        "es que sean corridas previas al minteo (smoke, verificación "
        "semántica). Se deduce del nombre, no del contenido: nada obliga a "
        "que un candidato lleve la `c`, y un directorio sin identificar cae "
        "también acá."
    ),
    "index_phase_candidate": "Candidato",
    "index_phase_candidate_full": (
        "El nombre del directorio lleva un id de candidato (`-c001`), así que "
        "es posterior al minteo. Ojo: eso NO dice sobre qué ventana ni a qué "
        "capital corrió cada informe -- un directorio de candidato suele "
        "mezclar corridas de campaña con tanteos a mano sobre ventanas "
        "arbitrarias. Eso lo dicen las columnas Etapa y Variante."
    ),
    "index_col_generated": "Generado",
    "index_col_size": "Tamaño",
    "index_size_unit": "kB",
    "index_col_open": "Abrir",
    "index_open": "ver informe",
    "index_col_profit_factor": "F. ganancia",
    "index_col_return_dd": "RR/DD máx",
    "index_col_drawdown": "DD máx %",
    "index_col_stagnation": "Estancam.",
    "index_col_trades": "Ops.",
    # The metric column heads are abbreviated so the table fits a laptop
    # screen. Each abbreviation carries its OWN expansion, attached to its
    # own `<th>` as a tooltip -- one string per column, next to the thing
    # it explains.
    #
    # An earlier revision put all five in a single run-on line under every
    # candidate heading. Nobody could tell it was a key: it sat where a
    # description of the CANDIDATE belongs, nothing tied each phrase to a
    # column, and it repeated identically on every group.
    "index_col_profit_factor_full": "Factor de ganancia: bruto ganado / bruto perdido",
    "index_col_return_dd_full": (
        "Retorno sobre drawdown máximo: cuánto rindió por unidad de la peor caída"
    ),
    "index_col_drawdown_full": "Drawdown máximo, como porcentaje de la cuenta",
    "index_col_stagnation_full": (
        "Estancamiento: días sin un nuevo máximo de BALANCE (no de equity)"
    ),
    "index_col_trades_full": (
        "Operaciones cerradas, no deals: un viaje de ida y vuelta son dos deals"
    ),
    # ONE line, ONCE, at the top of the page -- and only when some run on
    # it actually carries metrics. It says where to find the expansions
    # rather than being them; the tooltips are the expansions.
    "index_metric_legend": (
        "Las columnas de métricas van abreviadas para que la tabla entre en "
        "pantalla. Pasá el cursor por encima de cada cabecera para ver qué mide. "
        "En una fila de optimización las métricas son las del PUNTO ELEGIDO —el "
        "que pasa a las etapas siguientes—, no las de la grilla entera; una guión "
        "quiere decir que esa corrida no conservó esa medición."
    ),
    # {url}
    "cli_web_link": "Informe web (con rtb.api levantado):",
    "foot_candidate": "Candidato",
    "foot_design": "Diseño",
    "foot_stage": "Etapa",
    "foot_generated": "Generado",
    "foot_note": (
        "Informe generado por rtb.reporting a partir del reporte del Strategy Tester. "
        "Página autocontenida: no hace ninguna petición de red."
    ),
    # ---- grid page --------------------------------------------------------------
    "grid_eyebrow": "Informe agregado · System A · RTB-MT5",
    "grid_title_optimization": "Grilla de optimización",
    "grid_title_walk_forward": "Folds de walk-forward",
    "grid_title_sensitivity": "Barrido de sensibilidad",
    "grid_title_generic": "Estructura de backtests",
    "grid_deck_optimization": (
        "Un informe para toda la grilla, no uno por punto. La pregunta que la grilla "
        "existe para responder no es cuánto rindió el mejor punto, sino si ese punto "
        "es un pico que sus vecinos sostienen o una espiga rodeada de pérdidas."
    ),
    "grid_deck_walk_forward": (
        "Un informe para todos los folds. Lo que importa no es el resultado de un "
        "fold sino la estabilidad entre folds: un promedio bueno sobre folds que se "
        "contradicen no es evidencia de robustez."
    ),
    "grid_deck_sensitivity": (
        "Un informe para todo el barrido. Cada punto mueve un parámetro por vez; lo "
        "que se busca es si el resultado se degrada de forma suave o se cae de golpe "
        "al primer paso fuera del valor elegido."
    ),
    "grid_deck_generic": (
        "Un informe agregado para toda la estructura de backtests, no uno por corrida."
    ),
    "grid_id_axes": "Ejes",
    "grid_id_points": "Puntos medidos",
    "grid_flag_selected": "Resultado · punto elegido",
    "grid_flag_no_selection": "Resultado · sin selección",
    "grid_flag_unselectable": "Resultado · sin punto seleccionable",
    # {label}
    "grid_selected_headline": "Punto elegido: {label}",
    # {profitable} {total}
    "grid_selected_body": (
        "{profitable} de {total} puntos medidos terminaron en positivo. Mirá la "
        "dispersión antes que el máximo: un punto elegido cuyos vecinos pierden es "
        "un ajuste al ruido de la muestra, no un parámetro."
    ),
    "grid_no_selection_headline": "Ningún punto quedó marcado como elegido",
    "grid_no_selection_body": (
        "La estructura se midió completa pero no trae un punto seleccionado. Se "
        "reporta la medición igual: la ausencia de selección es un hecho, no un error."
    ),
    "grid_unselectable_headline": "No hubo ningún punto seleccionable",
    "grid_unselectable_all_points_unprofitable": (
        "Todos los puntos de la grilla se midieron y todos terminaron en negativo. "
        "Eso es un VEREDICTO que la fábrica midió, no evidencia faltante: el "
        "candidato queda rechazado. La grilla completa está abajo para que el "
        "rechazo se pueda leer contra los números que lo produjeron."
    ),
    "grid_m_points": "Puntos medidos",
    "grid_m_points_sub": "corridas completas",
    "grid_m_profitable": "En positivo",
    # {share}
    "grid_m_profitable_sub": "el {share} de los puntos",
    "grid_m_best": "Mejor neto",
    "grid_m_best_sub": "de toda la estructura",
    "grid_m_worst": "Peor neto",
    "grid_m_worst_sub": "de toda la estructura",
    "grid_m_spread": "Dispersión",
    "grid_m_spread_sub": "mejor menos peor",
    "grid_m_selected": "Punto elegido",
    # {net}
    "grid_m_selected_sub": "neto {net}",
    "grid_m_selected_none": "ninguno",
    "sec_grid_points": "Resultado por punto",
    "sec_grid_points_note": (
        "Un punto por corrida, en orden de medición. El punto elegido va marcado en "
        "verde y más grande."
    ),
    "grid_scatter_caption": "resultado neto por punto medido",
    # {net} {pf} {trades}
    "grid_tip": "neto {net}\nPF {pf}\n{trades} operaciones",
    "sec_grid_axes": "Resultado por eje",
    "sec_grid_axes_note": (
        "Para cada eje, el neto acumulado de todos los puntos que comparten cada "
        "valor. Un eje cuyo resultado cambia poco entre valores no está aportando "
        "capacidad de decisión."
    ),
    # {axis}
    "grid_axis_caption": "eje {axis}",
    "grid_points_abbrev": "puntos",
    "sec_grid_table": "Todos los puntos medidos",
    "sec_grid_table_note": (
        "La estructura completa, sin recortar. Un top-N escondería exactamente la "
        "cola que dice si el máximo es sostenible."
    ),
    "grid_col_point": "Punto",
    "grid_col_window": "Ventana",
    "grid_col_score": "Score",
    "grid_col_expectancy": "Expectativa",
    "grid_col_win_rate": "Aciertos",
    "grid_col_stagnation": "Estancamiento",
    "grid_detail_note": (
        "Las columnas de detalle salen de la tabla de métricas de cada punto, "
        "conservada mientras la grilla corría. No hay lista de operaciones ni curva "
        "por punto: eso sería la tabla de deals de cada corrida, y retenerlas es "
        "justamente el costo que este informe único evita."
    ),
    # ---- optimization surface ---------------------------------------------------
    "sec_grid_surface": "La superficie de la grilla",
    "sec_grid_surface_note": (
        "Cada punto en su lugar sobre sus propios ejes, no en orden de medición. "
        "Ésta es la pregunta que una lista ordenada no puede contestar: si el punto "
        "elegido es una CRESTA que sus vecinos sostienen o una celda con suerte. Una "
        "cresta se ve como una fila o una columna consistente; el ruido se ve como "
        "manchas aisladas."
    ),
    # {axis}
    "grid_surface_rows": "filas: {axis}",
    # {axis}
    "grid_surface_cols": "columnas: {axis}",
    "grid_surface_legend_selected": "punto elegido",
    "grid_surface_legend_discarded": "descartado por el objetivo",
    "grid_surface_legend_hole": "sin medir",
    "grid_surface_discard_note": (
        "Una celda rayada NO es un punto malo: es un punto que el objetivo apartó "
        "por falta de evidencia —pocas operaciones, drawdown degenerado o score no "
        "finito—. Se midió y se dejó de lado. Pintarla en el extremo de la escala "
        "de color pondría un punto que nadie evaluó en el medio de la cresta que se "
        "está leyendo."
    ),
    # {axis}
    "grid_surface_panel": "{axis}",
    "grid_surface_unavailable_no_axes": (
        "Esta estructura no tiene ejes de parámetros, así que no hay superficie que "
        "dibujar. La coordenada de un fold de walk-forward es su ventana, no un "
        "parámetro."
    ),
    # {panels} {maximum}
    "grid_surface_unavailable_too_many_panels": (
        "Con estos ejes harían falta {panels} paneles y el máximo legible es "
        "{maximum}. Más allá de eso los paneles quedan tan chicos que dicen menos "
        "que la tabla de abajo. Se declara la ausencia en lugar de dibujar una parte "
        "y presentarla como el todo. NINGÚN PUNTO SE PERDIÓ: la tabla de abajo los "
        "lista todos. Qué columnas trae depende de lo que haya medido quien generó "
        "la grilla — no todas las grillas puntúan sus puntos ni conservan el detalle "
        "por punto — y eso se ve en la tabla misma. Lo que falta acá es el dibujo, y "
        "un diseño de menos ejes sí lo produce."
    ),
    # {count}
    "grid_surface_unplaced": (
        "{count} punto(s) no se pudieron ubicar en la superficie porque les falta "
        "alguna coordenada de los ejes elegidos. Están en la tabla completa de abajo."
    ),
    "grid_m_median_score": "Score mediano",
    "grid_m_median_score_sub": "la mitad de la grilla queda por debajo",
    "grid_m_median_net": "Neto mediano",
    "grid_m_median_net_sub": "lo que rinde la familia, no el mejor",
    "grid_m_search": "Puntos medidos",
    # {selectable}
    #
    # NOT "el máximo salió de esta cantidad". Se midieron todos, pero el
    # objetivo descarta puntos, así que el máximo se eligió entre los
    # SELECCIONABLES. Decir lo otro exagera el denominador justo en el
    # panel que existe para exponerlo.
    "grid_m_search_sub": "corridas completas; {selectable} seleccionables",
    # Para una estructura SIN objetivo —folds de walk-forward, pasos de
    # un barrido— no hay selección de la que hablar, así que la frase se
    # cae entera en lugar de informar cero seleccionables sobre algo que
    # nunca se seleccionó.
    "grid_m_search_sub_unscored": "corridas completas",
    "grid_m_discarded": "Descartados",
    "grid_m_discarded_sub": "sin score, no evaluados",
    "cost_unknown_headline": "No se puede decir si el resultado sobrevive al costo",
    "cost_unknown_sub": "no hay operaciones que medir",
    "grid_search_note": (
        "El mejor de 25 puntos y el mejor de 3 no son la misma afirmación sobre el "
        "mismo mejor. Cuantos más puntos se prueban, más alto llega el máximo por "
        "razones que no tienen nada que ver con la estrategia: es el máximo de una "
        "muestra. Por eso acá van la MEDIANA y la cantidad medida al lado del "
        "máximo — la mediana dice cuánto rinde la familia de parámetros, el máximo "
        "dice cuánto rindió el punto más afortunado de la búsqueda. Ojo con los dos "
        "denominadores: se MIDIERON todos los puntos, pero el máximo se eligió sólo "
        "entre los que el objetivo pudo puntuar."
    ),
    "sec_grid_axes_mean_note": (
        "Para cada valor de cada eje, el neto MEDIO de todos los puntos que lo "
        "comparten y cuántos de ellos terminaron en positivo. La media y no la suma: "
        "una suma es un conteo disfrazado, y un valor presente en más puntos acumula "
        "más de todo por razones aritméticas. Un eje cuyo resultado no cambia entre "
        "valores no está aportando capacidad de decisión."
    ),
    # {positive} {total}
    "grid_axis_positive": "{positive} de {total} en positivo",
    "grid_col_mean_net": "Neto medio",
    "grid_col_positive": "En positivo",
    # ---- significance -----------------------------------------------------------
    "ap_evidence_unavailable": (
        "No se pudo recuperar la evidencia OOS vinculada a esta aprobación."
    ),
    "ap_search_pair_unavailable": (
        "No están disponibles ambas cifras de confianza; no se muestra ninguna."
    ),
    "sec_significance": "¿El resultado se distingue de cero?",
    "sec_significance_note": (
        "Un porcentaje de aciertos no dice si hay ventaja: 66,9 % sobre 130 "
        "operaciones y 66,9 % sobre 13 son el mismo número y evidencia "
        "completamente distinta. Lo que sigue es el error de muestreo de ese "
        "porcentaje, y la única conclusión que se puede sacar de él."
    ),
    "sig_payoff": "Ratio de pago",
    "sig_payoff_sub": "media neta ganada / perdida",
    "sig_breakeven": "Aciertos para empatar",
    "sig_breakeven_sub": "que exige ese ratio",
    "sig_observed": "Aciertos observados",
    # {wins} {total}
    "sig_observed_sub": "{wins} de {total} operaciones",
    "sig_margin": "Margen",
    "sig_margin_sub": "puntos porcentuales de ventaja",
    "sig_error": "Error estándar",
    "sig_error_sub": "raíz de p(1−p)/n",
    "sig_margin_errors": "Margen en errores estándar",
    "sig_margin_errors_sub": "cuántos errores mide la ventaja",
    "sig_interval": "Intervalo de confianza 95 %",
    # {low} {high}
    "sig_interval_sub": "de {low} a {high}",
    # ---- search cost (multiple testing) ------------------------------------------
    # The question one level above `sig_*`: not "is this edge real given
    # the sample" but "is it real given how many times we looked". Every
    # value here is PER TRADE and never annualised, so every label that
    # names the Sharpe says so -- the annualised figures quoted in the
    # literature are not comparable and a reader will assume they are.
    "sec_search_cost": "Costo de la búsqueda",
    "sec_search_cost_note": (
        "Un mejor resultado es un máximo sobre una muestra, y un máximo sube con la "
        "cantidad de intentos exista o no una ventaja real. Este bloque cobra por eso."
    ),
    "sc_sharpe": "Sharpe por operación",
    "sc_sharpe_sub": "media neta / desvío, sin anualizar",
    "sc_trials": "Intentos sobre esta familia",
    "sc_trials_sub": "diseños registrados con la misma huella estructural",
    "sc_undeflated": "Confianza con una sola mirada",
    "sc_undeflated_sub": "lo que afirmaría un análisis sin contar la búsqueda",
    "sc_bar": "Barra de selección",
    "sc_bar_sub": "el Sharpe que la suerte sola alcanzaría con estos intentos",
    "sc_deflated": "Confianza descontando la búsqueda",
    "sc_deflated_sub": "la misma serie, cobrada por cuántas veces miramos",
    "sc_flag_clears": "Supera lo que explica el azar",
    "sc_flag_below": "El azar ya explica este resultado",
    "sc_flag_uncharged": "Búsqueda sin contabilizar",
    "sc_flag_unmeasurable": "Sharpe no medible",
    "sc_flag_impossible_count": "Conteo de intentos inválido",
    # Deliberately NOT `sc_trials`/`sc_trials_sub`. That pair reads "diseños
    # registrados con la misma huella estructural", which is a claim about what
    # the memory MEASURED; this row exists precisely because the number cannot
    # be that. Labelling -3 as "diseños registrados" would assert, as a fact,
    # the provenance the surrounding copy denies one line below.
    "sc_trials_received": "Conteo recibido",
    "sc_trials_received_sub": "el valor que informó quien pidió el reporte, sin interpretar",
    "sc_impossible_count_headline": "El conteo de intentos recibido no es posible",
    "sc_impossible_count_body": (
        "Se midió el Sharpe, pero quien pidió el reporte informó menos de un intento "
        "sobre esta familia. La corrida que se está evaluando ya es un intento, así que "
        "el mínimo honesto es uno: un número menor es un defecto de quien llama, no una "
        "búsqueda sin contabilizar. El valor recibido se informa aparte, en su propia "
        "fila, a propósito: "
        "decir sólo que no es posible, sin decir cuál era, esconde la mitad del "
        "problema. No se descuenta nada hasta que se corrija."
    ),
    "sc_clears_headline": "El resultado supera la barra de selección",
    "sc_clears_body": (
        "El Sharpe observado queda por encima del que una búsqueda sin ventaja alguna "
        "esperaría alcanzar por suerte con esta cantidad de intentos."
    ),
    "sc_below_headline": "El azar ya explica un resultado así",
    "sc_below_body": (
        "El Sharpe observado NO supera el que una búsqueda sin ventaja esperaría "
        "alcanzar con esta cantidad de intentos. La ventaja aparente puede ser "
        "selección, no señal."
    ),
    "sc_uncharged_headline": "No sabemos cuántas veces miramos",
    "sc_uncharged_body": (
        "Se midió el Sharpe, pero nadie informó cuántos intentos previos hubo sobre "
        "esta familia, así que no se puede descontar la búsqueda. La confianza de una "
        "sola mirada es un techo, nunca la respuesta."
    ),
    "sc_unmeasurable_headline": "La serie no sostiene un Sharpe",
    "sc_unmeasurable_body": (
        "Hacen falta al menos dos operaciones con resultados distintos entre sí. Sin "
        "dispersión el cociente no está definido, y un número igual sería inventado."
    ),
    "cli_family_search_cost": "Costo de búsqueda de la familia de estrategias",
    "family_trials": "Intentos en la familia",
    "family_campaign_trials": "Intentos de esta campaña",
    "family_deflated": "Confianza descontando la familia",
    "family_partial": "Parcial",
    "family_caveat": (
        "Evidencia aproximada del costo de búsqueda de la familia, nunca una "
        "compuerta ni un criterio de aprobación."
    ),
    "sc_caveat": (
        "Aproximación, no el estadístico canónico: la dispersión entre intentos se "
        "estima bajo la hipótesis nula en vez de medirse, y la corrida evaluada aporta "
        "un intento aunque sea el punto elegido de su propia grilla. Sesgos de signo "
        "mixto — leerlo como indicio de que la búsqueda costó algo, nunca como un "
        "p-valor calibrado."
    ),
    "sig_flag_crosses": "Ventaja indistinguible de cero",
    "sig_flag_above": "Ventaja fuera del intervalo",
    "sig_flag_below": "Pérdida fuera del intervalo",
    "sig_flag_unavailable": "Ventaja no medible",
    # {breakeven}
    "sig_crosses_headline": "El intervalo cruza el punto de equilibrio",
    "sig_crosses_body": (
        "El intervalo de confianza del 95 % de la tasa de aciertos contiene el "
        "{breakeven} que la estrategia necesita para empatar. Con esta cantidad de "
        "operaciones, la ventaja medida NO se distingue de cero: una estrategia sin "
        "ninguna ventaja produciría este resultado con una frecuencia perfectamente "
        "corriente. Eso no dice que la estrategia sea mala; dice que este backtest "
        "no alcanza para afirmar que sea buena."
    ),
    "sig_above_headline": "El intervalo queda por encima del punto de equilibrio",
    # {breakeven}
    "sig_above_body": (
        "El intervalo de confianza del 95 % de la tasa de aciertos queda entero por "
        "encima del {breakeven} necesario para empatar. Eso es evidencia de ventaja "
        "sobre ESTA ventana; no es una predicción, y no cubre el riesgo de que la "
        "ventana in-sample haya sido elegida junto con los parámetros."
    ),
    "sig_below_headline": "El intervalo queda por DEBAJO del punto de equilibrio",
    # {breakeven}
    "sig_below_body": (
        "El intervalo de confianza del 95 % de la tasa de aciertos queda entero por "
        "DEBAJO del {breakeven} necesario para empatar. La estrategia no es "
        "simplemente incierta: con esta cantidad de operaciones, pierde de forma "
        "distinguible del azar. Es el mismo cálculo que el caso favorable, leído "
        "hacia el otro lado."
    ),
    "sig_unavailable_headline": "No se puede medir el error de muestreo",
    "sig_unavailable_body": (
        "Hace falta al menos una operación ganadora y una perdedora para tener un "
        "ratio de pago, y un porcentaje de aciertos distinto de 0 y de 100 para "
        "tener un error estándar. Sin eso el intervalo colapsaría en un punto, que "
        "es la falla clásica de esta aproximación: ninguna muestra sostiene un "
        "intervalo de ancho cero."
    ),
    "sig_approximation_thin": (
        "Aviso: la aproximación normal se apoya en al menos 5 aciertos y 5 fallos "
        "esperados, y acá no llega. El intervalo se muestra igual —no mostrarlo "
        "dejaría al lector con un porcentaje y ningún error de muestreo— pero es más "
        "grosero de lo que su ancho sugiere."
    ),
    "sig_independence_note": (
        "El intervalo trata cada operación como una observación independiente, y no "
        "lo son: entradas superpuestas o concentradas en un mismo régimen valen "
        "menos que su cantidad. El intervalo real es entonces más ANCHO que éste, "
        "nunca más angosto."
    ),
    # ---- costs -------------------------------------------------------------------
    "sec_costs": "Qué queda después de los costos",
    "sec_costs_note": (
        "El Strategy Tester ya aplica el spread del bróker y la comisión de la "
        "cuenta: las dos están adentro de cada número de arriba. Lo que NO modela es "
        "el slippage. Acá se le cobra a cada operación el slippage declarado y se "
        "muestra el resultado ajustado AL LADO del que reportó el tester, nunca en "
        "su lugar."
    ),
    # {slippage} {pip} {commission} {spread}
    "cost_assumption": (
        "Supuesto declarado por el operador: {slippage} pips de slippage por lado, "
        "con un valor de pip de {pip} por lote. Se cobra en las DOS puntas de cada "
        "operación, escalado por el volumen de esa operación. La comisión de "
        "{commission} y el spread de {spread} se declaran para que se vea qué cree "
        "el informe que ya está adentro de los números; no se vuelven a cobrar acá, "
        "porque el tester ya los cobró."
    ),
    "cost_assumption_none": "No se declaró ningún costo, así que no hay ajuste que mostrar.",
    "cost_col_metric": "Métrica",
    "cost_col_reported": "Como lo reportó el tester",
    "cost_col_adjusted": "Con el slippage cobrado",
    "cost_col_delta": "Diferencia",
    "cost_m_net": "Beneficio neto",
    "cost_m_expectancy": "Expectativa por operación",
    "cost_m_profit_factor": "Factor de beneficio (sobre neto)",
    "cost_m_win_rate": "Aciertos (sobre neto)",
    "cost_m_payoff": "Ratio de pago",
    "cost_m_breakeven": "Aciertos para empatar",
    "cost_m_total": "Costo total cobrado",
    "cost_m_per_trade": "Costo medio por operación",
    "cost_m_flipped": "Ganadoras que pasan a perdedoras",
    "cost_flipped_sub": "operaciones cuya ganancia era menor que su costo",
    # {count}
    #
    # El aviso se muestra SÓLO si el conteo es mayor que cero. Esta
    # verificación siempre corre —es un conteo sobre las operaciones que
    # ya se tienen en la mano—, así que la ausencia del aviso no se puede
    # confundir con una verificación que no se hizo.
    "cost_unchargeable_headline": (
        "A {count} operación(es) no se les pudo cobrar el costo"
    ),
    "cost_unchargeable_body": (
        "El modelo no pudo calcular el costo de esas operaciones —volumen negativo, "
        "no finito, o tan grande que el producto se desborda— y las dejó en cero. "
        "La columna ajustada es entonces un PISO, no una estimación: el "
        "costo real es mayor. Se avisa porque el error apunta hacia el lado que "
        "favorece: una fila sin cobrar acerca lo ajustado a lo reportado, que es "
        "justo la lectura «los costos no cambian nada» que este panel existe para "
        "que nadie saque por el motivo equivocado."
    ),
    # {share}
    "cost_share_headline": "El costo se come el {share} de la expectativa",
    "cost_share_body": (
        "Ésa es la parte de la ventaja por operación que el slippage declarado "
        "consume. Es el tipo de número que decide si una estrategia existe, y hasta "
        "ahora no se veía en ningún lado."
    ),
    "cost_survives_headline": "El resultado sigue en positivo con el costo cobrado",
    "cost_fails_headline": "El resultado pasa a negativo con el costo cobrado",
    "cost_base_note": (
        "Las dos columnas se calculan sobre el NETO de cada operación —resultado más "
        "comisión y swap de las dos patas—, así que son comparables entre sí. NO son "
        "los campos de la tabla de métricas de arriba: el factor de beneficio y los "
        "aciertos que publica el Strategy Tester salen del bruto de cada deal de "
        "cierre. Contrastar una de estas filas contra aquella tabla compara dos "
        "bases distintas."
    ),
    # ---- comparison page ---------------------------------------------------------
    "cmp_eyebrow": "Comparación · System A · RTB-MT5",
    "cmp_title": "Original contra optimizada",
    "cmp_deck": (
        "Dos backtests completos, uno al lado del otro. Esta página NO declara "
        "ganadora: muestra las dos columnas, la diferencia, y qué tan distinguible "
        "de cero es la ventaja de cada una. La decisión es del operador, y hace "
        "falta ver el error de muestreo antes de tomarla."
    ),
    "cmp_flag": "Comparación · sin veredicto",
    "cmp_headline": "Las dos mediciones, sin declarar ganadora",
    "cmp_body": (
        "Un cartel de «MEJOR» sobre una diferencia que ninguna muestra sostiene "
        "sería exactamente el error que este informe existe para no cometer. Cada "
        "métrica trae su dirección —más beneficio es mejor, más drawdown es peor, "
        "más estancamiento es peor—, su diferencia absoluta y esa diferencia medida "
        "contra el tamaño de la cuenta. Pesar el conjunto es tarea del que lee."
    ),
    "cmp_id_base": "Base",
    "cmp_id_variant": "Variante",
    "cmp_id_account": "Cuenta de referencia",
    "cmp_col_metric": "Métrica",
    "cmp_col_delta": "Diferencia",
    "cmp_col_relative": "Sobre la base",
    "cmp_col_account": "Sobre la cuenta",
    "sec_cmp_table": "Las dos mediciones, campo por campo",
    "sec_cmp_table_note": (
        "Los diecinueve campos de la tabla de métricas, incluidos los que no se "
        "mueven y los que no tienen diferencia. Mostrar sólo lo que cambió sería "
        "decidir por el lector qué campos importan."
    ),
    "cmp_direction_note": (
        "El color sigue la DIRECCIÓN de cada métrica, no el signo del número: en "
        "drawdown y estancamiento, subir es empeorar. Las métricas neutras "
        "—cantidad de operaciones, cantidad de deals, fechas— no se pintan, porque "
        "operar más no es ni mejor ni peor: es otra estrategia."
    ),
    "cmp_relative_note": (
        "Una diferencia sin tamaño no se puede leer. La columna «sobre la cuenta» "
        "mide la diferencia contra el nivel con el que arrancó la corrida, "
        "reconstruido del propio reporte: sobre 100.000 y siete años, un cambio de "
        "+92,45 es 0,09 %."
    ),
    "sec_cmp_curves": "Las dos curvas de balance",
    "sec_cmp_curves_note": (
        "Misma escala, mismo eje temporal, un solo cursor para las dos. Es la "
        "comparación más informativa que hay: dos netos parecidos pueden esconder "
        "recorridos completamente distintos."
    ),
    "sec_cmp_dist": "Distribución del resultado por operación",
    "sec_cmp_dist_note": (
        "Los dos histogramas sobre LOS MISMOS tramos, calculados una sola vez sobre "
        "la unión de las dos series. Con tramos calculados por separado se compara "
        "el binning tanto como los datos. Dice si la mejora vino de ganar más o de "
        "perder menos."
    ),
    "sec_cmp_edge": "¿Alguna de las dos tiene ventaja demostrable?",
    "sec_cmp_edge_note": (
        "El mismo error de muestreo aplicado a cada lado. Una diferencia entre dos "
        "estimaciones que por separado no se distinguen de cero tampoco se distingue "
        "de cero."
    ),
    "sec_cmp_costs": "Las dos, después de los costos",
    "sec_cmp_costs_note": (
        "El slippage declarado cobrado a cada operación de cada lado. Ajustado al "
        "lado del reportado, nunca en su lugar."
    ),
    "cmp_absent_curve": (
        "Una de las dos corridas no tiene suficientes operaciones cerradas para "
        "dibujar una curva. Se declara la ausencia en lugar de superponer un "
        "gráfico vacío."
    ),
    # ---- metric labels the comparison adds ---------------------------------------
    "m_max_dd_percent": "Drawdown máximo %",
    "m_deals": "Deals",
    "m_first_trade": "Primera operación",
    "m_last_trade": "Última operación",
    "m_balance_starts": "Inicio de la serie de balance",
    "m_balance_ends": "Fin de la serie de balance",
    # ---- robustness stages: shared ------------------------------------------------
    "rb_eyebrow": "Robustez · System A · RTB-MT5",
    "sec_criteria": "Lo que la campaña exigía, y por cuánto se cumplió",
    "sec_criteria_note": (
        "Cada criterio con su medición, el umbral que la campaña declaró y el MARGEN "
        "entre los dos. El margen es el número sobre el que se decide: una etapa que "
        "pasó raspando y una que pasó con holgura son hechos distintos sobre el mismo "
        "veredicto, y sólo uno de los dos merece que el candidato avance."
    ),
    "crit_col_name": "Criterio",
    "crit_col_measured": "Medido",
    "crit_col_threshold": "Umbral",
    "crit_col_margin": "Margen",
    "crit_col_share": "Sobre el umbral",
    "crit_no_threshold": "el gate no lo evalúa",
    "crit_passed": "cumple",
    "crit_failed": "no cumple",
    "crit_inconclusive": "evidencia insuficiente",
    # NOT "no medible". The tag is about the VERDICT, not the
    # measurement, and after the demotions it sits on rows that show a
    # real number -- the worst point's caída at 60,0 %, the risk of ruin
    # at 0,0300. Calling those "not measurable" beside their own value is
    # a plain contradiction on the row.
    "crit_unknown": "sin veredicto",
    "crit_note": (
        "Un margen POSITIVO siempre quiere decir que se cumplió, en los dos sentidos. "
        "Para un criterio de techo —drawdown, degradación— la resta cruda da el signo "
        "opuesto, así que un techo superado con holgura se leería como el peor número "
        "de la columna. Acá el signo dice cumplimiento, no dirección."
    ),
    "crit_verdict_note": (
        "Estos criterios NO son el veredicto: son la aritmética detrás del que el "
        "gate ya emitió y guardó. Si alguna vez no coincidieran, la página está mal "
        "y hay que arreglarla — que es mejor falla que una página repitiendo un "
        "veredicto que no verificó. Que no coincidan es lo que se chequea en "
        "test_reporting_gate_agreement.py, corriendo el criterio real del gate "
        "contra el recuento de esta tabla."
    ),
    "crit_context_note": (
        "Las filas SIN UMBRAL son CONTEXTO: se miden y se muestran, pero no entran "
        "en el recuento. Algunas no tienen umbral en ningún lado —el peor fold, el "
        "peor punto, la probabilidad de terminar en negativo—. Otras SÍ tienen uno "
        "declarado en la config y el criterio instalado no lo aplica: el techo de "
        "riesgo de ruina es opcional y el driver no lo activa, y la banda de "
        "degradación mide qué FRACCIÓN de puntos queda dentro, nunca el peor punto "
        "suelto. Los pisos de operaciones tampoco se puntúan: el runner corta antes "
        "de que un fold o un punto por debajo del piso llegue a un resultado, así "
        "que puntuarlos sólo agregaría un aprobado garantizado. Puntuar cualquiera "
        "de ellas sería reprobar una etapa que el pipeline aprobó."
    ),
    # ---- walk-forward -------------------------------------------------------------
    "wf_title": "Walk-forward",
    "twf_title": "True walk-forward",
    "wf_deck": (
        "La pregunta de esta etapa es si el resultado se sostiene A LO LARGO DEL "
        "TIEMPO. Sus folds son ventanas consecutivas, así que la lectura es una línea "
        "de tiempo: un total bueno construido sobre folds que se contradicen no es "
        "evidencia de robustez, es un promedio."
    ),
    # {passed} {judged} -- el cuerpo del veredicto NO repite el deck. Una
    # sesion anterior lo hizo y la pagina mostraba el mismo parrafo dos
    # veces seguidas, a tres centimetros de distancia.
    "rb_tally_body": (
        "{passed} de {judged} criterios que el gate evalúa se cumplieron. Los demás "
        "se informan igual: no gatean nada —algunos no tienen umbral en ningún lado, "
        "otros tienen uno declarado en la config que el criterio instalado no "
        "aplica— pero cambian de opinión sobre una corrida que pasó todos los que sí."
    ),
    "sec_wf_timeline": "Los folds sobre el tiempo real",
    "sec_wf_timeline_note": (
        "Cada fold ocupa el ancho de su propia ventana, no un lugar igual en una "
        "fila. Una espiga angosta y una meseta ancha con el mismo neto son cosas "
        "distintas, y una lista ordenada por resultado no las distingue."
    ),
    "sec_wf_table": "Todos los folds",
    "sec_wf_table_note": "La ventana de cada fold y lo que la estrategia hizo adentro.",
    "wf_c_total_net": "Neto total de la corrida",
    "wf_c_profitable_fraction": "Fracción de folds en positivo",
    "wf_c_profit_share": "Concentración: mayor aporte de un fold",
    "wf_c_min_trades": "Operaciones en el fold más flaco",
    "wf_c_worst_fold": "Peor fold",
    "twf_c_total_net": "Neto total de ventanas forward",
    "twf_c_profitable_fraction": "Fracción de ventanas forward en positivo",
    "twf_c_profit_share": "Concentración: mayor aporte de una ventana forward",
    "twf_c_min_trades": "Operaciones en la ventana forward más flaca",
    "wf_m_folds": "Folds medidos",
    "wf_m_folds_sub": "ventanas consecutivas",
    "wf_m_profitable": "En positivo",
    # {share}
    "wf_m_profitable_sub": "el {share} de los folds",
    "wf_m_total": "Neto total",
    "wf_m_total_sub": "suma de todos los folds",
    "wf_m_worst": "Peor fold",
    "wf_m_worst_sub": "la ventana que más perdió",
    "wf_m_concentration": "Mayor aporte",
    # {fold}
    "wf_m_concentration_sub": "del fold {fold}",
    "wf_concentration_note": (
        "Un walk-forward cuyo resultado entero salió de un fold no demostró "
        "estabilidad en el tiempo: demostró un buen mes. Por eso la campaña declara "
        "un techo de concentración y no sólo un piso de folds ganadores."
    ),
    "wf_col_fold": "Fold",
    "wf_col_window": "Ventana",
    "wf_col_share": "Aporte",
    # {index} {from} {to} {net} {trades} {share}
    "wf_tip": "fold {index}\n{from} → {to}\nneto {net} · {trades} ops\naporte {share}",
    "wf_absent": (
        "Esta corrida no registró ningún fold, así que no hay línea de tiempo que "
        "dibujar. Se declara la ausencia en lugar de mostrar un eje vacío."
    ),
    # ---- sensitivity --------------------------------------------------------------
    "sn_title": "Sensibilidad",
    "sn_deck": (
        "La pregunta de esta etapa es si el resultado sobrevive a MOVER UN PARÁMETRO. "
        "El barrido es de a uno por vez, así que la lectura es una curva por "
        "parámetro contra la línea base: una meseta es robustez, un acantilado es un "
        "borde contra el que el optimizador se estacionó, y un pico en el centro es "
        "un ajuste a la muestra."
    ),
    "sec_sn_curves": "Una curva por parámetro",
    "sec_sn_curves_note": (
        "Cada punto es un paso desde la línea base, en su propio eje de offsets. La "
        "línea punteada horizontal es la base: el barrido no la contiene como punto "
        "—el offset 0 es la corrida sin perturbar y no pertenece a ninguna curva—, "
        "así que se dibuja como referencia. La FORMA es la lectura, y una lista "
        "ordenada por resultado no la muestra."
    ),
    "sec_sn_table": "Todos los puntos perturbados",
    "sec_sn_table_note": (
        "El barrido completo, sin recortar. La LÍNEA BASE no está acá: no movió "
        "ningún parámetro, así que no pertenece a ninguna curva. Está contada en "
        "«Puntos medidos» arriba, que cuenta backtests despachados, y su resultado "
        "es el KPI «Línea base»."
    ),
    "sn_c_baseline_profit": "Neto de la línea base",
    "sn_c_robust_fraction": "Fracción de puntos robustos",
    "sn_c_degradation": "Peor caída de un punto",
    "sn_c_min_trades": "Operaciones en el punto más flaco",
    "sn_c_worst_point": "Peor punto",
    "sn_m_points": "Puntos medidos",
    "sn_m_points_sub": "backtests despachados, base incluida",
    "sn_m_params": "Parámetros barridos",
    "sn_m_params_sub": "una curva cada uno",
    "sn_m_baseline": "Línea base",
    "sn_m_baseline_sub": "el punto sin perturbar",
    "sn_m_worst": "Peor punto",
    "sn_m_worst_sub": "de todo el barrido",
    # {param}
    "sn_curve_caption": "parámetro {param}",
    "sn_col_param": "Parámetro",
    "sn_col_offset": "Offset",
    "sn_col_value": "Valor",
    "sn_col_degradation": "Caída",
    # {offset} {value} {net} {degradation}
    "sn_tip": "offset {offset}\nvalor {value}\nneto {net}\ncaída {degradation}",
    "sn_degradation_note": (
        "La caída se mide contra la línea base y puede ser NEGATIVA: eso significa "
        "que el vecino rindió MÁS que el centro, y vale verlo — un barrido cuyos "
        "vecinos le ganan al centro está diciendo que la optimización se quedó corta, "
        "no que la estrategia sea robusta. Con una base que no ganó dinero la caída "
        "no es una proporción y se declara no medible."
    ),
    "sn_absent": (
        "Este barrido no registró ningún punto perturbado, así que no hay curva que "
        "dibujar."
    ),
    # ---- monte carlo --------------------------------------------------------------
    "mc_title": "Monte Carlo",
    "mc_deck": (
        "La pregunta de esta etapa es qué habrían producido LAS MISMAS operaciones en "
        "otro orden, con otro costo, o faltando algunas. La lectura es distribucional, "
        "y la comparación que importa es dónde cae la corrida REAL dentro de lo "
        "simulado."
    ),
    "sec_mc_drawdown": "El drawdown real contra el simulado",
    "sec_mc_drawdown_note": (
        "La escalera es contexto; la marca es la corrida que tenés en la mano. El "
        "gate refuse en el p90 —`default_monte_carlo_criterion` compara "
        "`drawdown real <= dd_p90`— así que ése es el peldaño que decide. Si el "
        "drawdown real ya está más allá, la corrida fue más afortunada que su propia "
        "cola: el peor caso que viviste es de los que la simulación considera "
        "extremos. Los peldaños de arriba y de abajo se dibujan para que el p90 "
        "tenga escala, no porque gaten algo."
    ),
    "sec_mc_profit": "El resultado simulado",
    "sec_mc_profit_note": (
        "Percentiles del beneficio acumulado final entre simulaciones. El cero está "
        "marcado: si el p10 queda por debajo, una reordenación de estas mismas "
        "operaciones podía terminar perdiendo."
    ),
    "sec_mc_streak": "Racha perdedora",
    "sec_mc_streak_note": (
        "Operaciones perdedoras seguidas. Es el número que dice cuánta paciencia hay "
        "que tener antes de concluir que la estrategia se rompió."
    ),
    "sec_mc_expectancy": "¿La ventaja simulada se distingue de cero?",
    "sec_mc_expectancy_note": (
        "Intervalo de confianza del 95 % de la expectativa por operación entre "
        "simulaciones. La misma conclusión que el bloque de significancia saca sobre "
        "la tasa de aciertos, aplicada a otra estimación."
    ),
    "mc_m_simulations": "Simulaciones",
    "mc_m_simulations_sub": "sobre las mismas operaciones",
    "mc_m_seed": "Semilla",
    "mc_m_seed_sub": "la corrida es reproducible",
    "mc_m_ruin": "Riesgo de ruina",
    # {pct}
    "mc_m_ruin_sub": "tocar el {pct} del balance inicial",
    "mc_m_negative": "Terminan en negativo",
    "mc_m_negative_sub": "de todas las simulaciones",
    "mc_m_methods": "Métodos",
    "mc_m_methods_sub": "cómo se reordenaron las operaciones",
    "mc_m_balance": "Balance inicial",
    "mc_m_balance_sub": "declarado por la campaña",
    "mc_c_risk_of_ruin": "Riesgo de ruina",
    "mc_c_real_vs_p90": "Drawdown real contra el p90 simulado",
    "mc_c_prob_negative": "Probabilidad de terminar en negativo",
    "mc_c_simulations": "Simulaciones corridas",
    # {label}
    "mc_observed_beyond": "el drawdown real supera el {label} simulado",
    "mc_observed_within": "el drawdown real queda dentro de lo corriente",
    "mc_observed_absent": "no se informó el drawdown real de la corrida",
    "mc_observed_absent_body": (
        "La escalera simulada está completa, pero nadie pasó el drawdown medido "
        "contra el que compararla, así que esta página no hace esa comparación. No "
        "es lo mismo que quede dentro de lo corriente: es que no se miró."
    ),
    "mc_expectancy_crosses": "El intervalo de la expectativa contiene el cero",
    "mc_expectancy_crosses_body": (
        "Una reordenación de estas mismas operaciones podía plausiblemente no dejar "
        "ninguna ventaja. Eso no dice que la estrategia sea mala: dice que este "
        "conjunto de operaciones no alcanza para afirmar que sea buena."
    ),
    "mc_expectancy_clear": "El intervalo de la expectativa queda por encima del cero",
    "mc_expectancy_clear_body": (
        "El intervalo del 95 % queda entero por encima del cero. Eso es lo que dice "
        "el intervalo, y no más: el resultado guarda tres percentiles (2,5 / 50 / "
        "97,5), no las simulaciones, así que del 5 % que queda fuera del intervalo "
        "no se sabe nada."
    ),
    "mc_expectancy_below": "El intervalo de la expectativa queda por debajo del cero",
    "mc_expectancy_below_body": (
        "El intervalo del 95 % queda entero por debajo del cero. Es el caso más "
        "severo de los tres: no es que la ventaja no se distinga de cero, es que el "
        "intervalo entero está del lado de la pérdida. Con la misma salvedad que el "
        "caso opuesto: el resultado guarda tres percentiles, no las simulaciones, "
        "así que del 5 % que queda fuera no se afirma nada."
    ),
    "mc_no_curve_note": (
        "NO HAY CONO DE EQUITY NI HISTOGRAMA acá, y es una propiedad de la entrada, "
        "no de esta página. MonteCarloResult guarda percentiles: el motor arma la "
        "matriz completa de simulaciones, la reduce y la descarta. Trazar una curva "
        "por cuatro percentiles sería dibujar una distribución que nadie midió. Los "
        "escalones dicen exactamente lo que se computó y nada más."
    ),
    # ---- breadcrumbs, on every generated page -------------------------------------
    "crumb_all_reports": "Todos los informes",
    "crumb_backtest": "Backtest",
    "crumb_grid": "Estructura de backtests",
    "crumb_comparison": "Comparación",
    # ---- approved for demo ---------------------------------------------------
    "crumb_approval": "Aprobada para demo",
    "ap_eyebrow": "APPROVED_FOR_DEMO · System A · RTB-MT5",
    "ap_title": "Estrategia aprobada para demo",
    "ap_deck": (
        "El expediente completo de un candidato que pasó todo el flujo, en una "
        "página. Están juntas las dos cosas sobre las que se decide poner una EA "
        "en demo: qué hizo FUERA DE MUESTRA, y con cuánto margen despejó cada "
        "gate de robustez. Esta página no emite ningún veredicto propio ni "
        "vuelve a juzgar nada — cada uno lo emitió el gate que lo posee, y acá "
        "se muestran juntos con la aritmética detrás."
    ),
    "ap_flag": "Aprobada para demo",
    "ap_headline": "pasó las tres etapas de robustez",
    "ap_headline_partial": "aprobada, pero no todo su expediente se pudo releer",
    # {passed} {available}
    "ap_body": (
        "{passed} de {available} etapas de robustez se pudieron reconstruir desde "
        "las filas persistidas y coinciden con el veredicto que el gate grabó. Una "
        "etapa que no se puede releer NO invalida la aprobación: la aprobación la "
        "decidió el gate en su momento, esto es el expediente."
    ),
    "ap_id_approved": "Aprobada el",
    "ap_id_code": "SHA del código",
    "ap_m_oos_net": "Neto out-of-sample",
    "ap_m_oos_net_sub": "sobre la ventana reservada",
    "ap_m_oos_pf": "Factor de ganancia OOS",
    "ap_m_oos_pf_sub": "bruto ganado / bruto perdido",
    "ap_m_oos_rr": "RR/DD out-of-sample",
    "ap_m_oos_rr_sub": "retorno sobre drawdown máximo",
    "ap_m_oos_trades": "Operaciones OOS",
    "ap_m_oos_trades_sub": "cerradas, no deals",
    "ap_m_gates": "Gates releídos",
    "ap_m_gates_sub": "coinciden con lo grabado",
    "ap_m_window": "OOS desde",
    "ap_m_window_sub": "la ventana que nunca se miró antes",
    "sec_ap_curve": "El balance a lo largo de todo el historial",
    "sec_ap_curve_note": (
        "Las dos ventanas en UNA escala, para que el salto entre ellas se vea. Es "
        "el BALANCE, no la equity: es el único nivel corriente que llevan los "
        "deals persistidos, así que una estrategia que aguanta una posición "
        "perdedora abierta muestra acá MENOS drawdown del que su equity real "
        "justificaría."
    ),
    "ap_series_is": "In-sample",
    "ap_series_oos": "Out-of-sample",
    "ap_axis_balance": "Balance",
    "ap_curve_absent": "No hay deals persistidos para dibujar ninguna de las dos ventanas.",
    "ap_is_absent_schema_predates_025": (
        "Falta la mitad IN-SAMPLE: esta base de datos es anterior a la migración "
        "025, que es la que empezó a registrar qué backtest fue el in-sample de "
        "cada candidato. No es que no exista — es que no se puede saber cuál era. "
        "Lo que ves es sólo out-of-sample."
    ),
    "ap_is_absent_not_recorded": (
        "Falta la mitad IN-SAMPLE: este candidato no tiene fila en "
        "candidate_backtests, así que su corrida in-sample no es atribuible. Lo "
        "que ves es sólo out-of-sample."
    ),
    "ap_is_absent_no_deals": (
        "Falta la mitad IN-SAMPLE: la fila apunta a un backtest cuyos deals ya no "
        "están. Lo que ves es sólo out-of-sample."
    ),
    "ap_oos_unmeasured": (
        "La corrida out-of-sample TIENE deals y su curva se dibuja, pero su tabla "
        "de métricas no se pudo calcular: la serie es degenerada para "
        "summarize_performance (por ejemplo, la cantidad de cierres no coincide "
        "con las operaciones que el tester informó). Los números de esta ventana "
        "faltan; la curva y los gates no."
    ),
    "ap_oos_absent": (
        "Falta la mitad OUT-OF-SAMPLE entera: la campaña no tiene su corrida "
        "registrada con un backtest legible, así que lo que ves es sólo "
        "in-sample — la ventana con la que la estrategia fue ajustada, y la "
        "única sobre la que una aprobación NO se apoya."
    ),
    "sec_ap_metrics": "Las dos ventanas, lado a lado",
    "sec_ap_metrics_note": (
        "La comparación que decide. Un in-sample bueno con un out-of-sample flojo "
        "es la firma de un ajuste al ruido, y la única forma de verlo es esta "
        "columna contra la otra. Para las diecinueve métricas completas está el "
        "informe propio de cada ventana."
    ),
    "ap_col_metric": "Métrica",
    "ap_f_net_profit": "Neto",
    "ap_f_profit_factor": "Factor de ganancia",
    "ap_f_return_to_max_drawdown": "Retorno / drawdown máximo",
    "ap_f_trade_count": "Operaciones",
    "ap_f_deal_count": "Deals",
    "ap_f_max_drawdown": "Drawdown máximo",
    "ap_f_max_drawdown_percent": "Drawdown máximo %",
    "ap_f_max_stagnation_days": "Estancamiento (días)",
    "ap_f_expected_payoff": "Expectativa por operación",
    "ap_f_win_rate_percent": "Tasa de acierto %",
    "ap_f_average_win": "Ganancia media",
    "ap_f_average_loss": "Pérdida media",
    "ap_f_final_balance": "Balance final",
    "sec_ap_optimization": "Qué buscó la optimización",
    "sec_ap_optimization_note": (
        "El punto elegido es el que avanzó a todas las etapas siguientes. El "
        "MEDIANO y el conteo van al lado del mejor a propósito: un mejor-de-N es "
        "un máximo sobre N tiradas y sube con la cantidad de intentos, así que el "
        "mejor solo no distingue una estrategia de una búsqueda larga."
    ),
    "ap_opt_absent": "Este candidato no tiene una pasada de optimización aprobada registrada.",
    "ap_m_points": "Puntos medidos",
    "ap_m_points_sub": "la grilla completa",
    "ap_m_profitable": "En positivo",
    "ap_m_profitable_sub": "puntos con neto > 0",
    "ap_m_best": "Mejor puntaje",
    "ap_m_best_sub": "el punto elegido",
    "ap_m_median": "Puntaje mediano",
    "ap_m_median_sub": "cómo es el vecindario",
    "ap_col_param": "Parámetro",
    "ap_col_value": "Valor elegido",
    "sec_ap_gates": "Por qué pasó cada etapa de robustez",
    "sec_ap_gates_note": (
        "Cada criterio con su medición, el umbral que la campaña declaró y el "
        "MARGEN. Reconstruido desde las filas persistidas a través del mismo "
        "camino que las páginas de cada etapa, que se niega a dibujar una fila "
        "que discrepe del veredicto grabado."
    ),
    "ap_gate_walk-forward": "Walk-forward",
    "ap_gate_sensitivity": "Sensibilidad",
    "ap_gate_monte-carlo": "Monte Carlo",
    "ap_gate_unavailable": (
        "No se pudo releer esta etapa desde las filas persistidas. La aprobación "
        "no depende de esto: la decidió el gate cuando corrió."
    ),
    # {passed} {judged}
    "ap_gate_passed": "cumple · {passed} de {judged} criterios que el gate evalúa",
    "ap_gate_failed": "no cumple · {passed} de {judged}",
    "crumb_walk_forward": "Walk-forward",
    "crumb_sensitivity": "Sensibilidad",
    "crumb_monte_carlo": "Monte Carlo",
    "cmp_source_base": "ver informe de la base",
    "cmp_source_variant": "ver informe de la variante",
    # ---- terminal block ----------------------------------------------------------
    "cli_significance": "Significancia",
    "cli_search_cost": "Costo de la búsqueda",
    "cli_costs": "Costos",
    "cli_comparison": "Comparación",
    "cli_cmp_base": "base",
    "cli_cmp_variant": "variante",
    "cli_cmp_delta": "dif.",
    "cli_sig_interval": "IC 95 %",
    "cli_sig_crosses": (
        "el intervalo cruza el punto de equilibrio: la ventaja no se distingue de cero"
    ),
    "cli_sig_above": "el intervalo queda por encima del punto de equilibrio",
    "cli_sig_below": (
        "el intervalo queda por DEBAJO del punto de equilibrio: la pérdida se "
        "distingue del azar"
    ),
    "cli_sig_unavailable": "no medible: hace falta al menos una ganadora y una perdedora",
    "cli_cost_none": "sin costo declarado",
    # Short column heads for the fixed-width terminal block. The page's
    # own heads ("Como lo reportó el tester") are 25 characters and would
    # not fit a 16-wide numeric column.
    "cli_cost_reported": "reportado",
    "cli_cost_adjusted": "con slippage",
    "cli_grid_median": "score mediano",
    "cli_grid_search": "puntos buscados",
    "cli_grid_discarded": "descartados",
}


MONTE_CARLO_COST_COPY: dict[str, str] = {
    # Used ONLY when the stored result carries a declared cost stress, so every
    # page without one keeps its bytes unchanged.
    "sec_mc_cost": "Estrés de costos declarado",
    "sec_mc_cost_note": (
        "Costo adverso ADICIONAL declarado por la campaña y restado a cada operación "
        "antes de reordenar y remuestrear. El swap histórico del tester se conserva en "
        "el resultado neto original y no se modifica. Es una aproximación económica: "
        "no reconstruye el spread ni el swap históricos y no ejecuta pruebas "
        "adicionales en MT5."
    ),
    "mc_cost_source": "Fuente",
    "mc_cost_observed": "Observado (UTC)",
    "mc_cost_valid": "Vigencia (fechas del servidor)",
    "mc_cost_currency": "Moneda de la cuenta",
    "mc_cost_spread": "Puntos de spread adicionales por operación (mín.–máx.)",
    "mc_cost_swap": "Swap adicional por lote y noche de cargo (mín.–máx.)",
    "mc_cost_cutoff": "Corte de rollover (hora del servidor)",
    "mc_cost_multipliers": "Multiplicadores por día del corte (lunes a domingo)",
    "mc_cost_trades": "Operaciones cubiertas",
    "mc_cost_charged": "Operaciones con noches de cargo",
    "mc_cost_nights": "Noches de cargo ponderadas",
    "mc_cost_lot_nights": "Lotes × noches de cargo",
    "mc_cost_calc_mode": "Modo de cálculo del símbolo (observación actual)",
    "mc_cost_profit_currency": "Moneda de beneficio (observación actual)",
    "mc_cost_profile": "Perfil de ejecución vinculado",
    "mc_cost_limitations": "Límites del modelo",
    "mc_cost_lim_historical_swap_kept_in_net_pnl": (
        "El swap histórico queda dentro del resultado neto original."
    ),
    "mc_cost_lim_additional_adverse_cost_only": (
        "Solo se resta costo adicional: nunca mejora ni acredita una operación."
    ),
    "mc_cost_lim_spread_charged_once_per_trade": (
        "El spread adicional se cobra una vez por operación."
    ),
    "mc_cost_lim_cutoff_in_broker_server_time": (
        "El corte se evalúa en la hora del servidor del bróker."
    ),
    "mc_cost_lim_broker_holidays_and_exceptions_not_modelled": (
        "No se modelan feriados ni excepciones del bróker más allá del calendario declarado."
    ),
    "mc_cost_lim_current_instrument_facts_not_historical": (
        "Los datos del símbolo son observaciones actuales: convierten unidades, no prueban "
        "el historial."
    ),
    "mc_cost_lim_not_a_historical_reconstruction": (
        "No es una reconstrucción del historial de spread ni de swap."
    ),
    "mc_cost_lim_no_additional_tester_runs": "No ejecuta pruebas adicionales en el tester.",
    # T4.4: units and labels the report index and the final-results journey use
    # to read the same retained record; the stored payload is unchanged.
    "mc_cost_unit_points": "puntos por operación",
    "mc_cost_unit_swap": "{currency} por lote y noche de cargo",
    "mc_cost_weekdays": "lunes,martes,miércoles,jueves,viernes,sábado,domingo",
    "mc_cost_clock": "Base horaria del corte",
    "mc_cost_version": "Versión del formato de costos",
    "mc_cost_model": "Modelo de costo",
    "mc_cost_profile_currency": "Moneda de la cuenta (perfil vinculado)",
    "mc_cost_symbol": "Símbolo (perfil vinculado)",
    "mc_cost_symbol_suffix": "Sufijo del símbolo (perfil vinculado)",
    "mc_cost_point": "Punto del símbolo (perfil vinculado)",
    "mc_cost_contract_size": "Tamaño de contrato (perfil vinculado)",
    "mc_cost_clock_reference": "Reloj del bróker (perfil vinculado)",
    "mc_cost_unlabelled": "Dato registrado sin etiqueta",
    # FX5: the retained exact-close conversion of a converted (v2) record, read
    # from its own metadata; a record without conversion uses none of these.
    "mc_cost_conv_currencies": "Conversión del costo (beneficio → cuenta)",
    "mc_cost_conv_route": "Ruta de conversión (tramo y precio usado)",
    "mc_cost_conv_side_ask": "ask",
    "mc_cost_conv_side_bid_inverse": "1/bid",
    "mc_cost_conv_policy": "Cotización aplicada en cada cierre",
    "mc_cost_conv_quote_latest_at_or_before_close": (
        "última registrada al cierre o antes, como máximo {seconds} s antes"
    ),
    "mc_cost_conv_quote_latest_at_or_before_close_or_session_gap": (
        "última registrada al cierre o antes, como máximo {seconds} s antes; "
        "en cierres registrados sin cotización reciente (mercado cerrado o pausa de "
        "cotizaciones que se reanuda dentro de 60 s), la vigente hasta 96 h antes"
    ),
    "mc_cost_conv_fill_none_outside_evidence_window": (
        "sin relleno fuera de la ventana de evidencia"
    ),
    "mc_cost_conv_evidence": "Evidencia de conversión (sha256)",
    "mc_cost_conv_trades": "Operaciones convertidas",
    "mc_cost_lim_extra_spread_converted_at_close_quote_only": (
        "Solo se convierte el spread adicional, con la cotización vigente al cierre de cada "
        "operación."
    ),
    "mc_cost_lim_quote_freshness_limit_not_tick_completeness": (
        "El límite de antigüedad de la cotización no prueba que se hayan observado todos "
        "los ticks."
    ),
    "mc_cost_lim_net_pnl_and_account_currency_swap_not_converted": (
        "El resultado neto y el swap en moneda de la cuenta no se convierten."
    ),
}


MONTE_CARLO_POLICY_COPY: dict[str, str] = {
    # Merged into a Monte Carlo page's copy ONLY when the campaign pinned a
    # declared risk policy, so every legacy page keeps embedding COPY unchanged.
    "mc_c_policy_drawdown": "Drawdown simulado en el percentil declarado contra el presupuesto",
    "mc_c_policy_profit_p10": "Beneficio neto P10 contra el mínimo declarado",
    "mc_c_policy_ruin_frequency": "Frecuencia de ruina simulada contra el máximo declarado",
    "sec_mc_drawdown_note_policy": (
        "La campaña declaró una política de riesgo y esa política decide: el drawdown "
        "simulado en el percentil declarado debe quedar dentro del presupuesto, el "
        "beneficio neto P10 debe alcanzar el mínimo y, si se declaró un límite de ruina, "
        "la frecuencia simulada no debe superarlo. Presupuesto y mínimo son porcentajes "
        "del capital inicial registrado. La posición del drawdown real frente al p90 "
        "simulado se muestra solo como contexto: ya no decide."
    ),
}


MONTE_CARLO_DISTRIBUTION_COPY: dict[str, str] = {
    # T4.2. Used only by the Monte Carlo page and the report index, so every
    # other page keeps embedding COPY unchanged.
    "mc_dist_title": "Distribución simulada de métricas",
    "mc_dist_note": (
        "Cada métrica se calcula en cada simulación y después se resume. Para cada nivel, "
        "las métricas favorables (beneficio, factor de beneficio, % de aciertos, retorno/"
        "drawdown, expectativa) muestran la cola inferior y las adversas (drawdown, racha "
        "de pérdidas, estancamiento) la cola superior: al nivel 95 %, el 95 % de las "
        "simulaciones fue igual o mejor. Cada columna es independiente: una fila no es "
        "una única simulación conjunta. «Peor observado» es el extremo de estas "
        "simulaciones, no una garantía de cobertura futura."
    ),
    "mc_dist_basis_note": (
        "Los porcentajes de beneficio y drawdown son sobre el capital inicial registrado, "
        "no sobre el pico. El estancamiento cuenta posiciones de operación de la secuencia "
        "simulada sin un nuevo máximo de balance (incluye operaciones omitidas como pasos "
        "planos); no son días. Los cuantiles usan solo las simulaciones donde la métrica "
        "está definida; las demás se cuentan aparte con su motivo."
    ),
    # T8: a legacy result (no declared risk policy) may have used the configured
    # reference amount (`robustness/input.py`), so it is never called recorded capital.
    "mc_dist_basis_note_reference": (
        "Los porcentajes de beneficio y drawdown son sobre el capital de referencia del "
        "criterio heredado: el depósito inicial de las operaciones o el capital configurado, "
        "sin verificar como capital inicial registrado; no sobre el pico. El estancamiento "
        "cuenta posiciones de operación de la secuencia simulada sin un nuevo máximo de "
        "balance (incluye operaciones omitidas como pasos planos); no son días. Los "
        "cuantiles usan solo las simulaciones donde la métrica está definida; las demás se "
        "cuentan aparte con su motivo."
    ),
    "mc_dist_original_note": (
        "«Secuencia original»: las mismas definiciones sobre las operaciones del backtest en "
        "su orden real, sin estrés de costos ni omisiones."
    ),
    "mc_dist_not_recorded": (
        "Distribución no registrada: este resultado se guardó antes de que se conservara y "
        "no se recalcula al mostrarlo."
    ),
    "mc_dist_malformed": (
        "La distribución registrada no cumple su formato y no se muestra: se trata como "
        "evidencia dañada."
    ),
    "mc_dist_row_original": "Secuencia original",
    "mc_dist_row_worst": "Peor observado",
    "mc_dist_row_coverage": "Simulaciones definidas / evaluadas",
    "mc_dist_level": "Nivel",
    "mc_dist_unavailable": "No disponible",
    "mc_dist_m_net_profit": "Beneficio neto",
    "mc_dist_m_net_profit_pct": "Beneficio neto (% capital inicial)",
    "mc_dist_m_max_drawdown": "Drawdown máximo",
    "mc_dist_m_max_drawdown_pct": "Drawdown máximo (% capital inicial)",
    "mc_dist_m_net_profit_pct_reference": "Beneficio neto (% capital de referencia)",
    "mc_dist_m_max_drawdown_pct_reference": "Drawdown máximo (% capital de referencia)",
    "mc_dist_m_profit_factor": "Factor de beneficio",
    "mc_dist_m_win_rate_pct": "Aciertos (% operaciones conservadas)",
    "mc_dist_m_return_to_drawdown": "Retorno / drawdown",
    "mc_dist_m_max_losing_streak": "Racha máxima de pérdidas (operaciones)",
    "mc_dist_m_expectancy": "Expectativa por operación",
    "mc_dist_m_stagnation": "Estancamiento (posiciones de operación)",
    "mc_dist_reason_no_kept_trades": "sin operaciones conservadas",
    "mc_dist_reason_no_losing_trades": "sin operaciones perdedoras",
    "mc_dist_reason_zero_drawdown": "drawdown cero",
    "mc_dist_currency_unknown": "divisa no documentada",
    "mc_dist_context": "Contexto congelado de esta simulación",
    "mc_dist_simulations": "Simulaciones",
    "mc_dist_capital": "Capital inicial registrado",
    "mc_dist_capital_reference": "Capital de referencia (criterio heredado)",
    "mc_dist_ruin": "Frecuencia de ruina simulada",
    "mc_dist_prob_negative": "Simulaciones que terminan en negativo",
    "mc_dist_policy": "Política de riesgo congelada",
    "mc_dist_policy_none": "Sin política de riesgo declarada: rige el criterio heredado.",
    "mc_dist_policy_max_drawdown_pct": "Drawdown máximo permitido (% capital inicial)",
    "mc_dist_policy_drawdown_percentile": "Percentil de drawdown evaluado",
    "mc_dist_policy_min_profit_p10_pct": "Beneficio neto P10 mínimo (% capital inicial)",
    "mc_dist_policy_ruin_enabled": "Límite de ruina",
    "mc_dist_policy_ruin_critical_loss_pct": "Pérdida crítica (% capital inicial)",
    "mc_dist_policy_ruin_max_frequency_pct": "Frecuencia máxima de ruina (% simulaciones)",
    "mc_dist_cost": "Estrés de costos congelado",
    "mc_dist_cost_none": "Sin estrés de costos declarado.",
    "mc_dist_yes": "sí",
    "mc_dist_no": "no",
}
