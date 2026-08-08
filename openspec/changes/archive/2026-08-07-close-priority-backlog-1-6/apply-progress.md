# Apply Progress: Close Priority Backlog 1–6

**Mode**: Standard
**Delivery**: auto-chain / feature-branch-chain
**Apply status**: focused remediation complete after failed independent evidence revision `sha256:89c9925fcee45b978929330f3a22b10ccc5f86f7fd8e95914d101cda119784ba`; independent re-verification and parent-orchestrated Judgment Day remain post-apply gates.

## Completed Tasks

- [x] 1.1 RED: atomic failure/reuse, OOS crash-resume, closed-campaign zero-launch coverage.
- [x] 1.2 GREEN: atomic candidate-stage provenance, OOS evidence reuse, and dispatch preflights (`49e800f7`).
- [x] 1.3 RED: omitted/moved tick source and invalid-window zero-launch/state-preservation coverage; identical source remains single-pinned.
- [x] 1.4 GREEN: required declared `tick_pin_terminal_dir` at the public driver and CLI composition boundary (`7d517779`).
- [x] 2.1 RED: metric/context conflict and missing-only sensitivity retry coverage.
- [x] 2.2 GREEN: contextual `sensitivity:{index}` bindings, context-aware run hashes, canonical metric reload, and resume callbacks.
- [x] 2.3 REFACTOR: centralized persisted-point validation and documented the gated `backtest_id` contract (`b6a6a8e0`).
- [x] 3.1 RED: live-copy lineage/tamper, incomplete PK/UNIQUE rowid guard, planted -1/0 denial, and active-transaction fail-fast coverage.
- [x] 3.2 GREEN: migration 028 derives all vulnerable guards from the live audit contract, qualifies only rowid arms, and attests superseding results.
- [x] 3.3 VERIFY: fresh/v26/blessed replay, rollback restoration, ledger/tamper attestation, rowid audits, and runtime database-copy upgrades (`6da02d63`).
- [x] 4.1 RED: drawdown isolation/lower-context/non-finite coverage plus MCP responsiveness, per-server serialization, envelope, and exception parity.
- [x] 4.2 GREEN: finite `prior_peak_balance`, audit pre-window peak wiring, worker-thread SDK dispatch, and per-server terminal/SQLite serialization (`2b881bfc`).
- [x] 5.1 CLOSURE: removed owned pytest/React warning causes without suppression and aligned schema v28, architecture, roadmap, OpenSpec status, and affected module contracts (`e8fc78b1`).
- [x] 5.2 PREVERIFY: full backend/frontend verification, fresh/current/copy attestation, migration replay, and rowid audits passed; independent `sdd-verify` and parent-orchestrated Judgment Day remain post-apply gates.
- [x] 6.1 REMEDIATE C1: migration 029 derives guarded INTEGER PRIMARY KEY and every UNIQUE identity, repairs missing arms, and refuses unrepairable expression identities before schema/version/ledger mutation.
- [x] 6.2 REMEDIATE C2: architecture documentation distinguishes MT5-returned reconstructed history from unavailable, unknowable history; a lightweight contract test pins the boundary.
- [x] 6.3 REVERIFY-READY: focused/storage-wide tests, Ruff, and the v29 runtime harness pass with frozen failed-verification evidence preserved.

## Work Unit Evidence

