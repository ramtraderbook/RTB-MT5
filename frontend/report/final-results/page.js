import { sourceLabel, strategyTitle, assetName, rawDisclosure, parameterDisclosure, journeyPresentation, strategyPresentation } from "./presentation.mjs";
import { renderCombinedChart, renderMiniChart, renderRunChart } from "./charts.mjs";
import { bindCardNavigation, renderCatalogueCharts } from "./catalogue.mjs";
import { formatSpanishDate, formatSpanishNumber } from "./format.mjs";
import { catalogueQuery, escapeState, facets, mergePage, requestPath, routeFromUrl } from "./helpers.mjs";

const STRUCTURED_MAX_DEPTH = 6;
const STRUCTURED_NODE_BUDGET = 96;

function escapeStructured(value) {
  return String(value == null ? "No disponible" : value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function structuredValue(value, { maxDepth = STRUCTURED_MAX_DEPTH, nodeBudget = STRUCTURED_NODE_BUDGET } = {}) {
  let root = value;
  if (typeof root === "string") {
    try { root = JSON.parse(root); } catch { return `<span>${escapeStructured(root)}</span>`; }
  }

  const output = [];
  const work = [{ kind: "render", value: root, depth: 0, ancestors: [] }];
  let remainingNodes = nodeBudget;

  while (work.length) {
    const step = work.pop();
    if (step.kind === "html") {
      output.push(step.value);
      continue;
    }

    const current = step.value;
    if (current != null && typeof current === "object" && step.ancestors.includes(current)) {
      output.push('<span class="structured-more">referencia circular no mostrada</span>');
      continue;
    }
    if (current != null && typeof current === "object" && step.depth >= maxDepth) {
      output.push('<span class="structured-more">nivel adicional no mostrado</span>');
      continue;
    }
    if (remainingNodes <= 0) {
      output.push('<span class="structured-more">Límite de evidencia alcanzado: contenido restante no mostrado</span>');
      continue;
    }
    remainingNodes -= 1;
    if (current == null || typeof current !== "object") {
      output.push(`<span>${escapeStructured(current)}</span>`);
      continue;
    }

    const isArray = Array.isArray(current);
    let entries;
    try {
      entries = isArray ? Array.from(current, (item, index) => [String(index + 1), item]) : Object.entries(current);
    } catch {
      output.push('<span class="structured-more">Contenido no mostrable</span>');
      continue;
    }
    if (!entries.length) {
      output.push("<span>Sin elementos</span>");
      continue;
    }

    const limit = isArray ? 6 : 12;
    const visible = entries.slice(0, limit);
    const ancestors = [...step.ancestors, current];
    work.push({ kind: "html", value: "</ul>" });
    if (entries.length > limit) work.push({ kind: "html", value: `<li class="structured-more">+${entries.length - limit} elementos más</li>` });
    for (let index = visible.length - 1; index >= 0; index -= 1) {
      const [key, item] = visible[index];
      work.push({ kind: "html", value: "</li>" });
      work.push({ kind: "render", value: item, depth: step.depth + 1, ancestors });
      if (!isArray) work.push({ kind: "html", value: `<strong>${escapeStructured(key)}</strong>: ` });
      work.push({ kind: "html", value: "<li>" });
    }
    work.push({ kind: "html", value: `<ul class="structured-value depth-${step.depth}">` });
  }

  return output.join("");
}

(function finalResultsPage() {
  "use strict";

  const pageSize = 25;
  const state = { items: [], query: new URLSearchParams(location.search), total: 0, visibleDetailRoute: null };
  const byId = (id) => document.getElementById(id);
  const escape = (value) => {
    const node = document.createElement("span");
    node.textContent = value == null ? "No disponible" : String(value);
    return node.innerHTML;
  };
  const number = (value, suffix = "") => (typeof value === "number" ? `${formatSpanishNumber(value)}${suffix}` : "No disponible");
  const money = (value) => number(value, " USD");
  const humanDate = formatSpanishDate;
  const windowText = (window) => window?.from_utc && window?.to_utc
    ? `${humanDate(window.from_utc)} → ${humanDate(window.to_utc)}`
    : "Fechas no disponibles";
  const knownLimitation = (value) => ({
    "Balance samples are realized balance, not floating equity.": "Las muestras de balance son balance realizado, no equity flotante.",
    "Missing evidence is unavailable and is not replaced with zero.": "La evidencia ausente no está disponible y no se reemplaza por cero.",
    "report files are not database-bound evidence in this projection": "Los archivos de informe no son evidencia vinculada a la base de datos en esta proyección.",
  }[value] || value || "Limitación no disponible");
  const localizedKnownValue = (value) => ({
    VERIFIED: "Verificado",
    persisted_strategy_design: "Diseño de estrategia persistido",
  }[value] || value || "No disponible");
  const authenticatedM4 = (run) => run?.authentication?.status === "authenticated" && run?.receipt_context?.available === true && run.receipt_context.model === "M4";
  const runTitle = (base, run) => authenticatedM4(run) ? `${base} M4 autenticado` : `${base} · modelo no autenticado`;
  const selectedTitle = (run) => run?.kind === "historical_reported_is" ? "IS histórico documentado" : run?.curve_authentication?.status === "authenticated" ? "IS revalidado M4 autenticado" : "IS seleccionado · curva de etapa";
  const selectedRun = (payload) => payload.selected_is || payload.selected_model4_is;
  const runWindow = (run) => run?.receipt_context?.available ? run.receipt_context.effective_window : run?.window || (run?.balance?.samples?.length ? { from_utc: run.balance.samples[0].time_utc, to_utc: run.balance.samples.at(-1).time_utc } : null);
  const runProof = (run) => run?.kind === "historical_reported_is" ? "Informe histórico vinculado por identidad; no es una revalidación M4 ni un recibo autenticado." : run?.curve_authentication?.status === "authenticated" ? "Curva vinculada al intento y al informe del recibo autenticado." : run?.curve_authentication?.status === "candidate_stage_only" ? "Curva registrada de la etapa; no se verificó su vínculo con el recibo del intento." : run?.model === "M4" ? "Ejecución M4 autenticada." : "Evidencia de ejecución registrada; modelo no autenticado.";
  const hasCurve = (run) => Boolean(run?.balance?.available && run.balance.samples?.length);


  function api(path, query = new URLSearchParams(), candidateId = null, sourceId = null) {
    return fetch(requestPath(location.pathname, query, candidateId || path, sourceId), { headers: { Accept: "application/json" } })
      .then((response) => {
        if (!response.ok) throw new Error(`request failed: ${response.status}`);
        return response.json();
      });
  }

  function updateUrl(route = {}, replace = false) {
    const query = new URLSearchParams(state.query);
    if (route.sourceId && route.candidateId) {
      query.set("source", route.sourceId);
      query.set("candidate", route.candidateId);
    }
    const target = `${location.pathname}${query.size ? `?${query}` : ""}${route.hash || ""}`;
    history[replace ? "replaceState" : "pushState"](null, "", target);
  }

  function fillSelect(select, values, label) {
    const selected = state.query.get(select.name) || "";
    select.innerHTML = `<option value="">${escape(label)}</option>${values.map((value) => `<option value="${escape(value)}">${escape(value)}</option>`).join("")}`;
    select.value = selected;
  }

  function restoreForm(groups) {
    const form = byId("filters");
    form.elements.search.value = state.query.get("search") || "";
    form.elements.verdict.value = state.query.get("verdict") || "";
    const values = facets(groups);
    fillSelect(form.elements.symbol, values.symbols, "Todos los activos");
    fillSelect(form.elements.timeframe, values.timeframes, "Todas las temporalidades");
  }

  function counters(catalogue) {
    const values = catalogue.counters;
    byId("counters").innerHTML = [[values.total, "evaluaciones"], [values.approved, "aprobadas para demo"], [values.rejected, "rechazadas para demo"]]
      .map(([value, label]) => `<div><b>${escape(value)}</b><span>${escape(label)}</span></div>`).join("");
    const coverage = catalogue.source_coverage || [];
    const unavailable = coverage.filter((source) => !source.available);
    byId("coverage").innerHTML = coverage.map((source) => `<div class="coverage-item ${source.available ? "available" : "unavailable"}"><strong>${escape(sourceLabel(source))}</strong><span>${source.available ? `${escape(source.count)} resultados · esquema ${escape(source.schema)}` : `No disponible · ${escape(source.cause || "causa no disponible")}`}</span></div>`).join("");
    byId("coverage-note").textContent = unavailable.length ? `Cobertura parcial: ${unavailable.length} fuente${unavailable.length === 1 ? "" : "s"} no disponible${unavailable.length === 1 ? "" : "s"}.` : "Cobertura completa de las fuentes registradas.";
  }

  function badge(verdict) {
    return `<span class="badge ${escape(verdict)}">${verdict === "approved" ? "Aprobada para demo" : "Rechazada para demo"}</span>`;
  }

  function card(item) {
    const metrics = item.metrics || {};
    const runDate = item.completed_at_utc || item.recorded_at_utc || item.final_oos_recorded_at_utc;
    const title = strategyTitle(item);
    const detailHref = `?${new URLSearchParams({ ...Object.fromEntries(state.query), source: item.source?.id || "operational", candidate: item.candidate_id })}`;
    return `<article class="card" aria-label="Informe de ${escape(item.strategy_id)}">
      <div class="card-top"><span class="kicker">${escape(sourceLabel(item.source))} · ${escape(item.symbol)} / ${escape(item.timeframe)}</span>${badge(item.verdict)}</div>
      <h3><a href="${escape(detailHref)}">${escape(title)}</a></h3>
      <p class="card-sub">${escape(`${item.symbol} · ${item.timeframe}`)} · Evaluada ${escape(humanDate(runDate))}</p>
      <div class="card-middle"><div><span class="metric-label">Beneficio neto · OOS final</span><p class="metric">${money(metrics.total_net_profit)}</p></div>
        <div class="mini-chart-host" data-result-key="${escape(item.result_key || item.candidate_id)}"></div></div>
      <dl class="card-stats"><div><dt>Beneficio / DD monetario máx.</dt><dd>${number(metrics.return_to_max_drawdown, " ×")}</dd></div><div><dt>Drawdown máximo</dt><dd>${number(metrics.max_drawdown_percent, " %")}<small>${money(metrics.max_drawdown)}</small></dd></div><div><dt>Operaciones</dt><dd>${number(metrics.total_trades)}</dd></div></dl>
      <div class="card-bottom"><span>OOS final · ${escape(item.mini_series?.available ? "Balance realizado" : "Curva no disponible")}</span><a class="card-link" href="${escape(detailHref)}" aria-label="Ver informe de ${escape(title)}">Ver informe <span aria-hidden="true">↗</span></a></div>
      ${rawDisclosure("Identidad de la evaluación", { strategy_id: item.strategy_id, candidate_id: item.candidate_id, source: item.source })}
    </article>`;
  }

  function renderCards() {
    const host = byId("cards");
    const grouped = new Map();
    state.items.forEach((item) => {
      const key = `${assetName(item.symbol)} · ${item.symbol}`;
      grouped.set(key, [...(grouped.get(key) || []), item]);
    });
    host.innerHTML = [...grouped].map(([key, items]) => `<section class="group"><div class="group-heading"><h2>${escape(key)}</h2><span class="group-line" aria-hidden="true"></span><span>${items.length} mostradas</span></div><div class="cards">${items.map(card).join("")}</div></section>`).join("");
    byId("status").textContent = state.total ? `${state.total} evaluaciones coincidentes · resultados OOS en USD` : "Sin coincidencias con estos filtros";
    byId("more").hidden = state.items.length >= state.total;
    renderCatalogueCharts(host, state.items);
    bindCardNavigation(host);
  }

  function loadCatalogue(append = false) {
    const query = new URLSearchParams(state.query);
    query.set("limit", pageSize);
    query.set("offset", append ? state.items.length : 0);
    return api(null, query).then((catalogue) => {
      state.items = append ? mergePage(state.items, catalogue.items) : catalogue.items;
      state.total = catalogue.total;
      counters(catalogue);
      restoreForm(catalogue.groups);
      renderCards();
    }).catch(() => { byId("status").textContent = "No fue posible cargar el catálogo; la evidencia permanece sin mostrar."; });
  }

  function definitionList(rows, className = "facts") {
    return `<dl class="${className}">${rows.map(([label, value]) => `<div><dt>${escape(label)}</dt><dd>${escape(value)}</dd></div>`).join("")}</dl>`;
  }

  function metricStrip(metrics, capital, title, model) {
    return `<dl class="metric-strip"><div class="metric-item" data-metric="net-profit"><dt>Beneficio neto · ${escape(title)}</dt><dd><span class="metric-value">${money(metrics.total_net_profit)}</span><small>Capital inicial: ${money(capital.initial)}</small></dd></div><div class="metric-item" data-metric="return-to-max-drawdown"><dt>Beneficio / DD monetario máx.</dt><dd><span class="metric-value">${number(metrics.return_to_max_drawdown, " ×")}</span><small>${money(metrics.max_drawdown)} de DD monetario máx.</small></dd></div><div class="metric-item" data-metric="max-drawdown-percent"><dt>Drawdown máximo asociado</dt><dd><span class="metric-value">${number(metrics.max_drawdown_percent, " %")}</span><small>Porcentaje del descenso máximo</small></dd></div><div class="metric-item" data-metric="closed-trades"><dt>Operaciones cerradas</dt><dd><span class="metric-value">${number(metrics.total_trades)}</span><small>${escape(model || "Modelo no autenticado")}</small></dd></div></dl>`;
  }

  function runCard(run, title, summary = null, phase = "is") {
    if (!run?.available) return `<section id="resultado" class="result-view">${summary ? metricStrip(summary.metrics || {}, {}, "OOS registrado") : ""}<section class="panel result-panel"><h2>${escape(title)}</h2><p class="unavailable">No hay una ejecución vinculada disponible para esta fase. La evidencia ausente no se sustituye por ceros.</p>${rawDisclosure("Detalle de disponibilidad", run)}</section></section>`;
    const metrics = run.metrics || {}, capital = run.capital || {}, context = run.receipt_context || {};
    const window = runWindow(run);
    return `<section id="resultado" class="result-view"><p class="selected-context">${escape(runProof(run))} ${escape(windowText(window))}${!context.available && !run.window && window ? " · fechas de las muestras" : ""}.</p>${metricStrip(metrics, capital, title, run.model)}
      <section class="panel chart-panel"><div class="panel-heading"><div><h2>${hasCurve(run) ? "El recorrido del balance" : "Resultado documentado"}</h2><p>${escape(title)} · ${escape(windowText(window))}</p></div><span class="chart-unit">Balance realizado en USD</span></div>
      ${hasCurve(run) ? `<div class="chart-legend"><span><i class="legend-line ${phase === "oos" ? "oos" : ""}"></i>${escape(title)}</span><span><i class="legend-line reset"></i>Capital inicial: ${money(capital.initial)}</span></div><div class="chart-layout"><div class="run-chart-host"></div><aside class="chart-reading"><div class="context-block"><span class="kicker">Balance al cierre</span><strong>${money(metrics.final_balance)}</strong><p>Resultado de balance realizado</p></div><div class="context-block"><span class="kicker">Ventana</span><strong>${escape(windowText(window))}</strong><p>${context.available || run.window ? "Fechas de la ejecución registrada" : "Extremos de las muestras conservadas"}</p></div><div class="context-block secondary-evidence"><span class="kicker">Factor de beneficio</span><strong>${number(metrics.profit_factor)}</strong></div></aside></div><p class="chart-note">Inspeccione con puntero, toque o teclado · fechas UTC. Balance realizado, no equity flotante.</p>` : '<p class="unavailable">Hay métricas registradas, pero no muestras de balance vinculadas. No se dibuja una curva estimada.</p>'}
      ${parameterDisclosure(run)}${rawDisclosure("Evidencia técnica de la ejecución", run)}</section></section>`;
  }

  function combined(payload) {
    const runs = [[selectedTitle(selectedRun(payload)), selectedRun(payload)], [runTitle("OOS final", payload.final_oos), payload.final_oos]];
    const curves = runs.filter(([, run]) => hasCurve(run));
    const separate = curves.length === 2 && curves.every(([,run]) => Number.isFinite(run.capital?.initial)) && curves[0][1].capital.initial !== curves[1][1].capital.initial;
    return `<section id="resultado" class="result-view"><p class="selected-context">Cada ejecución conserva su propio capital, fechas y drawdown. No existe una estadística global de cuenta; comparar ejecuciones no demuestra independencia de las muestras.</p><div class="comparison-cards">${runs.map(([title, run]) => run?.available ? `<section class="comparison-card"><div><strong>${escape(title)}</strong><span>${escape(windowText(runWindow(run)))}</span></div>${definitionList([["Neto", money(run.metrics?.total_net_profit)], ["DD máximo", money(run.metrics?.max_drawdown)], ["Operaciones", number(run.metrics?.total_trades)], ["Capital inicial", money(run.capital?.initial)]], "comparison-metrics")}</section>` : `<section class="comparison-card"><strong>${escape(title)}</strong><p class="unavailable">Sin ejecución vinculada disponible.</p></section>`).join("")}</div><section class="panel chart-panel"><div class="panel-heading"><div><h2>${curves.length === 2 ? "Balance IS y OOS" : curves.length === 1 ? "Una curva documentada" : "Sin curvas vinculadas"}</h2><p>${curves.length === 2 ? (separate ? "Capitales distintos: cada panel conserva su escala monetaria y su ventana." : "Curvas separadas sobre el mismo calendario; no forman una cuenta continua.") : curves.length === 1 ? "Solo se muestra la serie disponible; no se reconstruye la fase ausente." : "Se conservan las métricas disponibles; no se fabrica una curva combinada."}</p></div></div>${curves.length ? `<div class="chart-legend">${curves.map(([title, run]) => `<span><i class="legend-line ${run === payload.final_oos ? "oos" : ""}"></i>${escape(title)}</span>`).join("")}</div>` : ""}<div class="combined-chart-host">${separate ? curves.map(([title],i) => `<section class="independent-chart"><h3>${escape(title)}</h3><div class="combined-run-chart-host" data-run-index="${i}"></div></section>`).join("") : ""}${!curves.length ? '<p class="unavailable">No hay muestras vinculadas; no se fabrica una curva combinada.</p>' : ""}</div>${curves.length === 2 && !separate ? '<p class="chart-note">Las líneas base corresponden al capital de cada prueba. El marcador vertical identifica el inicio del OOS, no una transferencia de capital ni un salto de una cuenta.</p>' : ""}</section></section>`;
  }

  function recordedSummary(summary) {
    const metrics = summary?.metrics || {};
    return `<section class="panel recorded-summary"><p class="kicker">Resumen final registrado</p><h2>Resultado económico persistido</h2><p>Estos datos provienen de la evaluación final completa. No son evidencia de ejecución autenticada ni sustituyen una curva.</p>${definitionList([["Veredicto", summary?.verdict === "approved" ? "Aprobada para demo" : "Rechazada para demo"], ["Finalización", summary?.completion === "complete" ? "Completa" : summary?.completion], ["Integridad", summary?.evidence_integrity === "verified" ? "Verificada" : summary?.evidence_integrity], ["Fecha registrada", humanDate(summary?.recorded_at_utc)], ["Beneficio neto", money(metrics.total_net_profit)], ["Beneficio / DD monetario máx.", number(metrics.return_to_max_drawdown, " ×")], ["DD monetario máximo", money(metrics.max_drawdown)], ["DD máximo asociado (%)", number(metrics.max_drawdown_percent, " %")], ["Factor de beneficio", number(metrics.profit_factor)], ["Operaciones", number(metrics.total_trades)]], "technical-list")}</section>`;
  }

  function phaseCard(phase, title, run) {
    if (!run?.available) return "";
    return `<section class="panel phase-card"><span class="kicker">${escape(title)}</span><h3>${money(run.metrics?.total_net_profit)}</h3><p>${escape(windowText(runWindow(run)))}</p><p class="phase-trades">Operaciones cerradas: <strong>${number(run.metrics?.total_trades)}</strong></p>${hasCurve(run) ? `<div class="phase-mini-chart-host" data-phase="${phase}"></div><p class="mini-caption">Balance realizado · USD<br>Capital inicial: ${money(run.capital?.initial)}</p>` : '<p class="unavailable">Métricas disponibles; curva no conservada.</p>'}<p class="muted">${escape(runProof(run))}</p></section>`;
  }

  function renderDetail(payload) {
    const detail = byId("detail");
    const isRun = selectedRun(payload);
    const reason = payload.recorded_reason || payload.verdict_reason || payload.reason;
    detail.hidden = false; byId("catalogue").hidden = true;
    const title = strategyTitle(payload.identity);
    detail.innerHTML = `<nav class="breadcrumb" aria-label="Ubicación"><a class="back" href="?${state.query}">← Resultados finales</a><span>${escape(sourceLabel(payload.source))} · ${escape(assetName(payload.identity.symbol))}</span></nav>
      <header class="detail-head"><div><p class="kicker">Informe de estrategia · ${escape(sourceLabel(payload.source))}</p><h1>${escape(title)}</h1><p class="detail-meta">${escape(payload.identity.symbol)} · ${escape(payload.identity.timeframe)} · Registrada ${escape(humanDate(payload.recorded_summary?.recorded_at_utc || payload.final_oos?.recorded_at_utc))}</p></div>${badge(payload.verdict)}</header>
      <div class="notice ${escape(payload.verdict)}">${reason ? `<strong>Motivo registrado</strong><span>${escape(reason)}</span>` : '<span>Veredicto de la evaluación completa para demo · lectura de evidencia registrada, no recomendación de inversión.</span>'}</div>
      ${payload.campaign_spec?.OOS_IS_CONTAMINATED ? `<aside class="notice quality-warning" role="note"><strong>OOS previamente explorado</strong><span>La campaña declara que estos datos ya se utilizaron para elegir la configuración. La aprobación registra la finalización del proceso, no valida una ventaja ni un OOS independiente.</span>${rawDisclosure("Advertencia original de la campaña", payload.campaign_spec.OOS_IS_CONTAMINATED)}</aside>` : ""}
      <nav class="section-nav" aria-label="Secciones del informe"><a href="#resultado">Balance IS / OOS</a><a href="#ejecuciones">Ejecuciones documentadas</a><a href="#como-opera">Cómo opera</a><a href="#recorrido">Recorrido de evaluación</a><a href="#evidencia">Evidencia técnica</a></nav>
      <div class="selector" aria-label="Seleccionar fase"><button type="button" data-view="oos" aria-pressed="true">${escape(runTitle("OOS final", payload.final_oos))}</button><button type="button" data-view="is" aria-pressed="false">${escape(selectedTitle(isRun))}</button><button type="button" data-view="combined" aria-pressed="false">Vista del período <small>IS + OOS</small></button></div><div id="runview"></div>
      <section id="ejecuciones" class="section"><header class="section-heading"><span>01</span><h2>Ejecuciones documentadas</h2></header><p class="section-intro">Cada curva conserva su ventana y su capital inicial. No forman una cuenta continua.</p><div class="phase-grid">${phaseCard("exploratory-is", "IS exploratorio M1", payload.exploratory_is)}${phaseCard("selected-is", selectedTitle(isRun), isRun)}${phaseCard("final-oos", runTitle("OOS final", payload.final_oos), payload.final_oos)}</div></section>
      ${strategyPresentation(payload)}${journeyPresentation(payload.journey || [])}
      <section id="evidencia" class="section"><header class="section-heading"><span>04</span><h2>Evidencia y límites de lectura</h2></header><div class="evidence-grid"><section class="panel"><h3>Identidad y trazabilidad</h3><p>Los identificadores, recibos y métricas originales se conservan sin recortes. La autenticación se informa por ejecución.</p><details><summary>Resumen final registrado</summary>${recordedSummary(payload.recorded_summary)}</details>${rawDisclosure("Identidad y valores originales", { identity: payload.identity, source: payload.source, campaign_id: payload.campaign_id, recorded_summary: payload.recorded_summary })}${rawDisclosure("Evidencia técnica completa del informe", payload)}</section><section class="panel"><h3>Ausencia explícita, no ceros</h3><ul>${(payload.limitations || ["La evidencia ausente no está disponible y no se reemplaza por cero."]).map((item) => `<li>${escape(knownLimitation(item))}</li>`).join("")}</ul><p>Balance realizado, no equity flotante. Las pruebas IS y OOS son independientes; no se calculan métricas globales.</p></section></div></section>`;
    const phaseRuns = { "exploratory-is": payload.exploratory_is, "selected-is": { ...isRun, label: selectedTitle(isRun) }, "final-oos": { ...payload.final_oos, verdict: payload.verdict } };
    detail.querySelectorAll(".phase-mini-chart-host").forEach((host) => renderMiniChart(host, phaseRuns[host.dataset.phase], { phase: host.dataset.phase === "final-oos" ? "oos" : "is" }));
    const show = (view) => {
      const selectedRun = view === "is" ? { ...isRun, label: selectedTitle(isRun) } : { ...payload.final_oos, verdict: payload.verdict };
      detail.querySelectorAll("[data-view]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.view === view)));
      byId("runview").innerHTML = view === "combined" ? combined(payload) : runCard(selectedRun, view === "is" ? selectedTitle(selectedRun) : runTitle("OOS final", selectedRun), view === "oos" ? payload.recorded_summary : null, view);
      if (view === "combined") {
        const host = detail.querySelector(".combined-chart-host");
        if (host.querySelector(".combined-run-chart-host")) host.querySelectorAll(".combined-run-chart-host").forEach((part) => renderRunChart(part, part.dataset.runIndex === "0" ? { ...isRun, label: selectedTitle(isRun) } : { ...payload.final_oos, label: runTitle("OOS final", payload.final_oos), verdict: payload.verdict }, { phase: part.dataset.runIndex === "0" ? "is" : "oos" }));
        else if (hasCurve(isRun) && hasCurve(payload.final_oos)) renderCombinedChart(host, { ...isRun, label: selectedTitle(isRun) }, { ...payload.final_oos, label: runTitle("OOS final", payload.final_oos) });
        else if (hasCurve(isRun) || hasCurve(payload.final_oos)) renderRunChart(host, hasCurve(isRun) ? { ...isRun, label: selectedTitle(isRun) } : { ...payload.final_oos, label: runTitle("OOS final", payload.final_oos), verdict: payload.verdict }, { phase: hasCurve(isRun) ? "is" : "oos" });
      }
      else renderRunChart(detail.querySelector(".run-chart-host"), selectedRun, { phase: view });
    };
    detail.querySelectorAll("[data-view]").forEach((button) => { button.onclick = () => show(button.dataset.view); });
    show("oos");
  }

  function showRoute() {
    const route = routeFromUrl(location.href);
    state.query = route.query;
    const candidateId = route.candidateId || route.detailId;
    if (!candidateId) {
      state.visibleDetailRoute = null;
      byId("detail").hidden = true;
      byId("catalogue").hidden = false;
      loadCatalogue();
      return;
    }
    const detailRoute = route.sourceId ? `${route.sourceId}\u0000${candidateId}` : null;
    if (detailRoute && detailRoute === state.visibleDetailRoute && !byId("detail").hidden) return;
    api(null, new URLSearchParams(), candidateId, route.sourceId).then((payload) => {
      state.visibleDetailRoute = detailRoute;
      renderDetail(payload);
    }).catch(() => { const detail = byId("detail"); detail.hidden = false; byId("catalogue").hidden = true; detail.innerHTML = "<header class=\"detail-head\"><div><p class=\"kicker\">Informe de estrategia</p><h1>Resultado final no disponible</h1></div></header><p class=\"unavailable\">La evaluación solicitada no está disponible.</p>"; });
  }

  byId("filters").addEventListener("submit", (event) => { event.preventDefault(); state.query = catalogueQuery(new FormData(event.currentTarget)); state.items = []; updateUrl(); showRoute(); });
  byId("filters").addEventListener("reset", () => setTimeout(() => { state.query = new URLSearchParams(); state.items = []; updateUrl(); showRoute(); }));
  byId("more").onclick = () => loadCatalogue(true);
  document.addEventListener("keydown", (event) => { if (escapeState(event.key).hidden) document.querySelectorAll(".chart-tooltip").forEach((node) => { node.hidden = true; }); });
  window.addEventListener("popstate", showRoute);
  showRoute();
})();
