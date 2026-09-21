// Faithful translations are keyed by the complete persisted rule pair, never by a
// candidate ID, strategy name, or parameter family. Unknown rules fail closed.
const translations = [
  {
    "sourceEntry": "On the first executable tick of a new H1 bar, while flat, enter long only if Close[1] > max(High[2]..High[21]) and Close[1] > SMA200 of completed closes. There is no crossover prerequisite and no ATR SMA filter. Execute at Ask.",
    "sourceExit": "On the first executable tick of a new H1 bar, close owned long exposure if Close[1] < min(Low[2]..Low[21]). The exit channel excludes the signal bar; exit handling prevents same-bar re-entry.",
    "idea": "Busca rupturas alcistas de un canal Donchian, con el cierre por encima de la media de 200 velas.",
    "entry": "En el primer tick ejecutable de una nueva vela H1, sin posición abierta, compra a Ask si el último cierre supera el máximo de las 20 velas anteriores (excluida la vela señal) y la SMA200 de cierres completados. No exige cruce previo ni filtro ATR/SMA.",
    "exit": "En el primer tick ejecutable de una nueva vela H1, cierra la compra si el último cierre cae bajo el mínimo de las 20 velas anteriores, sin incluir la vela señal. No vuelve a entrar en esa misma vela."
  },
  {
    "sourceEntry": "On a completed H1 bar, previous close <= current broker-day standard daily R2 and the signal close > R2; enter long at the next H1 open only if entry > stop and no symbol position is open.",
    "sourceExit": "Exit only at stop loss or take profit; stop is the lowest close of the prior N completed bars excluding the signal bar and target is entry + 3 * (entry - stop).",
    "idea": "Compra una ruptura del nivel diario R2 y mantiene la posición hasta el stop o el objetivo.",
    "entry": "Con una vela H1 completada: el cierre anterior estaba en o bajo el R2 diario del día del bróker y el cierre señal queda por encima. Compra en la siguiente apertura H1 solo si la entrada supera el stop y no hay una posición del símbolo.",
    "exit": "Sale únicamente por stop o por objetivo. El stop es el menor cierre de las N velas anteriores completadas, excluida la vela señal; el objetivo está a tres veces la distancia entre entrada y stop."
  },
  {
    "sourceEntry": "Long when the last closed H4 bar turned MACD main - signal positive from non-positive, RSI(InpRsiPeriod) on that bar is above InpRsiMidline, the last CLOSED daily bar closed ABOVE its SMA(InpTrendPeriod), nothing is open, and the fixed cash risk sizes to a lot inside the design's envelope. Short is the exact mirror, below the daily average.",
    "sourceExit": "There is no EA-initiated exit. Every position carries a broker-side stop at InpSLAtrMult * ATR and target at InpTPAtrMult * ATR, both attached at open, and is released when price reaches one of them. The design reports an exit for the record on which ownership is observed to have fallen since the previous record, and states a falsifiable reason for it only for bars the position was open for in full.",
    "idea": "Combina el cruce del MACD y el RSI en H4 con un filtro de tendencia diario, en compras y ventas.",
    "entry": "Compra si el MACD principal menos su señal pasa de no positivo a positivo en la última vela H4 cerrada, el RSI supera su nivel medio y el último cierre diario completado está sobre su SMA. La venta exige las condiciones inversas. Solo entra sin posiciones y con un tamaño permitido por el riesgo.",
    "exit": "No hay cierre iniciado por el robot. Al abrir coloca stop y objetivo en el bróker, a sus múltiplos de ATR; cierra al alcanzarse uno. El registro detecta el cierre al observar que la posición dejó de pertenecerle y solo atribuye un motivo verificable a velas completas de exposición."
  },
  {
    "sourceEntry": "Long when the last closed bar's RSI(InpRsiPeriod) is below InpRsiBuyLevel, that bar closed above SMA(InpMaPeriod), nothing is open, and the fixed cash risk sizes to a lot inside the design's envelope. Short is the mirror.",
    "sourceExit": "A long is released when a bar closes above the PREVIOUS bar's high; a short when a bar closes below the previous bar's low. Either side is also released by the protective stop at InpSLAtrMult * ATR from the entry reference. No take-profit and no time stop.",
    "idea": "Busca retrocesos con RSI extremo a favor de la media, con reglas simétricas de compra y venta.",
    "entry": "Compra si el RSI de la última vela cerrada está bajo el umbral de compra y su cierre está sobre la SMA. Vende si el RSI supera el umbral de venta y el cierre está bajo la SMA. Solo entra sin posiciones y si el riesgo monetario produce un lote dentro de los límites del diseño.",
    "exit": "Cierra una compra cuando una vela cierra sobre el máximo de la vela anterior, y una venta al cerrar bajo su mínimo. También sale por el stop protector a su múltiplo de ATR desde la referencia de entrada. No usa objetivo de beneficio ni salida por tiempo."
  }
];
const normalize = (value) => typeof value === "string" ? value.replace(/\s+/g, " ").trim() : "";
export function translatedRules(entry, exit) {
  return translations.find((row) => normalize(row.sourceEntry) === normalize(entry) && normalize(row.sourceExit) === normalize(exit)) || null;
}
