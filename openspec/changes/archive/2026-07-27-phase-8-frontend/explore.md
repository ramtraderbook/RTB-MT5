# Exploration — Phase 8: Frontend & Portfolio (decomposition)

Read-only exploration. No implementation. Grounded in the current codebase.

## Purpose

Phase 8 is one undesigned roadmap line (`docs/ROADMAP.md:16`) bundling FOUR
heterogeneous concerns — React frontend, FastAPI backend, MLflow experiment
tracking, skfolio portfolio selection. This exploration maps them against the
actual codebase and recommends a DECOMPOSITION into SDD-change-sized slices,
plus the minimal first vertical. It does not design all four.

## Current state (grounded)

- **No web framework exists.** Grep for `fastapi`/`uvicorn`/`starlette` across
  the tree returns only doc mentions (`docs/ROADMAP.md`, a Phase-1 archived
  design placeholder, `openspec/config.yaml`) — zero code.
- **Frontend is a placeholder.** `frontend/README.md`: "Nothing in this
  directory is wired up yet: no package.json, no build tooling, no source
  files." 8b is genuine greenfield.
- **Backend is a library + MCP server.** `backend/src/rtb/mcp/server.py` uses a
  CLOSED dict-based dispatch (`RtbMcpServer.dispatch`, server.py:275-294),
  exactly one tool per granted `Capability`, no generic attribute-forwarding —
  a pattern any new web layer should mirror.
- **Toolchain is 3.14.** `.python-version` = `3.14`; `pyproject.toml:10`
  `requires-python = ">=3.14,<3.15"`; `docs/ARCHITECTURE.md:94-119` records it
  as a settled PR2 decision. NOTE: the checked-in `CLAUDE.md` still says "Python
  3.12 or 3.13 ... not 3.14" — STALE, contradicted by the actual pin. Phase 8
  planning must not "correct" toward 3.12/3.13. (Housekeeping doc-fix, separate
  from Phase 8.)
- **Documented dependency gate, never executed.** `docs/ARCHITECTURE.md:121-128`
  explicitly names `mlflow`, `skfolio`, `quantstats-lumi`, `optuna`, `plotly` as
  needing a `pip download <pkg> --no-deps` cp314-wheel re-verification before a
  later phase adds them, with a fallback plan (re-pin to 3.13). Written for
  Phase 8's own deps; never run.

## Read surfaces a UI would want, and what is queryable today

From `backend/src/rtb/storage/repositories.py`, `storage/campaigns.py`,
`storage/audits.py` — every repository is get-by-known-id / get-by-hash:

- `StrategyRepository`: `get`, `lineage`.
- `BacktestRepository`: `get`, `get_by_run_hash`. `DealRepository`:
  `list_for_backtest`.
- `BaselineRepository`: `get`, `get_active`, `get_active_for_version`,
  `approve(...)` (the one human-controlled write action, repositories.py:571).
- `CampaignRepository`: `get(campaign_id)` only — NO list-all-campaigns.
- `CandidateRepository`: `get(candidate_id)` only — NO list-for-campaign.
- `TransitionLogRepository.list_for_campaign` — the one existing "list" query.
- MonteCarlo/WalkForward/Sensitivity/ApprovedPackage repos: `get(candidate_id)`
  only, NO list-all.
- `AuditResultRepository`: `get_by_hash`, `list_for_package` — no global list.

**Conclusion**: a dashboard needs NEW additive, read-only SELECT methods
(`list_campaigns()`, `list_candidates_for_campaign()`,
`list_approved_packages()`, `list_audit_results()`) — low-risk, no schema
change, but new code needing tests. Campaign/candidate progress is cleanly
serializable: `campaign/states.py` `CandidateState` (12) / `CampaignState` (3)
`StrEnum`s with a frozen transition table.

## Safety boundary for a web API (critical)

- `Capability` (capabilities.py:41-63) is a closed `StrEnum`, no trade member;
  `MODE_CAPABILITIES` is an immutable `MappingProxyType`.
