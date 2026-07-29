# Tasks: Per-Campaign Tick-Data Pinning

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | Production ~340, tests ~470, docs ~40, total ~850 |
| 400-line budget risk | Exceeded, deliberately |
| Chained PRs recommended | No |
| Delivery strategy | single |
| Review authority | **Judgment Day** (blind dual review) |

Judgment Day, not a single lens: this adds a **schema migration**, it is a
**determinism/fidelity** surface (the whole point is deciding when two
measurements are comparable), and it exceeds 400 lines. Three independent
triggers for the high-risk tier. The applying model is excluded from the
judging panel.

Single unit, no chain: the snapshot primitive, the write-once table, and
the driver seam are one mechanism. Landing the primitive alone would ship
a hasher nobody calls — which is the state the item has been in since
Phase 1.

---

## 1. `rtb.tester.tickdata` — the snapshot primitive

- [x] 1.1 New file `backend/src/rtb/tester/tickdata.py`. Module docstring
      MUST state: (a) what MT5 keeps under `bases/` and which `Model`
      values read which cache; (b) that this is DETECTION, not
      prevention — the pin attests, it cannot stop the terminal from
      re-downloading (design.md § 6.3); (c) the over-inclusive coverage
      trade and both directions of it (design.md § 2.3), so nobody
      "optimises" the false positive away without re-deciding; (d) that
      the module spawns no process, imports no `MetaTrader5`, and carries
      no research-terminal executable literal.
- [x] 1.2 `TICK_DATASET_SNAPSHOT_VERSION = 1`, `TickDatasetEntry`,
      `TickDatasetSnapshot` — both `@dataclass(frozen=True, slots=True)`,
      fields exactly as design.md § 2.1.
- [x] 1.3 Typed errors: `TickDataError` base, `TickDataUnavailableError`,
      `TickDataTooLargeError`. Put them in `rtb/tester/errors.py`
      alongside the existing `ConfigError` if that file's existing
      hierarchy admits them; otherwise define them in `tickdata.py`.
      Follow whichever the file already does — do NOT introduce a second
      error-hierarchy convention inside `rtb.tester`.
- [x] 1.4 `snapshot_tick_dataset(terminal_dir, symbol)`: validate
      `symbol` is a non-empty `str`; require `terminal_dir` and
      `terminal_dir / "bases"` to be existing directories; walk `bases/`
      WITHOUT following symlinks; select every regular file whose
      immediate parent directory name `casefold()`-equals
      `symbol.casefold()`.
- [x] 1.5 Apply every fail-closed rule in design.md § 2.4, each as a
      REFUSAL with a message that names the offending path and the rule.
      The zero-match refusal gets its own comment explaining WHY it is
      load-bearing (an empty snapshot verifies nothing while reporting
      success).
- [x] 1.6 Hash each file streamed in 64 KiB chunks with a
      stat-before-read size bound, mirroring
      `rtb.campaign.manifest.hash_ea_source()`. Named caps:
      per-file 1 GiB, per-snapshot 16 GiB. Refuse, never truncate.
- [x] 1.7 Render `relative_path` as `path.relative_to(terminal_dir).
      as_posix()`; sort entries by `relative_path`.
- [x] 1.8 `canonical_tick_dataset_json()` — `json.dumps(payload,
      sort_keys=True, separators=(",", ":"), allow_nan=False)`, mirroring
      `canonical_manifest_json()`. Comment that no float exists anywhere
      in this document, which is why `sanitize_non_finite()` is
      deliberately NOT called.
- [x] 1.9 `tick_dataset_sha256(canonical_json)` — sha256 over
      `canonical_json.encode("utf-8")`, mirroring `package_sha256()`.
- [x] 1.10 Export from `rtb/tester/__init__.py` following that file's
      existing (lazy or eager) re-export convention exactly.

## 2. Migration 020 + repository

- [x] 2.1 `_MIGRATION_020_CAMPAIGN_TICK_DATASETS` in
      `backend/src/rtb/storage/schema.py`, DDL exactly as design.md § 3,
      with the usual heavy rationale header: why a new table and not
      `ALTER TABLE campaigns` (the version-19 additivity guard forbids
      it), why the key is `(campaign_id, symbol)` (§ 3.1), and what the
      three triggers protect.
- [x] 2.2 Every `RAISE(ABORT, ...)` uses ONE string literal, no `||`.
- [x] 2.3 Append `(20, _MIGRATION_020_CAMPAIGN_TICK_DATASETS)` to
      `MIGRATIONS`. Change NOTHING else in `schema.py`.
- [x] 2.4 `CampaignTickDatasetRecord` + `CampaignTickDatasetRepository`
      in `backend/src/rtb/storage/campaigns.py`, placed after
      `CampaignRobustnessConfigRepository`. `get(campaign_id, symbol)`,
      `_get_by_row_id()`, `put_once(...)` — shape copied from
      `CampaignRobustnessConfigRepository.put_once()` INCLUDING its
      TOCTOU `IntegrityError` re-read-and-compare branch and its
      local-import comment.
