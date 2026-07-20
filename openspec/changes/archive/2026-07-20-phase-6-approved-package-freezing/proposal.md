# Proposal: Phase 6 — Approved-Package Freezing (immutable APPROVED_FOR_DEMO handoff)

## Intent

`MONTE_CARLO_PASSED -> APPROVED_FOR_DEMO` is the terminal System-A edge, and today it is a bare state flip: `machine.transition()` accepts it with zero freeze evidence (only `OUT_OF_SAMPLE_PASSED` is structurally locked, `machine.py:88-93`). A candidate can reach APPROVED_FOR_DEMO with nothing frozen — no identity snapshot, no evidence bundle, no checksum. Phase 6 makes approval mean something: freeze the approved strategy into an immutable, checksummed, versioned package that is the reproducible, tamper-evident handoff to System B (human demo/real). This resolves ROADMAP standing follow-up (a).

## Scope

### In Scope

- Migration 007: `approved_packages` STRICT table — `candidate_id` UNIQUE, `manifest_json`, `code_sha256`, `package_sha256`, `recorded_at_utc` — with write-once RAISE(ABORT) triggers (no UPDATE, no DELETE, no second insert per candidate; copy the `oos_results_no_update`/`_no_delete`/`_one_per_campaign` pattern in `schema.py`).
- `ApprovedPackageRepository`.
- Freeze gate (`backend/src/rtb/campaign/approval_gate.py`) mirroring `montecarlo_gate.py`/`sensitivity_gate.py`: ownership guard, `conn.in_transaction` fail-loud, standalone `enforce_campaign_limits()`, then ONE `with transaction(conn):` block — fresh-state guards (campaign ACTIVE, candidate MONTE_CARLO_PASSED, `CANDIDATE_TRANSITIONS` legality) + plain candidate UPDATE to APPROVED_FOR_DEMO (migration-002 OOS-lock trigger still fires) + transition_log + `approved_packages` insert.
- **Missing-evidence guard (load-bearing)**: fail closed with a typed error, no mutation, unless ALL FOUR gate-evidence rows exist — same-campaign `passed=1 oos_results`, `walk_forward_results`, `sensitivity_results`, `monte_carlo_results`. Manifest snapshots all four.
- `build_manifest()` pure function: canonical, deterministic, sha256-checksummed (mirror `ingest.run_hash()` / migration golden-hash conventions), collecting identity + params + the four evidence snapshots.
- `hash_ea_source(path)` read-only sha256 helper; the gate receives the precomputed `code_sha256` string (file I/O isolated in the helper, gate stays DB-pure).
- Close the residual gap: `machine.transition()` REFUSES `APPROVED_FOR_DEMO` as a target (mirroring the `OUT_OF_SAMPLE_PASSED` refusal), making the freeze gate the SOLE path.
- Public API additions + structural source-scan recheck.

### Out of Scope

- Filesystem archival of code bytes (Approach 3) — code is identified + checksummed, NOT archived; a materialized frozen-code copy is a separate future change. This limitation is stated honestly.
- System-B consumption/audit of the package (Phase 7).
- Full pipeline orchestrator (future; Phase 6 is the freeze gate + its lock only).

## Capabilities

### New Capabilities

- `approved-package-freezing`: manifest building, evidence-complete guard, write-once package persistence, checksums, sole-path approval gate.

### Modified Capabilities

- `campaign-state-machine`: `transition()` refuses `APPROVED_FOR_DEMO`; the edge gains a required gate. No new states/edges.

## Approach

Package shape is **DB-only manifest + external source hash** (user-chosen Approach 2): the `.mq5`/`.ex5` EA is identified and checksummed (`code_sha256`), the canonical manifest is checksummed (`package_sha256`) for tamper detection, immutability is trigger-enforced write-once. Identity/versioning falls out of the existing strategy-identity model: per-(strategy_id, version); any change = new version = new candidates row = its own package. No update path on the freeze table.

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `backend/src/rtb/storage/` | Modified (additive) | Migration 007, write-once triggers, repository |
| `backend/src/rtb/campaign/approval_gate.py` | New | Freeze gate + missing-evidence guard |
| `backend/src/rtb/campaign/machine.py` | Modified | APPROVED_FOR_DEMO refusal in `transition()` |
| Manifest/hash helper module | New | `build_manifest()`, `hash_ea_source()` |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| Non-canonical manifest serialization → unstable `package_sha256` | Med | Design fixes canonical JSON form; determinism tests |
| Code drifts after freeze (bytes not archived) | Med | `code_sha256` makes drift detectable; archival explicitly deferred, honestly documented |
| Refusal in `transition()` breaks an existing caller path | Low | Mirrors settled OOS refusal; tests cover the sole-path property |

## Rollback Plan

Revert gate, helper, and `transition()` refusal; migration 007 is additive/forward-only. Edge returns to the (known-gap) bare-flip state. No earlier-phase behavior changes.

## Dependencies

- Phase 4 state machine + OOS lock trigger — shipped.
- Phase 5 gate pattern (MC/sensitivity gates) and all four evidence tables — shipped.

## Success Criteria

- [ ] APPROVED_FOR_DEMO is reachable ONLY via the freeze gate; `transition()` refuses it.
- [ ] Freeze fails closed (typed error, no mutation) when any of the four evidence rows is absent.
- [ ] `approved_packages` rejects UPDATE, DELETE, and a second insert per candidate (triggers).
- [ ] Same candidate + evidence → byte-identical manifest and identical `package_sha256`.
- [ ] Migration-002 OOS-lock trigger still fires on the candidate UPDATE.
- [ ] No new MT5 symbols; structural source-scan test stays green.

## Open Proposal Questions (flagged for design phase)

1. Exact `manifest_json` schema + canonical serialization for a stable `package_sha256`.
2. Gate input: file path (gate hashes) vs. precomputed `code_sha256` — lean precomputed via `hash_ea_source()`; design finalizes the split.
3. Aggregate-trust lesson: should the freeze RE-VERIFY the evidence rows' own integrity, or trust them as already-guarded (written by the guarded gates)?
4. Error taxonomy: the missing-evidence error, mirroring the `CampaignError` convention.
