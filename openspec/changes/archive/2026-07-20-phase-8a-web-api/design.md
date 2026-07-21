# Design: Phase 8a — Minimal FastAPI Web API

## Technical Approach

New `backend/src/rtb/api/` package: a FastAPI app factory over the existing
repos, plus one audit-execution endpoint that opens a per-request MT5
connection via the existing `MT5Connection`/`ReadOnlyMT5Proxy`. Purely
additive; no schema change; `rtb.api` never imports `rtb.tester`, `rtb.mcp`,
or `rtb.permissions`.

## Architecture Decisions

| Decision | Choice | Rejected | Rationale |
|---|---|---|---|
| Module layout | `api/__init__.py`, `app.py` (factory + `ApiSettings` + exception handlers), `deps.py` (DI), `models.py` (pydantic), `routes/campaigns.py` (PR1), `routes/packages.py` + `routes/audits.py` (PR2), `__main__.py` (PR2) | Single-file app | Matches 2-PR split; DI keeps handlers testable |
| DI of infra | `ApiSettings(db_path, registry_path, mt5_api_factory)` stored on `app.state`; `mt5_api_factory: Callable[[], MT5API]` defaults to lazy `import MetaTrader5` | Import `MetaTrader5` at module top | Mirrors `mt5client`'s DI convention; tests inject `FakeMT5` |
| SQLite lifecycle | Per-request connection: `deps.get_conn` generator yields `rtb.storage.db.connect(settings.db_path)`, closes in `finally`. Sync `def` handlers (threadpool) | App-lifespan shared connection | `sqlite3` connections are thread-bound; a shared one needs locking across FastAPI's threadpool for zero benefit. WAL = concurrent readers; `connect()`'s migration step is an idempotent version check. Audit write path passes the SAME per-request conn into `run_audit()`, whose `record()` already owns `transaction()` atomicity |
| MT5 lifecycle | Per-request connect-on-demand; mode validated BEFORE connect; `disconnect()` in `finally`; no pooling | Long-lived connection holder | Proposal-locked; fail-closed, no stale state |
| Terminal registry | `deps.get_registry` reloads `load_registry(settings.registry_path)` per audit request | Load once at startup | YAML is tiny; per-request reload keeps the derived `installed` flag fresh (fail-closed) |
| Evidence shape (Q4) | Typed envelope per record (ids, `passed`, scalar metrics, timestamps) with `*_json` columns decoded to `dict[str, Any]` fields | Fully-typed nested models; raw JSON strings | Nested schemas are canonically owned by domain models — retyping duplicates and drifts; raw strings force client double-decode |
| Entrypoint (Q5) | `python -m rtb.api` (`__main__.py`): argparse `--db`, `--registry`, `--port` (default 8000); host is a hardcoded `_LOOPBACK_HOST = "127.0.0.1"` constant, NOT a CLI flag | `--host` flag; console script | Loopback-only is a locked decision — making it non-configurable enforces it structurally |
| Deps | `fastapi>=0.115`, `uvicorn>=0.35` (plain) to `[project.dependencies]`; `httpx>=0.27` to `[dev]` | `uvicorn[standard]`; rely on `mcp`'s transitive httpx | `[standard]` pulls uvloop (non-Windows); TestClient needs httpx declared, not inherited |

## Audit Execution Flow (`POST /audits/run`)