- The structural source-scan test (`test_permissions.py::TestNoTradeCapabilityExists`)
  globs EVERY `.py` under `backend/src/rtb` (`rglob("*.py")`) — a new
  `backend/src/rtb/api/` package is AUTOMATICALLY included, zero target-list
  change. The project convention (`TestAuditModuleCoveredByStructuralScan`,
  added for Phase 7) is to add an explicit test proving that inclusion plus a
  never-imports-disallowed-sibling assertion. RECOMMEND mirroring for `rtb.api`:
  assert it never imports `rtb.tester` (the sole subprocess/process-launch
  surface), and stays off `rtb.mcp`/`rtb.permissions`.
- The one legitimate UI write is `BaselineRepository.approve()` — already
  manual-only, human-gated. Keep it OUT of the first read-only slice.

## FastAPI integration shape

`pyproject.toml` has six runtime deps, no web framework. A `rtb.api` package
depends only on `rtb.storage`/`rtb.analytics` — never `rtb.tester`,
`rtb.mt5client`, `rtb.permissions`, or `rtb.mcp`. Sync `sqlite3` from routes is
fine (single-process local tool, no async story needed). Minimal endpoints:
list campaigns, campaign+candidate detail/evidence, list approved packages,
list/get stored audit results. Test story: FastAPI `TestClient`. Verify
`fastapi`/`uvicorn` cp314 wheels before pinning (low risk, but per the project's
own documented practice).

## Decomposition (main deliverable)

| Slice | Scope | Depends on | Safety | Effort |
|---|---|---|---|---|
| **8a** | Minimal read-only `rtb.api` (FastAPI) over existing storage/analytics; new list-query repo methods; no live MT5 | Nothing (foundation) | Never imports `rtb.tester`/`rtb.mcp`/`rtb.permissions`; mirror the Phase-7 scan test; audit execution out of scope | Medium — likely 2 PRs |
| **8b** | React app shell consuming 8a | 8a stable | Zero backend/safety surface | Medium-High — greenfield |
| **8c** | MLflow experiment tracking | Independent; touches reviewed Phase 2-5 code | New dep chain, log-only; wheel gate unrun | High |
| **8d** | skfolio portfolio selection | Logically after Phase 6 | Read-only/compute; heaviest dep-chain risk; wheel gate unrun | High |

## Forks surfaced (for the proposal to decide)

1. **Audit execution vs. stored-only reads.** `run_audit()` (`audit/runner.py`)
   requires a LIVE `MT5Connection` and persists a write-once row — not a pure DB
   read. RECOMMEND 8a exposes only stored `AuditResultRepository` reads;
   execution is a separate, explicitly reviewed follow-up.
2. **Auth/session.** Nothing today implies multi-user/remote access. RECOMMEND
   documenting v1 as `127.0.0.1`-only, no auth, as an explicit decision record —
   not a silent default.

## Recommendation

Build **8a first** — the only slice everything else depends on, smallest and
safety-clearest (zero live MT5 connection from the web layer), converting the
vague roadmap line into a reviewable PR-chain matching Phases 1-7's pattern. A
recommendation for `sdd-propose` to confirm, not a unilateral decision.

## Risks

- Safety: `rtb.api` must never import `rtb.tester`; needs an explicit
  structural-scan test extension.
- Dependency-wheel risk on the 3.14 pin: LOW for fastapi/uvicorn (verify
  anyway), HIGH for mlflow/skfolio (documented gate never executed — could force
  a toolchain re-pin to 3.13).
- No list/query repo methods exist today — new additive code for 8a.
- `run_audit()` needs a live MT5 connection — keep execution out of slice 1.
- Stale `CLAUDE.md` (says 3.12/3.13) contradicts the settled 3.14 pin —
  housekeeping, don't let it steer planning.
- `frontend/` has zero scaffolding — 8b is genuine greenfield.

## Next

`sdd-propose`, scoped to **8a** only.