| Unit | Focused tests | Runtime harness | Rollback boundary |
|---|---|---|---|
| 1 — provenance/dispatch | `pytest backend/tests/test_storage_ingest.py backend/tests/test_orchestrator_driver.py -q` → 70 passed | OOS crash-after-ingest resume → one OOS dispatch | Revert `49e800f7` |
| 2 — sensitivity evidence | `pytest backend/tests/test_storage_ingest.py backend/tests/test_sensitivity_models.py backend/tests/test_sensitivity_runner.py backend/tests/test_sensitivity_gate.py backend/tests/test_orchestrator_driver.py backend/tests/test_storage_schema_migration_{019,024,025,026,027}.py -q` → 308 passed, 3 pre-existing collection warnings | Partial-grid resume + v26→v27 attested upgrade → 2 passed; retry dispatched only three missing points | Revert `b6a6a8e0`; removes migration 027 context columns, sensitivity callbacks/validation, and their fixtures without reverting Unit 1 |
| 3 — mandatory tick source | `pytest backend/tests/test_orchestrator_driver.py backend/tests/test_orchestrator_launcher.py -q` → 115 passed, 2 pre-existing collection warnings | Real `python -m rtb.orchestrator` invocation without `--tick-pin-terminal-dir` → exit 2 and `DB_CREATED=False` | Revert `7d517779`; restores optional driver/CLI source and removes the deterministic tick fixture/call-site wiring without reverting Units 1–2 |
| 4 — storage integrity | `pytest backend/tests/test_storage_schema_migration_019.py backend/tests/test_storage_schema_migration_028.py backend/tests/test_storage_rowid_audit.py backend/tests/test_storage_attestation.py -q` → 88 passed; storage-wide `test_storage*.py` → 923 passed, 3 pre-existing collection warnings | Read-only copies of `research.db` v26 and `backend/var/rtb.db` v20 upgraded to v28: attestation verified, rowid clean, 0 vulnerable/20 immune, planted -1 plus legitimate insert succeeded; originals stayed unchanged | Revert `6da02d63`; removes migration 028, derived audit/repair contract, blessed-current checkpointing, and task reconciliation without reverting Units 1–3. Databases already migrated to v28 require restoration from the pre-migration backup; schema downgrade is forbidden |
| 5 — drawdown/nonblocking MCP | `pytest backend/tests/test_analytics_deals.py backend/tests/test_audit_runner.py backend/tests/test_mcp_server.py -q` → 102 passed, 1 gated live test deselected; related DB/launcher set → 191 passed, 1 deselected | Real SDK request-handler harness → event loop responsive=true, same-server max active=1, different-server max active=2, serialized SQLite counts={1,2} | Revert `2b881bfc`; removes prior-peak context, audit wiring, SDK worker dispatch/serialization, MCP-specific cross-thread SQLite opening, and tests without reverting Units 1–4 |
| 6 — warnings/docs cleanup | 16 warning-owner backend files → 339 passed, 1 deselected; full collection → 5454 collected / 8 deselected with zero local collection warnings; frontend Vitest → 330 passed with zero React act warnings; Ruff clean; build green | N/A — test ownership and documentation only; no product runtime boundary changed | Revert `e8fc78b1`; restores test aliases/pending mock and pre-v28/outdated docs without reverting Units 1–5 |
| 6 — apply/preverification handoff | `.venv/Scripts/python.exe -m pytest -q` → 5446 passed, 8 deselected, 1597 upstream-only warnings; Ruff → clean; frontend Vitest → 29 files/330 tests passed; frontend build → green | Fresh v28 plus read-only current v20/v26 databases and backup copies upgraded to v28 all attested and rowid-clean; original database and WAL/SHM hashes unchanged | Revert this task/apply-progress/config handoff commit only; implementation commits and their evidence remain intact |
| Remediation — C1/C2 | Focused storage/docs → 94 passed; storage-wide → 928 passed; Ruff → clean | Fresh v29 and copied live databases → attested with zero missing identities; deliberately incomplete UNIQUE arm repaired and enforced; expression identity refused at v28 with unchanged schema and zero v29 ledger rows; originals byte-identical | Revert the remediation commit; restores schema v28 behavior and pre-remediation docs/tasks while preserving the frozen failed verifier report |

## Final Apply Verification