- [x] 2.5 Compare BOTH `snapshot_json` and `snapshot_sha256`; report
      which field(s) mismatched, as `_mismatched_fields()` does today.
- [x] 2.6 `TickDatasetMismatchError(CampaignError)` in
      `backend/src/rtb/campaign/errors.py` — class docstring, module
      docstring entry, and `__all__` entry (alphabetical), matching the
      existing density and cross-reference style.

## 3. Driver seam

- [x] 3.1 Add keyword-only `tick_pin_terminal_dir: Path | None = None` to
      `rtb.orchestrator.driver.run_candidate_pipeline()`.
- [x] 3.2 Wire it immediately AFTER the existing
      `CampaignRobustnessConfigRepository.put_once(...)` block, guarded by
      `if tick_pin_terminal_dir is not None:`. Use `binding.symbol`.
- [x] 3.3 Extend the function docstring: what the seam does, that `None`
      is byte-for-byte today's behaviour (the `tracking` decision-D2
      precedent), and residuals 1 and 2 from design.md § 6.
- [x] 3.4 Do not change any other driver behaviour, parameter order, or
      call sequence.

## 4. Tests

- [x] 4.1 `backend/tests/test_tester_tickdata.py` — build real temp
      terminal trees with real files. Cover: determinism across two
      snapshots; digest changes on a same-size one-byte edit; ordering
      independent of creation order; both cache layouts
      (`bases/<srv>/ticks/<SYM>/` and `bases/<srv>/history/<srv>/<SYM>/`)
      picked up by the one parent-name rule; case-insensitive symbol
      match; a sibling symbol's files excluded; every fail-closed rule in
      design.md § 2.4 asserted as a raise, with the empty-snapshot case
      called out by name.
- [x] 4.2 **Independent verification vector** (delivery gate): a test
      that pins a hardcoded SHA-256 literal for a fixed byte string and
      asserts the module's streamed chunked hasher reproduces it, AND
      that a one-shot `hashlib.sha256(data).hexdigest()` reproduces the
      same literal. Two independent paths to one hand-checkable constant;
      the literal must be computed outside the test, not by running the
      code under test.
- [x] 4.3 `backend/tests/test_storage_schema_migration_020.py`, copying
      the structure of `test_storage_schema_migration_019.py`:
      `_PRIOR_GOLDENS` covering 001-019 (carry 018's dict forward and add
      019's own golden — compute it once with `hashlib` against
      `schema._MIGRATION_019_*` and paste the LITERAL); byte-identity of
      001-019; migration 020's own golden; gapless/ordered tuple through
      20; the exact expected table-name set updated with
      `campaign_tick_datasets`; no dropped tables; downgrade rejected;
      upgrade-from-19; the RAISE-lint class; and the three triggers'
      refusals exercised for real.
- [x] 4.4 `backend/tests/test_storage_campaign_tick_datasets.py` —
      `put_once()` insert, identical-re-pin no-op, divergent-re-pin
      raises `TickDatasetMismatchError` with the row unchanged,
      per-symbol independence within one campaign, and the concurrent
      `IntegrityError` absorb path (simulate it, as the existing
      robustness-config tests do).
- [x] 4.5 Driver tests in the existing driver test module: the `None`
      default writes no row and changes nothing; a declared directory
      pins once across two drives; a moved dataset propagates
      `TickDatasetMismatchError` before any state advance.
- [x] 4.6 Confirm `test_tester_structural_guard.py`,
      `test_permissions.py`, and the forbidden-MT5-symbol source scan all
      still pass unchanged — the new module must trip none of them.

## 5. Docs

- [x] 5.1 `docs/ARCHITECTURE.md` — rewrite the "Still deferred" paragraph
      (lines ~39-45): tick pinning is BUILT, as an attestation not a
      lock, opt-in at the driver seam; the remaining deferred items are
      the gated real-terminal E2E runs only. Update the `user_version`
      reference from 19 to 20 wherever it appears.
- [x] 5.2 `docs/ROADMAP.md` — move tick-data pinning out of "Standing
      follow-ups"/"Remaining", record migration 020 in the per-migration
      ledger, and state the two residuals (opt-in seam,
      first-drive-self-certifies).
- [x] 5.3 `CLAUDE.md` — `user_version` 19 → 20 with migration 020 named,
      and update the closing "Remaining across the whole program"
      sentence so tick-data pinning is no longer listed.

## 6. Delivery gate

- [x] 6.1 `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`
      — full suite green, output pasted verbatim.
- [x] 6.2 `./.venv/Scripts/python.exe -m ruff check .` — clean. Do NOT
      run `ruff format` (CLAUDE.md § "Linting").
- [x] 6.3 Report the independent verification vector's actual output.