Request: `{terminal_id, candidate_id, window_start_utc, window_end_utc}`.

    validate terminal_id via registry.get()        → KeyError → 404
    terminal.mode != Mode.AUDIT_READONLY           → 403 (research/unknown refused)
    MT5Connection(api=mt5_api_factory(),
      cfg=TerminalConnectionConfig(path=terminal.path,
          installed=terminal.installed, portable=False)).connect()
                                                   → TerminalNotInstalledError/
                                                     TerminalConnectFailedError → 503
    try: run_audit(conn, connection, candidate_id=..., terminal_id=...,
                   window_start_utc=..., window_end_utc=...,
                   now_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    finally: connection.disconnect()

`portable=False`: demo/real audit terminals are standard installs (per
phase-4c decision); document in code.

## HTTP Error Taxonomy

| Condition | Status |
|---|---|
| Persisted verdict PASS/FAIL/**BLOCKED** (incl. invalid window bounds — `run_audit()` persists BLOCKED) | 200 + `AuditResultResponse` |
| Unknown `terminal_id`; `ApprovedPackageNotFoundError`; unknown campaign/candidate/package id on reads | 404 |
| Terminal mode not `audit_readonly` | 403 |
| `TerminalNotInstalledError` / `TerminalConnectFailedError` | 503 |
| `AccountInfoUnavailableError` (unreadable/unmappable account) | 502 |
| Malformed request body | 422 (FastAPI) |

Domain exceptions map via `app.py` exception handlers returning
`{"detail": str, "error": ClassName}`.

## Read Endpoints (no pagination; `approve()` not exposed)

`GET /campaigns`, `GET /campaigns/{campaign_id}`,
`GET /campaigns/{campaign_id}/candidates`,
`GET /candidates/{candidate_id}` (detail + OOS/WF/sensitivity/MC evidence),
`GET /approved-packages`, `GET /approved-packages/{id}/audits`,
`GET /audit-results`.

## New Repo Methods (SELECT-only, no schema change)

| Method | SQL |
|---|---|
| `CampaignRepository.list_all() -> tuple[Campaign, ...]` | `SELECT {_CAMPAIGN_COLUMNS} FROM campaigns ORDER BY id ASC` |
| `CandidateRepository.list_for_campaign(campaign_id: int) -> tuple[Candidate, ...]` | `... WHERE campaign_id = ? ORDER BY id ASC` |
| `ApprovedPackageRepository.list_all() -> tuple[ApprovedPackageRecord, ...]` | `... ORDER BY id ASC` |
| `AuditResultRepository.list_all() -> tuple[AuditResult, ...]` | `... ORDER BY id ASC` |

All reuse the existing module-level column tuples and `_row_to_*` mappers
(deterministic `id ASC` ordering, matching `list_for_package`).

## File Changes

| File | Action |
|---|---|
| `backend/src/rtb/api/{__init__,app,deps,models}.py`, `api/routes/campaigns.py` | Create (PR1) |
| `backend/src/rtb/api/routes/{packages,audits}.py`, `api/__main__.py` | Create (PR2) |
| `backend/src/rtb/storage/{repositories,campaigns,audits}.py` | Modify — `list_*` (PR1) |
| `backend/tests/test_permissions.py` | Modify — `TestApiModuleCoveredByStructuralScan` (PR1) |
| `backend/tests/test_api_read.py`, `test_storage_lists.py` | Create (PR1) |
| `backend/tests/test_api_audit.py` | Create (PR2) |
| `pyproject.toml` | Modify — deps (PR1) |

## Testing Strategy

| Layer | Approach |
|---|---|
| Repo `list_*` | In-memory `db.connect(":memory:")`, seed via existing repos, assert ordering/shape |
| Read endpoints | `TestClient(create_app(ApiSettings(db_path=tmp_path/"rtb.db", ...)))`; seed the file DB first (per-request lifecycle forbids `:memory:`) |
| Audit endpoint | `ApiSettings(mt5_api_factory=lambda: fake_mt5)` reusing conftest `FakeMT5` + `test_audit_runner`'s date-aware deal fixtures; tmp registry YAML with `audit_readonly` (existing path → `installed=True`) and `research` entries; assert 200-BLOCKED, 403, 404, 503 paths and that `disconnect()` ran (FakeMT5 `shutdown` recorded) |
| Structural | Mirror `TestAuditModuleCoveredByStructuralScan`: `rtb/api/` files in `_scan_target_py_files` set; no forbidden MT5 symbols; no new `Capability` member; regex assert no `import rtb.tester` / `from rtb.tester` (nor `rtb.mcp`, `rtb.permissions`) anywhere under `rtb/api/` |

## Threat Matrix

N/A — no shell, subprocess, VCS/PR automation, or executable-file
classification boundary. `rtb.api` structurally excludes the sole subprocess
surface (`rtb.tester`) via the scan test above; network exposure is bounded by
the hardcoded loopback host.

## Safety

8a adds zero trade surface: only `run_audit()`'s existing write-once
`audit_results` row is written; all MT5 access goes through
`ReadOnlyMT5Proxy`'s allowlist; the `rglob` source scan auto-covers `rtb/api/`
and stays green; `Capability` enum untouched.

## Migration / Rollout

No migration. Rollback = revert PRs, drop two deps.

## Open Questions

None — Q1–Q5 resolved above or by proposal pre-resolutions.
