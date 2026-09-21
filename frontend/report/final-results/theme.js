(function reportTheme() {
  "use strict";
  const storageKey = "rtb-final-results-theme";
  const valid = (value) => value === "light" || value === "dark";
  let selected = "dark";
  try { const stored = localStorage.getItem(storageKey); if (valid(stored)) selected = stored; } catch { /* Storage can be disabled; dark remains the safe default. */ }
  document.documentElement.dataset.theme = selected;
  function bind() {
    const control = document.getElementById("theme-toggle");
    if (!control) return;
    control.value = document.documentElement.dataset.theme;
    control.addEventListener("change", () => {
      if (!valid(control.value)) return;
      document.documentElement.dataset.theme = control.value;
      try { localStorage.setItem(storageKey, control.value); } catch { /* Theme still works for this page. */ }
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind, { once: true });
  else bind();
})();
