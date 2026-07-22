# RTB-MT5

Research & Trading Backend for MetaTrader 5 — an automated strategy
research factory (System A) feeding a user-controlled demo/real trading
review workflow (System B), built on top of MT5 as the single source of
truth for account, history, and market data.

See `CLAUDE.md` for the full project orientation (architecture, safety
invariant, how to run tests, phase status), `docs/ARCHITECTURE.md` for
system design, and `docs/ROADMAP.md` for phase-by-phase status.

## Quick start (development)

```bash
# Requires Python 3.14 — the settled, cp314-validated pin
# (.python-version = 3.14; see docs/ARCHITECTURE.md).
py -3.14 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

## Repository layout

```
backend/    Python package `rtb` (src-layout) + tests
frontend/   React + Vite + TypeScript app (Phase 8b), own Vitest suite
docs/       Architecture and roadmap documentation
config/     Terminal registry configuration (config/terminals.yaml)
```
