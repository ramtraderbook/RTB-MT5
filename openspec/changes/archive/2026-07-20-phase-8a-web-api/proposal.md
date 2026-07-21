# Proposal: Phase 8a — Minimal FastAPI Web API

First slice of Phase 8, scoped down from the four-concern roadmap line
(React / FastAPI / MLflow / skfolio).

## Intent

Phases 1–7 produce campaigns, candidates, robustness evidence, approved
packages, and audit results — but the single operator can only reach them via
SQLite or MCP tools. 8a delivers the minimal local HTTP backend that (a) lets
the operator enumerate and inspect that data and (b) runs an on-demand audit,
and that the future React UI (8b) will consume.

## Scope

### In Scope
- New `rtb.api` package (FastAPI). Imports only `rtb.storage`, `rtb.analytics`,
  `rtb.audit`, plus the terminal registry + `rtb.mt5client` connection strictly
  for the audit-execution endpoint. **Never imports `rtb.tester`** (the sole
  process-launch surface) — the hard safety line.
- Additive read-only repo methods (no schema change): `list_campaigns()`,
  `list_candidates_for_campaign()`, `list_approved_packages()`,
  `list_audit_results()` (names/shapes per the real repos).
- Read endpoints: list campaigns; campaign + candidate detail with robustness
  evidence (OOS / walk-forward / sensitivity / Monte Carlo); list approved
  packages; list/get stored audit results.
- Execution endpoint: run `run_audit()` for approved package + strategy +
  window; fail-closed on missing connection, non-`audit_readonly` terminal, or
  missing input.
- Structural test `TestApiModuleCoveredByStructuralScan` mirroring Phase 7's
  `TestAuditModuleCoveredByStructuralScan` (rglob scan auto-includes `rtb/api/`;
  add explicit never-imports-`rtb.tester` assertion).
- Pydantic response models (existing `pydantic>=2`); FastAPI `TestClient` tests
  (httpx present); add `fastapi` + plain `uvicorn` (no `[standard]` on Windows)
  to `pyproject.toml`; bind `127.0.0.1` only.

### Out of Scope
React (8b), MLflow (8c), skfolio (8d) — separate later SDD changes;
`BaselineRepository.approve()` stays human-gated, out of the API; auth/session;
remote/multi-user access; WebSocket/streaming; any trade surface (forbidden
forever).

## Resolved Decisions (user-locked)

1. **8a = minimal FastAPI backend only**; 8b/8c/8d deferred.
2. **Audit execution IN scope** (chosen over stored-reads-only): the API owns a
   live MT5 connection path — see lifecycle below.
3. **`127.0.0.1` bind, no auth** — explicit decision for a single-user local
   tool, not a silent default. Becomes a blocking prerequisite the moment the
   deployment target turns remote/multi-user.

## MT5 Connection Lifecycle (execution endpoint)

- **Connect-on-demand per request**: resolve the configured `audit_readonly`
  terminal (mode validated BEFORE connecting — `research` refused), build
  `MT5Connection` (API always wrapped in `ReadOnlyMT5Proxy`), `connect()`,
  run `run_audit()`, `disconnect()` in `finally`. No pooling or long-lived
  connection holder in v1.
- **Fail-closed**: `TerminalNotInstalledError`/`TerminalConnectFailedError` and
  pre-persistence `run_audit()` errors map to clear HTTP errors with no partial
  state (`run_audit()` raises before any persistence on those paths).
- **Safety invariant preserved**: reads-only versus MT5 via the
  `ReadOnlyMT5Proxy` allowlist; the only write is `run_audit()`'s own
  write-once `audit_results` analytics row; no trade surface exists or is added.

## Capabilities

### New Capabilities
- `web-api`: local FastAPI surface — read endpoints, audit-execution endpoint,
  loopback binding, fail-closed behavior, structural isolation from `rtb.tester`.
- `storage-list-queries`: additive read-only enumeration methods on existing
  repositories.

