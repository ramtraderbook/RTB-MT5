# Design: Phase 1 — Foundation & Safety Substrate

## Technical Approach

Src-layout Python package `rtb` under `backend/`, driven by a mode-typed terminal registry. Safety is enforced at construction time: an MCP toolset is built FROM a terminal's declared mode, and only registrars for that mode's capability set are ever invoked. Trade code is never ported from upstream, never imported, never registered — structural absence, not flags. Read-only modules adapted from ariadng/metatrader-mcp-server (MIT): connection, account, history, market only. Deferred to Phases 2–8: tester runner, SQLite persistence, campaign state machine, walk-forward/monte-carlo, package freezing, live audit tools, React/FastAPI/MLflow.

## Repository Layout

```
RTB-MT5/
├── backend/
│   ├── src/rtb/
│   │   ├── __init__.py
│   │   ├── mt5client/            # adapted read-only client (NO order/trade modules)
│   │   │   ├── connection.py     # MT5Connection: DI-injected mt5 API, attach by path
│   │   │   ├── account.py        # account_info + detect_account_mode()
│   │   │   ├── history.py        # deals/orders history reads
│   │   │   ├── market.py         # symbols, rates, ticks reads
│   │   │   └── types.py
│   │   ├── registry/
│   │   │   ├── models.py         # Mode, TerminalConfig (pydantic)
│   │   │   └── loader.py         # load_registry(path) -> TerminalRegistry
│   │   ├── permissions/
│   │   │   ├── capabilities.py   # Capability enum + MODE_CAPABILITIES
│   │   │   └── factory.py        # build_toolset(cfg) -> ToolSet
│   │   └── mcp/server.py         # MCP skeleton; registers tools via factory only
│   └── tests/
│       ├── conftest.py           # FakeMT5 fixture, sample YAML fixtures
│       ├── test_registry.py
│       ├── test_permissions.py   # incl. structural source-scan test
│       └── test_account_mode.py
├── frontend/README.md            # placeholder (Phase 8)
├── config/terminals.yaml
├── docs/{ROADMAP.md, ARCHITECTURE.md}
├── .gitignore  .python-version  pyproject.toml  README.md  CLAUDE.md
```

## Architecture Decisions

| Decision | Choice | Rejected alternatives | Rationale |
|---|---|---|---|
| Interpreter | venv from `py -3.12` (fallback 3.13); pinned via `.python-version` + `requires-python = ">=3.12,<3.14"` | Host 3.14 | MetaTrader5 wheels lag CPython; verify with `pip download MetaTrader5` before pinning at apply |
| Build/layout | Single root `pyproject.toml` (hatchling), package dir `backend/src/rtb` | Per-dir pyproject | One tool root; frontend gets its own `package.json` in Phase 8 |
| Permissions | Construction-time capability set; `Capability` enum has NO trade member; `CAPABILITY_TOOLS: dict[Capability, registrar]` | Runtime flag checks; subclass of full client | Flags are bypassable; subclassing leaves trade methods importable. Absent code cannot run |
| Fail closed | `Mode` StrEnum parsed by pydantic (unknown mode → ValidationError at load); factory indexes `MODE_CAPABILITIES[mode]` directly, wraps KeyError in `ConfigError` — never `.get(default)` | Defaulting unknown modes to read-only | Wrong config must stop, not silently degrade |
| Upstream reuse | Port connection/account/history/market source selectively | Fork whole repo | Forking leaves dead trade code on disk, defeating the source-scan guarantee |
| Registry paths | Missing path → `installed=False` warning; connect on it raises `TerminalNotInstalledError` | Hard-fail load | Dev machines won't have all 4 terminals; audit config must still validate |
| MT5 testability | `MT5Connection(api=..., cfg=...)` dependency injection; real `MetaTrader5` module is default | Monkeypatching global import | Fixtures inject `FakeMT5`; no live terminal needed in CI |

## Data Flow

    config/terminals.yaml → registry.loader (pydantic) → TerminalConfig{id, path, mode, installed}
        → permissions.factory: MODE_CAPABILITIES[mode] → register mapped read-only tools ONLY
        → mcp.server skeleton → mt5client.connection → mt5.initialize(path=...) → terminal64.exe (reads)
    account.detect_account_mode() → AccountMode(HEDGING|NETTING) recorded on connection record
    (persistence to SQLite = Phase 3; Phase 1 records in-memory + exposes via account tool)

## Interfaces / Contracts

```python
class Mode(StrEnum): RESEARCH = "research"; AUDIT_READONLY = "audit_readonly"
class Capability(StrEnum): CONNECT; ACCOUNT_READ; HISTORY_READ; MARKET_READ  # no trade member exists
MODE_CAPABILITIES: dict[Mode, frozenset[Capability]]  # both modes = the 4 read caps in Phase 1;
# TESTER_* joins RESEARCH only in Phase 2
def build_toolset(cfg: TerminalConfig) -> ToolSet     # raises ConfigError on unmapped mode
class AccountMode(StrEnum): HEDGING; NETTING          # from account_info().margin_mode
```

`terminals.yaml`: `terminals: [{id, path, mode}]` — ids unique, mode ∈ enum, path may not exist. Deps (phase-pinned): `MetaTrader5`, `mcp`, `pydantic>=2`, `PyYAML`; dev: `pytest`, `ruff`. `[tool.ruff]` target py312; `[tool.pytest.ini_options]` testpaths `backend/tests`, pythonpath `backend/src`. No FastAPI/analytics deps yet.

## Testing Strategy

| Layer | What | Approach |
|---|---|---|
| Unit | Registry | 4-terminal config loads; duplicate id / bad mode / missing field rejected; missing path → `installed=False` |
| Unit | Permissions | Per mode: toolset names ⊆ read-only whitelist AND none matches `/order|trade|position_(open|close|modify)|buy|sell/i`; unmapped mode raises `ConfigError` |
| Unit | Structural absence | Source scan of `backend/src/rtb` asserts forbidden mt5 symbols (`order_send`, `order_check`, `order_calc_*`, `Buy(`, `Sell(`) appear nowhere |
| Unit | Account mode | FakeMT5 margin_mode constants map to HEDGING/NETTING; unknown value raises |
| Integration | Live connect (optional) | `@pytest.mark.mt5live`, skipped by default; no CI dependency on a terminal |

## Threat Matrix

| Boundary | Applicability | Design response | RED tests |
|---|---|---|---|
| Documentation-like paths | N/A — no file classification/execution of docs | — | — |
| Git repository selection | N/A — no VCS automation in product code | — | — |
| Commit state | N/A — same | — | — |
| Push state | N/A — same | — | — |
| PR commands | N/A — no PR automation | — | — |
| Terminal process attach (added) | Applicable — `mt5.initialize(path)` attaches/launches terminal64.exe from config | Path passed as API argument (no shell); `installed=False` fails closed before attach; unknown mode never builds a toolset | Connect on not-installed terminal raises; loader tolerates missing path but marks not installed |

## Migration / Rollout

No migration — greenfield. Rollback: delete created files / reset git history; MT5 is only read.

## Open Questions

- [ ] MetaTrader5 wheel for cp313 — verify at apply; pin 3.12 if absent.
- [ ] Exact `mcp` SDK version pin — resolve latest stable at apply time.
