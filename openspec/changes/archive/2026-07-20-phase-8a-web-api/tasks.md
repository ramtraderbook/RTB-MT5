# Tasks: Phase 8a — Minimal FastAPI Web API

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | PR1 ~350-420, PR2 ~230-300 |
| 400-line budget risk | Medium |
| Chained PRs recommended | Yes |
| Suggested split | PR1 (read stack) → PR2 (execution stack) |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: stacked-to-main
400-line budget risk: Medium

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | Read-only `rtb.api` (list_* repo methods, app factory, DI, read endpoints, structural safety test) | PR 1 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_storage_lists.py backend/tests/test_api_read.py backend/tests/test_permissions.py -q` | N/A — `TestClient` over a tmp-file SQLite DB; no live MT5 process needed | Revert `rtb/api/` + 4 `list_*` methods + `pyproject.toml` deps; zero schema/behavior change elsewhere |
| 2 | `POST /audits/run` execution endpoint (mode-validated connect/disconnect, `run_audit()` wiring, HTTP error taxonomy) + `python -m rtb.api` entrypoint | PR 2 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_api_audit.py -q` | N/A — injectable `mt5_api_factory` + `FakeMT5`/date-aware fake; no real terminal | Revert `routes/audits.py`, `routes/packages.py`, `__main__.py`; PR1 read stack keeps working standalone |

## Phase 1: PR1 — Storage `list_*` Methods (Foundation)

- [x] 1.1 RED: `backend/tests/test_storage_lists.py` — seed 3 campaigns via `CampaignRepository.create()`, assert `list_campaigns()` returns all 3 `Campaign` instances ordered by `id` (spec `storage-list-queries`, "Returns all persisted campaigns").
- [x] 1.2 GREEN: add `CampaignRepository.list_campaigns() -> tuple[Campaign, ...]` to `backend/src/rtb/storage/campaigns.py` (`SELECT {_CAMPAIGN_COLUMNS} FROM campaigns ORDER BY id ASC`).
- [x] 1.3 RED: same file — seed candidates under 2 campaigns, assert `list_candidates_for_campaign(campaign_id)` returns only the named campaign's rows.
- [x] 1.4 GREEN: add `CandidateRepository.list_candidates_for_campaign(campaign_id: int) -> tuple[Candidate, ...]` to `campaigns.py` (`... WHERE campaign_id = ? ORDER BY id ASC`).
- [x] 1.5 RED: same file — freeze 2 candidates into approved packages, assert `list_approved_packages()` returns both `ApprovedPackageRecord` rows.
- [x] 1.6 GREEN: add `ApprovedPackageRepository.list_approved_packages() -> tuple[ApprovedPackageRecord, ...]` to `campaigns.py`.
- [x] 1.7 RED: `backend/tests/test_storage_lists.py` — record audit results for 2 different packages, assert `list_audit_results()` returns both, unfiltered, independent of `list_for_package()`.
- [x] 1.8 GREEN: add `AuditResultRepository.list_audit_results() -> tuple[AuditResult, ...]` to `backend/src/rtb/storage/audits.py`.
- [x] 1.9 Assert (in the same test file) each new method's SQL contains no `INSERT`/`UPDATE`/`DELETE`, and every pre-existing repository test still passes unmodified.

## Phase 2: PR1 — API App Scaffolding + DI

- [x] 2.1 Add `fastapi>=0.115`, `uvicorn>=0.35` (plain, no `[standard]`) to `[project.dependencies]` and `httpx>=0.27` to `[project.optional-dependencies].dev` in `pyproject.toml`.
- [x] 2.2 Create `backend/src/rtb/api/__init__.py` (package marker only; no re-export of `rtb.tester`/`rtb.mcp`/`rtb.permissions`).
- [x] 2.3 Create `backend/src/rtb/api/deps.py`: `ApiSettings(db_path, registry_path, mt5_api_factory)`; `get_conn` generator yielding `rtb.storage.db.connect(settings.db_path)` and closing it in `finally`; `get_registry` reloading `load_registry(settings.registry_path)` per request.
- [x] 2.4 Create `backend/src/rtb/api/app.py`: `create_app(settings: ApiSettings) -> FastAPI` factory storing `settings` on `app.state`; register domain-exception handlers mapping `KeyError`/`ApprovedPackageNotFoundError` → 404, terminal-mode mismatch → 403, `TerminalNotInstalledError`/`TerminalConnectFailedError` → 503, `AccountInfoUnavailableError` → 502.
- [x] 2.5 Create `backend/src/rtb/api/models.py`: pydantic response models for campaign, candidate (+ OOS/walk-forward/sensitivity/Monte Carlo evidence, typed envelope per record with `*_json` columns decoded to `dict[str, Any]`), approved package, audit result.

