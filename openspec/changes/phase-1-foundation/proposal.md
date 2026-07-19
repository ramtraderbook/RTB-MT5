# Proposal: Phase 1 — Foundation & Safety Substrate

## Intent

RTB-MT5 is a greenfield two-system project (System A: automatic research factory IDEA→APPROVED_FOR_DEMO; System B: user-controlled demo/real operation with on-demand audits; MT5 as single source of truth — see Engram `rtb-mt5/kickoff-decisions` #2831). Nothing exists yet. Phase 1 builds the repo, toolchain, MCP+MT5 read-only client base, terminal registry, and — critically — the permissions layer that makes trade execution structurally impossible on demo/real terminals before any higher phase is built on top.

## Scope

### In Scope
- Repo scaffolding: `git init`, `.gitignore`, top-level split `backend/` (Python) + `frontend/` (React placeholder) + `docs/` + `config/`.
- Orientation docs (English): project `CLAUDE.md`, `docs/ROADMAP.md` (Phases 1–8 with status), `docs/ARCHITECTURE.md` (two-system model, MT5 as single source of truth).
- Python toolchain: `pyproject.toml`, ruff, pytest config; documented MT5-wheel constraint (venv 3.12/3.13, NOT host 3.14).
- MCP + MT5 client base adapted from ariadng/metatrader-mcp-server (connection, account, history, market modules + MCP server skeleton). Read-only capabilities only.
- Terminal registry: config-driven (research_01, research_02, darwinex_demo, darwinex_real), each with MODE `research` | `audit_readonly`; `terminal_registry` module loads and validates it.
- Permissions layer: `research` = compile/backtest/optimize, never trade; `audit_readonly` = history/account reads, never trade. Trade tools structurally absent on demo/real — not flag-disabled.
- pytest suite proving permission enforcement (no reachable trade path on audit_readonly/demo/real) and registry validation.
- Account-mode detection stub: hedging vs netting (Darwinex Zero = HEDGING); record only.

### Out of Scope (deferred)
- Strategy Tester runner / real backtest+optimization (Phase 2, port of psyb0t/mt5-httpapi).
- SQLite persistence + deal analytics (Phase 3); campaign state machine + OOS write-once lock (Phase 4); walk-forward/sensitivity/monte-carlo (Phase 5); package freezing (Phase 6); demo/live audit tools (Phase 7); React UI + MLflow + skfolio (Phase 8).
- Non-goals: NO live trading, NO auto-deployment, NO always-on monitoring loops. Claude = research agent + on-demand auditor only.

## Capabilities

### New Capabilities
- `mt5-readonly-client`: read-only MT5 access (connection, account, history, market) + MCP server skeleton.
- `terminal-registry`: config-driven terminal definitions with declared modes and validation.
- `terminal-permissions`: mode-based capability model; trade mutation tools structurally absent for audit_readonly/demo/real.
- `account-mode-detection`: hedging/netting detection stub, recorded per terminal.

### Modified Capabilities
None (greenfield).

## Approach

Permission model built structurally: tool registration is derived from terminal MODE, so demo/real-bound MCP servers never register order/trade tools. Registry validated at load; tests assert absence of trade paths. Forward constraints carried in docs, not built: tick data pinned per campaign; OOS lock structural.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| repo root, `docs/`, `config/` | New | Scaffolding + orientation docs |
| `backend/` | New | MCP server, MT5 client, registry, permissions, tests |
| `frontend/` | New | Placeholder only |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| MetaTrader5 wheel unavailable for chosen interpreter | Med | Pin venv to 3.12/3.13; verify wheel before pinning |
| Flag-based permission bypass creeps in | Med | Structural absence + pytest proof as acceptance gate |
| Upstream MCP base assumes live trading | Med | Adapt modules selectively; import read-only pieces only |

## Rollback Plan

Greenfield: revert = delete created files / reset git history. No external state touched (MT5 reads only).

## Success Criteria

- [ ] Repo scaffolded; docs render the two-system model and roadmap.
- [ ] `pytest` green in a 3.12/3.13 venv with MetaTrader5 importable.
- [ ] Registry loads 4 terminals with valid modes; invalid configs rejected.
- [ ] Tests prove no trade tool is registered/reachable for audit_readonly/demo/real.
- [ ] Account mode detected and recorded (HEDGING on Darwinex Zero).