### Modified Capabilities
- `terminal-permissions`: structural source-scan requirement extends to
  `rtb.api` (explicit coverage test + never-imports-`rtb.tester`).

## Affected Areas

| Area | Impact | Description |
|---|---|---|
| `backend/src/rtb/api/` | New | FastAPI app, routes, response models |
| `backend/src/rtb/storage/{repositories,campaigns,audits}.py` | Modified | Additive `list_*` methods |
| `backend/tests/test_permissions.py` | Modified | `TestApiModuleCoveredByStructuralScan` |
| `backend/tests/test_api*.py` | New | `TestClient` + repo-list tests |
| `pyproject.toml` | Modified | `fastapi`, `uvicorn` (plain) |

## Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Web layer holds live MT5 connection | Med | `audit_readonly` mode only, per-request connect/disconnect, `ReadOnlyMT5Proxy`, fail-closed errors |
| `rtb.api` coupling to forbidden surfaces | Low | Structural scan + explicit never-imports-`rtb.tester` test |
| cp314 wheels on 3.14 pin | Low | Already verified: `fastapi` is `py3-none-any`; uvicorn/httpx/starlette installed |
| SQLite concurrency from HTTP handlers | Low | Sync handlers, per-request connection; design phase decides exact lifecycle |

## Rollback Plan

Purely additive: revert the PR(s), delete `rtb.api`, drop the new deps. No
schema change, no data migration, no behavior change to existing modules.

## Dependencies

- `fastapi` (new), `uvicorn` plain (new pin; wheel already installed),
  `httpx` for tests (installed). No mlflow/skfolio wheel gate involved.

## Open Design Questions (for sdd-design)

1. HTTP status mapping: raised fail-closed errors vs persisted `BLOCKED`
   verdict rows (which are successful audits, not errors).
2. Terminal selection: single configured `audit_readonly` terminal vs
   `terminal_id` request parameter (mode-validated either way).
3. SQLite connection lifecycle in the app (per-request vs app-lifespan).
4. Response-model shape for robustness evidence (raw JSON columns vs typed).
5. Serving entrypoint (`python -m rtb.api` vs script) with hardcoded
   `127.0.0.1` default.

**Orchestrator pre-resolutions (single-user local MVP — design honors these):**
- Q1 → A persisted `BLOCKED` verdict is a SUCCESSFUL response (HTTP 200; the
  verdict is data). Connection/input/validation failures are HTTP 4xx/5xx.
- Q2 → The audit-execution request NAMES the target `audit_readonly` terminal by
  its registry id; the API validates it is `audit_readonly` (fail-closed
  otherwise). No single hardcoded terminal.
- No pagination/filtering on list endpoints in v1 (single-user, small local DB).
- `BaselineRepository.approve()` stays out of the API in 8a (human-gated).
- Q3 (SQLite lifecycle), Q4 (evidence response-model shape), Q5 (entrypoint)
  remain genuine design-phase decisions.

## Stacked PR Breakdown (~2 PRs, stacked-to-main)

- **PR1**: `rtb.api` core app + `list_*` repo methods + campaign/candidate/
  evidence read endpoints + structural test + deps.
- **PR2**: approved-package + audit-result read endpoints + `POST` audit
  execution (MT5 lifecycle) + serving entrypoint + docs.

## Success Criteria

- [ ] All read endpoints return stored data via new `list_*` methods; tests via `TestClient`.
- [ ] Audit execution endpoint runs `run_audit()` against an `audit_readonly` terminal and fails closed when unavailable.
- [ ] Structural scan test covers `rtb.api` and proves it never imports `rtb.tester`; full `pytest` suite green.
- [ ] Server binds `127.0.0.1` only; decision documented.

## Follow-up (not in 8a)

Checked-in `CLAUDE.md` still says Python 3.12/3.13; the settled pin is 3.14
(`.python-version`, `pyproject.toml`). Stale-doc housekeeping item — do not
bundle into 8a.
