import { renderMiniChart } from "./charts.mjs";

export function renderCatalogueCharts(host, items) {
  const byResultKey = new Map(items.map((item) => [item.result_key || item.candidate_id, item]));
  host.querySelectorAll(".mini-chart-host").forEach((chartHost) => {
    const item = byResultKey.get(chartHost.dataset.resultKey);
    if (!item) return;
    // Catalogue rows expose no account-currency or observed-clock evidence.
    renderMiniChart(chartHost, { label: "OOS final", balance: item.mini_series, verdict: item.verdict }, {
      phase: "oos", currencyLabel: "divisa no documentada", clockLabel: "reloj no documentado", reportedCalendar: true,
    });
  });
}

// Keep native links, text selection, disclosures, and chart inspection independent.
export function bindCardNavigation(host, navigate = (href) => location.assign(href)) {
  // `host` may itself be one card (a freshly appended one) or a container of cards.
  const cards = host.matches?.(".card") ? [host] : host.querySelectorAll(".card");
  cards.forEach((card) => card.addEventListener("click", (event) => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    if (event.target.closest("a,button,input,select,textarea,details,summary,svg,.mini-chart-host,[role=button]")) return;
    if (window.getSelection()?.toString()) return;
    const link = card.querySelector("h3 a");
    if (link) navigate(link.href);
  }));
}
