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

__all__ = ["COPY"]

COPY: dict[str, object] = {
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
    "index_col_stage": "Etapa",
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
    # Shown under the group heading when at least one run in it carries a
    # sidecar, so the abbreviated column heads above stay short enough to
    # keep the table readable on a laptop without becoming cryptic.
    "index_metric_legend": (
        "Factor de ganancia · Retorno sobre drawdown máximo · Drawdown máximo % · "
        "Estancamiento en días sin nuevo máximo de BALANCE · Operaciones (no deals)"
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
}