- Backend: `.venv/Scripts/python.exe -m pytest -q` → **5446 passed, 8 deselected, 1597 warnings in 138.69s**. Warnings are dependency-owned: FastAPI/Starlette `httpx` transition plus MLflow `codecs.open()` deprecations.
- Lint: `.venv/Scripts/python.exe -m ruff check backend/src backend/tests` → **All checks passed**.
- Frontend: `npm test` → **29 files, 330 tests passed** with no React `act` warning; `npm run build` → **green**.
- Build artifacts: `dist/index.html` SHA-256 `80084f0d1b1f7538f8f993b05907e3d25dda23eedca3e2061fc057fd95eaa4d7`; `dist/assets/index-oGiLxTQK.js` SHA-256 `2e15ff35a69e70d6c3e8f303304689c92e5a9253d93b4dbb3706efa145c6ded2`.
- Fresh database: v28, attestation `verified`, rowid `clean`, canonical schema SHA-256 `0e733a2a409e3de5fe52d07bf7cf46d9ed09fe91f62497fb452d17bcc15e8312`, database SHA-256 `c7f7e0e78d36b8d94fb90c098525ca76e68fd2c0e49d3a1640e945d1519d8c1e`.
- `research.db`: read-only v26 attestation `verified`, rowid `clean`; backup upgraded to v28, attestation `verified`, rowid `clean`, SHA-256 `d3529d20b43b1b3df2c1cfdfae95d9415d3eb215d446741ae16b26269666f61b`.
- `backend/var/rtb.db`: read-only v20 attestation `verified`, rowid `clean`; backup upgraded to v28, attestation `verified`, rowid `clean`, SHA-256 `4494ad9294ac068393b1d362ea8126652a5130b5f109f8a8f0ada20cb21a8364`.
- Original database plus WAL/SHM snapshots were byte-identical before and after the harness. Main database SHA-256 values stayed `research.db=7fe725c3d3f731cadec8ab6187d57376ca7d4829b8375c2b8d8fd821fb1ff6d7` and `backend/var/rtb.db=e758e5bdb4a11a8db69b3966480ba8404d466fe5543f39dd215c14e53ee4720c`.

The first ad-hoc harness attempt exposed a harness-only cleanup mistake: Python's
`sqlite3.Connection` context manager commits or rolls back but does not close the
connection. The successful rerun used `contextlib.closing`; no product code or
original database was changed.

## Focused Remediation Verification

- Focused storage/docs: **94 passed in 7.01s**; output SHA-256 `0e38d1cd2103bdedaa502b6d922c8ca7923d0ceec998bfaf2dccfe935149dcb9`.
- Storage-wide: **928 passed in 40.26s**; output SHA-256 `5c0b6d8c3bf923223ea2f8e32830adc4481e2531b9168d8553ecc51ad7e34247`.
- Ruff: **All checks passed**; output SHA-256 `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18`.
- Runtime: fresh/copy upgrades reached v29 with complete guarded identities; the incomplete UNIQUE arm was repaired and enforced; an expression identity failed before schema/version/ledger mutation; original databases remained byte-identical. Output SHA-256 `081b27d64b6690d81ed58f64de88a639a53090de0f2c3966008e2ddcd8aef8f6`.

```json
{"schema":"gentle-ai.remediation-result/v1","lineage_id":"sdd-close-priority-backlog-1-6","generation":1,"fix_batch":1,"failed_evidence_revision":"sha256:89c9925fcee45b978929330f3a22b10ccc5f86f7fd8e95914d101cda119784ba","status":"success","critical_findings_resolved":["C1","C2"],"evidence_revision":"sha256:009c9f1649569b9b3c37532fed51e20194a6191f43d1530cb5ed82cf7844ca42"}
```
```json
{"schema":"gentle-ai.remediation-evidence/v1","lineage_id":"sdd-close-priority-backlog-1-6","generation":1,"fix_batch":1,"failed_evidence_revision":"sha256:89c9925fcee45b978929330f3a22b10ccc5f86f7fd8e95914d101cda119784ba","evidence_revision":"sha256:009c9f1649569b9b3c37532fed51e20194a6191f43d1530cb5ed82cf7844ca42","preimage":"remediation-evidence/preimage.txt","focused":{"exit":0,"passed":94},"storage_wide":{"exit":0,"passed":928},"ruff":{"exit":0},"runtime_harness":{"exit":0,"latest_schema":29,"missing_identities":0,"originals_unchanged":true}}
```

## Post-Apply Gates

- Independent `sdd-verify` must re-validate the implementation against proposal, specs, design, tasks, and this remediation evidence.
- The parent orchestrator must launch Judgment Day after `sdd-verify`; `sdd-apply` neither launches nor adjudicates that review.