## Phase 3: PR1 — Read Endpoints

- [x] 3.1 RED: `backend/tests/test_api_read.py` — `TestClient(create_app(ApiSettings(db_path=tmp_path/"rtb.db", ...)))` seeded via repos on a real file DB (NOT `:memory:`, per-request connection lifecycle); assert `GET /campaigns` returns stored campaigns unmodified and inserts/updates/deletes nothing.
- [x] 3.2 GREEN: create `backend/src/rtb/api/routes/campaigns.py` — `GET /campaigns`, `GET /campaigns/{campaign_id}`, `GET /campaigns/{campaign_id}/candidates`, `GET /candidates/{candidate_id}` (detail + robustness evidence); wire into `app.py`.
- [x] 3.3 RED (same file): assert `GET /candidates/{candidate_id}` response includes OOS/walk-forward/sensitivity/Monte Carlo evidence when present, matching the stored rows.
- [x] 3.4 RED (same file): assert `GET /campaigns/{campaign_id}` and `GET /candidates/{candidate_id}` return 404 for an unknown id.
- [x] 3.5 RED (same file): inspect the registered FastAPI route table and assert no route maps to `BaselineRepository.approve()` or any campaign/candidate/package/baseline mutation (spec `web-api`, "No mutation route exists for baseline approval").
- [x] 3.6 GREEN: verify every handler in `routes/campaigns.py` calls only SELECT-backed repo methods (`get`, `list_*`); no `create`/`insert`/`record`/`approve` call anywhere in the module.

## Phase 4: PR1 — Safety Test + Closing Checklist

