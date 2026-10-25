(function reportTheme() {
  "use strict";
  const storageKey = "rtb-final-results-theme";
  const valid = (value) => value === "light" || value === "dark";
  // Browser chrome colour per theme: the header surface (--paper) of page.css.
  const chrome = { light: "#ffffff", dark: "#142131" };
  // First visit follows the OS preference; an explicitly stored choice always wins.
  let selected = "dark";
  try { if (globalThis.matchMedia?.("(prefers-color-scheme: light)").matches) selected = "light"; } catch { /* No media queries: dark remains the safe default. */ }
  try { const stored = localStorage.getItem(storageKey); if (valid(stored)) selected = stored; } catch { /* Storage can be disabled; the OS preference or dark remains. */ }
  function apply(theme) {
    document.documentElement.dataset.theme = theme;
    document.querySelectorAll('meta[name="theme-color"]').forEach((meta) => meta.setAttribute("content", chrome[theme]));
  }
  apply(selected);
  function bind() {
    const control = document.getElementById("theme-toggle");
    if (!control) return;
    control.value = document.documentElement.dataset.theme;
    control.addEventListener("change", () => {
      if (!valid(control.value)) return;
      apply(control.value);
      try { localStorage.setItem(storageKey, control.value); } catch { /* Theme still works for this page. */ }
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind, { once: true });
  else bind();
})();
