# Tasks: Phase 8a — API Hardening

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~230-260 |
| 400-line budget risk | Low |
| Chained PRs recommended | No |
| Suggested split | Single PR |
| Delivery strategy | auto-chain |
| Chain strategy | stacked-to-main |

Decision needed before apply: No
Chained PRs recommended: No
Chain strategy: stacked-to-main
400-line budget risk: Low

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| 1 | All 4 hardening decisions (window move, TrustedHost, error hygiene, logging) | PR 1 | `./.venv/Scripts/python.exe -m pytest backend/tests/test_audit_window.py backend/tests/test_api_read.py backend/tests/test_api_audit.py -q` | N/A — no MT5 terminal, subprocess, or VCS integration touched; pure FastAPI/stdlib change | Revert single commit; no schema/migration involved |

## Phase 1: Foundation — `rtb.audit.window` module

- [x] 1.1 RED: create `backend/tests/test_audit_window.py` — assert canonical UTC accepted; naive / non-UTC-offset / sub-second rejected; `InvalidWindowBoundError` is a `ValueError`; source-text scan asserts `models.py` contains neither `rtb.audit.runner` nor `_parse_canonical_utc`.
- [x] 1.2 GREEN: create `backend/src/rtb/audit/window.py` — verbatim move of `_CANONICAL_UTC_FORMAT`, `_InvalidWindowBoundError`, `_parse_canonical_utc` under public names (`CANONICAL_UTC_FORMAT`, `InvalidWindowBoundError`, `parse_canonical_utc`), `__all__` set, bodies untouched.
- [x] 1.3 Update `backend/src/rtb/audit/runner.py` — delete the moved definitions; add aliased import (`as _CANONICAL_UTC_FORMAT`, `as _InvalidWindowBoundError`, `as _parse_canonical_utc`) from `rtb.audit.window` so lines 313-316/366/410 and `_render_canonical_utc` need zero edits.
- [x] 1.4 Update `backend/src/rtb/api/models.py` — import `InvalidWindowBoundError`, `parse_canonical_utc` from `rtb.audit.window`; remove the `rtb.audit.runner` import; update the validator and its docstring to reference the public names.
- [x] 1.5 Verify: `pytest backend/tests/test_audit_window.py -q` — parity and structural-scan assertions pass.

## Phase 2: Host-header hardening

- [x] 2.1 RED: add `TestHostHeaderHardening` to `backend/tests/test_api_read.py` — non-loopback `Host` → 400; `127.0.0.1:8000` and `localhost` → 200.
- [x] 2.2 Update the 3 `TestClient` construction sites to `base_url="http://127.0.0.1"`: `test_api_read.py:92` (`client` fixture), `:309` (`empty_client`), `test_api_audit.py:74` (`_client`).
- [x] 2.3 GREEN: in `backend/src/rtb/api/app.py` `create_app()`, immediately after `app.state.settings = settings`, add `TrustedHostMiddleware(allowed_hosts=["127.0.0.1", "localhost"], www_redirect=False)`.
- [x] 2.4 Verify: `pytest backend/tests/test_api_read.py backend/tests/test_api_audit.py -q` — host tests pass; no regression from the `base_url` change.

## Phase 3: Error-detail hygiene + server-side logging

- [x] 3.1 RED: in `backend/tests/test_api_audit.py` — 503 body is the generic string with no registry-path substring; 502 generic via `FakeMT5.account_info() -> None`; 403 detail stays descriptive.
- [x] 3.2 RED: add `caplog`-based test in `backend/tests/test_api_audit.py` — ERROR record for 5xx carrying exception type + full message; WARNING record for 4xx.
- [x] 3.3 GREEN: in `backend/src/rtb/api/app.py` add `logger = logging.getLogger("rtb.api")`; extend `_json_error_handler` with `public_detail: str | None = None`, logging `logger.error`/`logger.warning` by status class, and body `detail = public_detail if public_detail is not None else str(exc)`.
- [x] 3.4 GREEN: wire `public_detail` per handler registration — 503 (`TerminalNotInstalledError`/`TerminalConnectFailedError`) → `"audit terminal unavailable"`; 502 (`AccountInfoUnavailableError`) → `"audit account information unavailable"`; 404/403/422 unchanged (no `public_detail`).
- [x] 3.5 Verify: `pytest backend/tests/test_api_audit.py -q` — generic 5xx bodies, log records, and unchanged 4xx all green.

## Phase 4: Non-goal note + closing checklist

- [x] 4.1 Non-goal (no code change): pagination/filtering on list endpoints stays explicitly deferred (single-user local v1, small DB) — confirm no such change was introduced.
- [x] 4.2 Closing checklist before merge:
  - [x] Full suite green: `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q` (1300 passed, 1 deselected)
  - [x] `ruff` clean
  - [x] No schema change (001-009 byte-identical)
  - [x] Safety scan green (no `order_send`/`order_check`/`order_calc_*`/`Buy(`/`Sell(` anywhere under `backend/src/rtb/`)
  - [x] Changed-line count recorded and confirmed under 400 (additions + deletions): ~243 lines across modified tracked files (182 insertions + 61 deletions) plus 2 new files (~105 lines) — well under 400