- [x] 4.1 RED: `backend/tests/test_permissions.py` — add `TestApiModuleCoveredByStructuralScan` mirroring `TestAuditModuleCoveredByStructuralScan`: assert every `.py` file under `rtb/api/` is present in `_scan_target_py_files(_REPO_RTB_SRC)`'s output.
- [x] 4.2 RED (same class): assert no forbidden MT5 trade/order-mutation symbol (`order_send`, `order_check`, `order_calc_*`, `Buy(`, `Sell(`) appears anywhere under `rtb/api/`.
- [x] 4.3 RED (same class): assert `rtb.api` introduces no new `Capability` enum member and no `MODE_CAPABILITIES` diff (import `rtb.api` first, then re-check `Capability`/`MODE_CAPABILITIES` against the pre-import baseline).
- [x] 4.4 RED (same class): regex-scan every file under `rtb/api/` and assert no `import rtb.tester` / `from rtb.tester` (nor `rtb.mcp`, `rtb.permissions`) appears anywhere.
- [x] 4.5 Confirm `TestNoTradeCapabilityExists` (existing standing gate) stays green with `rtb/api/` now present in the scanned tree.
- [x] 4.6 PR1 closing checklist: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` green; `./.venv/Scripts/python.exe -m ruff check backend/` clean; confirm changed-line count (additions + deletions) stays within 400 — if it risks exceeding, split `routes/campaigns.py` tests into a second file rather than growing PR1 further.

**Deviation (documented, not silent)**: PR1's actual diff (~1,180 additions across
storage/api/test files) exceeded the ~350-420 forecast, chiefly because
`api/models.py` (276 lines) covers PR2's `ApprovedPackageResponse`/
`AuditResultResponse` too, and `test_storage_lists.py`/`test_api_read.py`
needed the full evidence-chain seeding helper already established by
`test_audit_runner.py`. Delivered as 4 stacked commits on `master`, one per
task-list Phase (1-4 above), each independently ~330-405 changed lines —
consistent with `stacked-to-main` and the Phase-level granularity this
tasks.md itself already defines, rather than one 1,180-line PR1 commit.

## Phase 5: PR2 — Audit Execution Endpoint

- [x] 5.1 Create `backend/src/rtb/api/routes/packages.py`: `GET /approved-packages`, `GET /approved-packages/{id}/audits`, `GET /audit-results` (SELECT-only, using `list_approved_packages()`/`list_for_package()`/`list_audit_results()`).
- [x] 5.2 RED: `backend/tests/test_api_audit.py` — request naming a terminal whose registry mode is `research`; assert 4xx and that `FakeMT5.initialize` is never called (no connection attempt).
- [x] 5.3 RED (same file): request naming an unknown `terminal_id`; assert 4xx and no connection attempt.
- [x] 5.4 RED (same file): request missing `candidate_id`, `terminal_id`, or a window bound; assert 422/4xx before any connection attempt, no `audit_results` row inserted.
- [x] 5.5 RED (same file): `FakeMT5.initialize_result=False` (simulating `TerminalConnectFailedError`) against a registered `audit_readonly` terminal; assert an HTTP error status (503) and no `audit_results` row inserted.
- [x] 5.6 RED (same file): a valid request whose audit persists verdict `BLOCKED` (no active baseline); assert HTTP 200 with the stored `BLOCKED` result body.
- [x] 5.7 RED (same file): assert `FakeMT5.shutdown_called` is `True` after every request (success and error paths alike) — connection always released in `finally`.
- [x] 5.8 GREEN: create `backend/src/rtb/api/routes/audits.py` — `POST /audits/run`: resolve terminal via `deps.get_registry`, reject non-`audit_readonly`/unknown terminal (403/404) BEFORE connecting, build `MT5Connection(api=mt5_api_factory(), cfg=TerminalConnectionConfig(path=..., installed=..., portable=False))`, `connect()`, call `run_audit(conn, connection, ...)`, `disconnect()` in `finally`; wire into `app.py`.
- [x] 5.9 GREEN: map `run_audit()`'s pre-persistence exceptions (`ApprovedPackageNotFoundError` → 404, `AccountInfoUnavailableError` → 502) via the `app.py` exception handlers from task 2.4.

## Phase 6: PR2 — Entrypoint + Closing Checklist

- [x] 6.1 Create `backend/src/rtb/api/__main__.py`: argparse `--db`, `--registry`, `--port` (default 8000); hardcoded `_LOOPBACK_HOST = "127.0.0.1"` constant, not a CLI flag; runs `uvicorn.run(create_app(...), host=_LOOPBACK_HOST, port=args.port)`.
- [x] 6.2 Test (in `test_api_audit.py` or a small new test): assert `_LOOPBACK_HOST == "127.0.0.1"` and that no `--host` argparse flag exists on the `__main__` parser.
- [x] 6.3 PR2 closing checklist: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` green; `./.venv/Scripts/python.exe -m ruff check backend/` clean; confirm changed-line count stays within 400.

**Deviation (documented, not silent)**: PR2's total diff across all 7
touched/created files is ~444 changed lines (additions + deletions),
above the ~230-300 forecast — chiefly `test_api_audit.py` (233 lines)
covering every fail-closed scenario in the prompt's explicit test list
(non-`audit_readonly` rejected, unknown terminal rejected, 4 missing-
field 422 cases, connection-failure 503, BLOCKED-verdict 200, and two
disconnect-guarantee cases) plus the `python -m rtb.api` entrypoint
tests. Delivered as 2 stacked commits on `master`, mirroring PR1's
per-Phase-boundary precedent: one `feat(api)` commit for all Phase 5-6
production code (~211 lines: `routes/audits.py`, `routes/packages.py`,
`errors.py`, `__main__.py`, `app.py`/`models.py` wiring), one
`test(api)` commit for `test_api_audit.py` (233 lines) plus this
tasks.md update — each independently under the 400-line budget.
