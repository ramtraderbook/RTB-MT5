# Final-results composition prototypes

With the existing read-only report server running at `localhost:5183` and the baseline files in `.odd-baseline/before/`, run from the repository root:

```sh
node design/final-results-redesign/capture-variants.cjs
```

The script injects each overlay into the same three saved live URLs and writes screenshots, semantic snapshots and checks under `shots/`. It uses the project's Playwright installation and the specified local Chromium executable; its browser context bypasses CSP solely to inject the local prototype. No report data is changed.

- **A — Research Terminal:** compact horizontal KPI strip, neutral recorded-journey links, and denser catalogue cards.
- **B — Analytical Report:** editorial two-column KPI/chart composition on desktop, with the same underlying content.

These are transient prototypes, not product integration. Journey chips repeat only the page's own headings and evidence text; they do not assert gate outcomes. The snapshots compare number-bearing text tokens, not full semantic equivalence or chart data. Live records may change between captures; positive-inconclusive and undocumented examples were not available in the baseline. Theme, accessibility and interaction need full product-level verification before implementation.
